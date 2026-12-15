# -*- coding: utf-8 -*-
"""大盘每日情绪统计（同花顺问财）、成交总额回填、涨停/连板/跌停/炸板个股明细。"""
import bisect
import json
import sqlite3
import threading
import time
from datetime import datetime, timedelta

import pandas as pd

from .config import DB, MARKET_MAX_CONSEC_FAIL, TARGET_FROM, _dbg, ths_session
from .db_cal import _calendar, _latest_trading_date


# ---- 大盘每日情绪统计（同花顺 i 问财 wencai_nlp，含ST口径） ----
# 口径与用户确认的表格一致：红盘/绿盘/实际涨停(含ST)/非一字涨停/跌停(含ST)/
# 炸板(问财口径，含ST)/连板(连续涨停天数>=2)/二连板/三连板/三连板以上(>=4)/
# 最高板(非ST股票的连续涨停天数最大值)
def _cn_date(date_str):
    """'2026-08-26' -> '2026年8月26日'"""
    y, m, d = date_str.split('-')
    return f'{int(y)}年{int(m)}月{int(d)}日'


def _wencai_query(ths, cond, retries=4):
    """问财查询：成功返回 DataFrame（可能0行=当日无此情形）；
    接口返回 success=False（限频/超时等，df为空但不抛异常）或抛异常时
    重试，仍失败返回 None（与空结果严格区分，防止误记为0）"""
    last_err = None
    for attempt in range(retries):
        try:
            resp = ths.wencai_nlp(cond)
            if resp is not None and getattr(resp, 'success', True):
                df = resp.df
                return df if df is not None else pd.DataFrame()
            last_err = getattr(resp, 'error', 'success=False')
        except Exception as e:
            last_err = f'{type(e).__name__}: {e}'
        time.sleep(0.8 * (attempt + 1))
    _dbg(f'wencai ERR {cond}: {last_err}')
    return None


def _find_col(df, key):
    """按关键词模糊匹配列名（问财列名带日期后缀，如 '涨停类型[20260826]'）"""
    for c in df.columns:
        if key in str(c):
            return c
    return None


def _query_market_day(ths, date_str):
    """单日大盘情绪统计：5条问财查询。
    返回 dict（12项统计）；五项全为空结果返回 'skip'（非交易日）；
    任一查询失败返回 None（调用方保留待下次重试）。"""
    cn = _cn_date(date_str)
    # 逐条查询并在首条失败时立即中止：连接不可用/限频时后续几条必然同样失败，
    # 原实现先把 5 条全部跑完（每条内部重试 4 轮约 8 秒）再用 any() 判断，
    # 一个失败的日期要白等约 30 秒。
    dfs = []
    for cond in (f'{cn}涨跌幅大于0的股票',
                 f'{cn}涨跌幅小于0的股票',
                 f'{cn}涨停的股票，连续涨停天数，涨停类型',
                 f'{cn}跌停的股票',
                 f'{cn}炸板的股票'):
        if dfs:
            time.sleep(0.4)
        df = _wencai_query(ths, cond)
        if df is None:
            return None
        dfs.append(df)
    if all(len(df) == 0 for df in dfs):
        return 'skip'  # 非交易日：问财无任何记录
    df_red, df_green, df_zt, df_dt, df_zb = dfs

    rec = {'red': len(df_red), 'green': len(df_green),
           'zt': len(df_zt), 'dt': len(df_dt), 'zhaban': len(df_zb)}
    rec['fzt'] = rec['zt']
    rec['yizi'] = 0
    rec['lb'] = 0
    rec['lb2'] = 0
    rec['lb3'] = 0
    rec['lb3p'] = 0
    rec['high_lb'] = 0
    if len(df_zt) > 0:
        lb_col = _find_col(df_zt, '连续涨停天数')
        type_col = _find_col(df_zt, '涨停类型')
        name_col = _find_col(df_zt, '股票简称') or _find_col(df_zt, '股票名称')
        # 整列预解析（替代逐行构造 pd.Series，历史回填明显提速）
        n_zt = len(df_zt)
        if lb_col is not None:
            lb_nums = pd.to_numeric(df_zt[lb_col], errors='coerce').tolist()
            lb_strs = df_zt[lb_col].fillna('').astype(str).tolist()
        else:
            lb_nums = [float('nan')] * n_zt
            lb_strs = [''] * n_zt
        # pandas 3.x 的字符串 dtype 保留缺失值为 NaN（不再转成 'nan'），直接
        # astype(str) 后元素仍是 float，后续 in/startswith 会抛 TypeError；
        # 先 fillna('') 再转字符串，缺失值统一为空串。
        types = (df_zt[type_col].fillna('').astype(str).tolist()
                 if type_col is not None else [''] * n_zt)
        names = (df_zt[name_col].fillna('').astype(str).tolist()
                 if name_col is not None else [''] * n_zt)
        for i in range(n_zt):
            if lb_col is not None and pd.notna(lb_nums[i]):
                lb_days = int(lb_nums[i])
            else:
                # 中文数字或文本：按字符串解析，失败按首板计
                try:
                    lb_days = int(lb_strs[i].strip())
                except Exception:
                    lb_days = 1
            if '一字' in types[i]:
                rec['yizi'] += 1
            if lb_days >= 2:
                rec['lb'] += 1
            if lb_days == 2:
                rec['lb2'] += 1
            elif lb_days == 3:
                rec['lb3'] += 1
            elif lb_days >= 4:
                rec['lb3p'] += 1
            # 最高板：剔除 ST/*ST
            if not names[i].startswith(('ST', '*ST')):
                rec['high_lb'] = max(rec['high_lb'], lb_days)
    rec['fzt'] = rec['zt'] - rec['yizi']
    # 一致性校验（防接口异常导致错误数据入库）：
    # 涨停股必为红盘、跌停股必为绿盘、连板股必为涨停子集
    if rec['red'] < rec['zt'] or rec['green'] < rec['dt'] or rec['lb'] > rec['zt']:
        _dbg(f'market_daily {date_str} inconsistent: {rec} -> retry next run')
        return None
    return rec


def _market_trade_dates():
    """统计区间交易日列表：优先用交易日历（已由 _calendar 缓存），
    失败回退 klines 缓存日期并集。返回 ['YYYY-MM-DD', ...]（升序，不含未来日期）"""
    latest = _latest_trading_date()
    days = _calendar()
    if days:
        i = bisect.bisect_right(days, latest)
        j = bisect.bisect_left(days, TARGET_FROM)
        return days[j:i]
    # 回退：取 klines 缓存中若干只股票的日期并集。
    # 原写法 LIMIT 20 可能正好取到长期停牌/已剔除成分的孤儿记录（日期停在旧
    # 交易日），导致回退出的日期集合不含最新交易日；这里扩大样本并并入
    # market_daily 已统计的交易日（该表由 get_market_daily 维护，日期准确）。
    try:
        con = sqlite3.connect(DB)
        con.execute('PRAGMA busy_timeout=5000')
        rows = con.execute("SELECT data FROM klines LIMIT 300").fetchall()
        days = set()
        try:
            for (d,) in con.execute("SELECT date FROM market_daily"):
                days.add(d)
        except Exception:
            pass
        con.close()
        for (data,) in rows:
            try:
                for r in json.loads(data):
                    days.add(r['时间'])
            except Exception:
                continue
        return sorted(d for d in days if TARGET_FROM <= d <= latest)
    except Exception:
        return []


def _market_volume_cached():
    """只读市场成交总额缓存 {date: 万亿float}，绝不联网回填。
    用于 get_market_daily 渲染秒出：成交总额缺失时先显示 '-'，
    由后台线程 _market_volume_backfill 补全后回调界面刷新。"""
    try:
        con = sqlite3.connect(DB)
        con.execute('PRAGMA busy_timeout=5000')
        rows = con.execute("SELECT date, vol FROM market_volume").fetchall()
        con.close()
        return {d: v for d, v in rows}
    except Exception:
        return {}


def market_volume_needs_backfill():
    """成交总额缓存是否未覆盖最近交易日、存在历史缺口或口径非 official（需后台回填）。"""
    try:
        latest = _latest_trading_date()
    except Exception:
        latest = None
    try:
        con = sqlite3.connect(DB)
        con.execute('PRAGMA busy_timeout=5000')
        row = con.execute("SELECT value FROM meta WHERE key='market_volume_src'").fetchone()
        con.close()
        official = bool(row and row[0] == 'official')
    except Exception:
        official = False
    if not official:
        return True
    cache = _market_volume_cached()
    if latest is not None and latest not in cache:
        return True
    # 历史缺口：交易日历中任一交易日缺失（如程序多日未运行/中间某日接口失败）
    try:
        dates = _market_trade_dates()
    except Exception:
        dates = []
    for d in dates:
        if d not in cache:
            return True
    return False


# 成交总额后台回填：多调用方共享一个后台线程，回填完成后统一回调（GUI 侧刷新）
_VOL_BG_LOCK = threading.Lock()
_VOL_BG_ACTIVE = False
_VOL_BG_CBS = []


def request_volume_backfill(on_done=None):
    """请求后台回填市场成交总额；若已有回填线程在跑则把 on_done 挂到完成回调列表。
    幂等：无论调用多少次，同一时刻只跑一个回填线程。on_done 在回填完成后于后台线程调用。"""
    global _VOL_BG_ACTIVE
    with _VOL_BG_LOCK:
        if on_done is not None:
            _VOL_BG_CBS.append(on_done)
        if _VOL_BG_ACTIVE:
            return False
        _VOL_BG_ACTIVE = True

    def _run():
        # 嵌套函数不会继承外层的 global 声明：这里必须自己声明，否则下方赋值会创建
        # 局部变量，模块级 _VOL_BG_ACTIVE 永远保持 True，之后的回填请求全部被"幂等"挡掉
        global _VOL_BG_ACTIVE
        try:
            _market_volume_map(force=False)
        except Exception as e:
            _dbg(f'volume backfill ERR {type(e).__name__}: {e}')
        finally:
            with _VOL_BG_LOCK:
                _VOL_BG_ACTIVE = False
                cbs = _VOL_BG_CBS[:]
                _VOL_BG_CBS.clear()
            for cb in cbs:
                try:
                    cb()
                except Exception as e:
                    _dbg(f'volume backfill cb ERR {type(e).__name__}: {e}')

    threading.Thread(target=_run, daemon=True).start()
    return True


def _market_volume_map(force=False):
    """每日市场成交总额（沪深两市股票成交金额之和，单位：万亿元），缓存 market_volume 表。
    口径：上交所 stock_sse_deal_daily 股票成交金额 + 深交所 stock_szse_summary 股票成交金额，
    两市相加换算万亿（保留2位）。返回 {date: 万亿float}。
    快速路径：口径为 official 且缓存无任何缺口（含历史交易日）则免联网；
    否则逐日回填缺失交易日（TARGET_FROM 起约100+日，约2-4分钟，后台执行）。"""
    try:
        latest = _latest_trading_date()
    except Exception:
        latest = None
    try:
        con = sqlite3.connect(DB)
        con.execute('PRAGMA busy_timeout=5000')
        row = con.execute("SELECT value FROM meta WHERE key='market_volume_src'").fetchone()
        rows = con.execute("SELECT date, vol FROM market_volume").fetchall()
        con.close()
        official = bool(row and row[0] == 'official')
        cache = {d: v for d, v in rows}
    except Exception:
        cache = {}
        official = False
    try:
        dates = _market_trade_dates()
    except Exception:
        dates = []
    if not dates:
        dates = sorted(d for d in cache if (latest is None or d <= latest))
    todo = [d for d in dates if d not in cache]
    if force and latest is not None and latest not in todo and latest in dates:
        todo.append(latest)
    # 兜底：无论交易日历是否可用，只要最新交易日 T 未缓存就必须补。
    # 日历接口失败时 dates 会回退成 klines 前20只股票的日期并集，而这些股票
    # 可能是已从成分股剔除、长期停牌的孤儿记录（库里存在停在 08-25 的 192 只），
    # 于是 T 根本不在 dates 里、todo 为空，成交额一次网络请求都不发就"回填完成"，
    # 最新交易日成交额永远显示'-'（用户反馈"成交总额没有自动更新"的直接原因）。
    if latest is not None and latest not in cache and latest not in todo:
        todo.append(latest)
    # 快速路径：口径正确且无任何缺口（含中间交易日）才免联网直接返回。
    # 原实现只判 latest 是否在缓存，中间某日缺失（接口失败/程序多日未运行）时
    # 仍误判为新鲜而跳过回填，导致这些交易日成交额永久显示'-'。
    if not force and official and not todo:
        return cache
    if not official:
        # 旧口径数据（腾讯源指数成交额）作废，清空重拉
        try:
            con = sqlite3.connect(DB)
            con.execute('PRAGMA busy_timeout=5000')
            con.execute("DELETE FROM market_volume")
            con.commit()
            con.close()
        except Exception:
            pass
        cache = {}
        todo = [d for d in dates]
    if todo:
        import akshare as ak
        con = sqlite3.connect(DB)
        con.execute('PRAGMA busy_timeout=5000')
        n_ok = 0
        consec_fail = 0
        for d in todo:
            try:
                d_compact = d.replace('-', '')
                sse = ak.stock_sse_deal_daily(date=d_compact)
                amt_sse = float(sse[sse['单日情况'] == '成交金额']['股票'].values[0])  # 亿元
                szse = ak.stock_szse_summary(date=d_compact)
                amt_szse = float(szse[szse['证券类别'] == '股票']['成交金额'].values[0]) / 1e8  # 元→亿元
                total_yi = amt_sse + amt_szse  # 亿元
                v = round(total_yi / 1e4, 4)   # 万亿元
                con.execute("INSERT OR REPLACE INTO market_volume(date,vol,ts) VALUES(?,?,?)",
                            (d, v, time.time()))
                cache[d] = v
                n_ok += 1
                consec_fail = 0
            except Exception as e:
                _dbg(f'market_volume {d} ERR {type(e).__name__}: {e}')
                # 熔断：交易所接口不可用时空转上百天毫无意义
                consec_fail += 1
                if consec_fail >= MARKET_MAX_CONSEC_FAIL:
                    _dbg(f'market_volume abort after {consec_fail} consecutive failures')
                    break
        # 只有至少成功一天才标记为 official：全部失败时也标 official，
        # 会让后续判定误以为缓存已是权威口径而停止重试
        if n_ok:
            con.execute("INSERT OR REPLACE INTO meta(key,value) VALUES('market_volume_src','official')")
        con.commit()
        con.close()
    return cache


def get_market_daily(force=False, progress_cb=None):
    """大盘每日情绪统计（问财口径，含ST）。
    缓存：market_daily 表（valid=0 表示非交易日，避免重复探测）。
    快速路径：缓存已覆盖最近一个完整交易日（且非 force）时完全不联网
    ——跳过交易日历接口与问财查询，直接从缓存返回（启动秒出）。
    缓存落后时：todo = 未缓存日期逐日回填；force=True 额外重查最近一个
    交易日（立即刷新用）。写库使用单连接批量提交。
    返回 {'days': [{'date','red','green','zt','yizi','fzt','dt','zhaban',
    'lb','lb2','lb3','lb3p','high_lb'}], 'meta': {...}}"""
    con = sqlite3.connect(DB)
    con.execute('PRAGMA busy_timeout=5000')
    con.execute("CREATE TABLE IF NOT EXISTS market_daily("
                "date TEXT PRIMARY KEY, valid INTEGER, red INTEGER, green INTEGER,"
                "zt INTEGER, yizi INTEGER, fzt INTEGER, dt INTEGER, zhaban INTEGER,"
                "lb INTEGER, lb2 INTEGER, lb3 INTEGER, lb3p INTEGER, high_lb INTEGER, ts REAL)")
    cached = {}
    for row in con.execute("SELECT date, valid, red, green, zt, yizi, fzt, dt, zhaban,"
                           " lb, lb2, lb3, lb3p, high_lb FROM market_daily"):
        cached[row[0]] = row
    con.close()

    latest = _latest_trading_date()
    todo = []
    # 快速路径判定：最新交易日已有缓存记录（含 valid=0 的节假日探测记录）即视为新鲜；
    # 另需缓存已覆盖统计起点附近（避免起点前移后旧缓存命中导致更早历史永不回填）。
    _need_from = (datetime.strptime(TARGET_FROM, '%Y-%m-%d')
                  + timedelta(days=10)).strftime('%Y-%m-%d')
    history_gap = bool(cached) and min(cached) > _need_from
    if force or latest not in cached or history_gap:
        dates = _market_trade_dates()
        if not dates:
            dates = sorted(d for d in cached if TARGET_FROM <= d <= latest)
        todo = [d for d in dates if d not in cached]
        if force and latest not in todo:
            todo.append(latest)

    if todo:
        n_done = 0
        consec_fail = 0
        con = sqlite3.connect(DB)
        con.execute('PRAGMA busy_timeout=5000')
        try:
            for d in todo:
                # 每个交易日开一个独立会话：
                # 1) 不长时间独占连接锁，指数/板块拉取不会被大盘回填饿死；
                # 2) 连接若被异常掐断，下一天重新 connect 即可自愈。
                try:
                    with ths_session() as ths:
                        r = _query_market_day(ths, d)
                except Exception as e:
                    _dbg(f'market_daily {d} session ERR {type(e).__name__}: {e}')
                    r = None
                if r is None:
                    consec_fail += 1
                    _dbg(f'market_daily {d} query failed, skip for next run')
                    # 熔断：问财连续不可用（限频/未连接/休市）时立即中止，
                    # 否则上百个日期每个都要空转重试 4 轮，白等数十分钟。
                    if consec_fail >= MARKET_MAX_CONSEC_FAIL:
                        _dbg(f'market_daily abort after {consec_fail} consecutive failures')
                        break
                else:
                    consec_fail = 0
                    if r == 'skip':
                        con.execute(
                            "INSERT OR REPLACE INTO market_daily"
                            "(date,valid,red,green,zt,yizi,fzt,dt,zhaban,"
                            "lb,lb2,lb3,lb3p,high_lb,ts) "
                            "VALUES(?,0,0,0,0,0,0,0,0,0,0,0,0,0,?)", (d, time.time()))
                        cached[d] = (d, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0, time.time())
                    else:
                        con.execute(
                            "INSERT OR REPLACE INTO market_daily"
                            "(date,valid,red,green,zt,yizi,fzt,dt,zhaban,"
                            "lb,lb2,lb3,lb3p,high_lb,ts) "
                            "VALUES(?,1,?,?,?,?,?,?,?,?,?,?,?,?,?)",
                            (d, r['red'], r['green'], r['zt'], r['yizi'], r['fzt'],
                             r['dt'], r['zhaban'], r['lb'], r['lb2'], r['lb3'],
                             r['lb3p'], r['high_lb'], time.time()))
                        cached[d] = (d, 1, r['red'], r['green'], r['zt'], r['yizi'],
                                     r['fzt'], r['dt'], r['zhaban'], r['lb'], r['lb2'],
                                     r['lb3'], r['lb3p'], r['high_lb'], time.time())
                    con.commit()
                n_done += 1
                if progress_cb:
                    progress_cb(n_done, len(todo))
        finally:
            con.close()

    # 从（已含本次写入的）内存缓存直接构建，省一次全表扫描
    day_list = []
    # 成交总额：只读缓存秒出（缺失显示'-'），不阻塞大盘渲染；
    # 若缓存未覆盖最新交易日，交由 GUI 侧 request_volume_backfill 后台补全后刷新
    vol_map = _market_volume_cached()
    for d, row in cached.items():
        if d < TARGET_FROM or not row[1]:
            continue
        day_list.append({'date': d, 'red': row[2], 'green': row[3], 'zt': row[4],
                         'yizi': row[5], 'fzt': row[6], 'dt': row[7], 'zhaban': row[8],
                         'lb': row[9], 'lb2': row[10], 'lb3': row[11], 'lb3p': row[12],
                         'high_lb': row[13], 'vol': vol_map.get(d)})
    day_list.sort(key=lambda x: x['date'])
    meta = {
        'index': 'MARKET_DAILY', 'name': '大盘情绪统计',
        'n': len(day_list), 'total': len(day_list),
        'period': f"{day_list[0]['date']} ~ {day_list[-1]['date']}" if day_list else '-',
    }
    return {'days': day_list, 'meta': meta}


def _build_market_detail(date_str, rows):
    """从 market_detail 缓存行构建明细 dict。
    rows 元素形如 (kind, code, name, lb_days, xtype, valid)"""
    for r in rows:
        if r[0] == 'skip':
            return {'date': date_str, 'skip': True}
    out = {'date': date_str, 'zt': [], 'dt': [], 'zb': []}
    for kind, code, name, lb, xtype, valid in rows:
        if not valid:
            continue
        item = {'code': code, 'name': name}
        if kind == 'zt':
            item['lb_days'] = lb
            item['xtype'] = xtype
        out[kind].append(item)
    return out


def get_market_day_detail(date_str, force=False):
    """按交易日查询大盘明细个股（涨停/跌停/炸板，涨停行含连板天数与涨停类型），带缓存。
    缓存表 market_detail：(date,kind,code) 唯一，kind in (zt/dt/zb)，valid=0 表示非交易日。
    缓存命中直接返回；否则联网问财查询（3条）逐行入库。
    返回 {'date', 'zt':[...], 'dt':[...], 'zb':[...]} 或 {'date','skip':True}（非交易日）；
    任一查询失败返回 None（调用方保留待下次重试）。"""
    con = sqlite3.connect(DB)
    con.execute('PRAGMA busy_timeout=5000')
    con.execute("CREATE TABLE IF NOT EXISTS market_detail("
                "date TEXT, kind TEXT, code TEXT, name TEXT,"
                "lb_days INTEGER, xtype TEXT, valid INTEGER, ts REAL,"
                "PRIMARY KEY(date, kind, code))")
    rows = con.execute("SELECT kind, code, name, lb_days, xtype, valid"
                       " FROM market_detail WHERE date=?", (date_str,)).fetchall()
    con.close()
    if rows and not force:
        return _build_market_detail(date_str, rows)

    cn = _cn_date(date_str)
    with ths_session() as ths:
        df_zt = _wencai_query(ths, f'{cn}涨停的股票，连续涨停天数，涨停类型')
        if df_zt is None:
            return None  # 连接不可用：不必再跑后两条，交给下次重试
        time.sleep(0.4)
        df_dt = _wencai_query(ths, f'{cn}跌停的股票')
        time.sleep(0.4)
        df_zb = _wencai_query(ths, f'{cn}炸板的股票')
    if df_zt is None or df_dt is None or df_zb is None:
        return None
    if len(df_zt) == 0 and len(df_dt) == 0 and len(df_zb) == 0:
        con = sqlite3.connect(DB)
        con.execute('PRAGMA busy_timeout=5000')
        con.execute("INSERT OR REPLACE INTO market_detail"
                    "(date,kind,code,name,lb_days,xtype,valid,ts)"
                    " VALUES(?,?,?,?,?,?,?,?)",
                    (date_str, 'skip', '', '', 0, '', 0, time.time()))
        con.commit()
        con.close()
        return {'date': date_str, 'skip': True}

    ins = []  # 元素: (kind, code, name, lb_days, xtype, valid)
    for kind, df in (('zt', df_zt), ('dt', df_dt), ('zb', df_zb)):
        if df is None or len(df) == 0:
            continue
        code_col = _find_col(df, '股票代码')
        name_col = _find_col(df, '股票简称') or _find_col(df, '股票名称')
        n = len(df)
        codes = (df[code_col].astype(str).tolist() if code_col is not None
                 else [str(i + 1) for i in range(n)])
        names = (df[name_col].astype(str).tolist() if name_col is not None
                 else [''] * n)
        if kind == 'zt':
            lb_col = _find_col(df, '连续涨停天数')
            type_col = _find_col(df, '涨停类型')
            lb_nums = (pd.to_numeric(df[lb_col], errors='coerce').tolist()
                       if lb_col is not None else [float('nan')] * n)
            lb_strs = (df[lb_col].astype(str).tolist()
                       if lb_col is not None else [''] * n)
            types = (df[type_col].astype(str).tolist()
                     if type_col is not None else [''] * n)
            for i in range(n):
                if pd.notna(lb_nums[i]):
                    lb = int(lb_nums[i])
                else:
                    try:
                        lb = int(lb_strs[i].strip())
                    except Exception:
                        lb = 1
                ins.append(('zt', codes[i], names[i], lb, types[i], 1))
        else:
            for i in range(n):
                ins.append((kind, codes[i], names[i], 0, '', 1))
    if not ins:
        return None
    con = sqlite3.connect(DB)
    con.execute('PRAGMA busy_timeout=5000')
    if force:
        # 强制重查：先清掉该日旧记录，避免已不在列表中的个股（如炸板回封）残留
        con.execute("DELETE FROM market_detail WHERE date=?", (date_str,))
    con.executemany("INSERT OR REPLACE INTO market_detail"
                    "(date,kind,code,name,lb_days,xtype,valid,ts)"
                    " VALUES(?,?,?,?,?,?,?,?)",
                    [(date_str,) + t + (time.time(),) for t in ins])
    con.commit()
    con.close()
    return _build_market_detail(date_str, ins)
