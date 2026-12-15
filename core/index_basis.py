# -*- coding: utf-8 -*-
"""指数成分股读取、K线/后复权拉取与后台增量刷新、新高新低计算、期货基差（含持续自愈）。"""
import bisect
import hashlib
import json
import os
import sqlite3
import threading
import time
from datetime import datetime, timedelta

import numpy as np
import pandas as pd

from .config import DATA_DIR, DB, FUTURE_PREFIX, INDEXES, SPOT_MAP, STALE_SKIP_TRADE_DAYS, START_BENCH, TARGET_FROM, TZ, _THS_LOCK, _dbg, to_ths
from .db_cal import _bulk_merge_cache, _bulk_save_adj, _bulk_save_cache, _latest_trading_date, _load_raw_cache, _prev_trading_date, cache_latest, load_adj_map, load_all_cache
from .block_obv import block_display_name, load_block_constituents
from .market_wencai import _market_trade_dates


_BASIS_CACHE = {}
_FUT_CONTRACT_CACHE = {}
# 基差"当日数据就绪"口径升级标记（用于一次性清理旧版落库的失真当日基差）
_BASIS_READY_FIX_KEY = 'basis_ready_fix_v1'


def load_cons(idx_code):
    if str(idx_code).startswith('URFI'):
        # 板块代码：成分股已是 ths 格式，无需 to_ths 转换
        return load_block_constituents(idx_code)
    df = pd.read_csv(INDEXES[idx_code][1], encoding='utf-8-sig')
    return [(to_ths(str(c)), str(n))
            for c, n in zip(df['成分券代码'], df['成分券名称'])]


def pull_adj_chunk(chunk, gap=0.02):
    """串行拉取一批股票的后复权日K（单 THS 长连接复用，骨架同 pull_chunk）。
    返回 {code: [(date, close), ...]}；失败的票不进结果，由外层重试/放弃。"""
    from thsdk import THS
    results = {}
    n = len(chunk)

    def _fetch(ths, code):
        end = datetime.now(TZ) + timedelta(days=1)
        resp = ths.klines(code, interval='day', start_time=START_BENCH,
                          end_time=end, adjust='backward')
        if resp and resp.df is not None and not resp.df.empty:
            df = resp.df.reset_index()
            df['时间'] = pd.to_datetime(df['时间']).dt.strftime('%Y-%m-%d')
            return list(zip(df['时间'].astype(str),
                            pd.to_numeric(df['收盘价'], errors='coerce')))
        return None

    i = 0
    consec_fail = 0
    ths = None
    with _THS_LOCK:
        try:
            while i < n:
                if ths is None or consec_fail >= 5:
                    if ths is not None:
                        try:
                            ths.disconnect()
                        except Exception:
                            pass
                        ths = None
                    ths = THS()
                    try:
                        ths.connect()
                    except Exception:
                        ths = None
                        time.sleep(1.0)
                        continue
                    consec_fail = 0
                code, name = chunk[i]
                ok = False
                for attempt in range(3):
                    try:
                        seq = _fetch(ths, code)
                        if seq:
                            # 丢弃源端异常价（NaN），避免污染比较
                            results[code] = [(d, float(v)) for d, v in seq
                                             if pd.notna(v)]
                            ok = True
                            break
                    except Exception as e:
                        _dbg(f'klines_adj {code}({name}) attempt{attempt} '
                             f'ERR {type(e).__name__}: {e}')
                        time.sleep(0.4 * (attempt + 1))
                if ok:
                    consec_fail = 0
                else:
                    consec_fail += 1
                    _dbg(f'klines_adj {code}({name}) FAILED (consec={consec_fail})')
                i += 1
                time.sleep(gap)
        finally:
            if ths is not None:
                try:
                    ths.disconnect()
                except Exception:
                    pass
    _dbg(f'pull_adj_chunk done ok={len(results)}/{n}')
    return results


def ensure_adj(cons, rows_map, all_days=None, progress_cb=None, force=False):
    """确保后复权缓存覆盖每只成分股的不复权K线区间，返回 {code: {date: close}}。
    - 仅对 adj 落后于不复权缓存最后日期的票联网；失败票静默跳过，
      计算层对其回退不复权口径（见 _aggregate_highlow）。
    - 盘中 thsdk 会返回当日实时 bar，adj 末日可能领先不复权缓存一天：
      领先不重拉（当日 bar 尚未进入 klines，计算不会读取），当日收盘后由
      后台增量的 adj 同步 UPSERT 为收盘价，故这里只判"落后"不判"相等"。
    - 长期停牌/终止上市股（落后 >= STALE_SKIP_TRADE_DAYS）不联网，thsdk 对其
      历史接口持续超时，重试只是空等并占用网络锁；force 手动刷新旁路此规则。"""
    codes = [c for c, _ in cons]
    adj_map = load_adj_map(codes)
    con = sqlite3.connect(f"file:{DB}?mode=ro", uri=True)
    latest_of = dict(con.execute("SELECT code, MAX(date) FROM klines_adj GROUP BY code"))
    con.close()
    todo = []
    for code, name in cons:
        rows = rows_map.get(code)
        if not rows:
            continue
        if not force and all_days is not None:
            stale_gap = len(all_days) - bisect.bisect_right(all_days, rows[-1]['时间'])
            if stale_gap >= STALE_SKIP_TRADE_DAYS:
                continue
        # ISO 日期字符串可直接字典序比较；or '' 兜底 adj 无记录（None）的情况
        if force or (latest_of.get(code) or '') < rows[-1]['时间']:
            todo.append((code, name))
    if not todo:
        return adj_map

    CHUNK = 200
    with _NET_LOCK:  # 与 klines 拉取/后台刷新互斥，避免并发争用 thsdk
        for i in range(0, len(todo), CHUNK):
            chunk = todo[i:i + CHUNK]
            for attempt in range(2):
                res = pull_adj_chunk(chunk)
                failed = {c for c, _ in chunk if c not in res}
                if res:
                    _bulk_save_adj(list(res.items()))
                    for c, seq in res.items():
                        adj_map[c] = dict(seq)
                if not failed:
                    break
                _dbg(f'ensure_adj retry {len(failed)} of chunk '
                     f'[{i}:{i + CHUNK}] (attempt {attempt + 1})')
                chunk = [c for c in chunk if c[0] in failed]
            if failed:
                _dbg(f'ensure_adj give up {len(failed)} codes: '
                     f'{sorted(failed)[:10]}{"..." if len(failed) > 10 else ""}')
            if progress_cb:
                progress_cb(min(i + CHUNK, len(todo)), len(todo))
    return adj_map


def pull_chunk(chunk, workers=1, gap=0.02, count=-1):
    """串行拉取一批并复用单个 THS 长连接。

    thsdk 官方对 klines 限频 20ms/次（服务端实际还有账户级风控），
    实测多连接并发会撞限频/被断连，反而更慢；
    单连接复用则每只仅一次握手，2000 只全量约 2~3 分钟。
    连续失败超过阈值时重建连接再继续。返回 {code: rows|None}。
    count>0 仅作预留（thsdk 限制 count 不能与时间区间同用，且游客账号
    下此路径不稳定，实战一律走全量）。"""
    from thsdk import THS
    results = {}
    n = len(chunk)
    _dbg(f'pull_chunk start chunk={n} count={count}')

    def _fetch(ths, code, name):
        end = datetime.now(TZ) + timedelta(days=1)
        if count > 0:
            resp = ths.klines(code, interval='day', count=count)
        else:
            resp = ths.klines(code, interval='day',
                              start_time=START_BENCH, end_time=end)
        if resp and resp.df is not None and not resp.df.empty:
            df = resp.df.reset_index()
            df['时间'] = pd.to_datetime(df['时间']).dt.strftime('%Y-%m-%d')
            return df[['时间', '收盘价', '最高价', '最低价']].to_dict('records')
        return None  # 返回空视为未取到，交由外层重试

    steps = chunk[:]
    i = 0
    consec_fail = 0
    ths = None
    # 全程持有连接锁：本函数自行管理 connect/disconnect（连续失败时重建连接），
    # 期间不允许其他线程触碰同一个 dll 连接，否则会被对方的 disconnect 掐断。
    with _THS_LOCK:
        try:
            while i < n:
                # 连接不存在或连续失败过多时重建
                if ths is None or consec_fail >= 5:
                    if ths is not None:
                        try:
                            ths.disconnect()
                        except Exception:
                            pass
                        ths = None
                    ths = THS()
                    try:
                        ths.connect()
                    except Exception as e:
                        _dbg(f'pull_chunk reconnect ERR {type(e).__name__}: {e}')
                        ths = None
                        time.sleep(1.0)
                        continue
                    consec_fail = 0
                code, name = steps[i]
                ok = False
                for attempt in range(3):
                    try:
                        rows = _fetch(ths, code, name)
                        if rows is not None:
                            results[code] = rows
                            ok = True
                            break
                    except Exception as e:
                        _dbg(f'klines {code}({name}) attempt{attempt} ERR {type(e).__name__}: {e}')
                        time.sleep(0.4 * (attempt + 1))
                if ok:
                    consec_fail = 0
                else:
                    consec_fail += 1
                    _dbg(f'klines {code}({name}) FAILED (consec={consec_fail})')
                i += 1
                time.sleep(gap)
        finally:
            if ths is not None:
                try:
                    ths.disconnect()
                except Exception:
                    pass
    _dbg(f'pull_chunk done ok={len(results)}/{n}')
    return results


def ensure_fresh(cons, progress_cb=None, force=False):
    """确保每只成分股K线最新：非force先全表读缓存，缺失/不新鲜才联网拉取；
    force=True 时全部联网重拉。返回 {code: rows}"""
    out = {}
    todo = []
    if force:
        todo = list(cons)
    else:
        cache = load_all_cache()
        raw = _load_raw_cache()
        all_days = _market_trade_dates()
        for code, name in cons:
            if code in cache:
                out[code] = cache[code]
                continue
            old_rows = raw.get(code)
            if old_rows and all_days:
                # 库里有数据但未达渲染新鲜度：长期停牌/终止上市股（落后达
                # STALE_SKIP_TRADE_DAYS 个交易日）不再联网重试——thsdk 对这类
                # 标的历史接口持续 30s 超时（如已摘牌的信达证券），原逻辑每次
                # 启动都空等两轮并占用网络锁；短期停牌不足阈值的仍正常补拉。
                stale_gap = len(all_days) - bisect.bisect_right(
                    all_days, old_rows[-1]['时间'])
                if stale_gap >= STALE_SKIP_TRADE_DAYS:
                    _dbg(f"ensure_fresh skip stale {code}({name}) "
                         f"last={old_rows[-1]['时间']} gap={stale_gap}")
                    continue
            todo.append((code, name))

    if not todo:
        return out

    # 分片拉取，失败块换连接重试一次
    CHUNK = 200
    done_base = len(cons) - len(todo)
    cons_map = dict(cons)
    with _NET_LOCK:  # 与后台增量刷新互斥，避免并发争用 thsdk
        for i in range(0, len(todo), CHUNK):
            chunk = todo[i:i + CHUNK]
            for attempt in range(2):
                res = pull_chunk(chunk)
                # pull_chunk 只把成功的股票放进 results，失败的根本不在字典里。
                # 因此失败列表必须用「本批代码 - 成功代码」求差集得出；
                # 原写法 [c for c, r in res.items() if r is None] 恒为空，
                # 导致重试分支永不触发、失败个股被静默丢弃。
                failed = {c for c, _ in chunk if c not in res}
                items = []
                for code, rows in res.items():
                    old = out.get(code)
                    if old:
                        merged = {r['时间']: r for r in old}
                        merged.update({r['时间']: r for r in rows})
                        rows = [merged[d] for d in sorted(merged)]
                    items.append((code, cons_map[code], rows))
                    out[code] = rows
                if items:
                    _bulk_save_cache(items)  # 批量写库（一次连接+commit），提速显著
                if not failed:
                    break
                _dbg(f'ensure_fresh retry {len(failed)} failed of chunk '
                     f'[{i}:{i + CHUNK}] (attempt {attempt + 1})')
                chunk = [c for c in chunk if c[0] in failed]
            if failed:
                # 两轮仍失败：记录具体代码，便于排查停牌/退市/数据源问题
                _dbg(f'ensure_fresh give up {len(failed)} codes: '
                     f'{sorted(failed)[:10]}{"..." if len(failed) > 10 else ""}')
            if progress_cb:
                # 进度分母应为全部成分数 len(cons)，而非本次待拉数 len(todo)，
                # 否则缓存命中越多进度越虚高、甚至超过 100%
                progress_cb(done_base + min(i + CHUNK, len(todo)), len(cons))
    return out


# ---- B方案：最新交易日后台增量刷新 ----
# 渲染级新鲜（到T-1）即先渲染，最新交易日T由后台线程静默补拉，不阻塞界面。
_NET_LOCK = threading.Lock()        # 全局网络互斥：预加载/手动刷新与后台刷新串行
_BG_LOCK = threading.Lock()         # 后台任务队列锁
_BG_ACTIVE = False                  # 是否有后台刷新线程在跑
_BG_GEN = 0                         # 后台 worker 代际号（用于竞态时避免错误复位 _BG_ACTIVE）
_BG_PENDING = set()                 # 待补拉的 (idx_code, code, name)
_BG_CBS = {}                        # idx_code -> on_latest(data) 回调（GUI侧）
_TL = threading.local()             # 线程本地状态：见 _in_bg 说明
# 后台线程内 compute 递归标志。
# 必须是线程本地的：原实现用全局 bool，_bg_worker 在线程内把它置 True 后
# 会泄漏到其他线程——三指数并行预加载时，先提交的指数启动后台线程置位后，
# 其余指数的 compute 会误判自己"在后台线程内"而跳过补拉提交，
# 导致中证2000 等指数的成分股永远停在 T-1（库里长期半补状态的根因）。
def _in_bg_get():
    return getattr(_TL, 'in_bg', False)


def _bg_submit(idx_code, codes, cons_map, on_latest):
    """提交一批需要补到最新交易日T的股票；若已有后台线程在跑则并入队列。
    返回 True 表示本进程新启动了后台线程。"""
    global _BG_ACTIVE, _BG_GEN
    started = False
    gen = None
    with _BG_LOCK:
        _BG_CBS[idx_code] = on_latest
        # 预先取出已排队的 code 集合：原写法在循环内重复构造
        # {x[1] for x in _BG_PENDING}，中证2000 下是 O(n²)，这里降为 O(n)
        queued = {x[1] for x in _BG_PENDING}
        for c in codes:
            if c not in queued:
                _BG_PENDING.add((idx_code, c, cons_map.get(c, c)))
                queued.add(c)
        if not _BG_ACTIVE:
            _BG_ACTIVE = True
            _BG_GEN += 1
            gen = _BG_GEN
            started = True
    if started:
        threading.Thread(target=_bg_worker, args=(gen,), daemon=True).start()
    return started


def _bg_worker(gen, depth=0):
    """后台线程：把队列中所有停在T-1的成分增量补拉到最新T，随后对受影响的
    每个指数重算结果并通过 on_latest 回调通知界面刷新。

    depth：续跑轮次。重算期间若又产生新的待办，本 worker 会在 finally 里
    起一个同代 worker 继续处理（见 finally 注释），depth 用于限制续跑次数。"""
    global _BG_ACTIVE, _BG_PENDING, _BG_GEN
    try:
        while True:
            with _BG_LOCK:
                if not _BG_PENDING:
                    break
                batch = list(_BG_PENDING)
                _BG_PENDING = set()
            pairs = [(c, n) for (_i, c, n) in batch]
            # 预建 code->name 映射：原写法对每个结果线性扫描 batch（O(n²)）
            name_of = {c: n for (_i, c, n) in batch}
            _dbg(f'[bg] incremental refresh start n={len(pairs)}')
            CHUNK = 200
            with _NET_LOCK:
                for i in range(0, len(pairs), CHUNK):
                    chunk = pairs[i:i + CHUNK]
                    for attempt in range(2):
                        res = pull_chunk(chunk)
                        # 同 ensure_fresh：失败代码不在 res 里，必须用差集求
                        failed = {c for c, _ in chunk if c not in res}
                        items = []
                        for code, rows in res.items():
                            items.append((code, name_of.get(code, code), rows))
                        if items:
                            _bulk_merge_cache(items)  # 批量合并去重写库（一次连接+commit）
                            # 同步维护后复权收盘：同一批票、同一网络段内补拉 backward。
                            # 失败不阻塞主链路，下次 compute 的 ensure_adj 检测到落后会自愈。
                            try:
                                adj_res = pull_adj_chunk(
                                    [(c, name_of.get(c, c)) for c in res])
                                if adj_res:
                                    _bulk_save_adj(list(adj_res.items()))
                            except Exception as e:
                                _dbg(f'[bg] adj refresh ERR {type(e).__name__}: {e}')
                        if not failed:
                            break
                        _dbg(f'[bg] retry {len(failed)} failed of chunk '
                             f'[{i}:{i + CHUNK}] (attempt {attempt + 1})')
                        chunk = [(c, n) for (c, n) in chunk if c in failed]
                    if failed:
                        _dbg(f'[bg] give up {len(failed)} codes')
            _dbg(f'[bg] incremental refresh done n={len(pairs)}')
        # 全部补拉完成后，重算受影响指数的完整结果并回调界面。
        # 预加载多指数并发 compute 时回调可能稍后注册，循环取增量直至队列清空，
        # 确保每个提交过 on_latest 的指数（含仅基差缺T的情况）都被重算到。
        # 处理完即从 _BG_CBS 移除；同指数后续再次提交（新回调对象）会在下轮处理。
        # 退出时在锁内原子复位 _BG_ACTIVE：若新回调恰在旧 worker 收尾与复位之间
        # 注册，旧 worker 曾因「seen-empty 提前退出」而不复位，新回调被永久遗漏
        # （对应基差长期显示'-'的竞态）。
        while True:
            with _BG_LOCK:
                if not _BG_CBS:
                    break
                cbs = dict(_BG_CBS)
            for idx, cb in list(cbs.items()):
                if cb is None:
                    with _BG_LOCK:
                        _BG_CBS.pop(idx, None)
                    continue
                _TL.in_bg = True   # 仅本线程可见，避免污染其他预加载线程
                try:
                    # 后台重算：强制补齐最新交易日 T 的基差（渲染级容忍后启动不再联网拉基差）
                    _dbg(f'[bg] recompute {idx} start refresh_basis=True')
                    data = compute(idx, refresh_basis=True)
                    _dbg(f'[bg] recompute {idx} done')
                except Exception as e:
                    _dbg(f'[bg] recompute {idx} ERR {e}')
                    data = None
                finally:
                    _TL.in_bg = False
                if data is not None:
                    try:
                        cb(data)
                    except Exception as e:
                        _dbg(f'[bg] callback ERR {e}')
                # 处理完移除；若期间被重新提交（新回调对象），保留新回调下次处理
                with _BG_LOCK:
                    if _BG_CBS.get(idx) is cb:
                        _BG_CBS.pop(idx, None)
    finally:
        # 仅当仍是本代 worker 时才复位 _BG_ACTIVE：若期间新 worker 已被启动
        # （_BG_GEN 已递增），旧 worker 不能误把新 worker 的标志复位，
        # 否则会出现两个后台线程并发、重复补拉（原实现无条件复位即存在此竞态）。
        with _BG_LOCK:
            if _BG_GEN == gen:
                # 重算阶段 compute 内部可能又提交了补拉（_bg_submit 见 _BG_ACTIVE
                # 为 True 时只入队、不新起线程）。这些残留条目若随本次退出一起复位
                # _BG_ACTIVE，就再没有 worker 会处理它们（实测出现过 _BG_PENDING=2
                # 且 _BG_ACTIVE=False 的僵局，2 只个股永远停在 T-1）。
                # 这里保留本代标志并交给新 worker 续跑；depth 上限防止意外死循环。
                if depth < 4 and (_BG_PENDING or _BG_CBS):
                    _dbg(f'[bg] leftover pending={len(_BG_PENDING)} cbs={len(_BG_CBS)}, '
                         f'restart worker depth={depth + 1}')
                    threading.Thread(target=_bg_worker, args=(gen, depth + 1),
                                     daemon=True).start()
                else:
                    _BG_ACTIVE = False


# 新浪期货行情全局并发上限：三指数并行 × 每指数 8 线程会瞬时发出 24 个请求，
# 触发限频时个别合约会静默失败并被缓存为 None，导致加权价失真（基差算错）。
# 用信号量把全局在途请求压到 8，实测该并发度下结果与串行完全一致。
_FUT_FETCH_SEM = threading.Semaphore(8)


def _fut_contract_hist(pref, code, refresh_to=None, active_since=None):
    """拉取单个期货合约历史日线（含已到期合约），带进程内缓存。失败返回 None。

    refresh_to / active_since：缓存突破参数。新浪当日行情是「分批延迟发布」的，
    若某合约在"当日数据尚未发布"时被拉取并永久缓存，之后所有强制刷新都只会
    拿到这份不含最新交易日的旧数据——实测中证2000(IM) 连续 11 次重算都停在
    T-1，界面基差永远显示'-'（force=True 也无效，因为压根没再联网）。
    约定：仅当缓存末条日期落在 [active_since, refresh_to) 区间（合约仍在交易、
    但当日数据未出）时才重新联网；已含当日数据、或已到期（末条 < active_since）、
    或从未取到数据（未上市合约）的条目直接复用缓存，避免对大量无效合约重复空发请求。
    """
    if code in _FUT_CONTRACT_CACHE:
        cached = _FUT_CONTRACT_CACHE[code]
        if not refresh_to or cached is None:
            return cached
        try:
            last = str(cached['date'].iloc[-1])[:10]
        except Exception:
            last = ''
        if last >= refresh_to:
            return cached                      # 已含当日数据
        if not last or (active_since and last < active_since):
            return cached                      # 已到期/空数据：不再重复联网
    try:
        import akshare as ak
        with _FUT_FETCH_SEM:
            df = ak.futures_zh_daily_sina(symbol=code)
        _FUT_CONTRACT_CACHE[code] = df
        return df
    except Exception as e:
        # 尚未上市/已到期合约拉不到数据是正常情况（如候选枚举出的 IH2611），
        # 只在调试日志留痕，不再打到 stdout 日志里刷屏
        _dbg(f'[basis] contract {code} ERR {type(e).__name__}: {e}')
        _FUT_CONTRACT_CACHE[code] = None
        return None


def _fut_contract_batch(pref, codes, refresh_to=None, active_since=None):
    """并发拉取一批期货合约日线，返回 [(code, df|None), ...]（保持输入顺序）。
    并发度控制在 8，避免触发新浪行情接口限频。"""
    if not codes:
        return []
    from concurrent.futures import ThreadPoolExecutor
    workers = min(8, len(codes))
    if workers <= 1:
        return [(c, _fut_contract_hist(pref, c, refresh_to, active_since)) for c in codes]
    with ThreadPoolExecutor(max_workers=workers) as ex:
        dfs = list(ex.map(lambda c: _fut_contract_hist(pref, c, refresh_to, active_since),
                          codes))
    return list(zip(codes, dfs))


def _fut_weighted_daily(pref, start, end, refresh_to=None, active_since=None):
    """返回 (加权价map, 参与合约数map)：统计区间内所有上市合约按日持仓量加权。
    候选合约：当月/下月/季月（股指期货只挂 当月、下月、随后2个季月），
    提前上市等特殊情况通过逐个尝试拉取自动包含。
    参与合约数用于校验最新交易日数据是否就绪（收盘后远月合约当日数据可能延迟）。"""
    from datetime import datetime as _dt
    sy, sm = int(start[:4]), int(start[5:7])
    ey, em = int(end[:4]), int(end[5:7])
    # 多枚举4个月，覆盖交割日后新挂出的"下月"合约（如8-21交割后新挂2610）
    # 及后续远月/季月合约，确保最新交易日与远期合约全部进入候选枚举。
    for _ in range(4):
        ey, em = (ey + 1, 1) if em == 12 else (ey, em + 1)
    cands = set()
    y, m = sy, sm
    while (y, m) <= (ey, em):
        yymm = f'{y % 100:02d}{m:02d}'
        cands.add(f'{pref}{yymm}')
        # 下月
        ny, nm = (y + 1, 1) if m == 12 else (y, m + 1)
        cands.add(f'{pref}{(ny % 100):02d}{nm:02d}')
        # 随后两个季月（3、6、9、12月）
        q = ((m - 1) // 3 + 1) * 3
        cnt = 0
        yy, mm = y, q
        while cnt < 2:
            if mm > m or yy > y:  # 只取未来季月
                cands.add(f'{pref}{yy % 100:02d}{mm:02d}')
                cnt += 1
            yy, mm = (yy + 1, 3) if mm == 12 else (yy, mm + 3)
        y, m = ny, nm
    out = {}
    ncnt = {}
    # 并发拉取候选合约：原实现串行逐个请求新浪（每个约 1.3s，13+ 个合约 ≈ 30-45s），
    # 三个指数串行就要约 2 分钟，自动更新/后台 worker 一旦被用户关闭程序打断，
    # 后面的指数基差就永远停在旧交易日（实测只有部分指数补到 T）。
    # akshare 此处是纯 HTTP 请求、无连接互斥（不同于 thsdk 的进程级连接），可安全并发。
    codes = sorted(cands)
    dfs = _fut_contract_batch(pref, codes, refresh_to, active_since)
    for code, df in dfs:
        if df is None or df.empty:
            continue
        for _, r in df.iterrows():
            d = str(r['date'])[:10]
            if d < start or d > end:
                continue
            close = r['close']
            hold = r['hold']
            if pd.notna(close) and pd.notna(hold) and hold > 0:
                p, h = out.get(d, (0.0, 0.0))
                out[d] = (p + float(close) * float(hold), h + float(hold))
                ncnt[d] = ncnt.get(d, 0) + 1
    return ({d: p / h for d, (p, h) in out.items() if h > 0}, ncnt)


def _index_daily_last_date(df):
    """取指数日线 DataFrame 的最大日期（'YYYY-MM-DD'），异常返回 ''。"""
    try:
        d = pd.to_datetime(df['date']).dt.strftime('%Y-%m-%d')
        return max(d)
    except Exception:
        return ''


def _spot_index_daily(spot, latest):
    """取现货指数日线，返回 (DataFrame|None, 数据源)。

    腾讯源收盘后偶发滞后：它返回非空、不抛异常，但最新交易日缺失
    （实测 sh000300 在 2026-09-08 收盘后只到 09-07，而同期 sh000852 正常到 09-08）。
    原实现只在"抛异常/返回空"时才回退新浪源，于是拿着滞后数据却当作成功，
    当日基差直接缺失——这正是沪深300 基差长期显示'-'的根因。
    这里在腾讯源未覆盖 latest 时主动再取新浪源，并取日期更新的那一份。
    """
    import akshare as ak
    best, src = None, None
    try:
        s = ak.stock_zh_index_daily_tx(symbol=spot)
        if s is not None and len(s) > 0:
            best, src = s, 'tx'
    except Exception as e:
        _dbg(f'[basis] spot tx {spot} ERR {type(e).__name__}: {e}')
    if best is None or _index_daily_last_date(best) < latest:
        try:
            s2 = ak.stock_zh_index_daily(symbol=spot)
            if s2 is not None and len(s2) > 0:
                if best is None or (_index_daily_last_date(s2)
                                    > _index_daily_last_date(best)):
                    best, src = s2, 'sina'
        except Exception as e:
            _dbg(f'[basis] spot sina {spot} ERR {type(e).__name__}: {e}')
    if best is not None:
        _dbg(f'[basis] spot {spot} src={src} last={_index_daily_last_date(best)} '
             f'need={latest}')
    return best, src


def _delete_basis_days(idx_code, days):
    """删除指定日期的基差缓存行。

    用于"当日数据未就绪"时清除可能已入库的失真值：basis_needs_refresh 只看
    MAX(date)，失真值一旦入库就会被判定为"已覆盖 T"而停止重试，界面将长期
    显示错误基差（2026-09-09 上证50 28.74 / 沪深300 55.2 即由此产生）。
    """
    if not days:
        return
    try:
        con = sqlite3.connect(DB)
        con.execute('PRAGMA busy_timeout=5000')
        con.executemany("DELETE FROM basis_series WHERE code=? AND date=?",
                        [(str(idx_code), d) for d in days])
        con.commit()
        con.close()
        try:
            _BASIS_CACHE.pop(str(idx_code), None)
        except Exception:
            pass
    except Exception as e:
        _dbg(f'delete basis days ERR {type(e).__name__}: {e}')


def _purge_basis_today_once():
    """一次性清理：删除最近交易日的基差缓存行，交由新口径重算。

    旧版本在"当日只有部分合约出数据"时也会落库（加权价缺远月合约 → 基差虚低），
    这些失真值会被 basis_needs_refresh 判定为"已覆盖 T"从而永不重试。
    这里在升级后首次启动时清掉当日行，之后由自动更新按"合约数齐备"的新口径
    重算并在未就绪时保持缺失、继续重试。
    """
    try:
        con = sqlite3.connect(DB)
        con.execute('PRAGMA busy_timeout=5000')
        row = con.execute("SELECT value FROM meta WHERE key=?",
                          (_BASIS_READY_FIX_KEY,)).fetchone()
        if row and row[0] == '1':
            con.close()
            return
        latest = _latest_trading_date()
        cur = con.execute("DELETE FROM basis_series WHERE date>=?", (latest,))
        con.execute("INSERT OR REPLACE INTO meta(key,value) VALUES(?,?)",
                    (_BASIS_READY_FIX_KEY, '1'))
        con.commit()
        con.close()
        if cur.rowcount:
            print(f'[data] 清理失真基差缓存 {cur.rowcount} 行（date>={latest}）', flush=True)
    except Exception as e:
        _dbg(f'purge basis today ERR {type(e).__name__}: {e}')


def get_basis_series(idx_code, force=False):
    """每日基差序列 {date: basis}，基差 = 现货收盘 - 期货全合约持仓量加权价。
    中证2000(932000)页返回中证1000(IM)的基差。
    缓存：进程内 dict + SQLite basis_series 表双层；缓存已覆盖最近一个完整
    交易日时免联网直接返回（原来每次启动都要联网拉现货+全部期货合约）。"""
    idx_code = str(idx_code)
    if idx_code in _BASIS_CACHE and not force:
        return _BASIS_CACHE[idx_code]
    pref = FUTURE_PREFIX.get(idx_code)
    spot = SPOT_MAP.get(idx_code)
    if not pref or not spot:
        _BASIS_CACHE[idx_code] = {}
        return _BASIS_CACHE[idx_code]
    # SQLite 快速路径：缓存已含最近交易日则免联网（启动提速）
    if not force:
        try:
            con = sqlite3.connect(DB)
            con.execute('PRAGMA busy_timeout=5000')
            rows = con.execute("SELECT date, basis FROM basis_series WHERE code=?",
                               (idx_code,)).fetchall()
            # 渲染级容忍：缓存覆盖到 T-1 即免联网（启动提速），最新 T 由后台补齐
            if rows and max(d for d, _ in rows) >= _prev_trading_date(_latest_trading_date()):
                out = {d: b for d, b in rows}
                # 渲染层不展示失真当日值：T 行若缺"合约齐备"就绪证据(n/ref)则
                # 暂显'-'，由自动更新联网重算覆盖后再经 on_latest 回调刷新界面
                # （宁可短暂 '-',也不显示错误数值）。
                try:
                    _latest = _latest_trading_date()
                    if _latest in out:
                        rq = con.execute(
                            "SELECT n, ref FROM basis_series WHERE code=? AND date=?",
                            (idx_code, _latest)).fetchone()
                        if rq is None or rq[0] is None or rq[1] is None or \
                                (rq[1] > 0 and (rq[0] or 0) < rq[1]):
                            out.pop(_latest, None)
                except Exception:
                    pass
                con.close()
                _BASIS_CACHE[idx_code] = out
                return out
            con.close()
        except Exception as e:
            _dbg(f'basis cache read ERR {type(e).__name__}: {e}')
    try:
        import akshare as ak
        start = TARGET_FROM
        # 检索窗口向后扩展45天（跨自然月/季度），确保最新交易日及后续新上市/
        # 远月合约（当月/下月/随后两季月）全部进入候选枚举，提前检索基差数据。
        end = (datetime.now(TZ) + timedelta(days=45)).strftime('%Y-%m-%d')
        latest = _latest_trading_date()
        # 腾讯源优先，未覆盖最新交易日时自动回退新浪源（详见 _spot_index_daily）
        s, spot_src = _spot_index_daily(spot, latest)
        if s is None or len(s) == 0:
            raise RuntimeError(f'spot {spot} both sources empty')
        # 关键：把 latest/prev_td 传给合约拉取层，突破"数据未发布时已缓存"的
        # 旧快照。否则当日数据延迟时，进程内缓存会让后续 force 刷新全部空转
        # （中证2000 基差永远停在 T-1 的直接原因）。
        prev_td = _prev_trading_date(latest)
        fmap, fcnt = _fut_weighted_daily(pref, start, end,
                                         refresh_to=latest, active_since=prev_td)
        out = {}
        n_latest = ref_n = 0    # 就绪证据：最新交易日参与合约数 / 期望合约数
        for _, r in s.iterrows():
            d = str(r['date'])[:10]
            if d in fmap:
                out[d] = round(float(r['close']) - fmap[d], 2)
        # 最新交易日就绪判定（基差数值正确性的关键）：
        # 新浪当日行情按合约分批延迟发布，若只有部分合约出齐就做持仓量加权，
        # 加权价会明显偏离——远月合约贴水更深，缺失会抬高加权价、使基差虚低。
        # 实测 2026-09-09 16:38：IH 仅 3/4 合约有当日数据 → 基差 28.74，
        # 全部到齐后应为 46.23；IF 同样虚低（55.2，全齐 71.94）。
        # 因此以"最近若干交易日的正常合约数"为基准判定就绪：未就绪则剔除当日、
        # 不落库并删除可能已存在的失真行；就绪则把当日行的 n/ref 一并入库，
        # 供 basis_needs_refresh 做质量关判定（失真中间态即便入库也会被重算覆盖）。
        try:
            hist = [fcnt[d] for d in sorted(fcnt) if d < latest]
            ref_n = max(hist[-10:]) if hist else 0
            n_latest = fcnt.get(latest, 0)
            if n_latest >= max(1, ref_n):
                _dbg(f'basis {idx_code} {latest} ready contracts={n_latest}/{ref_n}')
            else:
                _dbg(f'basis {idx_code} {latest} 期货当日数据未就绪：'
                     f'{n_latest}/{ref_n} 个合约，剔除当日不落库')
                out.pop(latest, None)
                _delete_basis_days(idx_code, [latest])
        except Exception:
            pass
        _BASIS_CACHE[idx_code] = out
        # 写入 SQLite 缓存供下次启动秒出
        try:
            con = sqlite3.connect(DB)
            con.execute('PRAGMA busy_timeout=5000')
            # T 行额外写入"就绪证据"n/ref（历史行留空），供 basis_needs_refresh
            # 质量关判定：失真中间态即便落库，下轮自动更新也会联网重算覆盖。
            _w_n = n_latest if latest in out else None
            _w_ref = ref_n if latest in out else None
            con.executemany(
                "INSERT OR REPLACE INTO basis_series(code,date,basis,ts,n,ref) "
                "VALUES(?,?,?,?,?,?)",
                [(idx_code, d, b, time.time(),
                  _w_n if d == latest else None,
                  _w_ref if d == latest else None)
                 for d, b in out.items()])
            con.commit()
            con.close()
        except Exception as e:
            _dbg(f'basis cache write ERR {type(e).__name__}: {e}')
        try:
            with open(os.path.join(DATA_DIR, 'basis_debug.log'), 'a', encoding='utf-8') as f:
                f.write(f'[{datetime.now(TZ).strftime("%Y-%m-%d %H:%M:%S")}] '
                        f'get_basis_series {idx_code} OK days={len(out)} spot={spot_src} '
                        f'last={max(out) if out else "-"}:{out.get(max(out)) if out else "-"}\n')
        except Exception:
            pass
        return out
    except Exception as e:
        import traceback
        try:
            with open(os.path.join(DATA_DIR, 'basis_debug.log'), 'a', encoding='utf-8') as f:
                f.write(f'[{datetime.now(TZ).strftime("%Y-%m-%d %H:%M:%S")}] get_basis_series '
                        f'{idx_code} ERR {e}\n{traceback.format_exc()}\n')
        except Exception:
            pass
        _BASIS_CACHE[idx_code] = {}
        return _BASIS_CACHE[idx_code]


_BASIS_TRY_TS = {}     # idx_code -> 上次强制补齐的 monotonic 时间（失败节流）


def basis_needs_refresh(idx_code):
    """基差缓存是否需要联网补齐（轻量查询，不联网）。

    判定两关：
    1) 覆盖关：MAX(date) 是否 >= 最新完整交易日 T（失真行会把 MAX 钉在 T，
       此关通过不代表当日数据正确）；
    2) 质量关：T 行是否携带"合约齐备"就绪证据（n>=ref>0）。旧口径在当日
       只有部分合约出数据时落库的失真值、以及缺 n/ref 的旧库行，都会在此
       被识别为"待刷新"，交由自动更新联网重算覆盖——持续自愈，不再依赖
       一次性 meta 清理。
    """
    idx_code = str(idx_code)
    try:
        latest = _latest_trading_date()
    except Exception:
        return False
    try:
        con = sqlite3.connect(DB)
        con.execute('PRAGMA busy_timeout=5000')
        row = con.execute(
            "SELECT MAX(date) FROM basis_series WHERE code=?", (idx_code,)).fetchone()
        if not (row and row[0] and row[0] >= latest):
            con.close()
            return True          # 覆盖关未过：最新完整交易日尚无基差
        q = con.execute(
            "SELECT n, ref FROM basis_series WHERE code=? AND date=?",
            (idx_code, latest)).fetchone()
        con.close()
        if q is None:
            return True          # MAX>=T 但 T 行缺失（异常态）：确保重算
        n, ref = q
        if n is None or ref is None:
            return True          # 旧库行无就绪证据：重算一次补齐
        if ref > 0 and (n or 0) < ref:
            return True          # 质量关未过：失真中间态，需联网重算覆盖
        return False
    except Exception as e:
        _dbg(f'basis_needs_refresh {idx_code} ERR {type(e).__name__}: {e}')
        return False


def ensure_basis_fresh(idx_code, min_interval=600):
    """若基差缓存未覆盖最新完整交易日 T，则强制联网补齐一次。

    返回 True 表示本次确实补到了 T。调用方（每日自动更新）应在 compute 之前
    逐个指数调用，不依赖后台 worker 重算循环的存活时间：worker 重算三个指数是
    串行的（每个需拉 20+ 个期货合约，约 25 秒），用户中途关闭程序时后面的指数
    基差就永远停在旧交易日（曾出现只有中证2000 到 T、上证50/沪深300 停在 T-1）。

    min_interval：同一指数强制补齐的最小间隔（秒）。收盘后远月合约当日数据可能
    延迟未就绪，此时补齐会失败；watchdog 每 2 分钟复查一次，若不限流会反复
    联网拉 20+ 个合约，因此失败/成功后都按该间隔节流。
    当日数据未就绪（"缺合约"）时缩短为 5 分钟后即可再试：新浪是分批延迟发布的，
    间隔太长会让当日基差迟迟出不来（默认由 20 分钟下调为 10 分钟，
    未就绪时进一步缩短到 5 分钟）。"""
    idx_code = str(idx_code)
    if not basis_needs_refresh(idx_code):
        return False
    now = time.monotonic()
    if now - _BASIS_TRY_TS.get(idx_code, 0.0) < min_interval:
        return False
    _BASIS_TRY_TS[idx_code] = now
    try:
        s = get_basis_series(idx_code, force=True)
    except Exception as e:
        _dbg(f'ensure_basis_fresh {idx_code} ERR {type(e).__name__}: {e}')
        return False
    latest = None
    try:
        latest = _latest_trading_date()
    except Exception:
        pass
    ok = bool(s and latest and latest in s)
    if not ok and min_interval > 300:
        # 未就绪（当日合约数据未出齐）：5 分钟后再试，而不是等满 min_interval
        _BASIS_TRY_TS[idx_code] = now - (min_interval - 300)
    return ok


def refresh_all_basis(codes=None, min_interval=600):
    """并行补齐多个指数的基差到最新交易日 T，返回 {code: 是否补到 T}。

    三个指数的基差互不依赖（不同现货/不同期货品种），akshare 无连接互斥
    （不同于 thsdk 的进程级连接），可安全并行。原实现在自动更新循环里逐个串行
    调用 ensure_basis_fresh，每个 30-45 秒、合计约 2 分钟，用户中途关闭程序时
    后面的指数基差就永远停在旧交易日（实测每次只有部分指数补到 T）。
    并行后整批耗时≈单个指数的耗时，且一次调用即可保证三指数都被处理到。"""
    codes = [str(c) for c in (codes if codes is not None else FUTURE_PREFIX)]
    if not codes:
        return {}
    from concurrent.futures import ThreadPoolExecutor
    out = {}
    with ThreadPoolExecutor(max_workers=min(3, len(codes))) as ex:
        futs = {c: ex.submit(ensure_basis_fresh, c, min_interval) for c in codes}
        for c, f in futs.items():
            try:
                out[c] = bool(f.result())
            except Exception as e:
                _dbg(f'refresh_all_basis {c} ERR {type(e).__name__}: {e}')
                out[c] = False
    _dbg(f'refresh_all_basis done {out}')
    return out


def _aggregate_highlow(rows_map, adj_map=None):
    """事件化聚合新高/新低：每只股票只记录实际发生事件的日期，再按日期归并。
    逻辑与原实现逐日一致：close > 前20日最高(不含当日) 记 high，< 前20日最低记 low。
    返回 {day: {'high': [code...], 'low': [code...]}}，含全部交易日键（无事件日为空列表），
    替代原 O(交易日×股数) 全量扫描（如中证2000：2000股 × 98日 → 大量纯空判断）。

    复权口径：adj_map={code: {date: 后复权收盘}} 覆盖某票全部日期时，该票改用
    后复权收盘判定，消除除权除息假跳空（如 1 拆 3 不复权当天 -66.9% 的假新低）；
    覆盖不全（拉取失败/退市股）的票整体回退不复权，避免两口径混用产生新跳变。

    实现：逐股直接抽数组 + pandas rolling（向量化），不做 DataFrame 构造——
    原实现每只股票 pd.DataFrame(rows).set_index()（list-of-dicts 逐行解析），
    中证2000 2000 股每次 compute 都要重复一遍，实测是该步骤的主要耗时；
    NaN 参与比较结果为 False，与原 notna 掩码口径完全一致。"""
    all_days = set()
    ev = {}
    for code, rows in rows_map.items():
        if not rows:
            ev[code] = ([], [])
            continue
        dates = [r['时间'] for r in rows]
        adj = (adj_map or {}).get(code)
        if adj and all(d in adj for d in dates):
            closes = np.array([adj[d] for d in dates], dtype=float)
        else:
            closes = np.array([r['收盘价'] for r in rows], dtype=float)
        s = pd.Series(closes)
        prev_high = s.shift(1).rolling(20).max().to_numpy()
        prev_low = s.shift(1).rolling(20).min().to_numpy()
        with np.errstate(invalid='ignore'):
            hi_mask = closes > prev_high
            lo_mask = closes < prev_low
        ev[code] = ([dates[i] for i in np.flatnonzero(hi_mask)],
                    [dates[i] for i in np.flatnonzero(lo_mask)])
        all_days.update(dates)
    stats = {d: {'high': [], 'low': []} for d in sorted(all_days)}
    for code, (hi_days, lo_days) in ev.items():
        for d in hi_days:
            stats[d]['high'].append(code)
        for d in lo_days:
            stats[d]['low'].append(code)
    return stats


# ---- 指数计算结果快照（compute 秒开快速路径）----
def _cons_signature(cons):
    """成分股列表（代码+名称）签名：成分调整时快照自动失效。"""
    payload = '|'.join(f'{c}:{n}' for c, n in cons)
    return hashlib.md5(payload.encode('utf-8')).hexdigest()


def _compute_fingerprint(cons):
    """计算快照指纹：统计起点 / 拉取起点 / 成分签名 / 本指数成分股的数据版本签名。

    版本签名只取"本指数成分股"在 klines_ver 小表中的版本（get_codes_ver_sig，按 900
    个一批 IN 查询），不再使用全局 meta.data_ver —— 只有本指数成分的 K线/后复权
    数据被写入，才会让本指数快照失效（其它指数成分写入不影响本指数）。
    全程不扫描 101MB klines JSON。"""
    from . import db_cal   # 延迟取模块：始终读到当前 DB 对应的小表
    codes = [c for c, _n in cons]
    ver_sig = db_cal.get_codes_ver_sig(codes)
    bench = START_BENCH.strftime('%Y-%m-%d')
    return f'{TARGET_FROM}|{bench}|{_cons_signature(cons)}|{ver_sig}'


def _load_compute_snapshot(idx_code, fingerprint):
    """读取指数计算快照：指纹一致且快照最新日期达到渲染级（>= T-1）才返回，否则 None。"""
    try:
        con = sqlite3.connect(DB)
        con.execute('PRAGMA busy_timeout=5000')
        row = con.execute(
            "SELECT latest_date, fingerprint, data FROM idx_compute_cache WHERE code=?",
            (str(idx_code),)).fetchone()
        con.close()
        if not row:
            _dbg(f'compute snapshot MISS {idx_code}: 无快照记录（首次计算）')
            return None
        if row[1] != fingerprint:
            _dbg(f'compute snapshot MISS {idx_code}: 指纹变化（K线/后复权数据或成分已更新）')
            return None
        latest_date, _fp, raw = row
        if not latest_date or not raw:
            _dbg(f'compute snapshot MISS {idx_code}: 快照数据为空')
            return None
        try:
            need_from = _prev_trading_date(_latest_trading_date())
        except Exception:
            need_from = None
        if need_from and str(latest_date) < need_from:
            # 快照只到更早日期（跨日/跨多日未更新）：走正常计算（含联网增量）
            _dbg(f'compute snapshot MISS {idx_code}: 快照日期 {latest_date} 未达渲染级 {need_from}')
            return None
        data = json.loads(raw)
        if not isinstance(data, dict) or not isinstance(data.get('days'), list):
            _dbg(f'compute snapshot MISS {idx_code}: 快照格式异常')
            return None
        return data
    except Exception as e:
        _dbg(f'compute snapshot read ERR {type(e).__name__}: {e}')
        return None


def _save_compute_snapshot(idx_code, fingerprint, day_list, meta, all_days, last_dates):
    """写入指数计算快照：days（高/低个股列表）+ meta + all_days + 各成分股最后日期。"""
    try:
        latest_date = day_list[-1]['date'] if day_list else ''
        payload = {
            'days': day_list,
            'meta': {k: v for k, v in meta.items() if k != 'latest_refreshing'},
            'all_days': all_days,
            'last_dates': last_dates,
        }
        raw = json.dumps(payload, ensure_ascii=False, separators=(',', ':'))
        con = sqlite3.connect(DB)
        con.execute('PRAGMA busy_timeout=5000')
        con.execute(
            "INSERT OR REPLACE INTO idx_compute_cache"
            "(code,latest_date,fingerprint,data,ts) VALUES(?,?,?,?,?)",
            (str(idx_code), latest_date, fingerprint, raw, time.time()))
        con.commit()
        con.close()
        _dbg(f'compute snapshot saved {idx_code} latest={latest_date} '
             f'days={len(day_list)} bytes={len(raw)}')
    except Exception as e:
        _dbg(f'compute snapshot write ERR {type(e).__name__}: {e}')


def compute(idx_code, progress_cb=None, force=False, on_latest=None, refresh_basis=False):
    """计算指数新高/新低统计。
    refresh_basis=True 时（后台增量刷新重算用）强制联网补齐最新交易日 T 的基差；
    正常渲染走渲染级（T-1）缓存，避免启动联网。

    快照快速路径（not force 且 not refresh_basis）：idx_compute_cache 指纹一致且
    快照最新日期达到渲染级（>= T-1）时，直接反序列化快照里的 days，只轻量拼上
    最新基差（get_basis_series SQLite 快速路径），完全跳过 load_all_cache（101MB
    JSON）、load_adj_map（167 万行）与 _aggregate_highlow；若快照最新日期落后于
    最新完整交易日 T 或当日基差缺失，仍按原逻辑提交 _bg_submit 后台增量补齐。"""
    cons = load_cons(idx_code)
    cons_map = dict(cons)
    fingerprint = _compute_fingerprint(cons)
    _t0 = time.monotonic()

    if not force and not refresh_basis and not _in_bg_get():
        snap = _load_compute_snapshot(idx_code, fingerprint)
        if snap is not None:
            days = snap['days']
            meta = dict(snap.get('meta') or {})
            meta.pop('latest_refreshing', None)
            # 轻量拼上最新基差（SQLite 快速路径覆盖 T-1 时免联网；不碰 klines 大表）
            basis_map = get_basis_series(idx_code, force=False)
            for d in days:
                if isinstance(d, dict):
                    d['basis'] = basis_map.get(d.get('date'))
            if on_latest is not None:
                latest_td = _latest_trading_date()
                all_days_snap = snap.get('all_days') or []
                last_dates = snap.get('last_dates') or {}
                todo_latest = []
                for c, last in last_dates.items():
                    if not last or last >= latest_td:
                        continue      # 已到最新完整交易日 T（等价 cache_latest(r)）
                    # 长期停牌/终止上市股（落后达 STALE_SKIP_TRADE_DAYS 个交易日）
                    # 不再每日后台重试（同正常路径的 stale 跳过逻辑）
                    if all_days_snap:
                        stale_gap = len(all_days_snap) - bisect.bisect_right(
                            all_days_snap, last)
                        if stale_gap >= STALE_SKIP_TRADE_DAYS:
                            continue
                    todo_latest.append(c)
                basis_stale = basis_map.get(latest_td) is None
                if todo_latest or basis_stale:
                    started = _bg_submit(idx_code, todo_latest, cons_map, on_latest)
                    meta['latest_refreshing'] = started
            _dbg(f'compute {idx_code} snapshot HIT days={len(days)} '
                 f'latest={days[-1]["date"] if days else "-"} '
                 f'cost={time.monotonic() - _t0:.3f}s')
            return {'days': days, 'meta': meta}
    elif force or refresh_basis:
        _dbg(f'compute {idx_code} snapshot SKIP (force={force} refresh_basis={refresh_basis})'
             ' -> full compute')

    rows_map = ensure_fresh(cons, progress_cb, force=force)

    # 后复权收盘缓存（仅增量联网，失败票回退不复权），供新高/新低判定消除除权假跳空
    trading_days = sorted({r['时间'] for rows in rows_map.values() for r in rows})
    adj_map = ensure_adj(cons, rows_map, all_days=trading_days,
                         progress_cb=progress_cb, force=force)

    # 事件化聚合：每只股票只记录发生新高/新低的日期，再按日期归并
    stats = _aggregate_highlow(rows_map, adj_map)
    all_days = sorted(stats)

    target_days = [d for d in all_days if d >= TARGET_FROM]
    # 手动"立即刷新"(force=True) 也应强制联网补齐基差：否则点击刷新后成分股已到
    # 最新交易日，基差却仍走渲染级(T-1)缓存、永远停在旧值不更新。
    basis_map = get_basis_series(idx_code, force=(refresh_basis or force))
    day_list = []
    for d in target_days:
        day_list.append({
            'date': d,
            'basis': basis_map.get(d),
            'high': [{'code': c, 'name': cons_map.get(c, c)} for c in stats[d]['high']],
            'low': [{'code': c, 'name': cons_map.get(c, c)} for c in stats[d]['low']],
        })

    if str(idx_code).startswith('URFI'):
        disp_name = block_display_name(idx_code)
    else:
        disp_name = INDEXES[idx_code][0]
    meta = {
        'index': idx_code, 'name': disp_name,
        'n': len(rows_map), 'total': len(cons),
        'period': f"{target_days[0]} ~ {target_days[-1]}" if target_days else '-',
    }

    # B方案：渲染级数据（>=T-1）已足够立即显示；若尚未到最新交易日T，
    # 提交后台增量刷新，界面先渲染、最新T静默补拉完成后经 on_latest 回调刷新。
    # 注意：基差快速路径采用渲染级（T-1）容忍，即使成分股已到T，基差缓存仍可能
    # 只覆盖到T-1；此时必须同样提交后台补T，否则最新交易日基差将一直显示'-'。
    if on_latest is not None and not force and not _in_bg_get():
        todo_latest = []
        for c, r in rows_map.items():
            if not r or cache_latest(r):
                continue
            # 长期停牌/终止上市股（如被换股吸并摘牌的信达证券）最后 bar 长期
            # 不前进，thsdk 拉取只会持续超时；落后超过阈值即不再每日后台重试。
            stale_gap = len(all_days) - bisect.bisect_right(all_days, r[-1]['时间'])
            if stale_gap >= STALE_SKIP_TRADE_DAYS:
                continue
            todo_latest.append(c)
        basis_stale = basis_map.get(_latest_trading_date()) is None
        if todo_latest or basis_stale:
            started = _bg_submit(idx_code, todo_latest, cons_map, on_latest)
            meta['latest_refreshing'] = started

    # 写入计算结果快照（下次启动秒开）：指纹在 ensure_fresh/ensure_adj 全部写库
    # 完成后重新取，确保与库内最新 data_ver 一致。
    last_dates = {c: (r[-1]['时间'] if r else '') for c, r in rows_map.items()}
    _save_compute_snapshot(idx_code, _compute_fingerprint(cons), day_list, meta,
                           all_days, last_dates)
    _dbg(f'compute {idx_code} FULL days={len(day_list)} n={meta["n"]}/{meta["total"]} '
         f'period={meta["period"]} cost={time.monotonic() - _t0:.2f}s')

    return {'days': day_list, 'meta': meta}
