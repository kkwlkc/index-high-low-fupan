# -*- coding: utf-8 -*-
"""复盘 v1.6.4 云端静态数据导出器。

复用现有 ``server.py`` / ``core/`` 的刷新与缓存逻辑，把 SQLite 中的结果拆成
Android 端可直接消费的轻量 JSON，输出到 ``public_data/``：

    manifest.json                  版本、最近交易日、交易日历、文件清单(sha256)
    market.json                    大盘 12 项情绪 + 成交总额（万亿）
    market_detail/YYYY-MM-DD.json  最近 60 个交易日的涨停/跌停/炸板明细
    index_000016|000300|932000.json 三大指数新高/新低个股 + 期货基差
    block.json                     90 个同花顺行业板块 OBV 强势统计
    margin.json                    沪深京三市融资余额与日增减

单个模块刷新失败不会中断导出：脚本回退到 ``klines_idx.db`` 中已有缓存，
把异常写入 ``manifest.json`` 的 ``warnings``，其余模块照常发布。

命令行示例::

    python export_static_data.py                     # 全量刷新并导出
    python export_static_data.py --stage close       # 收盘首轮（大盘/板块/指数）
    python export_static_data.py --stage basis       # 补齐股指期货基差
    python export_static_data.py --stage margin      # 补齐沪深京两融
    python export_static_data.py --no-refresh        # 不联网，仅导出本地缓存
"""
from __future__ import annotations

import argparse
import hashlib
import json
import os
import sqlite3
import sys
import time
import traceback
from datetime import datetime
from pathlib import Path
from typing import Any, Callable, Iterable, Optional
from zoneinfo import ZoneInfo

ROOT = Path(__file__).resolve().parent
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

TZ = ZoneInfo('Asia/Shanghai')
TARGET_FROM = '2024-01-01'
DETAIL_DAYS = 60
INDEXES = (
    ('000016', '上证50', 'IH'),
    ('000300', '沪深300', 'IF'),
    ('932000', '中证2000', 'IM'),
)
STAGES = ('auto', 'all', 'close', 'basis', 'margin')

_SERVER = None


def load_server():
    """延迟导入现有计算核心，避免测试/仅解析参数时触发重量级依赖。"""
    global _SERVER
    if _SERVER is None:
        import server as _srv  # noqa: WPS433 (延迟导入是刻意设计)
        _SERVER = _srv
    return _SERVER


def _json_bytes(obj: Any) -> bytes:
    """紧凑 JSON（UTF-8 无 BOM），保证相同数据产生稳定哈希。"""
    text = json.dumps(obj, ensure_ascii=False, separators=(',', ':'), allow_nan=False)
    return text.encode('utf-8')


def _sha256(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


def _clean_float(value: Any) -> Optional[float]:
    if value is None or isinstance(value, bool):
        return None
    try:
        num = float(value)
    except (TypeError, ValueError):
        return None
    if num != num or num in (float('inf'), float('-inf')):
        return None
    return round(num, 4)


def _clean_int(value: Any) -> int:
    if value is None or isinstance(value, bool):
        return 0
    try:
        return int(value)
    except (TypeError, ValueError):
        return 0


def _stock_ref(item: Any) -> Optional[dict]:
    """规范化个股引用为 {'code','name'}。"""
    if not isinstance(item, dict):
        return None
    code = str(item.get('code') or '').strip()
    name = str(item.get('name') or '').strip()
    if not code and not name:
        return None
    return {'code': code, 'name': name}


class StaticDataExporter:
    """把现有复盘数据导出为公开静态 JSON。

    ``srv`` 可注入替身（测试用）；默认延迟导入项目根目录的 ``server`` 门面。
    """

    def __init__(self, srv=None, out_dir: os.PathLike | str | None = None,
                 db_path: os.PathLike | str | None = None,
                 now_fn: Optional[Callable[[], datetime]] = None):
        self.srv = srv if srv is not None else load_server()
        self.out_dir = Path(out_dir) if out_dir is not None else ROOT / 'public_data'
        db = db_path if db_path is not None else getattr(self.srv, 'DB', ROOT / 'klines_idx.db')
        self.db_path = Path(db)
        self._now_fn = now_fn or (lambda: datetime.now(TZ))
        self.warnings: list[str] = []
        self._results: dict[str, Any] = {}

    # ------------------------------------------------------------------ 公共入口
    def run(self, stage: str = 'auto', refresh: bool = True, force: bool = False,
            detail_days: int = DETAIL_DAYS, max_detail_fetch: Optional[int] = None,
            export_details: bool = True) -> dict:
        """刷新（可选）并导出全部静态数据，返回 manifest 字典。"""
        stage = (stage or 'auto').lower()
        if stage not in STAGES:
            raise ValueError(f'unknown stage: {stage!r}; expected one of {STAGES}')
        if stage == 'auto':
            stage = 'all'
        detail_days = max(0, min(int(detail_days or 0), 250))
        if max_detail_fetch is None:
            max_detail_fetch = DETAIL_DAYS if refresh else 0
        max_detail_fetch = max(0, int(max_detail_fetch))

        self.warnings = []
        self._results = {}
        self.out_dir.mkdir(parents=True, exist_ok=True)

        if refresh:
            # 与 gui.py 启动流程一致：先建表/迁移/WAL，再刷新；空库首次运行尤其依赖这一步
            init_db = getattr(self.srv, 'init_db', None)
            if callable(init_db):
                try:
                    init_db()
                except Exception as exc:  # noqa: BLE001
                    self._warn('db', f'init_db failed, continue with existing cache: '
                                      f'{type(exc).__name__}: {exc}')
            self._refresh_stage(stage, force=force)

        now = self._now_fn().astimezone(TZ)
        updated_at = now.strftime('%Y-%m-%d %H:%M:%S')
        version = str(getattr(self.srv, 'APP_VERSION', 'v1.6.4'))

        calendar = self._collect_trade_calendar(refresh=refresh)
        latest = self._collect_latest_trading_date(calendar, now, refresh=refresh)

        manifest_files: dict[str, dict] = {}
        detail_dates: list[str] = []

        market_days = self._normalise_market_days(self._results.get('market'))
        if not market_days:
            market_days = self._read_market_days_from_db()
        if not market_days:
            self._warn('market', 'no market data available; exported empty series')
        self._write_and_register(
            manifest_files, 'market.json',
            {'version': version, 'updated_at': updated_at, 'days': market_days})

        index_latest: dict[str, str] = {}
        for code, name, future in INDEXES:
            raw = self._results.get(f'index:{code}')
            if not isinstance(raw, dict) or not isinstance(raw.get('days'), list):
                raw = self._read_index_snapshot(code, name)
            days = self._normalise_index_days(raw)
            index_latest[code] = days[-1]['date'] if days else ''
            if not days:
                self._warn(f'index {code}', f'no {name} data available; exported empty series')
            self._write_and_register(
                manifest_files, f'index_{code}.json',
                {'code': code, 'name': name, 'future': future,
                 'version': version, 'updated_at': updated_at, 'days': days})

        block_raw = self._results.get('block')
        if not isinstance(block_raw, dict) or not isinstance(block_raw.get('days'), list):
            block_raw = self._read_block_cache()
        block_days = self._normalise_block_days(block_raw)
        if not block_days:
            self._warn('block', 'no block data available; exported empty series')
        self._write_and_register(
            manifest_files, 'block.json',
            {'version': version, 'updated_at': updated_at, 'days': block_days})

        margin_raw = self._results.get('margin')
        if not isinstance(margin_raw, dict) or not isinstance(margin_raw.get('days'), list):
            margin_raw = None
        margin_days = self._normalise_margin_days(margin_raw)
        if not margin_days:
            margin_days = self._read_margin_days_from_db()
        if not margin_days:
            self._warn('margin', 'no margin data available; exported empty series')
        self._write_and_register(
            manifest_files, 'margin.json',
            {'version': version, 'updated_at': updated_at, 'days': margin_days})

        self._warn_if_lagging(
            stage=stage, refresh=refresh, latest=latest, market_days=market_days,
            index_latest=index_latest, block_days=block_days, margin_days=margin_days)

        if export_details and detail_days > 0:
            target_dates = self._detail_target_dates(calendar, latest, market_days, detail_days)
            allow_fetch = bool(refresh and stage in ('auto', 'all', 'close'))
            detail_exports = self._collect_details(
                target_dates, allow_fetch=allow_fetch, max_fetch=max_detail_fetch)
            for date_str, payload in sorted(detail_exports.items()):
                info = self._write_and_register(
                    manifest_files, f'market_detail/{date_str}.json', payload)
                manifest_files[f'market_detail/{date_str}.json'] = info
                detail_dates.append(date_str)
            self._prune_detail_files(set(detail_exports))

        manifest_files = dict(sorted(manifest_files.items()))
        manifest = {
            'version': version,
            'updated_at': updated_at,
            'latest_trading_date': latest,
            'trade_calendar': calendar,
            'files': manifest_files,
            'detail_dates': sorted(detail_dates),
            'warnings': list(self.warnings),
        }
        manifest_path = self.out_dir / 'manifest.json'
        tmp = manifest_path.with_suffix('.json.tmp')
        tmp.write_bytes(_json_bytes(manifest))
        os.replace(tmp, manifest_path)
        return manifest

    # ------------------------------------------------------------------ 刷新调度
    def _warn(self, module: str, message: str) -> None:
        text = f'[{module}] {str(message).replace(chr(10), " ").strip()}'
        if len(text) > 400:
            text = text[:397] + '...'
        self.warnings.append(text)

    def _attempt(self, module: str, fn: Callable[[], Any],
                 keep: Optional[Callable[[Any], bool]] = None) -> Any:
        """执行单个模块刷新；异常只记录 warning，不向上抛出。"""
        try:
            result = fn()
            if keep is not None and not keep(result):
                self._warn(module, f'refresh returned unexpected result: {type(result).__name__}')
                return None
            return result
        except Exception as exc:  # noqa: BLE001 (容错是此处的业务要求)
            detail = f'{type(exc).__name__}: {exc}'
            self._warn(module, f'refresh failed, keep existing cache: {detail}')
            print(f'[export] WARN {module}: {detail}\n{traceback.format_exc(limit=4)}',
                  file=sys.stderr, flush=True)
            return None

    def _refresh_stage(self, stage: str, force: bool = False) -> None:
        srv = self.srv
        if stage in ('auto', 'all', 'close'):
            # 1) 成交总额先回填，get_market_daily 读取 market_volume 时即可带上最新值
            self._attempt(
                'volume', lambda: srv._market_volume_map(force=bool(force)),
                keep=lambda r: isinstance(r, dict))

            # 2) 大盘情绪（force=True 重查最新交易日，历史走缓存）
            res = self._attempt(
                'market', lambda: srv.get_market_daily(force=True),
                keep=lambda r: isinstance(r, dict) and isinstance(r.get('days'), list))
            if res is not None:
                self._results['market'] = res

            # 3) 90 个行业板块 OBV 强势统计：非强制时优先走 thsdk 当日增量补齐（约 2 秒），
            #    若存在多日缺口或补点失败，核心内部会自动回退到 akshare 全量重建。
            res = self._attempt(
                'block', lambda: srv.get_block_obv_daily(force=bool(force)),
                keep=lambda r: isinstance(r, dict) and isinstance(r.get('days'), list))
            if res is not None:
                self._results['block'] = res

            # 4) 三大指数：优先用批量快照补齐当日 1 天 K 线/后复权（除权股自动回退 thsdk），
            #    将原本 4700 次串行拉取压缩到数秒；全量阶段带基差，收盘首轮基差 17:00 补齐。
            self._refresh_indexes(
                refresh_basis=(stage in ('auto', 'all')),
                force=bool(force),
                basis_only=False)

        if stage == 'basis':
            # 17:00 仅补齐股指期货基差：复用已缓存的成分股 K 线与快照，不再重拉 2350 只股票
            self._refresh_indexes(refresh_basis=True, force=bool(force), basis_only=True)

        if stage in ('auto', 'all', 'margin'):
            res = self._attempt(
                'margin', lambda: srv.get_margin_daily(force=True),
                keep=lambda r: isinstance(r, dict) and isinstance(r.get('days'), list))
            if res is not None:
                self._results['margin'] = res

    @staticmethod
    def _ths_to_tx_symbol(ths_code: str) -> Optional[str]:
        s = str(ths_code or '').strip().upper()
        if len(s) < 6:
            return None
        digits = s[-6:]
        if not digits.isdigit():
            return None
        if s.startswith('USHA') or digits.startswith(('60', '68', '50', '51', '56', '58')):
            return 'sh' + digits
        if s.startswith('USZA') or digits.startswith(('00', '30', '15', '16')):
            return 'sz' + digits
        if s.startswith('USTM') or digits.startswith(('8', '4', '92')):
            return 'bj' + digits
        return None

    def _fetch_tx_quotes_batch(self, ths_codes: list[str]) -> dict[str, dict]:
        """用腾讯批量实时快照接口一次拉取多只股票当日 OHLC/昨收/成交量（~60 只/批，8 并发）。"""
        import concurrent.futures
        import requests

        sym_to_ths: dict[str, str] = {}
        for c in ths_codes:
            sym = self._ths_to_tx_symbol(c)
            if sym:
                sym_to_ths[sym] = c
        if not sym_to_ths:
            return {}

        syms = list(sym_to_ths.keys())
        chunks = [syms[i:i + 60] for i in range(0, len(syms), 60)]

        def _pull(chunk: list[str]) -> dict[str, dict]:
            out: dict[str, dict] = {}
            url = 'https://qt.gtimg.cn/q=' + ','.join(chunk)
            r = requests.get(
                url,
                headers={'User-Agent': 'Mozilla/5.0 (Windows NT 10.0; Win64; x64)'},
                timeout=15,
            )
            r.encoding = 'gbk'
            for line in r.text.splitlines():
                line = line.strip()
                if not line.startswith('v_') or '="' not in line:
                    continue
                head, rest = line.split('="', 1)
                sym = head[2:].strip()
                ths_c = sym_to_ths.get(sym)
                if not ths_c:
                    continue
                parts = rest.rstrip('";').split('~')
                if len(parts) < 35:
                    continue
                try:
                    close = float(parts[3])
                    pre_close = float(parts[4])
                    vol = float(parts[6])
                    high = float(parts[33])
                    low = float(parts[34])
                    dt_raw = str(parts[30]).strip()
                except (TypeError, ValueError):
                    continue
                if len(dt_raw) < 8 or not dt_raw[:8].isdigit():
                    continue
                date_str = f'{dt_raw[:4]}-{dt_raw[4:6]}-{dt_raw[6:8]}'
                if close > 0 and pre_close > 0 and high > 0 and low > 0 and vol > 0:
                    out[ths_c] = {
                        'date': date_str,
                        'close': close,
                        'pre_close': pre_close,
                        'high': high,
                        'low': low,
                    }
            return out

        merged: dict[str, dict] = {}
        with concurrent.futures.ThreadPoolExecutor(max_workers=8) as ex:
            for part in ex.map(_pull, chunks):
                merged.update(part)
        return merged

    def _fast_patch_today_klines(self) -> None:
        """当日收盘增量加速：对停留在 T-1 的成分股用腾讯批量快照补齐今日 1 天 K 线与后复权。

        除权除息校验：对比今日快照昨收 pre_close 与缓存 T-1 收盘价；若存在差异（当日除权除息）
        或缺少后复权基准，跳过快照补点，交由下方少量个股精准走 thsdk 重拉，确保 0 误差。
        """
        srv = self.srv
        if not all(hasattr(srv, fn) for fn in (
            '_latest_trading_date', '_prev_trading_date', 'load_cons',
            '_load_raw_cache', 'load_adj_map', '_bulk_merge_cache', '_bulk_save_adj',
        )):
            return
        now = self._now_fn().astimezone(TZ)
        today = now.strftime('%Y-%m-%d')
        latest = str(srv._latest_trading_date())[:10]
        if latest != today or (now.hour * 60 + now.minute) < 15 * 60 + 10:
            return
        prev_td = str(srv._prev_trading_date(latest))[:10]

        all_cons: dict[str, str] = {}
        for code, _name, _future in INDEXES:
            for c, n in srv.load_cons(code):
                all_cons[c] = n

        raw = srv._load_raw_cache()
        adj_map = srv.load_adj_map(list(all_cons.keys()))
        need_patch: list[str] = []
        for c in all_cons:
            rows = raw.get(c)
            if rows and rows[-1].get('时间') == prev_td:
                need_patch.append(c)

        if need_patch:
            t0 = time.monotonic()
            quotes = self._fetch_tx_quotes_batch(need_patch)
            kline_items = []
            adj_items = []
            ex_div_skipped = 0
            for c in need_patch:
                q = quotes.get(c)
                if not q or q['date'] != today:
                    continue
                old_rows = raw.get(c)
                if not old_rows:
                    continue
                try:
                    old_close = float(old_rows[-1]['收盘价'])
                except (TypeError, ValueError, KeyError):
                    continue
                old_adj = (adj_map.get(c) or {}).get(prev_td)
                # 除权除息判定：昨日收盘与今日交易所除权昨收不一致，不走快照估算，回退 thsdk
                tol = max(0.015, old_close * 0.0005)
                if old_adj is None or old_adj <= 0 or abs(q['pre_close'] - old_close) > tol:
                    ex_div_skipped += 1
                    continue
                kline_items.append((
                    c,
                    all_cons[c],
                    [{'时间': today, '收盘价': q['close'], '最高价': q['high'], '最低价': q['low']}],
                ))
                new_adj = round(float(old_adj) * (q['close'] / q['pre_close']), 4)
                adj_items.append((c, [(today, new_adj)]))

            if kline_items:
                srv._bulk_merge_cache(kline_items)
            if adj_items:
                srv._bulk_save_adj(adj_items)
            print(
                f'[export] fast_patch {today}: patched={len(kline_items)}/{len(need_patch)} '
                f'ex_div_fallback={ex_div_skipped} cost={time.monotonic() - t0:.2f}s',
                flush=True,
            )

        # 对极少数未补齐的活跃股（当日除权除息、短期复牌或缓存落后多日）走 thsdk 精准补拉，
        # 跳过长期停牌/退市股（落后 >= STALE_SKIP_TRADE_DAYS）避免 30s 超时空等。
        if not (hasattr(srv, 'pull_chunk') and hasattr(srv, 'pull_adj_chunk')):
            return
        raw_after = srv._load_raw_cache()
        stale_limit = getattr(srv, 'STALE_SKIP_TRADE_DAYS', 20)
        cal_days = srv._market_trade_dates() if hasattr(srv, '_market_trade_dates') else []
        import bisect
        remaining: list[tuple[str, str]] = []
        for c, n in all_cons.items():
            rows = raw_after.get(c)
            if rows and rows[-1].get('时间', '') >= latest:
                continue
            if rows and cal_days:
                gap = len(cal_days) - bisect.bisect_right(cal_days, rows[-1]['时间'])
                if gap >= stale_limit:
                    continue
            remaining.append((c, n))

        if remaining:
            t1 = time.monotonic()
            print(f'[export] thsdk fallback pull remaining={len(remaining)} codes', flush=True)
            for i in range(0, len(remaining), 200):
                chunk = remaining[i:i + 200]
                res = srv.pull_chunk(chunk)
                if res:
                    srv._bulk_merge_cache([(c, all_cons[c], r) for c, r in res.items()])
                    adj_res = srv.pull_adj_chunk([(c, all_cons[c]) for c in res])
                    if adj_res:
                        srv._bulk_save_adj(list(adj_res.items()))
            print(f'[export] thsdk fallback done cost={time.monotonic() - t1:.2f}s', flush=True)

    def _refresh_indexes(self, refresh_basis: bool, force: bool = False,
                         basis_only: bool = False) -> None:
        if basis_only:
            has_parallel = hasattr(self.srv, 'refresh_all_basis')
            if has_parallel:
                self._attempt('basis', lambda: self.srv.refresh_all_basis(min_interval=0))
            for code, _name, _future in INDEXES:
                res = self._attempt(
                    f'index {code}',
                    lambda c=code, rb=(not has_parallel): self.srv.compute(
                        c, force=False, refresh_basis=rb),
                    keep=lambda r: isinstance(r, dict) and isinstance(r.get('days'), list))
                if res is not None:
                    self._results[f'index:{code}'] = res
            return

        if not force:
            self._attempt('index_fast_patch', self._fast_patch_today_klines)

        for code, _name, _future in INDEXES:
            res = self._attempt(
                f'index {code}',
                lambda c=code, rb=refresh_basis, f=force: self.srv.compute(
                    c, force=f, refresh_basis=rb),
                keep=lambda r: isinstance(r, dict) and isinstance(r.get('days'), list))
            if res is not None:
                self._results[f'index:{code}'] = res

    # ------------------------------------------------------------------ 交易日历
    def _read_calendar_from_db(self) -> list[str]:
        try:
            if not self.db_path.exists():
                return []
            con = sqlite3.connect(str(self.db_path))
            try:
                row = con.execute(
                    "SELECT value FROM meta WHERE key='trade_calendar_days'").fetchone()
            finally:
                con.close()
            if not row or not row[0]:
                return []
            data = json.loads(row[0])
            if not isinstance(data, list):
                return []
            return sorted({str(d)[:10] for d in data if str(d)[:4].isdigit()})
        except Exception as exc:  # noqa: BLE001
            self._warn('calendar', f'read trade calendar cache failed: {type(exc).__name__}: {exc}')
            return []

    def _collect_trade_calendar(self, refresh: bool) -> list[str]:
        raw: Any = None
        cal_fn = getattr(self.srv, '_calendar', None)
        if refresh and callable(cal_fn):
            try:
                raw = cal_fn()
            except Exception as exc:  # noqa: BLE001
                self._warn('calendar', f'fetch trade calendar failed: {type(exc).__name__}: {exc}')
        if not raw:
            raw = self._read_calendar_from_db()
        if not raw:
            self._warn('calendar', 'trade calendar unavailable; exported empty calendar')
            return []
        days = sorted({str(d)[:10] for d in raw
                       if isinstance(d, (str, bytes)) and str(d)[:4].isdigit()
                       and str(d)[:10] >= TARGET_FROM})
        return days

    def _collect_latest_trading_date(self, calendar: list[str], now: datetime,
                                     refresh: bool = True) -> str:
        if refresh:
            try:
                latest = str(self.srv._latest_trading_date())[:10]
                datetime.strptime(latest, '%Y-%m-%d')
                return latest
            except Exception as exc:  # noqa: BLE001
                self._warn('calendar', f'latest trading date fallback: {type(exc).__name__}: {exc}')
        today = now.strftime('%Y-%m-%d')
        past = [d for d in calendar if d <= today]
        if past:
            return past[-1]
        return today

    def _warn_if_lagging(self, stage: str, refresh: bool, latest: str,
                         market_days: list[dict], index_latest: dict[str, str],
                         block_days: list[dict], margin_days: list[dict]) -> None:
        """底层接口常把联网失败吞掉并返回旧缓存：用数据末日与最近完整交易日比对补记 warning。"""
        if not refresh:
            return

        def lag(module: str, actual: str) -> None:
            if actual < latest:
                self._warn(module, f'latest data date {actual or "none"} lags latest trading date '
                                   f'{latest}; possible upstream/network delay, exported cached data')

        if stage in ('auto', 'all', 'close'):
            lag('market', market_days[-1]['date'] if market_days else '')
            for code, _name, _future in INDEXES:
                lag(f'index {code}', index_latest.get(code, ''))
            lag('block', block_days[-1]['date'] if block_days else '')
        if stage in ('auto', 'all', 'margin'):
            lag('margin', margin_days[-1]['date'] if margin_days else '')

    # ------------------------------------------------------------------ 收集/规范化
    def _normalise_market_days(self, raw: Any) -> list[dict]:
        out = []
        if not isinstance(raw, dict):
            return out
        for item in raw.get('days') or []:
            if not isinstance(item, dict):
                continue
            date = str(item.get('date') or '')[:10]
            if len(date) != 10 or date < TARGET_FROM:
                continue
            amount = item.get('amount')
            if amount is None:
                amount = item.get('vol')
            out.append({
                'date': date,
                'amount': _clean_float(amount),
                'red': _clean_int(item.get('red')),
                'green': _clean_int(item.get('green')),
                'zt': _clean_int(item.get('zt')),
                'yizi': _clean_int(item.get('yizi')),
                'fzt': _clean_int(item.get('fzt')),
                'dt': _clean_int(item.get('dt')),
                'zhaban': _clean_int(item.get('zhaban')),
                'lb': _clean_int(item.get('lb')),
                'lb2': _clean_int(item.get('lb2')),
                'lb3': _clean_int(item.get('lb3')),
                'lb3p': _clean_int(item.get('lb3p')),
                'high_lb': _clean_int(item.get('high_lb')),
            })
        out.sort(key=lambda d: d['date'])
        return out

    def _read_market_days_from_db(self) -> list[dict]:
        if not self.db_path.exists():
            return []
        con = None
        try:
            con = sqlite3.connect(str(self.db_path))
            con.execute('PRAGMA busy_timeout=5000')
            rows = con.execute(
                "SELECT date, red, green, zt, yizi, fzt, dt, zhaban, lb, lb2, lb3, lb3p, high_lb "
                "FROM market_daily WHERE valid=1 AND date>=? ORDER BY date", (TARGET_FROM,)).fetchall()
            try:
                vols = {r[0]: r[1] for r in con.execute("SELECT date, vol FROM market_volume")}
            except sqlite3.Error:
                vols = {}
        except sqlite3.Error as exc:
            self._warn('market', f'read SQLite cache failed: {exc}')
            return []
        finally:
            if con is not None:
                con.close()
        out = []
        for r in rows:
            out.append({
                'date': r[0], 'amount': _clean_float(vols.get(r[0])),
                'red': int(r[1] or 0), 'green': int(r[2] or 0), 'zt': int(r[3] or 0),
                'yizi': int(r[4] or 0), 'fzt': int(r[5] or 0), 'dt': int(r[6] or 0),
                'zhaban': int(r[7] or 0), 'lb': int(r[8] or 0), 'lb2': int(r[9] or 0),
                'lb3': int(r[10] or 0), 'lb3p': int(r[11] or 0), 'high_lb': int(r[12] or 0),
            })
        return out

    def _read_index_snapshot(self, code: str, name: str) -> dict:
        """db_cal / idx_compute_cache 中的旧计算快照（不联网兜底）。"""
        if not self.db_path.exists():
            return {'days': []}
        con = None
        try:
            con = sqlite3.connect(str(self.db_path))
            con.execute('PRAGMA busy_timeout=5000')
            row = con.execute(
                "SELECT data FROM idx_compute_cache WHERE code=?", (str(code),)).fetchone()
        except sqlite3.Error:
            row = None
        finally:
            if con is not None:
                con.close()
        if not row or not row[0]:
            return {'days': []}
        try:
            data = json.loads(row[0])
            if isinstance(data, dict) and isinstance(data.get('days'), list):
                return data
        except Exception as exc:  # noqa: BLE001
            self._warn(f'index {code}', f'cached snapshot parse failed: {type(exc).__name__}: {exc}')
        return {'days': []}

    def _normalise_index_days(self, raw: Any) -> list[dict]:
        out = []
        if not isinstance(raw, dict):
            return out
        for item in raw.get('days') or []:
            if not isinstance(item, dict):
                continue
            date = str(item.get('date') or '')[:10]
            if len(date) != 10 or date < TARGET_FROM:
                continue
            high = [s for s in (_stock_ref(x) for x in (item.get('high') or [])) if s]
            low = [s for s in (_stock_ref(x) for x in (item.get('low') or [])) if s]
            out.append({
                'date': date,
                'high_count': len(high),
                'low_count': len(low),
                'basis': _clean_float(item.get('basis')),
                'high': high,
                'low': low,
            })
        out.sort(key=lambda d: d['date'])
        return out

    def _read_block_cache(self) -> dict:
        """读取 SQLite 中 block_kline 的旧缓存（不联网兜底）。"""
        fn = getattr(self.srv, '_cached_block_stats', None)
        if callable(fn):
            try:
                data = fn()
                if isinstance(data, dict):
                    return data
            except Exception as exc:  # noqa: BLE001
                self._warn('block', f'read cached block stats failed: {type(exc).__name__}: {exc}')
        return {'days': []}

    def _normalise_block_days(self, raw: Any) -> list[dict]:
        out = []
        if not isinstance(raw, dict):
            return out
        for item in raw.get('days') or []:
            if not isinstance(item, dict):
                continue
            date = str(item.get('date') or '')[:10]
            if len(date) != 10 or date < TARGET_FROM:
                continue
            strong_names = [str(n) for n in (item.get('obv_strong_names') or []) if str(n).strip()]
            above_names = [str(n) for n in (item.get('obv_above60_names') or []) if str(n).strip()]
            out.append({
                'date': date,
                'obv_strong': _clean_int(item.get('obv_strong')),
                'obv_strong_above60': _clean_int(item.get('obv_strong_above60')),
                'obv_strong_names': strong_names,
                'obv_above60_names': above_names,
            })
        out.sort(key=lambda d: d['date'])
        return out

    def _read_margin_days_from_db(self) -> list[dict]:
        if not self.db_path.exists():
            return []
        con = None
        try:
            con = sqlite3.connect(str(self.db_path))
            con.execute('PRAGMA busy_timeout=5000')
            rows = con.execute(
                "SELECT date, sh, sz, bj, total FROM margin_daily WHERE date>=? "
                "ORDER BY date", (TARGET_FROM,)).fetchall()
        except sqlite3.Error as exc:
            self._warn('margin', f'read SQLite cache failed: {exc}')
            return []
        finally:
            if con is not None:
                con.close()
        raw = [{'date': r[0], 'sh': r[1], 'sz': r[2], 'bj': r[3], 'total': r[4]}
               for r in rows if r[0]]
        return self._normalise_margin_days({'days': raw})

    def _normalise_margin_days(self, raw: Any) -> list[dict]:
        """按交易日升序重算合计与较前一日：三市缺任一市时合计/增减为 None。"""
        if not isinstance(raw, dict):
            return []
        rows = []
        for item in raw.get('days') or []:
            if not isinstance(item, dict):
                continue
            date = str(item.get('date') or '')[:10]
            if len(date) != 10 or date < TARGET_FROM:
                continue
            sh, sz, bj = (_clean_float(item.get(k)) for k in ('sh', 'sz', 'bj'))
            if sh is None and sz is None and bj is None:
                continue
            rows.append({'date': date, 'sh': sh, 'sz': sz, 'bj': bj})
        rows.sort(key=lambda d: d['date'])
        out = []
        prev_total: Optional[float] = None
        for row in rows:
            vals = (row['sh'], row['sz'], row['bj'])
            total = round(sum(vals), 4) if all(v is not None for v in vals) else None
            chg = round(total - prev_total, 4) if (total is not None and prev_total is not None) else None
            if total is not None:
                prev_total = total
            out.append({'date': row['date'], 'sh': row['sh'], 'sz': row['sz'], 'bj': row['bj'],
                        'total': total, 'chg': chg})
        return out

    # ------------------------------------------------------------------ 个股明细
    def _detail_target_dates(self, calendar: list[str], latest: str,
                             market_days: list[dict], detail_days: int) -> list[str]:
        if not calendar:
            calendar = [d['date'] for d in market_days]
        dates = [d for d in calendar if TARGET_FROM <= d <= latest]
        return dates[-detail_days:] if detail_days > 0 else []

    def _read_detail_from_db(self, date_str: str) -> Optional[dict]:
        if not self.db_path.exists():
            return None
        con = None
        try:
            con = sqlite3.connect(str(self.db_path))
            con.execute('PRAGMA busy_timeout=5000')
            rows = con.execute(
                "SELECT kind, code, name, lb_days, xtype, valid FROM market_detail WHERE date=?",
                (date_str,)).fetchall()
        except sqlite3.Error:
            return None
        finally:
            if con is not None:
                con.close()
        if not rows:
            return None
        return self._build_detail_payload(date_str, rows)

    @staticmethod
    def _build_detail_payload(date_str: str, rows: Iterable[tuple]) -> Optional[dict]:
        rows = list(rows)
        if any(r[0] == 'skip' for r in rows):
            return None
        out = {'date': date_str, 'zt': [], 'dt': [], 'zb': []}
        for kind, code, name, lb, xtype, valid in rows:
            if not valid or kind not in ('zt', 'dt', 'zb'):
                continue
            item = {'code': str(code or ''), 'name': str(name or '')}
            if kind == 'zt':
                item['lb_days'] = _clean_int(lb)
                item['xtype'] = str(xtype or '')
            out[kind].append(item)
        if not (out['zt'] or out['dt'] or out['zb']):
            return None
        return out

    @staticmethod
    def _normalise_detail(raw: Any, date_str: str) -> Optional[dict]:
        if not isinstance(raw, dict) or raw.get('skip'):
            return None

        def refs(key: str) -> list[dict]:
            return [s for s in (_stock_ref(x) for x in (raw.get(key) or [])) if s]

        zt = []
        for item in raw.get('zt') or []:
            ref = _stock_ref(item)
            if not ref:
                continue
            ref['lb_days'] = _clean_int(item.get('lb_days'))
            ref['xtype'] = str(item.get('xtype') or '')
            zt.append(ref)
        out = {'date': date_str, 'zt': zt, 'dt': refs('dt'), 'zb': refs('zb')}
        if not (out['zt'] or out['dt'] or out['zb']):
            return None
        return out

    def _collect_details(self, dates: list[str], allow_fetch: bool,
                         max_fetch: int) -> dict[str, dict]:
        exports: dict[str, dict] = {}
        fetched = 0
        skipped_budget = 0
        for date_str in dates:
            payload = self._read_detail_from_db(date_str)
            if payload is not None:
                exports[date_str] = payload
                continue
            prev = self._load_existing_detail(date_str)
            if not allow_fetch:
                if prev is not None:
                    exports[date_str] = prev
                continue
            if fetched >= max_fetch:
                skipped_budget += 1
                if prev is not None:
                    exports[date_str] = prev
                continue
            fetched += 1
            fn = getattr(self.srv, 'get_market_day_detail', None)
            if not callable(fn):
                if prev is not None:
                    exports[date_str] = prev
                else:
                    self._warn('detail ' + date_str, 'detail missing (not cached / fetch failed)')
                continue
            try:
                raw = fn(date_str, force=False)
            except Exception as exc:  # noqa: BLE001
                self._warn('detail ' + date_str,
                           f'fetch failed, keep existing cache: {type(exc).__name__}: {exc}')
                if prev is not None:
                    exports[date_str] = prev
                continue
            payload = self._normalise_detail(raw, date_str)
            if payload is not None:
                exports[date_str] = payload
            elif prev is not None:
                # 查询失败（None）或确认无个股（skip）：保留旧文件兜底
                exports[date_str] = prev
                self._warn('detail ' + date_str,
                           'detail unavailable, reused previous public file')
            else:
                # 未取到且无旧文件：跳过该日，由 warnings 记录（不阻塞其它模块）
                self._warn('detail ' + date_str, 'detail missing (not cached / fetch failed)')
        if skipped_budget:
            self._warn('detail', f'{skipped_budget} trading days skipped by max_detail_fetch={max_fetch}')
        return exports

    def _load_existing_detail(self, date_str: str) -> Optional[dict]:
        path = self.out_dir / 'market_detail' / f'{date_str}.json'
        if not path.is_file():
            return None
        try:
            raw = json.loads(path.read_text(encoding='utf-8'))
            return self._normalise_detail(raw, date_str)
        except Exception:  # noqa: BLE001
            return None

    def _prune_detail_files(self, keep_dates: set[str]) -> None:
        folder = self.out_dir / 'market_detail'
        if not folder.is_dir():
            return
        for path in folder.glob('*.json'):
            if path.stem not in keep_dates:
                try:
                    path.unlink()
                except OSError:
                    pass

    # ------------------------------------------------------------------ 写文件
    def _write_and_register(self, registry: dict, rel_path: str, payload: Any) -> dict:
        data = _json_bytes(payload)
        target = self.out_dir / rel_path
        target.parent.mkdir(parents=True, exist_ok=True)
        tmp = target.with_name(target.name + '.tmp')
        tmp.write_bytes(data)
        os.replace(tmp, target)
        info = {'bytes': len(data), 'sha256': _sha256(data)}
        registry[rel_path] = info
        return info


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        description='复盘 v1.6.4 云端静态 JSON 导出器（复用 server/core 计算核心）')
    parser.add_argument('--stage', choices=STAGES, default='all',
                        help='刷新阶段：all=全部(默认)，close=收盘首轮，basis=补基差，'
                             'margin=补两融；auto 等同 all')
    parser.add_argument('--out', default=str(ROOT / 'public_data'),
                        help='输出目录（默认 ./public_data）')
    parser.add_argument('--db', default=None,
                        help='SQLite 缓存路径（默认使用 server.DB）')
    parser.add_argument('--no-refresh', action='store_true',
                        help='不联网刷新，仅导出 klines_idx.db 中已有缓存')
    parser.add_argument('--force', action='store_true',
                        help='强制重拉最新成交总额缓存（与全量刷新阶段配合）')
    parser.add_argument('--detail-days', type=int, default=DETAIL_DAYS,
                        help=f'导出个股明细的最近交易日数量（默认 {DETAIL_DAYS}）')
    parser.add_argument('--max-detail-fetch', type=int, default=DETAIL_DAYS,
                        help='单次运行最多联网补拉的明细交易日数（默认 60）')
    parser.add_argument('--skip-details', action='store_true',
                        help='不导出 market_detail（其余文件照常导出）')
    return parser


def main(argv: Optional[list[str]] = None) -> int:
    args = build_parser().parse_args(argv)
    t0 = time.time()
    srv = load_server()
    if args.db:
        srv.DB = args.db
    exporter = StaticDataExporter(srv=srv, out_dir=args.out, db_path=args.db)
    manifest = exporter.run(
        stage=args.stage,
        refresh=not args.no_refresh,
        force=args.force,
        detail_days=args.detail_days,
        max_detail_fetch=(0 if args.no_refresh else args.max_detail_fetch),
        export_details=not args.skip_details,
    )
    total_bytes = sum(v['bytes'] for v in manifest['files'].values())
    print(f"[export] {manifest['version']} latest={manifest['latest_trading_date']} "
          f"files={len(manifest['files'])} details={len(manifest['detail_dates'])} "
          f"bytes={total_bytes} warnings={len(manifest['warnings'])} "
          f"out={Path(args.out).resolve()} cost={time.time() - t0:.1f}s", flush=True)
    for warning in manifest['warnings'][:30]:
        print(f'[export] WARNING {warning}', flush=True)
    return 0


if __name__ == '__main__':
    raise SystemExit(main())
