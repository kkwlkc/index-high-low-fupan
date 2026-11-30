# -*- coding: utf-8 -*-
"""后复权新高/新低判定离线测试（无网络、无 DB）。

防回归场景：
  1) 除权日不复权口径产生假 20 日新低（如 1 拆 3，价格 -66%），
     传入完整后复权 adj_map 后假新低必须消失，且真实新高新低不受影响；
  2) adj_map 对某票覆盖不全（拉取失败/退市股）时整体回退不复权口径，
     结果必须与不传 adj_map 完全一致，避免两口径混用产生新跳变。
运行：python tests/test_adj.py
"""
import os
import sys
import unittest

PROJ = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
if PROJ not in sys.path:
    sys.path.insert(0, PROJ)

import server


def _build_rows():
    """25 个交易日：前 21 日在 100 附近小幅波动，第 22 日除权（100 -> 34），
    其后在 34 附近。除权日在不复权口径下必破前 20 日最低（约 99.5）。"""
    rows = []
    base = [100.0, 100.2, 99.8, 100.1, 100.3, 99.9, 100.0, 100.4, 99.7, 100.1,
            100.2, 99.8, 100.0, 100.3, 99.9, 100.1, 100.2, 99.8, 100.0, 100.3,
            100.0]  # 第 1~21 日
    for i, px in enumerate(base):
        rows.append({'时间': f'2026-01-{i+1:02d}', '收盘价': px,
                     '最高价': px + 0.2, '最低价': px - 0.2})
    # 第 22 日除权：不复权 34（假暴跌）；第 23~25 日在 34 附近
    for j, px in enumerate([34.0, 34.1, 34.2, 34.3], start=22):
        rows.append({'时间': f'2026-01-{j:02d}', '收盘价': px,
                     '最高价': px + 0.1, '最低价': px - 0.1})
    return rows


class TestAdjustedHighLow(unittest.TestCase):
    def setUp(self):
        self.rows = _build_rows()
        self.ex_date = '2026-01-22'

    def test_raw_has_false_low_on_ex_date(self):
        stats = server._aggregate_highlow({'USZA000001': self.rows})
        low_days = [d for d in stats
                    if 'USZA000001' in stats[d]['low']]
        self.assertIn(self.ex_date, low_days,
                      '基线：不复权口径下除权日应是假新低')

    def test_full_adj_removes_false_low(self):
        # 后复权：除权前后价格连续（100 中枢），末日小幅新高
        adj = {r['时间']: r['收盘价'] for r in self.rows[:21]}
        adj[self.ex_date] = 100.2      # 后复权口径下除权日真实价格
        adj['2026-01-23'] = 100.5
        adj['2026-01-24'] = 100.4
        adj['2026-01-25'] = 100.8      # 续创区间新高
        stats = server._aggregate_highlow(
            {'USZA000001': self.rows}, {'USZA000001': adj})
        low_days = [d for d in stats
                    if 'USZA000001' in stats[d]['low']]
        self.assertNotIn(self.ex_date, low_days,
                         '后复权口径下除权日不得再判新低')
        high_days = [d for d in stats
                     if 'USZA000001' in stats[d]['high']]
        self.assertIn('2026-01-25', high_days,
                      '后复权口径下真实新高仍应被识别')

    def test_partial_adj_falls_back_to_raw(self):
        # 只覆盖部分日期：必须整体回退不复权，结果与无 adj 完全一致
        partial = {self.rows[0]['时间']: self.rows[0]['收盘价']}
        stats_raw = server._aggregate_highlow({'USZA000001': self.rows})
        stats_fb = server._aggregate_highlow(
            {'USZA000001': self.rows}, {'USZA000001': partial})
        self.assertEqual(
            {d: stats_raw[d] for d in stats_raw},
            {d: stats_fb[d] for d in stats_fb},
            'adj 覆盖不全时必须逐日复刻不复权结果')

    def test_missing_code_in_adj_falls_back(self):
        # adj_map 里根本没有该票：回退不复权，不报错
        stats = server._aggregate_highlow(
            {'USZA000001': self.rows}, {'USZA999999': {'2026-01-01': 1.0}})
        low_days = [d for d in stats
                    if 'USZA000001' in stats[d]['low']]
        self.assertIn(self.ex_date, low_days)


if __name__ == '__main__':
    unittest.main(verbosity=2)
