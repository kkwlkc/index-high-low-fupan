# -*- coding: utf-8 -*-
"""export_static_data.py 离线回归测试（不联网、不读取真实 klings_idx.db）。"""
import hashlib
import json
import os
import sqlite3
import sys
import tempfile
import unittest
from datetime import datetime
from pathlib import Path
from zoneinfo import ZoneInfo

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

import export_static_data as ex  # noqa: E402

TZ = ZoneInfo('Asia/Shanghai')
CAL = ['2026-12-07', '2026-12-08', '2026-12-09', '2026-12-10', '2026-12-11',
       '2026-12-14', '2026-12-15']


def make_db(path: Path, with_cache: bool = False) -> None:
    con = sqlite3.connect(str(path))
    for table in ('market_daily', 'market_volume', 'market_detail', 'margin_daily',
                  'idx_compute_cache', 'meta'):
        con.execute(f'DROP TABLE IF EXISTS {table}')
    con.execute("CREATE TABLE market_daily(date TEXT PRIMARY KEY, valid INTEGER, red INTEGER, "
                "green INTEGER, zt INTEGER, yizi INTEGER, fzt INTEGER, dt INTEGER, zhaban INTEGER, "
                "lb INTEGER, lb2 INTEGER, lb3 INTEGER, lb3p INTEGER, high_lb INTEGER, ts REAL)")
    con.execute("CREATE TABLE market_volume(date TEXT PRIMARY KEY, vol REAL, ts REAL)")
    con.execute("CREATE TABLE market_detail(date TEXT, kind TEXT, code TEXT, name TEXT, "
                "lb_days INTEGER, xtype TEXT, valid INTEGER, ts REAL, "
                "PRIMARY KEY(date, kind, code))")
    con.execute("CREATE TABLE margin_daily(date TEXT PRIMARY KEY, sh REAL, sz REAL, bj REAL, "
                "total REAL, ts REAL)")
    con.execute("CREATE TABLE idx_compute_cache(code TEXT PRIMARY KEY, latest_date TEXT, "
                "fingerprint TEXT, data TEXT, ts REAL)")
    con.execute("CREATE TABLE meta(key TEXT PRIMARY KEY, value TEXT)")
    con.execute("INSERT INTO meta(key,value) VALUES('trade_calendar_days',?)",
                (json.dumps(CAL),))
    if with_cache:
        for i, d in enumerate(CAL[:5]):
            con.execute("INSERT INTO market_daily VALUES(?,1,?,?,?,?,?,?,?,?,?,?,?,?,0)",
                        (d, 3100 + i, 1800, 50, 5, 45, 8, 12, 20, 6, 3, 2, 7))
        con.execute("INSERT INTO market_volume VALUES('2026-12-11', 1.2345, 0)")
        con.execute("INSERT INTO margin_daily VALUES('2026-12-11', 10000.0, 9000.0, 500.0, 19500.0, 0)")
        snap = {'days': [
            {'date': '2026-12-11', 'basis': 12.34,
             'high': [{'code': '600000', 'name': '浦发银行'}], 'low': []},
        ]}
        con.execute("INSERT INTO idx_compute_cache VALUES('000016','2026-12-11','fp',?,0)",
                    (json.dumps(snap, ensure_ascii=False),))
        con.execute("INSERT INTO idx_compute_cache VALUES('000300','2026-12-11','fp',?,0)",
                    (json.dumps(snap, ensure_ascii=False),))
        con.execute("INSERT INTO idx_compute_cache VALUES('932000','2026-12-11','fp',?,0)",
                    (json.dumps(snap, ensure_ascii=False),))
        con.execute("INSERT INTO market_detail VALUES('2026-12-11','zt','000001','平安银行',2,'放量',1,0)")
        con.execute("INSERT INTO market_detail VALUES('2026-12-11','dt','000002','万科A',0,'',1,0)")
    con.commit()
    con.close()


class FakeSrv:
    APP_VERSION = 'v1.6.4-test'
    DB = ''

    def __init__(self, fail=(), detail_none=()):
        self.fail = set(fail)
        self.detail_none = set(detail_none)
        self.calls = []

    def _maybe_fail(self, name):
        if name in self.fail:
            raise RuntimeError(f'{name} boom')

    def init_db(self):
        self.calls.append('init_db')

    def _calendar(self):
        self.calls.append('_calendar')
        self._maybe_fail('_calendar')
        return list(CAL)

    def _latest_trading_date(self):
        self.calls.append('_latest_trading_date')
        self._maybe_fail('_latest_trading_date')
        return '2026-12-11'

    def _market_volume_map(self, force=False):
        self.calls.append(('volume', force))
        self._maybe_fail('volume')
        return {'2026-12-10': 1.1, '2026-12-11': 1.23}

    def get_market_daily(self, force=False, progress_cb=None):
        self.calls.append(('market', force))
        self._maybe_fail('market')
        return {'days': [
            {'date': '2026-12-10', 'red': 2800, 'green': 2100, 'zt': 40, 'yizi': 4, 'fzt': 36,
             'dt': 5, 'zhaban': 9, 'lb': 15, 'lb2': 5, 'lb3': 2, 'lb3p': 1, 'high_lb': 6, 'vol': 1.1},
            {'date': '2026-12-11', 'red': 3500, 'green': 1500, 'zt': 60, 'yizi': 6, 'fzt': 54,
             'dt': 3, 'zhaban': 10, 'lb': 18, 'lb2': 7, 'lb3': 3, 'lb3p': 2, 'high_lb': 7, 'vol': 1.23},
        ]}

    def compute(self, idx_code, progress_cb=None, force=False, on_latest=None, refresh_basis=False):
        self.calls.append(('compute', idx_code, force, refresh_basis))
        self._maybe_fail(f'compute:{idx_code}')
        return {'days': [
            {'date': '2026-12-11', 'basis': 1.5 if idx_code == '932000' else None,
             'high': [{'code': '600000', 'name': '浦发银行'}, {'code': '000001', 'name': '平安银行'}],
             'low': [{'code': '000002', 'name': '万科A'}]},
        ]}

    def get_block_obv_daily(self, force=False):
        self.calls.append(('block', force))
        self._maybe_fail('block')
        return {'days': [
            {'date': '2026-12-11', 'obv_strong': 12, 'obv_strong_above60': 4,
             'obv_strong_names': ['半导体', '软件服务'], 'obv_above60_names': ['煤炭']},
        ]}

    def _cached_block_stats(self):
        return {'days': []}

    def get_margin_daily(self, force=False, progress_cb=None):
        self.calls.append(('margin', force))
        self._maybe_fail('margin')
        return {'days': [
            {'date': '2026-12-10', 'sh': 10000.0, 'sz': 9000.0, 'bj': 500.0, 'total': 19500.0, 'chg': None},
            {'date': '2026-12-11', 'sh': 10010.5, 'sz': 9010.5, 'bj': None, 'total': 99999.0, 'chg': 99.0},
            {'date': '2026-12-14', 'sh': 10020.0, 'sz': 9020.0, 'bj': 510.0, 'total': 19550.0, 'chg': None},
        ]}

    def get_market_day_detail(self, date_str, force=False):
        self.calls.append(('detail', date_str, force))
        self._maybe_fail('detail')
        if date_str in self.detail_none:
            return None
        if date_str == '2026-12-11':
            return {'date': date_str,
                    'zt': [{'code': '000001', 'name': '平安银行', 'lb_days': 2, 'xtype': '放量'}],
                    'dt': [{'code': '000002', 'name': '万科A'}],
                    'zb': [{'code': '000003', 'name': '国华网安'}]}
        return {'date': date_str,
                'zt': [{'code': '600000', 'name': '浦发银行', 'lb_days': 1, 'xtype': '首板'}],
                'dt': [], 'zb': []}


class ExportStaticDataTest(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.tmp_path = Path(self.tmp.name)
        self.db = self.tmp_path / 'klines_idx.db'
        make_db(self.db)
        self.out = self.tmp_path / 'public_data'
        self.now = lambda: datetime(2026, 12, 11, 15, 35, 0, tzinfo=TZ)

    def tearDown(self):
        self.tmp.cleanup()

    def _run(self, srv=None, **kwargs):
        srv = srv or FakeSrv()
        srv.DB = str(self.db)
        exporter = ex.StaticDataExporter(srv=srv, out_dir=self.out, db_path=self.db, now_fn=self.now)
        return exporter.run(**kwargs)

    def test_full_export_structure_hashes_and_compact_utf8(self):
        srv = FakeSrv()
        manifest = self._run(srv=srv, stage='all')
        self.assertEqual(manifest['version'], 'v1.6.4-test')
        self.assertEqual(manifest['updated_at'], '2026-12-11 15:35:00')
        self.assertEqual(manifest['latest_trading_date'], '2026-12-11')
        self.assertEqual(manifest['trade_calendar'], CAL)
        self.assertEqual(manifest['warnings'], [])
        self.assertEqual(srv.calls[0], 'init_db')  # 必须先建表/迁移再刷新
        self.assertNotIn('manifest.json', manifest['files'])
        for rel, info in manifest['files'].items():
            raw = (self.out / rel).read_bytes()
            self.assertFalse(raw.startswith(b'\xef\xbb\xbf'), rel)
            self.assertEqual(info['bytes'], len(raw), rel)
            self.assertEqual(info['sha256'], hashlib.sha256(raw).hexdigest(), rel)
            raw.decode('utf-8')
            self.assertNotIn(b': ', raw, f'{rel} should be compact JSON')

        market = json.loads((self.out / 'market.json').read_text('utf-8'))
        day = market['days'][-1]
        self.assertEqual(day['date'], '2026-12-11')
        self.assertEqual(day['amount'], 1.23)
        for key in ('red', 'green', 'zt', 'yizi', 'fzt', 'dt', 'zhaban',
                    'lb', 'lb2', 'lb3', 'lb3p', 'high_lb'):
            self.assertIn(key, day)

        idx = json.loads((self.out / 'index_932000.json').read_text('utf-8'))
        self.assertEqual(idx['code'], '932000')
        self.assertEqual(idx['future'], 'IM')
        self.assertEqual(idx['days'][0]['high_count'], 2)
        self.assertEqual(idx['days'][0]['low_count'], 1)
        self.assertEqual(idx['days'][0]['basis'], 1.5)

        block = json.loads((self.out / 'block.json').read_text('utf-8'))
        self.assertEqual(block['days'][0]['obv_strong_names'], ['半导体', '软件服务'])

        margin = json.loads((self.out / 'margin.json').read_text('utf-8'))
        self.assertEqual(margin['days'][0]['total'], 19500.0)
        # 缺京市：合计强制为 None，chg 也 None；下一日齐全时只与上一个齐全日比较
        self.assertIsNone(margin['days'][1]['total'])
        self.assertIsNone(margin['days'][1]['chg'])
        self.assertEqual(margin['days'][2]['total'], 19550.0)
        self.assertEqual(margin['days'][2]['chg'], 50.0)

        self.assertEqual(manifest['detail_dates'], CAL[:5])
        detail = json.loads((self.out / 'market_detail/2026-12-11.json').read_text('utf-8'))
        self.assertEqual(detail['zt'][0]['xtype'], '放量')
        self.assertEqual(detail['zb'][0]['code'], '000003')

        # 全量阶段三大指数各刷新一次且带基差
        compute_calls = [c for c in srv.calls if isinstance(c, tuple) and c[0] == 'compute']
        self.assertEqual(len(compute_calls), 3)
        self.assertTrue(all(c[3] is True for c in compute_calls))

    def test_module_failure_keeps_existing_cache_and_publishes_others(self):
        make_db(self.db, with_cache=True)
        srv = FakeSrv(fail={'market', 'compute:000016', 'block', 'detail'})
        manifest = self._run(srv=srv, stage='close')
        warns = '\n'.join(manifest['warnings'])
        self.assertIn('[market]', warns)
        self.assertIn('[index 000016]', warns)
        self.assertIn('[block]', warns)

        # 大盘从 SQLite 旧缓存导出，其它正常模块仍然更新
        market = json.loads((self.out / 'market.json').read_text('utf-8'))
        self.assertEqual(len(market['days']), 5)
        self.assertEqual(market['days'][-1]['date'], '2026-12-11')
        self.assertEqual(market['days'][-1]['amount'], 1.2345)
        # 000016 回退旧快照，000300 使用新结果
        idx16 = json.loads((self.out / 'index_000016.json').read_text('utf-8'))
        self.assertEqual(idx16['days'][0]['basis'], 12.34)
        self.assertEqual(idx16['days'][0]['high_count'], 1)
        idx300 = json.loads((self.out / 'index_000300.json').read_text('utf-8'))
        self.assertEqual(idx300['days'][0]['basis'], None)
        self.assertEqual(idx300['days'][0]['high_count'], 2)
        # 明细联网失败时保留 SQLite 旧明细
        detail = json.loads((self.out / 'market_detail/2026-12-11.json').read_text('utf-8'))
        self.assertEqual(detail['zt'][0]['name'], '平安银行')
        # 两融：close 阶段不刷新，但导出旧的缓存
        margin = json.loads((self.out / 'margin.json').read_text('utf-8'))
        self.assertEqual(margin['days'][0]['total'], 19500.0)
        self.assertTrue((self.out / 'manifest.json').is_file())

    def test_close_stage_skips_margin_refresh_and_basis_stage_only_refreshes_index(self):
        srv = FakeSrv()
        self._run(srv=srv, stage='close')
        self.assertFalse(any(isinstance(c, tuple) and c[0] == 'margin' for c in srv.calls))
        compute_calls = [c for c in srv.calls if isinstance(c, tuple) and c[0] == 'compute']
        self.assertTrue(all(c[3] is False for c in compute_calls))

        srv2 = FakeSrv()
        self._run(srv=srv2, stage='basis')
        self.assertFalse(any(isinstance(c, tuple) and c[0] == 'market' for c in srv2.calls))
        self.assertFalse(any(isinstance(c, tuple) and c[0] == 'margin' for c in srv2.calls))
        compute_calls = [c for c in srv2.calls if isinstance(c, tuple) and c[0] == 'compute']
        self.assertEqual(len(compute_calls), 3)
        self.assertTrue(all(c[3] is True for c in compute_calls))

        srv3 = FakeSrv()
        self._run(srv=srv3, stage='margin')
        margin_calls = [c for c in srv3.calls if isinstance(c, tuple) and c[0] == 'margin']
        self.assertEqual(margin_calls, [('margin', True)])
        self.assertFalse(any(isinstance(c, tuple) and c[0] == 'compute' for c in srv3.calls))

    def test_detail_failure_reuses_previous_public_file(self):
        d = self.out / 'market_detail'
        d.mkdir(parents=True)
        old = {'date': '2026-12-11', 'zt': [{'code': '600519', 'name': '贵州茅台',
                                              'lb_days': 1, 'xtype': '首板'}], 'dt': [], 'zb': []}
        (d / '2026-12-11.json').write_text(json.dumps(old, ensure_ascii=False), encoding='utf-8')
        srv = FakeSrv(detail_none={'2026-12-11'})
        manifest = self._run(srv=srv, stage='close', detail_days=1)
        detail = json.loads((d / '2026-12-11.json').read_text('utf-8'))
        self.assertEqual(detail['zt'][0]['code'], '600519')
        self.assertEqual(manifest['detail_dates'], ['2026-12-11'])
        self.assertTrue(any('reused previous public file' in w for w in manifest['warnings']))

    def test_detail_budget_limits_network_fetches_and_skips_cleanly(self):
        srv = FakeSrv()
        manifest = self._run(srv=srv, stage='close', detail_days=5, max_detail_fetch=2)
        detail_calls = [c for c in srv.calls if isinstance(c, tuple) and c[0] == 'detail']
        self.assertEqual(len(detail_calls), 2)
        self.assertEqual(manifest['detail_dates'], CAL[:2])
        self.assertTrue(any('max_detail_fetch=2' in w for w in manifest['warnings']))

    def test_missing_detail_from_network_is_warned_not_fatal(self):
        # 2026-12-11 明细正常，2026-12-10 返回 None -> 仅跳过缺失日并记录 warning
        srv = FakeSrv(detail_none={'2026-12-10'})
        manifest = self._run(srv=srv, stage='close', detail_days=2, max_detail_fetch=5)
        self.assertEqual(manifest['detail_dates'], ['2026-12-11'])
        self.assertTrue(any('detail 2026-12-10' in w for w in manifest['warnings']))
        self.assertTrue((self.out / 'block.json').is_file())

    def test_no_refresh_offline_exports_cached_sqlite_only(self):
        make_db(self.db, with_cache=True)
        srv = FakeSrv()
        manifest = self._run(srv=srv, stage='all', refresh=False)
        self.assertEqual(srv.calls, [])
        self.assertEqual(len(manifest['trade_calendar']), len(CAL))
        market = json.loads((self.out / 'market.json').read_text('utf-8'))
        self.assertEqual(market['days'][-1]['amount'], 1.2345)
        idx16 = json.loads((self.out / 'index_000016.json').read_text('utf-8'))
        self.assertEqual(idx16['days'][0]['basis'], 12.34)
        margin = json.loads((self.out / 'margin.json').read_text('utf-8'))
        self.assertEqual(margin['days'][0]['total'], 19500.0)
        self.assertEqual(manifest['detail_dates'], ['2026-12-11'])


if __name__ == '__main__':
    unittest.main(verbosity=2)
