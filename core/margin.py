# -*- coding: utf-8 -*-
"""沪深京三市两融（融资余额）拉取、缓存与刷新判定。"""
import sqlite3
import threading
import time

from .config import DB, TARGET_FROM, _dbg
from .db_cal import _latest_trading_date, _prev_trading_date
from .market_wencai import _market_trade_dates


# ---- 两融：沪深京三市融资余额（同花顺融资融券页面口径，只要融资余额） ----
# 数据源（单位已统一为"亿元"）：
#   沪市：交易所汇总 akshare stock_margin_sse（区间一次取回，原始单位元）
#   深市：akshare stock_margin_szse（只支持单日，需逐日补齐，原始单位亿元）
#   京市：北交所官网 rzrqjyyexxController/summaryInfoResult.do（JSONP，原始单位元）
#   交叉校验：2026-10-22 沪12469.38 + 深11721.62 + 京78.13 = 24269.13 亿元，
#            与东方财富两融历史合计 RZYE 24269.14 亿元一致（口径正确）。
_BSE_MARGIN_URL = 'https://www.bse.cn/rzrqjyyexxController/summaryInfoResult.do'
_BSE_REFERER = 'https://www.bse.cn/disclosure/rzrq_trans_list.html'
# ponytail: 全局非阻塞锁，够用——两融补齐只在冷启动/每日更新触发，
# 若将来出现多路高频合并需求，再按日期分段细化
_MARGIN_LOCK = threading.Lock()
_MARGIN_RETRY_TTL = 6 * 3600        # 历史缺市日重拉节流：6 小时内不重复联网
# 两融数据当日并不即时发布（沪深京一般当晚陆续出数），且交易所接口偶发 SSL
# 断连/空响应。最近几个交易日若沿用 6 小时节流，一次偶发失败就会让该日合计
# 整天显示 "-"，要等 6 小时后才重试（"两融数据未更新"的直接根因）。
# 因此最近 N 个交易日改用分钟级节流，让失败日/未发布日快速自愈。
_MARGIN_RETRY_TTL_RECENT = 180      # 最近交易日缺市日：3 分钟即重试
_MARGIN_RECENT_N = 3                # "最近"窗口（交易日个数）
_MARGIN_FORCE_RECENT_N = 5          # 手动刷新时强制重查的最近交易日个数


def _bse_margin_day(date_str):
    """北交所（京市）单日融资余额（亿元）。非交易日/无数据返回 None。

    北交所官网偶发 ReadTimeout/连接重置（并发补齐时更明显），
    单次失败即落空会让当日合计整天为 "-"，故取数做 3 次退避重试。
    """
    try:
        import ast
        import re

        import requests
        r = None
        last = None
        for attempt in range(3):
            try:
                r = requests.get(_BSE_MARGIN_URL,
                                 params={'callback': 'cb', 'transDate': date_str,
                                         'page': '0'},
                                 headers={'User-Agent': 'Mozilla/5.0 (Windows NT 10.0; Win64; x64) '
                                                        'AppleWebKit/537.36 Chrome/138.0.0.0',
                                          'Referer': _BSE_REFERER},
                                 timeout=30)
                break
            except Exception as e:
                last = e
                if attempt < 2:
                    time.sleep(0.8 * (attempt + 1))
        if r is None:
            _dbg(f'margin bse {date_str} ERR {type(last).__name__}: {last}')
            return None
        m = re.search(r'^[^(]+\((.*)\)\s*$', r.text, flags=re.S)
        if not m:
            return None
        # JSONP 负载本身是合法字面量（末尾日期字段用单引号、json 解析不了），
        # literal_eval 直接吃下；原先用正则只补最后一个字段，响应一改就静默失败
        j = ast.literal_eval(m.group(1))[0]
        if not j:
            return None
        v = j[0].get('rzye')
        if v is None:
            return None
        return round(float(v) / 1e8, 4)      # 元 -> 亿元
    except Exception as e:
        _dbg(f'margin bse {date_str} ERR {type(e).__name__}: {e}')
        return None


def _sse_margin_range(start, end):
    """沪市融资余额区间：{date: 亿元}（一次请求覆盖整段区间）。

    akshare 在区间内一行都没有时会抛 "Length mismatch"（=当日尚未发布），
    这属于正常情况不是网络故障，直接返回空；其余异常（连接重置/超时）退避重试。
    """
    import akshare as ak
    df = None
    for attempt in range(3):
        try:
            df = ak.stock_margin_sse(start_date=start.replace('-', ''),
                                    end_date=end.replace('-', ''))
            break
        except ValueError as e:
            if 'Length mismatch' in str(e):
                return {}          # 区间内无数据（未发布），非故障
            if attempt == 2:
                raise
        except Exception:
            if attempt == 2:
                raise
        time.sleep(0.8 * (attempt + 1))
    if df is None:
        return {}
    out = {}
    for _, r in df.iterrows():
        raw = str(r['信用交易日期'])
        d = raw if '-' in raw else f'{raw[:4]}-{raw[4:6]}-{raw[6:8]}'
        try:
            out[d] = round(float(r['融资余额']) / 1e8, 4)
        except (TypeError, ValueError):
            continue
    return out


_SZSE_MARGIN_ENDPOINTS = (
    ('https://www.szse.cn/api/report/ShowReport/data',
     'https://www.szse.cn/disclosure/margin/margin/index.html'),
    ('http://www.szse.cn/api/report/ShowReport/data',
     'http://www.szse.cn/disclosure/margin/margin/index.html'),
)
# 深市接口首选协议（优化 5）：默认 https；某种协议请求成功时记住它（进程内 + meta 持久化，
# 跨启动生效），下次优先尝试上次成功的协议，失败仍自动回退另一种协议。避免代理/TLS
# 拦截环境下每次启动/每轮看门狗都先白等 HTTPS 超时才回退 HTTP。
_SZSE_PREF_SCHEME = 'https'
_SZSE_PREF_LOADED = False
_SZSE_PREF_LOCK = threading.Lock()   # 保护首选协议的读取/更新与 meta 写入（8 线程并发取数）
_SZSE_PREF_META_KEY = 'szse_margin_scheme'


def _load_szse_pref():
    """从 meta 读取上次成功的深市协议（读不到/异常返回 None，调用方保持默认 https）。"""
    try:
        con = sqlite3.connect(DB)
        con.execute('PRAGMA busy_timeout=5000')
        row = con.execute("SELECT value FROM meta WHERE key=?",
                          (_SZSE_PREF_META_KEY,)).fetchone()
        con.close()
        if row and row[0] in ('https', 'http'):
            return row[0]
    except Exception:
        pass
    return None


def _save_szse_pref(scheme):
    """把上次成功的深市协议持久化到 meta（失败静默，不影响取数）。"""
    try:
        con = sqlite3.connect(DB)
        con.execute('PRAGMA busy_timeout=5000')
        con.execute("CREATE TABLE IF NOT EXISTS meta(key TEXT PRIMARY KEY, value TEXT)")
        con.execute("INSERT OR REPLACE INTO meta(key,value) VALUES(?,?)",
                    (_SZSE_PREF_META_KEY, scheme))
        con.commit()
        con.close()
    except Exception:
        pass


def _szse_margin_day(date_compact):
    """深市单日融资余额（亿元）。非交易日/当日未发布返回 None。

    直连深交所"融资融券交易总量"报表接口，不再经 akshare：
    akshare 的实现对空响应直接抛 ValueError 且无重试，交易所偶发 SSL 断连时
    会被误判为"无数据"落库，使当日合计长期显示 "-"。
    接口字段 jrrzye 单位已是亿元（含千分位逗号）。
    部分网络环境对 szse.cn 的 HTTPS 做 TLS 拦截（连接被直接重置），
    同路径 HTTP 明文可正常返回：优先尝试上次成功的协议（_SZSE_PREF_SCHEME），
    失败自动回退另一种协议，每个协议各试两次。
    """
    global _SZSE_PREF_SCHEME, _SZSE_PREF_LOADED
    if not _SZSE_PREF_LOADED:
        with _SZSE_PREF_LOCK:
            if not _SZSE_PREF_LOADED:
                saved = _load_szse_pref()
                if saved:
                    _SZSE_PREF_SCHEME = saved
                _SZSE_PREF_LOADED = True
    # 本线程开始时固定首选协议：8 线程并发时互不干扰，避免来回翻转
    pref = _SZSE_PREF_SCHEME
    import requests
    last = None
    order = list(_SZSE_MARGIN_ENDPOINTS)
    if pref == 'http':
        order.reverse()          # 上次 HTTP 成功：本轮先试 HTTP，不再白等 HTTPS 超时
    for url, referer in order:
        scheme = 'https' if url.startswith('https') else 'http'
        for attempt in range(2):
            try:
                r = requests.get(
                    url,
                    params={'SHOWTYPE': 'JSON', 'CATALOGID': '1837_xxpl',
                            'txtDate': date_compact, 'tab1PAGENO': '1',
                            'random': str(time.time())},
                    headers={'User-Agent': 'Mozilla/5.0 (Windows NT 10.0; Win64; x64) '
                                           'AppleWebKit/537.36 Chrome/138.0.0.0',
                             'Referer': referer,
                             'X-Requested-With': 'XMLHttpRequest'},
                    timeout=20)
                j = r.json()
                if scheme != pref:
                    # 只有"首选协议失败、回退协议成功"才更新首选协议；
                    # 加锁后二次确认，值真正变化时才写 meta（避免并发重复写 SQLite）
                    with _SZSE_PREF_LOCK:
                        if _SZSE_PREF_SCHEME != scheme:
                            _SZSE_PREF_SCHEME = scheme
                            _dbg(f'margin szse 记住可用协议 {scheme}（下次优先尝试）')
                            _save_szse_pref(scheme)
                rows = (j[0].get('data') or []) if j else []
                if not rows:
                    return None      # 当日尚未发布（非异常，无需重试或换协议）
                return round(float(str(rows[0]['jrrzye']).replace(',', '')), 4)
            except Exception as e:
                last = e
                time.sleep(0.5 * (attempt + 1))
        _dbg(f'margin szse {date_compact} {url[:5]} 连接失败，切换协议: '
             f'{type(last).__name__}')
    _dbg(f'margin szse {date_compact} ERR {type(last).__name__}: {last}')
    return None


def _margin_pull_day(d):
    """并发任务：拉某一交易日的深市/京市融资余额，返回 (date, sz, bj)。"""
    return d, _szse_margin_day(d.replace('-', '')), _bse_margin_day(d)


def _margin_cached():
    """读两融缓存 {date: (sh, sz, bj, total, ts)}（不联网）。"""
    try:
        con = sqlite3.connect(DB)
        con.execute('PRAGMA busy_timeout=5000')
        rows = con.execute(
            "SELECT date, sh, sz, bj, total, ts FROM margin_daily").fetchall()
        con.close()
        return {r[0]: tuple(r[1:]) for r in rows}
    except Exception as e:
        _dbg(f'margin cache read ERR {type(e).__name__}: {e}')
        return {}


def _margin_view(cache):
    """缓存 -> {'days','meta'}：chg = 合计较上一个有效交易日的增减（亿元）。"""
    day_list = []
    prev_total = None
    for d in sorted(cache):
        if d < TARGET_FROM:
            continue
        sh, sz, bj, total = cache[d][:4]
        if sh is None and sz is None and bj is None:
            continue    # 三市均未发布（如当日盘前/未出数）：不展示空行，数据到后自动出现
        chg = None
        if total is not None and prev_total is not None:
            chg = round(total - prev_total, 4)
        if total is not None:
            prev_total = total
        day_list.append({'date': d, 'sh': sh, 'sz': sz, 'bj': bj,
                         'total': total, 'chg': chg})
    return {
        'days': day_list,
        'meta': {
            'index': 'MARGIN_DAILY', 'name': '两融融资余额（沪深京）',
            'n': len(day_list), 'total': len(day_list),
            'period': f"{day_list[0]['date']} ~ {day_list[-1]['date']}" if day_list else '-',
        },
    }


def get_margin_daily(force=False, progress_cb=None):
    """沪深京三市融资余额逐日统计（亿元）。

    返回 {'days': [{'date','sh','sz','bj','total','chg'}], 'meta'}；
    total 仅在沪深京三市都取到时才有值，缺任一市记 None（界面显示'-'）——
    用残缺数据算合计会出现万亿级虚假跳变，且落库后即永久错误。
    联网补齐由 _MARGIN_LOCK 串行：并发调用方直接读缓存返回，不重复拉。
    """
    cache = _margin_cached()
    try:
        latest = _latest_trading_date()
    except Exception:
        latest = None
    dates = [d for d in _market_trade_dates() if d >= TARGET_FROM]
    if latest and latest >= TARGET_FROM:
        dates = sorted(set(dates) | {latest})
    now = time.time()
    recent = set(dates[-_MARGIN_RECENT_N:])
    # 缺市日（total 为 None）按 TTL 节流重拉；三市齐全的历史日永不再联网。
    # 最近几个交易日改用分钟级 TTL：两融当晚才陆续发布、交易所接口偶发失败，
    # 沿用 6 小时节流会让当日合计整天显示 "-"，直到下次启动才可能补上。
    todo = [d for d in dates
            if d not in cache
            or (cache[d][3] is None
                and now - cache[d][4] > (_MARGIN_RETRY_TTL_RECENT if d in recent
                                         else _MARGIN_RETRY_TTL))]
    if force:
        # 手动刷新：最近若干交易日的缺市日一律重拉（不受 TTL 限制）。
        # 原实现只重拉最新交易日，点【立即刷新】也补不上更早的缺市日（如
        # 深市当日偶发失败导致合计为 "-" 的那天），用户只能等 6 小时。
        force_days = {d for d in dates[-_MARGIN_FORCE_RECENT_N:]
                      if d not in cache or cache[d][3] is None}
        if latest and latest >= TARGET_FROM:
            force_days.add(latest)
        todo = sorted(set(todo) | force_days)

    if todo and _MARGIN_LOCK.acquire(blocking=False):
        try:
            sse = {}
            try:
                sse = _sse_margin_range(todo[0], max(todo))
            except Exception as e:
                _dbg(f'margin sse ERR {type(e).__name__}: {e}')
            # 深市/京市只有单日接口，并发 8 补齐
            from concurrent.futures import ThreadPoolExecutor
            n = len(todo)
            with ThreadPoolExecutor(max_workers=8) as ex:
                results = list(ex.map(_margin_pull_day, todo))
            con = sqlite3.connect(DB)
            con.execute('PRAGMA busy_timeout=5000')
            for i, (d, sz, bj) in enumerate(results, 1):
                if progress_cb:
                    progress_cb(i, n)
                sh = sse.get(d)
                miss = None in (sh, sz, bj)
                if miss and sh is None and sz is None and bj is None and d in cache:
                    continue    # 三市全空且已有历史值：网络故障，不把好数据覆盖成空
                ts = time.time()
                con.execute("INSERT OR REPLACE INTO margin_daily"
                            "(date,sh,sz,bj,total,ts) VALUES(?,?,?,?,?,?)",
                            (d, sh, sz, bj,
                             None if miss else round(sh + sz + bj, 4), ts))
                cache[d] = (sh, sz, bj, None if miss else round(sh + sz + bj, 4), ts)
            con.commit()
            con.close()
            _dbg(f'margin daily fetched {len(results)}/{n} days')
        finally:
            _MARGIN_LOCK.release()
    return _margin_view(cache)


def margin_needs_refresh():
    """是否需要联网补齐（纯查询）：T-1 缺失，或缺市日超过 TTL 没重试过。

    两融数据常在交易日当晚才发布：若按"T 缺失"判定，watchdog 会每轮都认为
    过期、反复拉起全量每日更新；若完全不管缺市日，数据发布后又没人再去拉。
    折中只用"缺市日的 ts（=上次尝试时间）是否超过 TTL"来重试，等于每 6 小时
    自动补一次，不会高频触发自动更新。
    """
    cache = _margin_cached()
    try:
        ref = _prev_trading_date(_latest_trading_date())
    except Exception:
        return False
    if ref not in cache:
        return True
    now = time.time()
    return any(v[3] is None and now - v[4] > _MARGIN_RETRY_TTL
               for d, v in cache.items() if d >= ref)


def margin_recent_incomplete():
    """最近 N 个交易日是否仍有合计缺失（纯查询，不联网）。

    供界面看门狗判断要不要静默重试：两融当日数据当晚才发布，只看"最新日缺失"
    会在发布前反复空转，因此限定在最近几个交易日；TTL 节流交给 get_margin_daily。
    """
    try:
        cache = _margin_cached()
        dates = [d for d in _market_trade_dates() if d >= TARGET_FROM]
        latest = _latest_trading_date()
        if latest >= TARGET_FROM:
            dates = sorted(set(dates) | {latest})
        return any(cache.get(d, (None,) * 5)[3] is None
                   for d in dates[-_MARGIN_RECENT_N:])
    except Exception as e:
        _dbg(f'margin recent incomplete ERR {type(e).__name__}: {e}')
        return False
