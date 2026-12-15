# -*- coding: utf-8 -*-
"""SQLite 初始化、K线/后复权缓存读写合并、交易日历。"""
import bisect
import hashlib
import json
import os
import shutil
import sqlite3
import threading
import time
from datetime import datetime, timedelta

from .config import DATA_DIR, DB, RES_DIR, START_BENCH, TARGET_FROM, TZ, _dbg


def init_db():
    os.makedirs(DATA_DIR, exist_ok=True)
    # 数据文件策略：优先使用 exe 同目录已存在的 DB（保留用户刷新结果）；
    # 若不存在或内置 DB 更新（built_at 更大），则用内置 DB 覆盖，保证首次打开即有完整数据
    bundled = os.path.join(RES_DIR, 'klines_idx.db')
    need_copy = not os.path.exists(DB)
    if not need_copy and os.path.exists(bundled):
        try:
            need_copy = _db_built_at(bundled) > _db_built_at(DB)
        except Exception:
            need_copy = False
    if need_copy and os.path.exists(bundled):
        try:
            shutil.copyfile(bundled, DB)
            print(f'[data] 使用内置数据缓存（built_at={_db_built_at(bundled)}）', flush=True)
        except Exception as e:
            print(f'[data] copy bundled db failed: {e}', flush=True)
    con = sqlite3.connect(DB)
    # WAL 模式：指数/板块/大盘三个预加载线程并行读写不再互相阻塞（写不挡读）
    con.execute('PRAGMA journal_mode=WAL')
    con.execute('PRAGMA busy_timeout=5000')
    con.execute("CREATE TABLE IF NOT EXISTS klines("
                "code TEXT PRIMARY KEY, name TEXT, data TEXT, status TEXT, err TEXT, ts REAL)")
    con.execute("CREATE TABLE IF NOT EXISTS block_obv("
                "code TEXT PRIMARY KEY, name TEXT, strong INTEGER, obv REAL, obv_ma REAL, days INTEGER, ts REAL)")
    con.execute("CREATE TABLE IF NOT EXISTS block_kline("
                "code TEXT PRIMARY KEY, name TEXT, data TEXT, ts REAL)")
    con.execute("CREATE TABLE IF NOT EXISTS market_daily("
                "date TEXT PRIMARY KEY, valid INTEGER, red INTEGER, green INTEGER,"
                "zt INTEGER, yizi INTEGER, fzt INTEGER, dt INTEGER, zhaban INTEGER,"
                "lb INTEGER, lb2 INTEGER, lb3 INTEGER, lb3p INTEGER, high_lb INTEGER, ts REAL)")
    con.execute("CREATE TABLE IF NOT EXISTS basis_series("
                "code TEXT, date TEXT, basis REAL, ts REAL,"
                "n INTEGER, ref INTEGER, PRIMARY KEY(code,date))")
    con.execute("CREATE TABLE IF NOT EXISTS market_volume("
                "date TEXT PRIMARY KEY, vol REAL, ts REAL)")
    con.execute("CREATE TABLE IF NOT EXISTS margin_daily("
                "date TEXT PRIMARY KEY, sh REAL, sz REAL, bj REAL, total REAL, ts REAL)")
    # 后复权收盘价（thsdk adjust='backward'）：仅用于新高/新低判定，消除除权除息
    # 造成的假跳空（如 1 拆 3 在不复权口径下当天 -66.9% 会误判 20 日新低）。
    # 只存收盘价：判定逻辑只比较收盘；界面展示的真实价格仍读 klines 不复权数据。
    con.execute("CREATE TABLE IF NOT EXISTS klines_adj("
                "code TEXT, date TEXT, close REAL, ts REAL,"
                "PRIMARY KEY(code, date))")
    con.execute("CREATE TABLE IF NOT EXISTS meta(key TEXT PRIMARY KEY, value TEXT)")
    # 指数计算结果快照缓存（compute 快速路径）：指纹一致且快照日期达到渲染级时
    # 直接反序列化快照，跳过 101MB K线 JSON 解析与新高/新低全量重算。
    con.execute("CREATE TABLE IF NOT EXISTS idx_compute_cache("
                "code TEXT PRIMARY KEY, latest_date TEXT, fingerprint TEXT, "
                "data TEXT, ts REAL)")
    # 个股级数据版本（v1.6.4）：每次写 klines/klines_adj 时按涉及的 code 记录版本，
    # 指数快照指纹只取"本指数成分股"的版本签名——其它指数成分被写入不会连带作废本指数快照。
    con.execute("CREATE TABLE IF NOT EXISTS klines_ver("
                "code TEXT PRIMARY KEY, ver REAL)")
    # 旧库迁移：给 basis_series 补上"就绪证据"列 n/ref（写当日基差行时记录
    # 参与合约数/期望合约数）。basis_needs_refresh 依此做质量校验：失真中间态
    # 即便已入库也会被识别并安排联网重算覆盖，实现持续自愈（不只靠一次性清理）。
    for _col in ('n', 'ref'):
        try:
            con.execute(f'ALTER TABLE basis_series ADD COLUMN {_col} INTEGER')
        except Exception:
            pass  # 已存在
    con.commit()
    # 统计起点前移（如 2026-04-07 -> 2024-01-01）后，旧 K 线缓存只含旧起点之后
    # 的行情，更早历史缺失；这里用 meta 记录当前拉取起点，变更时清空一次缓存，
    # 由启动预加载按新起点全量重拉（否则 ensure_fresh 命中缓存永远不会补历史）。
    _bench_key = START_BENCH.strftime('%Y-%m-%d')
    _bench_row = con.execute("SELECT value FROM meta WHERE key='klines_bench'").fetchone()
    if not _bench_row or _bench_row[0] != _bench_key:
        _n_del = con.execute("DELETE FROM klines").rowcount
        # 后复权缓存必须同步清空：ensure_adj 只比较"末日是否落后"，旧区间的
        # adj 数据末日并不落后（甚至有当日实时 bar），会判定为已覆盖而不重拉，
        # 导致复权口径静默回退且无自愈路径（见 _aggregate_highlow 全覆盖判定）。
        _n_adj = con.execute("DELETE FROM klines_adj").rowcount
        # K线/后复权已清空：旧的指数计算快照、个股版本与后复权进程内缓存同步失效
        con.execute("DELETE FROM idx_compute_cache")
        con.execute("DELETE FROM klines_ver")
        _bump_data_ver(con)
        con.execute("INSERT OR REPLACE INTO meta(key,value) VALUES('klines_bench',?)",
                    (_bench_key,))
        con.commit()
        _invalidate_adj_cache()
        _invalidate_raw_cache()
        print(f'[data] K线拉取起点更新为 {_bench_key}，清理旧缓存 {_n_del} 只/'
              f'后复权 {_n_adj} 行并全量重拉', flush=True)
    # 基差历史回补：统计起点前移后，旧库基差只覆盖旧区间；用 meta 记录期望
    # 起点，变更时清空一次 basis_series，由渲染/后台按新起点重新计算落库。
    _basis_row = con.execute("SELECT value FROM meta WHERE key='basis_from'").fetchone()
    if not _basis_row or _basis_row[0] != TARGET_FROM:
        _bn = con.execute("DELETE FROM basis_series").rowcount
        con.execute("INSERT OR REPLACE INTO meta(key,value) VALUES('basis_from',?)",
                    (TARGET_FROM,))
        con.commit()
        if _bn:
            print(f'[data] 统计起点更新为 {TARGET_FROM}，清理基差缓存 {_bn} 行并重拉',
                  flush=True)
    con.close()
    # 一次性清理：旧口径落库的最新交易日基差可能失真（部分合约未出数据即加权），
    # 会被判定为"已覆盖 T"而永不重算，这里清掉后由自动更新重新按新口径补。
    try:
        # 延迟导入：index_basis 依赖本模块，顶层导入会形成循环依赖
        from .index_basis import _purge_basis_today_once
        _purge_basis_today_once()
    except Exception as e:
        _dbg(f'purge basis ERR {type(e).__name__}: {e}')


# ---- 交易日历 ----
# 原来 _latest_trading_date / _prev_trading_date 只跳过周末、不认节假日，
# 国庆/春节等长假期间会把休市日当成交易日，导致每天反复联网拉取不存在的数据。
# 这里统一以 akshare 交易日历为准，拿不到日历时回退到原有的"仅跳过周末"近似。
# 交易日历持久化到 SQLite meta 表（trade_calendar_days / trade_calendar_date）：
# 缓存覆盖到今天时直接读本地，不再 import akshare、不再联网，提升启动速度。
_CAL_LOCK = threading.Lock()
_CAL_DAYS = None      # 升序交易日列表 ['YYYY-MM-DD', ...]，含未来日期
_CAL_TRIED = False    # 是否已尝试过联网拉取（失败后本进程不再重试，避免反复拖慢启动）
_CAL_META_KEY = 'trade_calendar_days'
_CAL_DATE_KEY = 'trade_calendar_date'


def _cal_from_db(today):
    """读取 SQLite meta 持久化的交易日历。返回 (days, usable)：

    - days：库中缓存的交易日历（无缓存/损坏为 None），联网失败时可作为兜底继续使用；
    - usable：可直接使用（不再联网）的条件，满足任一即可：
        * 最后日期 >= today（日历覆盖到今天/未来）；
        * trade_calendar_date == today（今天已经联网拉过一次 → 每天最多联网一次，
          跨年日历过期时也不会反复联网）。
    """
    try:
        if not os.path.exists(DB):
            return None, False
        con = sqlite3.connect(DB)
        con.execute('PRAGMA busy_timeout=5000')
        rows = dict(con.execute("SELECT key, value FROM meta WHERE key IN (?,?)",
                                (_CAL_META_KEY, _CAL_DATE_KEY)).fetchall())
        con.close()
        raw = rows.get(_CAL_META_KEY)
        if not raw:
            return None, False
        days = json.loads(raw)
        if not isinstance(days, list) or not days:
            return None, False
        days = [str(d)[:10] for d in days]
        if not days:
            return None, False
        usable = (days[-1] >= today) or (str(rows.get(_CAL_DATE_KEY) or '') == today)
        return days, usable
    except Exception as e:
        _dbg(f'trade calendar db read ERR {type(e).__name__}: {e}')
        return None, False


def _save_cal_to_db(days):
    """把联网拉取的交易日历落盘到 meta（key=trade_calendar_days/date），失败静默。"""
    try:
        con = sqlite3.connect(DB)
        con.execute('PRAGMA busy_timeout=5000')
        con.execute("CREATE TABLE IF NOT EXISTS meta(key TEXT PRIMARY KEY, value TEXT)")
        con.executemany(
            "INSERT OR REPLACE INTO meta(key,value) VALUES(?,?)",
            [(_CAL_META_KEY, json.dumps(days, separators=(',', ':'))),
             (_CAL_DATE_KEY, datetime.now(TZ).strftime('%Y-%m-%d'))])
        con.commit()
        con.close()
    except Exception as e:
        _dbg(f'trade calendar db write ERR {type(e).__name__}: {e}')


def _calendar():
    """交易日列表（升序，含未来日期）。

    优先读 SQLite meta 持久化缓存：
      - 覆盖到今天（最后日期 >= 今天）或今天已联网拉取过（trade_calendar_date == 今天）
        直接使用，不 import akshare、不联网 → 每天最多联网一次，跨年不反复联网；
      - 否则联网拉取 akshare 并落盘；联网失败但本地有旧日历时继续使用旧日历
        （不回退"周一到周五"近似）；本地也没有才返回 None 由调用方回退近似。
    """
    global _CAL_DAYS, _CAL_TRIED
    if _CAL_DAYS is not None or _CAL_TRIED:
        return _CAL_DAYS
    with _CAL_LOCK:
        if _CAL_DAYS is None and not _CAL_TRIED:
            _CAL_TRIED = True
            today = datetime.now(TZ).strftime('%Y-%m-%d')
            cached, usable = _cal_from_db(today)
            if cached and usable:
                _CAL_DAYS = cached
                _dbg(f'trade calendar DB cache HIT n={len(cached)} last={cached[-1]} (offline)')
                return _CAL_DAYS
            try:
                import akshare as ak
                t0 = time.time()
                df = ak.tool_trade_date_hist_sina()
                # 向量化取日期列（原 df.iterrows() 逐行构造慢一个数量级）
                days = sorted(df['trade_date'].astype(str).str[:10].tolist())
                if days:
                    _CAL_DAYS = days
                    _save_cal_to_db(days)
                    _dbg(f'trade calendar DB cache MISS -> fetched n={len(days)} '
                         f'last={days[-1]} cost={time.time() - t0:.2f}s')
            except Exception as e:
                _dbg(f'trade calendar ERR {type(e).__name__}: {e}')
            if _CAL_DAYS is None and cached:
                # 联网失败（或返回空）但本地有旧日历：继续用旧日历，不回退"周一到周五"近似
                _CAL_DAYS = cached
                _dbg(f'trade calendar fetch FAIL -> use stale DB cache '
                     f'n={len(cached)} last={cached[-1]}')
    return _CAL_DAYS


def _latest_trading_date():
    """最近一个完整交易日：今天已过 15:10 且今天为交易日则取今天，否则取上一交易日。"""
    now = datetime.now(TZ)
    today = now.date().isoformat()
    after_close = now.hour * 60 + now.minute >= 15 * 60 + 10
    days = _calendar()
    if days:
        i = bisect.bisect_left(days, today)
        if after_close and i < len(days) and days[i] == today:
            return today
        return days[i - 1] if i > 0 else today
    # 回退：仅按周末近似（节假日无法识别）
    d = now.date()
    if after_close and d.weekday() < 5:
        return d.isoformat()
    d = d - timedelta(days=1)
    while d.weekday() >= 5:
        d = d - timedelta(days=1)
    return d.isoformat()


def _prev_trading_date(t):
    """t 的上一交易日（按交易日历，正确跨越节假日）。"""
    days = _calendar()
    if days:
        i = bisect.bisect_left(days, t)
        if i > 0:
            return days[i - 1]
    d = datetime.strptime(t, '%Y-%m-%d').date() - timedelta(days=1)
    while d.weekday() >= 5:
        d = d - timedelta(days=1)
    return d.isoformat()


def is_trading_day(day=None):
    """指定日期（默认今天，可传 date 或 'YYYY-MM-DD'）是否交易日。

    以 akshare 交易日历为准（含节假日）；拿不到日历时回退"周一~周五"近似。
    日历未覆盖到该日期（跨年/日历过期）时同样回退星期几，避免把正常交易日误判为休市。
    """
    if day is None:
        day = datetime.now(TZ).date()
    elif isinstance(day, str):
        try:
            day = datetime.strptime(day, '%Y-%m-%d').date()
        except ValueError:
            return True          # 解析不了的日期不拦，交给调用方
    days = _calendar()
    if days:
        key = day.isoformat()
        i = bisect.bisect_left(days, key)
        if i < len(days):
            return days[i] == key
    return day.weekday() < 5


def latest_trading_date():
    """最近一个完整交易日（界面提示用）。"""
    return _latest_trading_date()


def calendar_ready():
    """交易日历是否已缓存（区分"日历说话"与"周一~五近似"）。"""
    return _CAL_DAYS is not None


def trading_days_between(start, end):
    """区间 [start, end] 内的交易日（升序，'YYYY-MM-DD'）。

    日历已缓存则按日历（可识别节假日），否则按周一~五近似。
    只读缓存、不触发联网，界面线程调用安全。
    """
    try:
        if start > end:
            return []
        datetime.strptime(start, '%Y-%m-%d')
        datetime.strptime(end, '%Y-%m-%d')
    except (TypeError, ValueError):
        return []
    days = _CAL_DAYS
    if days:
        return [d for d in days if start <= d <= end]
    out = []
    d = datetime.strptime(start, '%Y-%m-%d').date()
    last = datetime.strptime(end, '%Y-%m-%d').date()
    while d <= last:
        if d.weekday() < 5:
            out.append(d.isoformat())
        d += timedelta(days=1)
    return out


def recent_trading_days(count=20, end=None):
    """截至 end（默认今天）的最近 count 个交易日（升序）。

    与 trading_days_between 一致：只读缓存日历，拿不到时回退工作日近似。
    """
    end = end or datetime.now(TZ).strftime('%Y-%m-%d')
    try:
        count = max(1, int(count))
    except (TypeError, ValueError):
        count = 20
    days = _CAL_DAYS
    if days:
        past = [d for d in days if d <= end]
        if past:
            return past[-count:]
    try:
        d = datetime.strptime(end, '%Y-%m-%d').date()
    except (TypeError, ValueError):
        d = datetime.now(TZ).date()
    out = []
    while len(out) < count:
        if d.weekday() < 5:
            out.append(d.isoformat())
        d -= timedelta(days=1)
    return list(reversed(out))


def cache_latest(rows):
    """最新级新鲜：缓存已包含最近一个完整交易日（T）"""
    if not rows:
        return False
    return rows[-1]['时间'] >= _latest_trading_date()


def cache_renderable(rows):
    """渲染级新鲜：K线至少到最近交易日前一日（T-1）即可直接渲染。
    B方案核心：成分停留在T-1也能秒出界面，最新T由后台增量静默补拉。"""
    if not rows:
        return False
    return rows[-1]['时间'] >= _prev_trading_date(_latest_trading_date())


def idx_cache_latest(idx_code, tol=0.005):
    """该指数成分股K线缓存是否已覆盖最近完整交易日T；
    允许极少数成分因停牌/数据缺失未覆盖（默认 ≤0.5%，至少1只），
    避免个别死穴股导致每日都全量重拉。True 时仅加载缓存零联网，否则需全量加载。"""
    latest = _latest_trading_date()
    raw = _load_raw_cache()
    from .index_basis import load_cons   # 延迟导入：避免 db_cal <-> index_basis 循环
    cons = load_cons(idx_code)
    missing = [c for c, _ in cons
               if not (raw.get(c) and raw[c][-1]['时间'] >= latest)]
    tol_n = max(1, int(len(cons) * tol))
    return len(missing) <= tol_n


def block_cache_latest():
    """板块逐日OBV统计缓存是否已覆盖最近完整交易日T（比对 meta 实际写入日期）。"""
    latest = _latest_trading_date()
    con = sqlite3.connect(DB)
    con.execute('PRAGMA busy_timeout=5000')
    row = con.execute("SELECT value FROM meta WHERE key='block_obv_daily_date'").fetchone()
    con.close()
    return bool(row and row[0] == latest)


def market_cache_latest():
    """大盘情绪统计缓存是否已覆盖最近完整交易日T（含 valid=0 节假日探测记录）。"""
    latest = _latest_trading_date()
    con = sqlite3.connect(DB)
    con.execute('PRAGMA busy_timeout=5000')
    row = con.execute("SELECT 1 FROM market_daily WHERE date=?", (latest,)).fetchone()
    con.close()
    return row is not None


def _db_built_at(path):
    try:
        con = sqlite3.connect(path)
        row = con.execute("SELECT value FROM meta WHERE key='built_at'").fetchone()
        con.close()
        return int(row[0]) if row else 0
    except Exception:
        return 0


_RAW_CACHE = None  # 进程内全表缓存：{code: rows}（原始，未做新鲜度过滤）
_RAW_CACHE_DB = None  # 缓存所属 DB 路径（测试/运行期切换 DB 时自动失效，避免跨库污染）
_RAW_CACHE_LOCK = threading.Lock()   # 进程级互斥：防止多线程同时全表读盘+解析 101MB JSON


def _invalidate_raw_cache():
    global _RAW_CACHE, _RAW_CACHE_DB
    with _RAW_CACHE_LOCK:
        _RAW_CACHE = None
        _RAW_CACHE_DB = None


def _bump_codes_ver(con, codes, now=None):
    """记录本次写入涉及个股的数据版本到 klines_ver（与写库同一事务，ver=time.time()）。

    指数快照指纹只用"本指数成分股"的版本签名（get_codes_ver_sig），因此只给某个
    指数独有的成分股写 klines/klines_adj，不会连带作废其它指数的快照。
    """
    try:
        uniq = list(dict.fromkeys(str(c) for c in (codes or ()) if c is not None))
        if not uniq:
            return
        now = time.time() if now is None else now
        con.executemany("INSERT OR REPLACE INTO klines_ver(code, ver) VALUES(?,?)",
                        [(c, now) for c in uniq])
    except Exception as e:
        _dbg(f'bump codes ver ERR {type(e).__name__}: {e}')


def get_codes_ver_sig(codes):
    """本批个股的数据版本签名（md5）：只读小表 klines_ver（按 900 个一批 IN 查询，
    按 code 排序后序列化求 md5），绝不扫描 101MB 的 klines 大表。
    无任何版本记录时返回 '0'；异常返回 '0'（退化为不复用快照，安全方向）。"""
    try:
        uniq = sorted({str(c) for c in (codes or ())})
        if not uniq:
            return '0'
        con = sqlite3.connect(DB)
        con.execute('PRAGMA busy_timeout=5000')
        rows = []
        for i in range(0, len(uniq), 900):
            part = uniq[i:i + 900]
            qmarks = ','.join('?' * len(part))
            rows.extend(con.execute(
                f"SELECT code, ver FROM klines_ver WHERE code IN ({qmarks})", part))
        con.close()
        if not rows:
            return '0'
        rows.sort(key=lambda r: r[0])
        payload = '|'.join(f'{c}:{v!r}' for c, v in rows)
        return hashlib.md5(payload.encode('utf-8')).hexdigest()
    except Exception as e:
        _dbg(f'get codes ver sig ERR {type(e).__name__}: {e}')
        return '0'


def _bump_data_ver(con):
    """更新 meta.data_ver（K线/后复权缓存全局数据版本号；保留以兼容旧逻辑）。"""
    try:
        con.execute("INSERT OR REPLACE INTO meta(key,value) VALUES('data_ver',?)",
                    (f'{time.time():.6f}',))
    except Exception as e:
        _dbg(f'bump data_ver ERR {type(e).__name__}: {e}')


def get_data_ver():
    """返回当前 K线/后复权缓存数据版本号（读 meta，O(1)）。"""
    try:
        con = sqlite3.connect(DB)
        con.execute('PRAGMA busy_timeout=5000')
        row = con.execute("SELECT value FROM meta WHERE key='data_ver'").fetchone()
        con.close()
        return row[0] if row and row[0] else '0'
    except Exception as e:
        _dbg(f'get data_ver ERR {type(e).__name__}: {e}')
        return '0'


def _load_raw_cache(force=False):
    """一次连接读全表 K线并反序列化，进程内缓存，供各处共享。

    双重检查锁定（DCL）：启动时三指数预加载线程并发调用，只有第一个线程真正
    读盘+解析 101MB JSON，其余线程在锁内二次检查后直接复用结果，避免重复解析
    3 遍并长时间占用 GIL 饿死 Tkinter 主线程。
    """
    global _RAW_CACHE, _RAW_CACHE_DB
    cached = _RAW_CACHE
    if cached is not None and not force and _RAW_CACHE_DB == DB:
        return cached
    with _RAW_CACHE_LOCK:
        if _RAW_CACHE is not None and not force and _RAW_CACHE_DB == DB:
            return _RAW_CACHE
        t0 = time.time()
        con = sqlite3.connect(DB)
        con.execute('PRAGMA busy_timeout=5000')
        rows = con.execute("SELECT code, data FROM klines").fetchall()
        con.close()
        out = {}
        for code, data in rows:
            try:
                d = json.loads(data)
            except Exception:
                continue
            if d:
                out[code] = d
        _RAW_CACHE = out
        _RAW_CACHE_DB = DB
        _dbg(f'raw cache loaded codes={len(out)} rows={len(rows)} '
             f'cost={time.time() - t0:.2f}s')
        return out


def load_all_cache(force=False):
    """返回 {code: rows}，仅含渲染级新鲜数据（K线 >= T-1）。

    基于 _RAW_CACHE 派生，不再单独缓存一份，避免两份缓存不一致。
    """
    raw = _load_raw_cache(force=force)
    return {c: r for c, r in raw.items() if cache_renderable(r)}


def _update_raw_cache(items):
    """批量写库后同步更新进程内全表缓存（持锁 + 写时复制：
    读线程继续迭代旧字典，不会撞上"dictionary changed size during iteration"）。"""
    global _RAW_CACHE
    with _RAW_CACHE_LOCK:
        old = _RAW_CACHE
        if old is None or _RAW_CACHE_DB != DB:
            return
        new_cache = dict(old)
        for c, _n, r in items:
            if r:
                new_cache[c] = r
        _RAW_CACHE = new_cache


def _bulk_save_cache(items):
    """批量写 klines 缓存：一次连接 + 一次 commit（替代逐股开连接提交，
    中证2000 全量 2000 次连接+commit → 数批完成，DB 写入提速明显）。
    items: [(code, name, rows)]，rows 非 None。同时增量更新进程内全表缓存。"""
    if not items:
        return
    con = sqlite3.connect(DB)
    con.execute('PRAGMA busy_timeout=5000')
    con.executemany(
        "INSERT OR REPLACE INTO klines(code,name,data,status,err,ts) VALUES(?,?,?,?,?,?)",
        [(c, n, json.dumps(r, ensure_ascii=False), 'ok', None, time.time())
         for c, n, r in items])
    _bump_data_ver(con)
    _bump_codes_ver(con, [c for c, _n, _r in items])
    con.commit()
    con.close()
    _update_raw_cache(items)


def _bulk_merge_cache(items):
    """批量把新拉K线增量合入已有缓存（按时间去重），一次连接 + 一次 commit。
    items: [(code, name, new_rows)]。同时增量更新进程内全表缓存。"""
    if not items:
        return
    merged_out = {}
    con = sqlite3.connect(DB)
    con.execute('PRAGMA busy_timeout=5000')
    for code, name, new_rows in items:
        row = con.execute("SELECT data FROM klines WHERE code=?", (code,)).fetchone()
        try:
            old = json.loads(row[0]) if row else None
        except Exception:
            old = None
        if old:
            seen = {r['时间'] for r in old}
            merged = old + [r for r in new_rows if r['时间'] not in seen]
            merged.sort(key=lambda r: r['时间'])
        else:
            merged = new_rows
        merged_out[code] = (name, merged)
    con.executemany(
        "INSERT OR REPLACE INTO klines(code,name,data,status,err,ts) VALUES(?,?,?,?,?,?)",
        [(c, n, json.dumps(r, ensure_ascii=False), 'ok', None, time.time())
         for c, (n, r) in merged_out.items()])
    _bump_data_ver(con)
    _bump_codes_ver(con, list(merged_out.keys()))
    con.commit()
    con.close()
    _update_raw_cache([(c, n, r) for c, (n, r) in merged_out.items()])


# ---- 后复权收盘价（仅用于新高/新低判定，消除除权除息假跳空）----
_ADJ_CACHE = None        # {code: {date: close}} 进程内后复权全量缓存
_ADJ_CACHE_DB = None     # 缓存所属 DB 路径（测试/运行期切换 DB 时自动失效）
_ADJ_CACHE_LOCK = threading.Lock()


def _invalidate_adj_cache():
    global _ADJ_CACHE, _ADJ_CACHE_DB
    with _ADJ_CACHE_LOCK:
        _ADJ_CACHE = None
        _ADJ_CACHE_DB = None


def _load_adj_cache_locked():
    """（调用方须持有 _ADJ_CACHE_LOCK）全表读 klines_adj 到进程内缓存。"""
    global _ADJ_CACHE, _ADJ_CACHE_DB
    t0 = time.time()
    out = {}
    n_rows = 0
    con = sqlite3.connect(f"file:{DB}?mode=ro", uri=True)
    try:
        for c, d, v in con.execute("SELECT code,date,close FROM klines_adj"):
            out.setdefault(c, {})[d] = v
            n_rows += 1
    finally:
        con.close()
    _ADJ_CACHE = out
    _ADJ_CACHE_DB = DB
    _dbg(f'adj cache loaded rows={n_rows} codes={len(out)} cost={time.time() - t0:.2f}s')
    return out


def _bulk_save_adj(items):
    """批量写 klines_adj：items=[(code, [(date, close), ...])]，UPSERT 语义。
    写入时顺手更新 data_ver（供快照指纹校验）并增量更新进程内后复权缓存。"""
    if not items:
        return
    now = time.time()
    con = sqlite3.connect(DB)
    con.execute('PRAGMA busy_timeout=5000')
    con.executemany(
        "INSERT OR REPLACE INTO klines_adj(code,date,close,ts) VALUES(?,?,?,?)",
        [(c, d, float(v), now) for c, seq in items for d, v in seq])
    _bump_data_ver(con)
    _bump_codes_ver(con, [c for c, _seq in items], now=now)
    con.commit()
    con.close()
    with _ADJ_CACHE_LOCK:
        if _ADJ_CACHE is not None and _ADJ_CACHE_DB == DB:
            for c, seq in items:
                d_map = _ADJ_CACHE.setdefault(c, {})
                for d, v in seq:
                    d_map[d] = float(v)


def load_adj_map(codes=None):
    """读后复权收盘缓存，返回 {code: {date: close}}。codes=None 读全表。

    进程内缓存：167 万行 klines_adj 只全表扫一次，三指数预加载/后台重算复用；
    _bulk_save_adj 写入时同步增量更新，init_db 清空 klines_adj 时失效。
    外层返回新 dict（内层 {date: close} 为共享视图：调用方只整数项替换、勿原地改内层）。
    """
    global _ADJ_CACHE
    if _ADJ_CACHE is None or _ADJ_CACHE_DB != DB:
        with _ADJ_CACHE_LOCK:
            if _ADJ_CACHE is None or _ADJ_CACHE_DB != DB:
                _load_adj_cache_locked()
    full = _ADJ_CACHE or {}
    with _ADJ_CACHE_LOCK:      # 持锁取外层视图：_bulk_save_adj 可能并发新增 code 键
        if codes is None:
            return {c: d for c, d in full.items()}
        # 注意：空列表也走此分支直接返回空映射（与原行为一致，不触发全表扫描）
        return {c: full.get(c, {}) for c in codes}
