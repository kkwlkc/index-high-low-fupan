# -*- coding: utf-8 -*-
"""同花顺行业板块列表与成分、板块 OBV 逐日强势统计、同花顺当日行情增量补齐。"""
import json
import sqlite3
import time
from datetime import datetime, timedelta

import numpy as np
import pandas as pd

from .config import DB, TARGET_FROM, TZ, _dbg, ths_session
from .db_cal import _latest_trading_date, _prev_trading_date


# ---- 板块支持（同花顺行业板块） ----
_BLOCK_LIST_LOADED = False
_BLOCK_LIST_CACHE = []       # [(板块代码, 板块名称)]
_BLOCK_CONS_CACHE = {}       # {板块代码: [(ths代码, 名称)]} 内存缓存

# 板块今日行情补点的最小覆盖率：thsdk 增量补当日时，成功补到的板块数须 >= 该比例，
# 否则整体放弃补当日（避免少数板块补到当日、多数停在上一日导致的"假新鲜"与计数失真）
_BLOCK_TODAY_MIN_COVER = 0.9
# 板块全量重建节流：akshare 板块指数源端收盘后常滞后一日，若 thsdk 当日行情又不可用，
# 会反复触发全量重建（约1-3分钟/次）空转。非 force 时两次重建最小间隔 30 分钟。
_BLOCK_REBUILD_TS = 0.0
_BLOCK_REBUILD_MIN_SEC = 1800


def load_block_list(force=False):
    """获取同花顺行业板块列表，返回 [(板块代码, 板块名称)]，带内存缓存"""
    global _BLOCK_LIST_LOADED
    if _BLOCK_LIST_LOADED and not force:
        return _BLOCK_LIST_CACHE
    with ths_session() as ths:
        resp = ths.ths_industry()
        df = resp.df
    items = [(str(c), str(n)) for c, n in zip(df['代码'], df['名称'])]
    _BLOCK_LIST_CACHE[:] = items
    _BLOCK_LIST_LOADED = True
    return items


def load_block_constituents(block_code):
    """获取板块成分股，返回 [(ths代码, 名称)]（已是ths格式，无需再转换），带内存缓存"""
    if block_code in _BLOCK_CONS_CACHE:
        return _BLOCK_CONS_CACHE[block_code]
    with ths_session() as ths:
        resp = ths.block_constituents(block_code)
        df = resp.df
    items = [(str(c), str(n)) for c, n in zip(df['代码'], df['名称'])]
    _BLOCK_CONS_CACHE[block_code] = items
    return items


def block_display_name(block_code):
    """板块代码 -> 板块名称（列表未加载时触发一次加载）"""
    for c, n in _BLOCK_LIST_CACHE:
        if c == block_code:
            return n
    try:
        for c, n in load_block_list():
            if c == block_code:
                return n
    except Exception:
        pass
    return block_code


# ---- 板块 OBV 逐日强势统计（只看板块指数本身，不看个股） ----
def _block_daily_metrics(df):
    """按板块指数日K（日期/收盘价/成交量）逐日计算 OBV 强势与 60 日线状态。
    规则：OBV[0]=0；收盘涨 OBV[i]=OBV[i-1]+成交量[i]，跌则减，平不变。
    强势：当日 OBV > OBV20日均线 且 当日 OBV > 5个交易日前 OBV。
    60日线：当日收盘价 > 收盘价60日简单移动平均（含当日）。
    返回 {日期: (obv_strong, above60)}，数据不足（<61个交易日）返回 None"""
    df = df.sort_values('日期').reset_index(drop=True)
    # 源端个股行情字段可能异常（'-'/None/NaN）。收盘价用前值填充（缺失 bar 视为平盘延续），
    # 成交量必须按 0 处理：NaN 一旦进入 cumsum 会让 OBV 从该日起永久变成 NaN，
    # 该板块此后再也判不出强势（原实现未处理，属静默错误）。
    closes = pd.to_numeric(df['收盘价'], errors='coerce').ffill().fillna(0.0).astype(float).values
    vols = pd.to_numeric(df['成交量'], errors='coerce').fillna(0.0).astype(float).values
    dates = df['日期'].astype(str).tolist()
    n = len(closes)
    if n < 61:
        return None
    # OBV 向量化：diff>0 累加成交量，diff<0 累减，平盘不变（OBV[0]=0）
    diff = np.diff(closes)
    obv = np.concatenate([[0.0], np.cumsum(
        np.where(diff > 0, vols[1:], np.where(diff < 0, -vols[1:], 0.0)))])
    obv_ma20 = pd.Series(obv).rolling(20).mean().values
    ma60 = pd.Series(closes).rolling(60).mean().values
    out = {}
    for i in range(n):
        if pd.isna(obv_ma20[i]):
            continue
        strong = obv[i] > obv_ma20[i] and i >= 5 and obv[i] > obv[i - 5]
        above60 = (not pd.isna(ma60[i])) and closes[i] > ma60[i]
        out[dates[i]] = (bool(strong), bool(above60))
    return out


def _build_block_daily_stats(krows):
    """汇总板块逐日统计：daily[date] 含两个计数 + 当日板块名称列表。
    每条记录：obv_strong 强势且未站上60日线数（已剔除）/
    obv_strong_above60 强势且站上60日线数（被剔除）/
    obv_strong_names 剔除后强势板块名称列表 / obv_above60_names 被剔除板块名称列表"""
    daily = {}
    total_ok = 0
    for _code, name, data in krows:
        if not data:
            continue
        m = _block_daily_metrics(pd.DataFrame(data))
        if m is None:
            continue
        total_ok += 1
        for d, (strong, above60) in m.items():
            if d < TARGET_FROM:
                continue
            rec = daily.setdefault(d, {'obv_strong': 0, 'obv_strong_above60': 0,
                                       'obv_strong_names': [], 'obv_above60_names': []})
            if strong:
                if above60:
                    # 站上60日线：从强势统计中剔除，单独计入"被剔除"栏
                    rec['obv_strong_above60'] += 1
                    rec['obv_above60_names'].append(name)
                else:
                    rec['obv_strong'] += 1
                    rec['obv_strong_names'].append(name)
    days = [{'date': d, 'obv_strong': v['obv_strong'],
             'obv_strong_above60': v['obv_strong_above60'],
             'obv_strong_names': v['obv_strong_names'],
             'obv_above60_names': v['obv_above60_names']}
            for d, v in sorted(daily.items())]
    meta = {
        'index': 'BLOCK_OBV_DAILY', 'name': '板块OBV强势统计',
        'n': total_ok, 'total': len(krows),
        'period': f"{days[0]['date']} ~ {days[-1]['date']}" if days else '-',
    }
    return {'days': days, 'meta': meta}


def _block_today_ths_quotes(block_codes, last_close_map):
    """用 thsdk 补齐板块指数今日实时行情（akshare 数据源延迟缺当天K线）。
    串行调用 market_data_block：基础数据(成交量) -> sleep 1.2s -> 扩展(涨幅)。
    今日收盘 = 昨日收盘 × (1 + 涨幅/100)；返回 {code: {'日期','收盘价','成交量'}}，个别失败跳过。
    """
    today = datetime.now(TZ).strftime('%Y-%m-%d')
    result = {}
    if not block_codes:
        return result
    try:
        with ths_session() as ths:
            base = ths.market_data_block(block_codes, query_key='基础数据')
            time.sleep(1.2)
            ext = ths.market_data_block(block_codes, query_key='扩展')
        vol_map = {}
        for _, r in base.df.iterrows():
            try:
                vol_map[str(r['代码'])] = float(r['成交量'])
            except (TypeError, ValueError):
                # 单板块成交量字段异常（'-'/None/NaN）跳过，不影响其余板块
                continue
        for _, r in ext.df.iterrows():
            code = str(r['代码'])
            last_close = last_close_map.get(code)
            if last_close is None or code not in vol_map:
                continue
            try:
                chg = float(r['涨幅'])
            except (TypeError, ValueError):
                continue
            close = round(last_close * (1 + chg / 100.0), 4)
            result[code] = {'日期': today, '收盘价': close, '成交量': vol_map[code]}
    except Exception as e:
        print(f'[obv_daily] ths today quotes ERR {e}', flush=True)
    return result


def _block_via_ths_incremental(krows, target_date):
    """thsdk 增量补齐板块指数K线到指定交易日：收集末条日期<target 的板块，
    用 market_data_block 当日实时行情以“昨收×(1+涨幅%)”补当日收盘点，
    省去 akshare 全量重拉（90块约3分钟）。任一块失败整体返回 None 由调用方兜底。
    返回补到 target 后的完整 krows；已全到无需补时原样返回。"""
    need_today = []
    last_close_map = {}
    for code, name, data in krows:
        if data and data[-1]['日期'] < target_date:
            need_today.append(code)
            last_close_map[code] = float(data[-1]['收盘价'])
    if not need_today:
        return krows
    quotes = _block_today_ths_quotes(need_today, last_close_map)
    # 覆盖率不足时整体放弃补当日：若只补到少数板块，逐日统计会在当日用不完整数据
    # 计数（明显偏低），且 meta 仍会被标为最新交易日造成"假新鲜"，多数板块永远停
    # 在上一日。
    if not quotes or len(quotes) < _BLOCK_TODAY_MIN_COVER * len(need_today):
        _dbg(f'block inc today insufficient {len(quotes) if quotes else 0}/'
             f'{len(need_today)} -> skip')
        return None
    out = []
    for code, name, data in krows:
        q = quotes.get(code)
        if q and (not data or data[-1]['日期'] < q['日期']):
            data = list(data) + [q]
        out.append((code, name, data))
    return out


def _cached_block_stats():
    """从 block_kline 缓存直接构建逐日统计（不联网）。用于全量重建被节流时退回
    现有缓存结果，避免数据源滞后时界面显示空白。失败返回 None。"""
    try:
        con = sqlite3.connect(DB)
        con.execute('PRAGMA busy_timeout=5000')
        rows = con.execute("SELECT code, name, data FROM block_kline").fetchall()
        con.close()
        if not rows:
            return None
        krows = [(c, n, json.loads(d)) for c, n, d in rows]
        return _build_block_daily_stats(krows)
    except Exception as e:
        _dbg(f'cached block stats ERR {type(e).__name__}: {e}')
        return None


def get_block_obv_daily(force=False):
    """逐日统计板块指数 OBV 强势：返回 {'days': [{'date','obv_strong','obv_strong_above60'}], 'meta'}。
    数据：90个同花顺行业板块指数日K（akshare ak.stock_board_industry_index_ths，只看板块指数本身）。
    缓存：block_kline 表 + meta.block_obv_daily_date（= 实际写入数据的真实最新日期）。
    meta 记录的是源端真实最新日期而非"最新交易日"；
    源端未出更新则命中缓存秒出；源端更新则自动全量重建，保证板块自动更新到源可得最新。
    统计区间：TARGET_FROM 起；首次联网较慢，二次缓存秒出。
    """
    # 模块级节流时间戳必须在函数内声明 global：下方有赋值（_BLOCK_REBUILD_TS = ...），
    # 未声明时它被当作局部变量，上方节流判断读取它就会抛
    # UnboundLocalError，导致板块数据在"缓存未命中、需要全量重建"时永远加载失败。
    global _BLOCK_REBUILD_TS
    con = sqlite3.connect(DB)
    con.execute('PRAGMA busy_timeout=5000')
    latest = _latest_trading_date()
    row = con.execute("SELECT value FROM meta WHERE key='block_obv_daily_date'").fetchone()
    if not force and row and row[0]:
        krows = con.execute("SELECT code, name, data FROM block_kline").fetchall()
        con.close()
        if krows:
            krows = [(c, n, json.loads(d)) for c, n, d in krows]
            stats = _build_block_daily_stats(krows)
            # 防"假新鲜"：meta 标为最新交易日但数据实际未含该日时
            # （如上次 thsdk 补今日行情失败仍写入 meta），强制重新联网更新。
            # 命中要求缓存数据实际日期与 meta 一致，且源端未出现更新日期。
            if stats['days'] and stats['days'][-1]['date'] == row[0]:
                if row[0] >= latest:
                    # 缓存已覆盖最近一个完整交易日：源端不可能有更新，
                    # 直接命中（免 thsdk 板块列表 + akshare 探针两次联网）
                    return stats
                # 缓存落后于最新交易日（跨日/收盘后首次运行）。
                # 注意：akshare 板块指数源端收盘后常滞后一日，不能以其日期判定
                # “源端未更新”（否则 thsdk 补当日路径永不触发，板块永远停在 T-1）。
                # 当日已收盘（>=15:10）且最新交易日即今天时，用 thsdk 增量补当日；
                # 补不到（盘中/未出/失败）则命中现有缓存，等下一轮自动更新。
                today = datetime.now(TZ).strftime('%Y-%m-%d')
                now = datetime.now(TZ)
                prev_td = _prev_trading_date(latest)
                cache_last = stats['days'][-1]['date'] if stats['days'] else None
                # 仅当缓存末条紧邻最新交易日（== prev_td，只缺 latest 一个点）时，
                # thsdk 增量补当日才安全；若中间缺交易日（缓存末条 < prev_td，如缓存
                # 停08-31而latest=09-02缺09-01），增量会跳过缺失日致板块K线日期不连续
                # 且永不回补，必须 fall through 到 akshare 全量重建（源端滞后一日亦可
                # 捕获缺失日）。
                if cache_last != prev_td:
                    _dbg(f'block cache gap -> rebuild: latest={latest} cache_last={cache_last} '
                         f'prev_td={prev_td}')
                elif latest == today and now.hour * 60 + now.minute >= 15 * 60 + 10:
                    inc = _block_via_ths_incremental(krows, latest)
                    if inc is not None:
                        stats2 = _build_block_daily_stats(inc)
                        if stats2['days'] and stats2['days'][-1]['date'] == latest:
                            # 写库并更新 meta（数据已含 latest → 后续直接命中秒出）
                            con2 = sqlite3.connect(DB)
                            con2.execute('PRAGMA busy_timeout=5000')
                            for c, n, dd in inc:
                                con2.execute(
                                    "INSERT OR REPLACE INTO block_kline(code,name,data,ts) VALUES(?,?,?,?)",
                                    (c, n, json.dumps(dd, ensure_ascii=False), time.time()))
                            con2.execute(
                                "INSERT OR REPLACE INTO meta(key,value) VALUES('block_obv_daily_date',?)",
                                (latest,))
                            con2.commit()
                            con2.close()
                            _dbg(f'block incremental->latest {latest} OK ({len(inc)} blocks)')
                            return stats2
                    _dbg(f'block inc today unavailable (latest={latest} row0={row[0]}) -> keep cache')
                    return stats
                elif latest == today:
                    # 盘中：今日数据源端必无，保留缓存，等收盘后(>=15:10)增量补当日
                    _dbg(f'block cache intraday keep: latest={latest} now={now.strftime("%H:%M")}')
                    return stats
                else:
                    # 缓存落后于已完成的过去交易日（跨日，如最新T=昨日08-31而缓存停在08-28）。
                    # 源端(akshare 板块指数)收盘后滞后一日，此刻重查可捕捉缺失交易日，
                    # 走全量重建补上，避免板块永远停在更早日期。
                    _dbg(f'block cache stale -> rebuild: latest={latest} row0={row[0]} '
                         f'now={now.strftime("%H:%M")}')
                    # fall through 到下方 akshare 全量重建
    con.close()

    # 节流：非 force 且距上次全量重建过近时，退回缓存结果。
    # 触发场景：akshare 板块指数源端收盘后滞后一日，且 thsdk 当日行情又不可用时，
    # 板块 meta 始终落后于最新交易日 -> watchdog 每 2 分钟判定一次"陈旧"并触发全量
    # 重建（90 块 × 联网约 1-3 分钟），反复空转。这里限制重建频率，缓存结果仍可显示。
    if not force:
        if time.time() - _BLOCK_REBUILD_TS < _BLOCK_REBUILD_MIN_SEC:
            cached_stats = _cached_block_stats()
            if cached_stats is not None:
                _dbg('block rebuild throttled -> return cache')
                return cached_stats
    _BLOCK_REBUILD_TS = time.time()

    import akshare as ak  # 局部导入，避免启动变慢
    today = datetime.now(TZ)
    # 拉足够长历史：确保 TARGET_FROM 之前有 60 个以上交易日，60日均线从统计首日起即有值
    _from_d = datetime.strptime(TARGET_FROM, '%Y-%m-%d').replace(tzinfo=TZ)
    start = min(today - timedelta(days=300),
                _from_d - timedelta(days=100)).strftime('%Y%m%d')
    end = today.strftime('%Y%m%d')
    blocks = load_block_list()
    _dbg(f'get_block_obv_daily blocks={len(blocks)} latest={latest}')
    con = sqlite3.connect(DB)
    con.execute('PRAGMA busy_timeout=5000')
    krows = []
    need_today = []        # 最新日期缺今天的板块
    last_close_map = {}    # {code: akshare最后一日收盘价}
    last_date_map = {}     # {code: akshare最后一日日期}
    for code, name in blocks:
        try:
            df = ak.stock_board_industry_index_ths(
                symbol=name, start_date=start, end_date=end)
            if df is None or df.empty:
                raise ValueError('empty df')
            df = df.sort_values('日期')
            df['日期'] = pd.to_datetime(df['日期']).dt.strftime('%Y-%m-%d')
            data = df[['日期', '收盘价', '成交量']].to_dict('records')
            if data:
                last_date_map[code] = data[-1]['日期']
                if data[-1]['日期'] < latest:
                    need_today.append(code)
                    last_close_map[code] = float(data[-1]['收盘价'])
            krows.append((code, name, data))
        except Exception as e:
            _dbg(f'block {name}({code}) ERR {type(e).__name__}: {e}')
            print(f'[obv_daily] {name} ERR {e}', flush=True)
        time.sleep(0.3)
    # akshare 数据源延迟缺当天 -> 用 thsdk 补齐今日行情点，追加到板块K线序列末尾。
    # 仅当 akshare 末条紧邻最新交易日（只缺 latest 一天）时才补当日：缺多日时直接
    # 追加今日会造成日期断层（中间交易日永远缺失且无法回补），必须放弃补点。
    if need_today:
        prev_td = _prev_trading_date(latest)
        adjacent = [c for c in need_today if last_date_map.get(c) == prev_td]
        if len(adjacent) < len(need_today):
            _dbg(f'block akshare gap >1 day -> skip thsdk today patch '
                 f'({len(adjacent)}/{len(need_today)} adjacent)')
        else:
            today_quotes = _block_today_ths_quotes(need_today, last_close_map)
            if today_quotes and len(today_quotes) >= _BLOCK_TODAY_MIN_COVER * len(need_today):
                fixed = 0
                for i, (code, name, data) in enumerate(krows):
                    q = today_quotes.get(code)
                    if q:
                        krows[i] = (code, name, data + [q])
                        fixed += 1
                _dbg(f'block today quotes fixed {fixed}/{len(need_today)}')
            else:
                _dbg(f'block today quotes insufficient '
                     f'{len(today_quotes) if today_quotes else 0}/{len(need_today)} -> skip today')
    for code, name, data in krows:
        con.execute("INSERT OR REPLACE INTO block_kline(code,name,data,ts) VALUES(?,?,?,?)",
                    (code, name, json.dumps(data, ensure_ascii=False), time.time()))
    stats = _build_block_daily_stats(krows)
    # meta 记录实际数据的真实最新日期（thsdk 补今日失败时可能仍是上一交易日），
    # 供下次启动按探针源端日期判定缓存新鲜度，避免"假新鲜"与每日重复全量重建
    real_latest = stats['days'][-1]['date'] if stats['days'] else latest
    con.execute("INSERT OR REPLACE INTO meta(key,value) VALUES('block_obv_daily_date',?)",
                (real_latest,))
    con.commit()
    con.close()
    return stats
