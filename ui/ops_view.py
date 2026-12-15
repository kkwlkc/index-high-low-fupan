# -*- coding: utf-8 -*-
"""「操作」页签：顶部精简栏 + 左极简评分表（日期/评分）+ 右评分走势图；
5 项市场环境评分、交易日校验、每日评分记录（复盘_评分记录.json）读写、
升级版评分弹窗（盘面快照、大色块分段按钮、键盘盲打、上下翻页、清除记录）。"""
import json
import os
import threading
import tkinter as tk
from tkinter import ttk
from datetime import datetime

import server  # 复用计算核心

from .theme import (COLOR_BG, COLOR_HEADER, COLOR_HIGH, COLOR_LOW, COLOR_PANEL,
                    COLOR_RED, COLOR_TEXT, SRC_OPS, TZ, _LOG_FILE, _fmt_amount,
                    _log, _save_ui_config, _weekday_cn)


# 市场环境评分项：(配置键, 标题, (2分, 1分, 0分) 三档文字, 级别定义举例)
# 分档顺序固定为 2/1/0（强→弱），与规则卡一致
OPS_DIMS = (
    ('mood', '①市场情绪', ('强', '中', '弱'),
     '高度（连板高度、趋势高度），宽度（板块数量、题数量、涉及个股容量），'
     '强度（上涨幅度和上涨数量）'),
    ('trend', '②市场趋势', ('上涨', '震荡', '下跌'),
     '范围波动，振幅（缓慢、中等还是加速）'),
    ('volume', '③市场量能', ('增量', '存量', '减量'),
     '波动，速率，基础（什么样的形式增量、什么级别的存量、减量速度情况等等）'),
    ('direction', '④市场方向', ('容易', '博弈', '剧烈'),
     '趋势（m5、m20），连板（情绪加小票），轮动（n型、反包），超跌（修复），'
     '加速（极致行情）容易参与，市场博弈中，剧烈变化难以捉摸上窜下跳'),
    ('profit', '⑤市场收益', ('正', '中', '负'),
     '强、中、弱（正反馈、负反馈。参与的收获和代价）'),
)
OPS_MAX = 2 * len(OPS_DIMS)        # 满分 10 分
OPS_UNSCORED = -1                  # 未评分（IntVar 初值，不计入合计）
OPS_KINDS = ('判断性（模拟买入）', '参与性（实际买入）')
# (评分项键, 分数) -> 该档文字，历史/摘要里显示「强/中/弱」而不是裸数字
OPS_LABELS = {(k, s): lab for k, _t, opts, _d in OPS_DIMS
              for lab, s in zip(opts, (2, 1, 0))}

# 每日评分记录：评完 5 项后自动落库，按日期去重（同日重评覆盖当日记录）
OPS_HISTORY_FILE = os.path.join(os.path.dirname(_LOG_FILE), '复盘_评分记录.json')
OPS_HISTORY_MAX = 2000             # 保留天数上限（约 8 年，超出丢弃最旧）
OPS_TABLE_MIN_DAYS = 20            # 记录表至少列出最近 N 个交易日（漏评的交易日也能补录）

# 评分分档前景色（左侧极简表）：≥5 暖红 / 2-4 琥珀橙 / 0-1 冷绿 / 未评浅灰
OPS_TAG_COLORS = {'high': COLOR_HIGH, 'mid': '#c87f0a', 'low': COLOR_LOW,
                  'empty': '#9aa5b1'}


def _load_ops_history():
    """读取历史评分记录（损坏视为空，不影响启动）。"""
    try:
        with open(OPS_HISTORY_FILE, 'r', encoding='utf-8') as f:
            data = json.load(f)
        return [r for r in data if isinstance(r, dict)] if isinstance(data, list) else []
    except Exception:
        return []


def _save_ops_history(records):
    try:
        with open(OPS_HISTORY_FILE, 'w', encoding='utf-8') as f:
            json.dump(records[-OPS_HISTORY_MAX:], f, ensure_ascii=False, indent=1)
    except Exception:
        pass


def _ops_verdict(total):
    """合计分 -> 结论短标签（与页面建议口径一致）。"""
    if total >= 5:
        return '投入(10-20%)'
    if total >= 2:
        return '试错(5%)'
    return '观望'


def _ops_advice(total, kind=''):
    """合计分 + 试错方式 -> 仓位建议文字（操作页与补录弹窗共用同一口径）。"""
    if total >= 5:
        return '投入：仓位占总体 10-20%'
    if total >= 2:
        advice = '试错：仓位占总体 5%'
        if str(kind).startswith('判断性'):
            advice += '；判断性试错仅模拟买入，市场预期参考按参与性的一半计'
        return advice
    return '观望：暂不开仓，等评分回到 2 分以上'


def _ops_table_days(history, today, min_days=OPS_TABLE_MIN_DAYS):
    """评分记录表的行：逐交易日（升序，截至 today），不含周末/节假日。

    至少列出最近 min_days 个交易日 —— 漏评的日子也在表里（显示待评，双击可补录）；
    已有记录早于该窗口时把起点前移到最早记录，保证历史记录都能看到。
    """
    recs = []
    for r in history or ():
        d = str(r.get('date', '')) if isinstance(r, dict) else ''
        try:
            # 记录文件被手工改坏时跳过非法日期，不能让一条坏记录把整张表拖空
            datetime.strptime(d, '%Y-%m-%d')
        except ValueError:
            continue
        if d <= today:
            recs.append(d)
    recent = server.recent_trading_days(min_days, today) or []
    start = min([today] + recent + recs)
    days = set(server.trading_days_between(start, today) or ())
    if not server.calendar_ready():
        # 日历还没拿到：工作表里的记录本身就是交易日，别因为近似口径漏掉行
        days |= set(recs)
    return sorted(days)


def _ops_find_day(result, day):
    """在 {'days': [{'date': ...}, ...]} 结果中按日期查找（纯内存，无则 None）。"""
    if not isinstance(result, dict):
        return None
    for d in result.get('days') or ():
        if isinstance(d, dict) and str(d.get('date', '')) == day:
            return d
    return None


def _ops_key_score(keysym='', char='', keycode=0):
    """弹窗数字键 2/1/0 -> 分数（含小键盘）；其它按键返回 None。

    兼容三种来源：主键盘数字/小键盘 keysym（'2'/'1'/'0' 或 'KP_2'/'KP_1'/'KP_0'）、
    字符 char，以及 Windows 小键盘虚拟键码 VK_NUMPAD0~9（0x60~0x69）。
    """
    ks = str(keysym or '')
    ch = str(char or '')
    if ks in ('KP_0', 'KP_1', 'KP_2'):
        return int(ks[-1])
    if ks in ('0', '1', '2'):
        return int(ks)
    if ch in ('0', '1', '2'):
        return int(ch)
    try:
        kc = int(keycode or 0)
    except (TypeError, ValueError):
        kc = 0
    if 0x60 <= kc <= 0x69 and (kc - 0x60) in (0, 1, 2):
        return kc - 0x60
    return None


class OpsViewMixin:
    """操作页签相关方法（由 gui.App 混入）：精简评分表、评分走势、评分落盘与升级版评分弹窗。"""

    # ---------- 视图创建 ----------
    def _create_ops_view(self, parent):
        """操作页：顶部精简栏（标题/口径/交易日状态 + 今日评分 + 规则说明）
        + 左侧极简评分表（日期/评分两列）+ 右侧评分走势图 + 底部选中摘要栏。"""
        outer = tk.Frame(parent, bg=COLOR_BG)
        outer.pack(fill='both', expand=True, pady=(4, 4))

        # 今日评分状态（复盘_ui.json 的 ops_scores，跨天不沿用旧分；与旧版数据 100% 兼容）
        saved = {} if self.ops_scores_stale else self.ui_cfg.get('ops_scores')
        saved = saved if isinstance(saved, dict) else {}
        self.ops_vars = {}
        for key, _t, _o, _d in OPS_DIMS:
            val = saved.get(key, OPS_UNSCORED)
            if val not in (2, 1, 0):
                val = OPS_UNSCORED
            self.ops_vars[key] = tk.IntVar(value=val)

        # ---- 顶部精简工具栏 ----
        bar = tk.Frame(outer, bg=COLOR_PANEL, highlightthickness=1,
                       highlightbackground='#d7dee6')
        bar.pack(side='top', fill='x', pady=(0, 6))
        left = tk.Frame(bar, bg=COLOR_PANEL)
        left.pack(side='left', fill='x', expand=True, padx=(12, 8), pady=(6, 6))
        tk.Label(left, text='市场环境评分', bg=COLOR_PANEL, fg=COLOR_HEADER,
                 font=('Microsoft YaHei UI', 12, 'bold')).pack(anchor='w')
        tk.Label(left, text=f'满分 {OPS_MAX} 分：≥5分投入(10-20%) · 2-4分试错(5%) · '
                            '<2分观望 ｜ 双击日期打分',
                 bg=COLOR_PANEL, fg='#6b7684',
                 font=('Microsoft YaHei UI', 9)).pack(anchor='w')
        self.ops_banner_var = tk.StringVar(value='')
        self.ops_banner = tk.Label(left, textvariable=self.ops_banner_var, bg=COLOR_PANEL,
                                   fg=COLOR_HIGH, font=('Microsoft YaHei UI', 9, 'bold'),
                                   anchor='w')
        self.ops_banner.pack(anchor='w')

        right = tk.Frame(bar, bg=COLOR_PANEL)
        right.pack(side='right', padx=(0, 10))
        self.ops_today_btn = tk.Button(right, text='今日评分', command=self._on_ops_today_btn,
                                       bg=COLOR_HEADER, fg='white',
                                       activebackground='#3a4856', activeforeground='white',
                                       relief='flat', bd=0, font=('Microsoft YaHei UI', 10),
                                       padx=14, pady=4, takefocus=0)
        self.ops_today_btn.pack(side='left', padx=(0, 6))
        tk.Button(right, text='? 规则说明', command=self._show_ops_rules_dialog,
                  bg='#e6ebf1', fg=COLOR_HEADER, activebackground='#d7dee6',
                  activeforeground=COLOR_HEADER, relief='flat', bd=0,
                  font=('Microsoft YaHei UI', 9), padx=10, pady=4,
                  takefocus=0).pack(side='left')

        # ---- 底部选中摘要栏：单击某行即显示该日五项明细与试错方式 ----------
        self.ops_sel_var = tk.StringVar(
            value='单击交易日行可速览当日五项明细与试错方式；双击某行或按回车/空格打开评分弹窗')
        sum_bar = tk.Frame(outer, bg='#eef3fb', highlightthickness=1,
                           highlightbackground='#d7dee6')
        sum_bar.pack(side='bottom', fill='x', pady=(6, 0))
        self.ops_sel_label = tk.Label(
            sum_bar, textvariable=self.ops_sel_var, bg='#eef3fb', fg=COLOR_TEXT,
            font=('Microsoft YaHei UI', 9), justify='left', anchor='w', padx=10, pady=5)
        self.ops_sel_label.pack(fill='x')

        # ---- 主体：左窄表（≈300-330px） + 右评分走势图 ----
        body = tk.Frame(outer, bg=COLOR_BG)
        body.pack(side='top', fill='both', expand=True)

        left_wrap = tk.Frame(body, bg=COLOR_PANEL, width=318,
                             highlightthickness=1, highlightbackground='#d7dee6')
        left_wrap.pack(side='left', fill='y', padx=(0, 6))
        left_wrap.pack_propagate(False)
        tf = tk.Frame(left_wrap, bg=COLOR_PANEL)
        tf.pack(fill='both', expand=True, padx=4, pady=4)

        ht = ttk.Treeview(tf, columns=('date', 'score'), show='headings',
                          selectmode='browse')
        ht.heading('date', text='日期')
        ht.heading('score', text='评分')
        ht.column('date', width=150, anchor='center', stretch=False)
        ht.column('score', width=132, anchor='center', stretch=True)
        hvsb = ttk.Scrollbar(tf, orient='vertical', command=ht.yview)
        ht.configure(yscrollcommand=hvsb.set)
        ht.pack(side='left', fill='both', expand=True)
        hvsb.pack(side='right', fill='y')
        ht.tag_configure('odd', background='#f2f5f8')
        ht.tag_configure('high', foreground=COLOR_HIGH)
        ht.tag_configure('mid', foreground='#c87f0a')
        ht.tag_configure('low', foreground=COLOR_LOW)
        ht.tag_configure('empty', foreground='#9aa5b1')
        # 今天且未评分：醒目暖底 + 红字加粗
        ht.tag_configure('today', foreground=COLOR_RED, background='#ffe9dc',
                         font=('Microsoft YaHei UI', 10, 'bold'))
        self.ops_hist_tree = ht
        self._attach_sort(ht)
        self._attach_copy_menu(ht)
        ht.bind('<<TreeviewSelect>>', self._on_ops_hist_select)
        ht.bind('<Double-1>', self._on_ops_hist_double_click)
        ht.bind('<Return>', self._on_ops_hist_activate)
        ht.bind('<space>', self._on_ops_hist_activate)

        right_wrap = tk.Frame(body, bg=COLOR_PANEL, highlightthickness=1,
                              highlightbackground='#d7dee6')
        right_wrap.pack(side='left', fill='both', expand=True)
        chart = tk.Canvas(right_wrap, bg='white', highlightthickness=0)
        chart.pack(fill='both', expand=True, padx=4, pady=4)
        chart.bind('<Configure>', lambda e: self._schedule_ops_chart_redraw())
        self.ops_chart = chart

        def _on_outer_conf(e):
            try:
                self.ops_sel_label.configure(wraplength=max(300, e.width - 28))
            except Exception:
                pass

        outer.bind('<Configure>', _on_outer_conf)

        self.ops_view = {'chart': chart, 'canvas': chart, 'table': ht}
        self._refresh_ops_history()
        self._sync_ops_scoring_state()
        return self.ops_view

    # ---------- 顶部状态与交易日 ----------
    def _update_ops_banner(self, scored=None, total_days=None):
        """顶部交易日状态短提示 + [今日评分] 按钮状态（非交易日禁用并显示休市）。"""
        if scored is None or total_days is None:
            days = _ops_table_days(self.ops_history, self.ops_today)
            total_days = len(days)
            day_set = set(days)
            scored = sum(1 for r in self.ops_history
                         if isinstance(r, dict) and str(r.get('date', '')) in day_set)
        btn = getattr(self, 'ops_today_btn', None)
        if self.ops_trading:
            self.ops_banner_var.set(
                f'{self.ops_today}（{_weekday_cn()}）交易日 · 已评 {scored}/{total_days} 个交易日')
            self.ops_banner.config(fg='#1e8449')
            if btn is not None:
                btn.config(state='normal', text='今日评分', bg=COLOR_HEADER, fg='white',
                           activebackground='#3a4856', activeforeground='white')
        else:
            last = self.ops_last_trading or '上一交易日'
            self.ops_banner_var.set(
                f'{self.ops_today}（{_weekday_cn()}）非交易日，休市不评分 · 最近交易日 {last}')
            self.ops_banner.config(fg=COLOR_HIGH)
            if btn is not None:
                btn.config(state='disabled', text='休市 · 不评分', bg='#c9d0d8', fg='#6b7684',
                           disabledforeground='#7d8792')

    def _sync_ops_scoring_state(self):
        """按「今天是否交易日」同步顶部提示与今日评分按钮（评分入口已收敛到弹窗）。"""
        self._update_ops_banner()

    def _refresh_ops_trading_day(self):
        """先按星期几给出临时判定并同步顶部状态，再后台用交易日历校正节假日。

        akshare 交易日历首次调用较慢（联网+导入），一律放后台线程，避免卡住界面启动；
        周末的临时判定已足够禁用今日评分，后台结论只用来补"最近交易日"和剔除历史休市记录。
        """
        self.ops_trading = datetime.now(TZ).weekday() < 5
        self.ops_trading_known = not self.ops_trading
        self._sync_ops_scoring_state()
        # 周末也要查一次日历：仅用于拿到"最近交易日"提示、并按日历剔除历史里的
        # 休市日记录（交易日历在行情预加载里本来就会加载，不额外增加联网）
        threading.Thread(target=self._check_ops_trading_day, daemon=True).start()

    def _check_ops_trading_day(self):
        """后台确认今天是否交易日（以 akshare 交易日历为准，可识别节假日）。"""
        try:
            trading = server.is_trading_day()
            last = server.latest_trading_date()
        except Exception as e:
            _log(f'ops trading day ERR {e}')
            return
        self._ui_call(lambda t=trading, l=last: self._apply_ops_trading_day(t, l))

    def _apply_ops_trading_day(self, trading, last):
        """应用交易日历结论：节假日则清空当天评分并禁用今日评分，同时剔除历史里的休市日记录。"""
        self.ops_trading = trading
        self.ops_trading_known = True
        if last:
            self.ops_last_trading = last
        had_score = any(v.get() >= 0 for v in self.ops_vars.values())
        if not trading:
            for v in self.ops_vars.values():
                v.set(OPS_UNSCORED)
            self.ui_cfg['ops_scores'] = {k: OPS_UNSCORED for k in self.ops_vars}
            self.ui_cfg['ops_scores_date'] = self.ops_today
            _save_ui_config(self.ui_cfg)
            self._record_ops_today()      # 非交易日：撤销当日记录
        self._prune_ops_history()
        # 日历就绪后记录表的行要从"工作日近似"纠正为"真交易日"（剔除节假日行），并刷新走势图
        self._refresh_ops_history()
        self._sync_ops_scoring_state()
        if self.cur_src == SRC_OPS and not trading:
            # 日历结论推翻"工作日=交易日"的临时判定时，状态栏同步纠正，
            # 避免页面已可点今日评分、状态栏还在提示"交易日可打分"
            self._set_status(
                f'{self.ops_today}（{_weekday_cn()}）非交易日，休市不评分'
                + ('（已清空当日评分）' if had_score else ''))

    def _prune_ops_history(self):
        """剔除落在非交易日的历史记录（周末恒判；节假日需交易日历可用时再判）。"""
        def _ok(rec):
            text = str(rec.get('date', ''))
            try:
                day = datetime.strptime(text, '%Y-%m-%d').date()
            except ValueError:
                return True               # 认不出的日期保持原样
            if day.weekday() >= 5:
                return False
            if self.ops_trading_known:
                return server.is_trading_day(day)
            return True
        kept = [r for r in self.ops_history if _ok(r)]
        if len(kept) != len(self.ops_history):
            self.ops_history = kept
            _save_ops_history(kept)
            self._refresh_ops_history()
            _log(f'ops history pruned {len(self.ops_history)} rows (non-trading days)')

    # ---------- 今日评分（兼容 复盘_ui.json 的 ops_scores） ----------
    def _on_ops_score_change(self):
        """今日评分变化：落盘 ui_cfg 并写入/撤销当日记录（仅交易日；由今日弹窗保存触发）。"""
        if not self.ops_trading:
            return
        self.ui_cfg['ops_scores'] = {k: v.get() for k, v in self.ops_vars.items()}
        self.ui_cfg['ops_kind'] = self.ops_kind_var.get()
        self.ui_cfg['ops_scores_date'] = self.ops_today
        _save_ui_config(self.ui_cfg)
        recorded = self._record_ops_today()
        self._set_status('市场环境评分已保存'
                         + ('，已记入当日评分记录' if recorded else ''))

    def _record_ops_today(self):
        """5 项评完 -> 记入当日记录（同日覆盖）；未评完 -> 撤销当日记录。

        只记录"评完"的结果：中途只选了两三项时不该在历史里留下一行残缺数据。
        非交易日一律不写入（已有当日记录也会被移除）。返回是否已完整记录。
        """
        scores = {k: v.get() for k, v in self.ops_vars.items()}
        complete = (self.ops_trading and len(scores) == len(OPS_DIMS)
                    and all(s in (2, 1, 0) for s in scores.values()))
        self.ops_history = [r for r in self.ops_history if r.get('date') != self.ops_today]
        if complete:
            total = sum(scores.values())
            self.ops_history.append({
                'date': self.ops_today,
                'total': total,
                'verdict': _ops_verdict(total),
                'scores': scores,
                'kind': self.ops_kind_var.get(),
                'ts': datetime.now(TZ).strftime('%Y-%m-%d %H:%M:%S'),
            })
            self.ops_history.sort(key=lambda r: str(r.get('date', '')))
            self.ops_history = self.ops_history[-OPS_HISTORY_MAX:]
        _save_ops_history(self.ops_history)
        self._refresh_ops_history()
        return complete

    # ---------- 左侧极简评分表 + 摘要栏 ----------
    def _refresh_ops_history(self):
        """评分表重绘：逐交易日（最新在上），仅两列（日期 YYYY-MM-DD 周X / 评分），
        按分档设置前景色；保留隔行底色、排序、右键复制；同步摘要栏与右侧走势图。"""
        tree = getattr(self, 'ops_hist_tree', None)
        if tree is None:
            return
        prev_sel = ''
        try:
            sel = tree.selection()
            prev_sel = sel[0] if sel else ''
        except Exception:
            prev_sel = ''
        tree.delete(*tree.get_children())
        by_date = {}
        for r in self.ops_history:
            if isinstance(r, dict):
                by_date[str(r.get('date', ''))] = r
        days = _ops_table_days(self.ops_history, self.ops_today)
        scored = 0
        for day in reversed(days):
            rec = by_date.get(day)
            try:
                wd = _weekday_cn(datetime.strptime(day, '%Y-%m-%d').date())
            except ValueError:
                wd = ''
            is_today = (day == self.ops_today)
            if rec:
                scored += 1
                try:
                    total = int(rec.get('total', 0))
                except (TypeError, ValueError):
                    total = 0
                short = _ops_verdict(total).split('(')[0]       # 投入(10-20%) -> 投入
                score_txt = f'{total} 分 · {short}'
                tag = 'high' if total >= 5 else ('mid' if total >= 2 else 'low')
                tags = (tag,)
            elif is_today and self.ops_trading:
                score_txt = '● 今日待评'
                tags = ('today',)
            else:
                score_txt = '—  待评'
                tags = ('empty',)
            tree.insert('', 'end', iid=day, values=(f'{day} {wd}', score_txt), tags=tags)
        self._stripe(tree)
        # 今天待评行：不叠加隔行底色，保证醒目暖底样式稳定
        kids = tree.get_children('')
        if self.ops_today in kids and by_date.get(self.ops_today) is None \
                and self.ops_trading:
            tree.item(self.ops_today, tags=('today',))
        want = ''
        if prev_sel and prev_sel in kids:
            want = prev_sel
        elif self.ops_today in kids:
            want = self.ops_today
        elif kids:
            want = kids[0]
        if want:
            tree.selection_set(want)
            tree.see(want)
        self._on_ops_hist_select()
        self._redraw_ops_chart()
        self._update_ops_banner(scored=scored, total_days=len(days))

    def _on_ops_hist_select(self, event=None):
        """单击选中某交易日行：底部摘要栏即时显示该日五项明细与试错方式（不弹窗）。"""
        tree = getattr(self, 'ops_hist_tree', None)
        var = getattr(self, 'ops_sel_var', None)
        if tree is None or var is None:
            return
        try:
            sel = tree.selection()
        except Exception:
            sel = ()
        if not sel:
            return
        day = sel[0]
        rec = None
        for r in self.ops_history:
            if isinstance(r, dict) and str(r.get('date', '')) == day:
                rec = r
                break
        if rec is None:
            var.set(f'{day}：该交易日尚未评分，双击该行或按回车/空格可补录')
            return
        sc = rec.get('scores') or {}
        cells = [f'{short}[{OPS_LABELS.get((k, sc.get(k)), "-")}]'
                 for k, short in (('mood', '情绪'), ('trend', '趋势'), ('volume', '量能'),
                                  ('direction', '方向'), ('profit', '收益'))]
        kind = rec.get('kind', '')
        try:
            total = int(rec.get('total', 0))
        except (TypeError, ValueError):
            total = 0
        verdict = _ops_verdict(total)
        var.set(f'{day}：' + ' · '.join(cells) + f' ｜ {kind} ｜ 合计 {total} 分 · {verdict}')

    def _on_ops_hist_double_click(self, event):
        """双击评分表某行 -> 打开该交易日的评分弹窗（补录/修改）。"""
        tree = getattr(self, 'ops_hist_tree', None)
        if tree is None or tree.identify_region(event.x, event.y) != 'cell':
            return
        day = tree.identify_row(event.y)
        if day:
            self._open_ops_day_dialog(day)

    def _on_ops_hist_activate(self, event=None):
        """评分表选中行按回车/空格 -> 打开该交易日评分弹窗。"""
        tree = getattr(self, 'ops_hist_tree', None)
        if tree is None:
            return 'break'
        try:
            sel = tree.selection()
        except Exception:
            sel = ()
        if sel:
            self._open_ops_day_dialog(sel[0])
        return 'break'

    def _on_ops_today_btn(self):
        """[今日评分] 按钮：仅交易日可用，直接打开今日评分弹窗。"""
        if not self.ops_trading:
            return
        self._open_ops_day_dialog(self.ops_today)

    # ---------- 规则说明弹窗（只读） ----------
    def _show_ops_rules_dialog(self):
        """只读规则说明弹窗：仓位规则、判断性/参与性试错说明、5 项级别定义。"""
        old = getattr(self, '_ops_rules_dlg', None)
        if old is not None:
            try:
                if old.winfo_exists():
                    old.lift()
                    old.focus_force()
                    return
            except Exception:
                pass
        dlg = tk.Toplevel(self.root)
        self._ops_rules_dlg = dlg
        dlg.title('规则说明 · 短线操作纪律')
        dlg.configure(bg=COLOR_BG)
        dlg.transient(self.root)
        dlg.resizable(False, False)
        dlg.protocol('WM_DELETE_WINDOW', dlg.destroy)

        outer = tk.Frame(dlg, bg=COLOR_BG)
        outer.pack(fill='both', expand=True, padx=14, pady=12)
        tk.Label(outer, text='短线操作纪律：试错与投入', bg=COLOR_BG, fg=COLOR_HEADER,
                 font=('Microsoft YaHei UI', 12, 'bold')).pack(anchor='w')

        pos = tk.Frame(outer, bg=COLOR_PANEL, highlightthickness=1,
                       highlightbackground='#d7dee6')
        pos.pack(fill='x', pady=(8, 8))
        tk.Label(pos, text='仓位规则', bg=COLOR_PANEL, fg=COLOR_HEADER,
                 font=('Microsoft YaHei UI', 10, 'bold')).pack(anchor='w', padx=10, pady=(6, 2))
        for line in ('试错：仓位占总体 5%', '投入：仓位占总体 10-20%',
                     '试错分为：判断性试错，和参与性试错',
                     '判断性可以模拟买入，参与性试错为实际买入',
                     '判断性试错只能提供参与性试错一半的市场预期参考',
                     f'满分 {OPS_MAX} 分：5 分及以上投入（仓位 10-20%），'
                     '2-4 分试错（仓位 5%），2 分以下观望',
                     '如何判断市场环境：可以从级别定义和试错中得到的结果'
                     '（市场预期参考）进行比较判断'):
            tk.Label(pos, text=line, bg=COLOR_PANEL, fg=COLOR_TEXT, anchor='w',
                     justify='left', font=('Microsoft YaHei UI', 9)).pack(
                anchor='w', padx=10, pady=(1, 0))
        tk.Frame(pos, bg=COLOR_PANEL, height=6).pack()

        sc = tk.Frame(outer, bg=COLOR_PANEL, highlightthickness=1,
                      highlightbackground='#d7dee6')
        sc.pack(fill='x')
        tk.Label(sc, text=f'市场环境评分（每项 2/1/0 分，满分 {OPS_MAX} 分）', bg=COLOR_PANEL,
                 fg=COLOR_HEADER, font=('Microsoft YaHei UI', 10, 'bold')).pack(
            anchor='w', padx=10, pady=(6, 2))
        for _key, title, opts, desc in OPS_DIMS:
            row = tk.Frame(sc, bg=COLOR_PANEL)
            row.pack(fill='x', padx=10, pady=2)
            tk.Label(row, text=title, bg=COLOR_PANEL, fg=COLOR_TEXT, width=10, anchor='w',
                     font=('Microsoft YaHei UI', 9, 'bold')).pack(side='left', anchor='n')
            opt_txt = ' / '.join(f'{lab}({s})' for lab, s in zip(opts, (2, 1, 0)))
            tk.Label(row, text=f'{opt_txt}：{desc}', bg=COLOR_PANEL, fg='#4a5a6a',
                     anchor='w', justify='left', font=('Microsoft YaHei UI', 8),
                     wraplength=480).pack(side='left', fill='x')
        tk.Frame(sc, bg=COLOR_PANEL, height=6).pack()

        tk.Button(outer, text='关闭', command=dlg.destroy, bg=COLOR_HEADER, fg='white',
                  activebackground='#3a4856', activeforeground='white', relief='flat', bd=0,
                  font=('Microsoft YaHei UI', 9), padx=18, pady=4, takefocus=0).pack(
            anchor='e', pady=(8, 0))
        dlg.bind('<Escape>', lambda e: dlg.destroy())
        dlg.update_idletasks()
        x = self.root.winfo_rootx() + max(
            0, (self.root.winfo_width() - dlg.winfo_width()) // 2)
        y = self.root.winfo_rooty() + max(
            0, (self.root.winfo_height() - dlg.winfo_height()) // 3)
        dlg.geometry(f'+{x}+{y}')
        dlg.grab_set()
        dlg.focus_force()

    # ---------- 该日客观盘面快照（纯内存） ----------
    def _ops_snapshot_text(self, day):
        """该交易日客观盘面快照：从已缓存的行情结果中按日期匹配（不联网，缺项显示 -）。"""
        def _n(v):
            return '-' if v is None else str(v)

        def _v(x):
            return '-' if x is None else f'{x:.2f}'

        parts = []
        md = _ops_find_day(getattr(self, 'market_result', None), day)
        if md is not None:
            parts.append('成交 ' + ('-' if md.get('vol') is None else f'{md.get("vol"):.2f}万亿'))
            parts.append('涨停 {} / 跌停 {} / 炸板 {} / 最高 {}板'.format(
                _n(md.get('zt')), _n(md.get('dt')), _n(md.get('zhaban')),
                _n(md.get('high_lb'))))
        else:
            parts.append('成交 -')
            parts.append('涨停 - / 跌停 - / 炸板 - / 最高 -板')
        results = getattr(self, 'results', None) or {}
        idx_txt = []
        for code, label in (('000300', '沪深300'), ('932000', '中证2000')):
            iday = _ops_find_day(results.get(code), day)
            if iday is not None:
                idx_txt.append(f'{label}新高 {len(iday.get("high") or ())}'
                               f'/新低 {len(iday.get("low") or ())}')
            else:
                idx_txt.append(f'{label}新高 -/新低 -')
        parts.append(' · '.join(idx_txt))
        bd = _ops_find_day(getattr(self, 'block_result', None), day)
        parts.append('OBV强势板块 ' + ('-' if bd is None else f'{_n(bd.get("obv_strong"))}个'))
        mg = _ops_find_day(getattr(self, 'margin_result', None), day)
        if mg is None or mg.get('chg') is None:
            parts.append('两融 -')
        else:
            parts.append(f'两融 {_fmt_amount(mg.get("chg"), signed=True)}亿')
        return '当日盘面：' + ' ｜ '.join(parts)

    def _refresh_ops_snapshot(self):
        """行情数据源加载/刷新完成后调用（主线程）：若评分弹窗正打开，就地刷新盘面快照。"""
        cb = getattr(self, '_ops_dlg_snapshot', None)
        if cb is None:
            return
        dlg = getattr(self, '_ops_dlg', None)
        try:
            if dlg is not None and dlg.winfo_exists():
                cb()
            else:
                self._ops_dlg_snapshot = None
        except Exception:
            self._ops_dlg_snapshot = None

    # ---------- 升级版评分弹窗 ----------
    def _open_ops_day_dialog(self, day):
        """升级版评分弹窗：盘面快照条 + 大色块分段按钮 + 键盘 2/1/0 盲打流 +
        上下翻页补录（改动自动保存）+ 清除该日记录。

        - 盘面快照：读取已缓存的行情结果（不联网），评今天/补录历史都能对照当天客观数据；
        - 键盘：2/1/0（含小键盘）给当前 ▶ 行打分并自动下移，↑/↓ 切换行，
          5 项评完按回车保存并关闭，Esc 取消；
        - 翻页：在 _ops_table_days 交易日列表内切换，已评完且有修改时先自动保存再翻页；
        - 清除：仅该日已有保存记录时可用，移除记录并同步刷新列表与走势图。
        """
        try:
            datetime.strptime(str(day), '%Y-%m-%d')
        except (TypeError, ValueError):
            return
        if day == self.ops_today and not self.ops_trading:
            self._set_status(
                f'{self.ops_today}（{_weekday_cn()}）非交易日，休市不评分；'
                '可双击历史交易日补录/修改')
            return
        days = _ops_table_days(self.ops_history, self.ops_today)
        if day not in days:
            days = sorted(set(days) | {day})
        old = getattr(self, '_ops_dlg', None)
        if old is not None:
            try:
                if old.winfo_exists():
                    old.lift()
                    old.focus_force()
                    return
            except Exception:
                pass

        st = {'day': day, 'days': days, 'active': 0, 'vars': {}, 'orig': {},
              'orig_kind': '', 'has_rec': False, 'note': '', 'closed': False}

        dlg = tk.Toplevel(self.root)
        self._ops_dlg = dlg
        dlg.configure(bg=COLOR_BG)
        dlg.transient(self.root)
        dlg.resizable(False, False)

        # ---- 标题行：标题 + [◀ 上一日] [下一日 ▶] ----
        head = tk.Frame(dlg, bg=COLOR_BG)
        head.pack(fill='x', padx=14, pady=(12, 4))
        title_var = tk.StringVar(value='')
        tk.Label(head, textvariable=title_var, bg=COLOR_BG, fg=COLOR_HEADER,
                 font=('Microsoft YaHei UI', 12, 'bold')).pack(side='left')
        next_btn = tk.Button(head, text='下一日 ▶', bg='#e6ebf1', fg=COLOR_HEADER,
                             activebackground='#d7dee6', activeforeground=COLOR_HEADER,
                             relief='flat', bd=0, font=('Microsoft YaHei UI', 9),
                             padx=10, pady=3, takefocus=0,
                             disabledforeground='#aab4bf')
        next_btn.pack(side='right')
        prev_btn = tk.Button(head, text='◀ 上一日', bg='#e6ebf1', fg=COLOR_HEADER,
                             activebackground='#d7dee6', activeforeground=COLOR_HEADER,
                             relief='flat', bd=0, font=('Microsoft YaHei UI', 9),
                             padx=10, pady=3, takefocus=0,
                             disabledforeground='#aab4bf')
        prev_btn.pack(side='right', padx=(0, 6))

        # ---- 该日客观盘面快照条 ----
        snap_var = tk.StringVar(value='')
        snap_lb = tk.Label(dlg, textvariable=snap_var, bg='#e6ebf1', fg='#3d4a57',
                           font=('Microsoft YaHei UI', 9), justify='left', anchor='w',
                           wraplength=660, padx=10, pady=6)
        snap_lb.pack(fill='x', padx=14, pady=(0, 8))

        tk.Label(dlg, text='键盘：2 / 1 / 0（含小键盘）给 ▶ 行打分并自动下移 · ↑ / ↓ 切换行 · '
                           '5 项评完按回车保存 · Esc 取消',
                 bg=COLOR_BG, fg='#6b7684', font=('Microsoft YaHei UI', 8)).pack(
            anchor='w', padx=14, pady=(0, 4))

        # ---- 5 个维度：大色块分段按钮 ----
        grid = tk.Frame(dlg, bg=COLOR_PANEL, highlightthickness=1,
                        highlightbackground='#d7dee6')
        grid.pack(fill='x', padx=14)
        BTN_BG = '#f2f5f8'
        SEL_BG = {2: COLOR_HIGH, 1: '#3a6696', 0: COLOR_LOW}   # 2 暖红 / 1 蓝灰 / 0 冷绿
        score_btns = {}
        row_widgets = []
        keys_all = [k for k, _t, _o, _d in OPS_DIMS]

        def _pick(key, score):
            var = st['vars'].get(key)
            if var is None:
                return
            var.set(score)
            st['note'] = ''
            try:
                idx = keys_all.index(key)
            except ValueError:
                idx = 0
            # 键盘打分（当前激活行）后自动跳到下一项；鼠标点其它行不强制跳行
            if idx == st['active'] and idx < len(keys_all) - 1:
                st['active'] = idx + 1
            _refresh_visual()

        for r, (key, title, opts, desc) in enumerate(OPS_DIMS):
            arrow = tk.Label(grid, text='', bg=COLOR_PANEL, fg=COLOR_RED, width=2,
                             font=('Microsoft YaHei UI', 11, 'bold'))
            arrow.grid(row=r, column=0, sticky='n', padx=(6, 0), pady=6)
            tf = tk.Frame(grid, bg=COLOR_PANEL)
            tf.grid(row=r, column=1, sticky='w', padx=(0, 8), pady=4)
            tlb = tk.Label(tf, text=title, bg=COLOR_PANEL, fg=COLOR_TEXT, anchor='w',
                           font=('Microsoft YaHei UI', 10, 'bold'))
            tlb.pack(anchor='w')
            dlb = tk.Label(tf, text=desc, bg=COLOR_PANEL, fg='#6b7684', anchor='w',
                           justify='left', font=('Microsoft YaHei UI', 8), wraplength=280)
            dlb.pack(anchor='w')
            row_widgets.append((arrow, tf, tlb, dlb))
            for c, (lab, score) in enumerate(zip(opts, (2, 1, 0)), start=2):
                b = tk.Button(grid, text=f'{lab} ({score})', width=8, relief='flat', bd=0,
                              font=('Microsoft YaHei UI', 10, 'bold'),
                              bg=BTN_BG, fg=COLOR_TEXT, activebackground='#dde6f0',
                              activeforeground=COLOR_TEXT, pady=4, takefocus=0,
                              command=lambda k=key, s=score: _pick(k, s))
                b.grid(row=r, column=c, padx=(0, 6), pady=4, sticky='ew')
                score_btns[(key, score)] = b
        grid.columnconfigure(4, weight=1)

        # ---- 试错方式（大按钮，同样点选式） ----
        kind_var = tk.StringVar(value=OPS_KINDS[1])
        krow = tk.Frame(dlg, bg=COLOR_BG)
        krow.pack(fill='x', padx=14, pady=(8, 0))
        tk.Label(krow, text='本次试错方式：', bg=COLOR_BG, fg=COLOR_TEXT,
                 font=('Microsoft YaHei UI', 10, 'bold')).pack(side='left')
        kind_btns = {}

        def _pick_kind(lab):
            kind_var.set(lab)
            st['note'] = ''
            _refresh_visual()

        for lab in OPS_KINDS:
            kb = tk.Button(krow, text=lab, relief='flat', bd=0,
                           font=('Microsoft YaHei UI', 9), bg=BTN_BG, fg=COLOR_TEXT,
                           activebackground='#dde6f0', activeforeground=COLOR_TEXT,
                           padx=10, pady=4, takefocus=0,
                           command=lambda l=lab: _pick_kind(l))
            kb.pack(side='left', padx=(0, 6))
            kind_btns[lab] = kb

        # ---- 合计 / 建议 / 状态提示 ----
        total_var = tk.StringVar(value='')
        advice_var = tk.StringVar(value='')
        note_var = tk.StringVar(value='')
        tk.Label(dlg, textvariable=total_var, bg=COLOR_BG, fg=COLOR_HEADER,
                 font=('Microsoft YaHei UI', 11, 'bold')).pack(
            anchor='w', padx=14, pady=(8, 0))
        tk.Label(dlg, textvariable=advice_var, bg=COLOR_BG, fg=COLOR_HIGH,
                 font=('Microsoft YaHei UI', 10, 'bold'), justify='left', anchor='w',
                 wraplength=660).pack(anchor='w', padx=14, pady=(2, 0))
        note_lb = tk.Label(dlg, textvariable=note_var, bg=COLOR_BG, fg='#1e8449',
                           font=('Microsoft YaHei UI', 9), anchor='w')
        note_lb.pack(anchor='w', padx=14, pady=(4, 0))

        # ---- 底部按钮：左 [清除该日记录] / 右 [取消] [保存] ----
        btns = tk.Frame(dlg, bg=COLOR_BG)
        btns.pack(fill='x', padx=14, pady=(8, 12))
        clear_btn = tk.Button(btns, text='清除该日记录', bg=COLOR_BG, fg='#6b7684',
                              activebackground=COLOR_BG, activeforeground=COLOR_HIGH,
                              relief='flat', bd=0, font=('Microsoft YaHei UI', 9),
                              padx=4, pady=3, takefocus=0,
                              disabledforeground='#c3cad2')
        clear_btn.pack(side='left')
        save_btn = tk.Button(btns, text='保存', bg=COLOR_HEADER, fg='white',
                             activebackground='#3a4856', activeforeground='white',
                             relief='flat', bd=0, font=('Microsoft YaHei UI', 10),
                             padx=20, pady=4, takefocus=0, disabledforeground='#c3cad2')
        save_btn.pack(side='right')
        cancel_btn = tk.Button(btns, text='取消', bg='#8894a2', fg='white',
                               activebackground='#77828f', activeforeground='white',
                               relief='flat', bd=0, font=('Microsoft YaHei UI', 10),
                               padx=20, pady=4, takefocus=0)
        cancel_btn.pack(side='right', padx=(0, 8))

        # ---- 内部逻辑 ----
        def _scores():
            return {k: st['vars'][k].get() for k in keys_all if k in st['vars']}

        def _complete():
            sc = _scores()
            return len(sc) == len(OPS_DIMS) and all(v in (2, 1, 0) for v in sc.values())

        def _is_dirty():
            return _scores() != st['orig'] or kind_var.get() != st['orig_kind']

        def _update_snapshot():
            snap_var.set(self._ops_snapshot_text(st['day']))

        def _refresh_visual():
            sc = _scores()
            for (key, score), b in score_btns.items():
                if sc.get(key) == score:
                    b.config(bg=SEL_BG[score], fg='white',
                             activebackground=SEL_BG[score], activeforeground='white')
                else:
                    b.config(bg=BTN_BG, fg=COLOR_TEXT, activebackground='#dde6f0',
                             activeforeground=COLOR_TEXT)
            for r, (arrow, tf, tlb, dlb) in enumerate(row_widgets):
                on = (r == st['active'])
                bg = '#eef3fb' if on else COLOR_PANEL
                arrow.config(text='▶' if on else '', bg=bg)
                for w in (tf, tlb, dlb):
                    w.config(bg=bg)
            for lab, kb in kind_btns.items():
                if kind_var.get() == lab:
                    kb.config(bg='#3a4856', fg='white', activebackground='#3a4856',
                              activeforeground='white')
                else:
                    kb.config(bg=BTN_BG, fg=COLOR_TEXT, activebackground='#dde6f0',
                              activeforeground=COLOR_TEXT)
            done = [v for v in sc.values() if v in (2, 1, 0)]
            total = sum(done)
            if len(done) < len(OPS_DIMS):
                total_var.set(f'已评 {len(done)}/{len(OPS_DIMS)} 项 · 当前合计 {total} 分')
                advice_var.set(f'还差 {len(OPS_DIMS) - len(done)} 项未选，选完才能保存')
                save_btn.config(state='disabled')
            else:
                total_var.set(f'合计 {total} / {OPS_MAX} 分（{_ops_verdict(total)}）')
                advice_var.set(_ops_advice(total, kind_var.get()))
                save_btn.config(state='normal')
            clear_btn.config(state='normal' if st.get('has_rec') else 'disabled')
            note = st.get('note', '')
            note_var.set(note)
            note_lb.config(fg='#1e8449' if note.startswith('已自动保存') else '#b03a37')

        def _load(day, note=''):
            try:
                d = datetime.strptime(day, '%Y-%m-%d').date()
            except (TypeError, ValueError):
                return
            st['day'] = day
            st['note'] = note
            rec = None
            for r in self.ops_history:
                if isinstance(r, dict) and str(r.get('date', '')) == day:
                    rec = r
                    break
            st['has_rec'] = rec is not None
            saved = (rec or {}).get('scores') or {}
            if rec is None and day == self.ops_today and not self.ops_scores_stale:
                # 兼容旧 复盘_ui.json：今日尚未写成记录的评分仍可带出
                saved = {k: v.get() for k, v in self.ops_vars.items()
                         if v.get() in (2, 1, 0)}
            kind0 = (rec or {}).get('kind') or self.ops_kind_var.get()
            if kind0 not in OPS_KINDS:
                kind0 = OPS_KINDS[1]
            st['vars'] = {}
            for key, _t, _o, _d in OPS_DIMS:
                val = saved.get(key, OPS_UNSCORED)
                if val not in (2, 1, 0):
                    val = OPS_UNSCORED
                st['vars'][key] = tk.IntVar(master=dlg, value=val)
            st['orig'] = _scores()
            st['orig_kind'] = kind0
            kind_var.set(kind0)
            # 初始激活行：第 1 个未评项，全部已评则定位第 1 项
            st['active'] = 0
            for i, (key, _t, _o, _d) in enumerate(OPS_DIMS):
                if st['orig'].get(key) == OPS_UNSCORED:
                    st['active'] = i
                    break
            wd = _weekday_cn(d)
            title_var.set(f'{day}（{wd}）市场环境评分'
                          + ('  ·  已保存' if st['has_rec'] else '  ·  未评'))
            dlg.title(f'{day}（{wd}）评分')
            i = st['days'].index(day) if day in st['days'] else -1
            prev_btn.config(state='normal' if i > 0 else 'disabled')
            next_btn.config(state='normal' if 0 <= i < len(st['days']) - 1 else 'disabled')
            _update_snapshot()
            _refresh_visual()

        def _close():
            st['closed'] = True
            self._ops_dlg_snapshot = None
            self._ops_dlg = None
            try:
                dlg.destroy()
            except Exception:
                pass

        def _save():
            if st.get('closed'):
                return False
            cur = st['day']
            if not _complete():
                st['note'] = f'还差 {len(OPS_DIMS) - len([v for v in _scores().values() if v in (2, 1, 0)])} 项未选，选完再保存'
                _refresh_visual()
                return False
            ok = self._save_ops_day(cur, _scores(), kind_var.get())
            if not ok:
                st['note'] = f'{cur} 是休市日，不能评分/写入记录'
                _refresh_visual()
                return False
            return True

        def _on_save_click():
            if _save():
                _close()

        def _on_clear_click():
            if st.get('closed') or not st.get('has_rec'):
                return
            if self._clear_ops_day(st['day']):
                _close()

        def _step(delta):
            if st.get('closed'):
                return
            cur = st['day']
            i = st['days'].index(cur) if cur in st['days'] else -1
            if i < 0:
                return
            j = i + delta
            if not (0 <= j < len(st['days'])):
                return
            note = ''
            # 已评完 5 项且有修改：先自动保存当前日，再翻页；未评完/未改动直接翻页
            if _complete() and _is_dirty():
                if _save():
                    note = f'已自动保存 {cur}'
            if st.get('closed'):
                return
            _load(st['days'][j], note)

        def _on_key_score(score):
            if st.get('closed'):
                return 'break'
            if 0 <= st['active'] < len(keys_all):
                _pick(keys_all[st['active']], score)
            return 'break'

        def _move(delta):
            if st.get('closed'):
                return 'break'
            st['active'] = max(0, min(len(keys_all) - 1, st['active'] + delta))
            _refresh_visual()
            return 'break'

        def _on_return(_e=None):
            if st.get('closed'):
                return 'break'
            if _complete():
                if _save():
                    _close()
            else:
                left = len(OPS_DIMS) - len([v for v in _scores().values() if v in (2, 1, 0)])
                st['note'] = f'还差 {left} 项未选，选完再按回车保存'
                _refresh_visual()
            return 'break'

        def _on_key_press(e):
            """数字键 2/1/0 盲打：主键盘与小键盘统一由 _ops_key_score 识别。"""
            if st.get('closed'):
                return None
            score = _ops_key_score(getattr(e, 'keysym', ''),
                                   getattr(e, 'char', ''),
                                   getattr(e, 'keycode', 0))
            if score is not None:
                return _on_key_score(score)
            return None

        save_btn.config(command=_on_save_click)
        cancel_btn.config(command=_close)
        clear_btn.config(command=_on_clear_click)
        prev_btn.config(command=lambda: _step(-1))
        next_btn.config(command=lambda: _step(1))
        dlg.protocol('WM_DELETE_WINDOW', _close)
        # 键盘：2/1/0（含小键盘，见 _on_key_press）、↑/↓、回车保存、Esc 取消
        dlg.bind('<KeyPress>', _on_key_press)
        dlg.bind('<Up>', lambda e: _move(-1))
        dlg.bind('<Down>', lambda e: _move(1))
        dlg.bind('<Return>', _on_return)
        dlg.bind('<KP_Enter>', _on_return)
        dlg.bind('<Escape>', lambda e: _close())

        self._ops_dlg_snapshot = _update_snapshot
        _load(day)
        dlg.update_idletasks()
        x = self.root.winfo_rootx() + max(
            0, (self.root.winfo_width() - dlg.winfo_width()) // 2)
        y = self.root.winfo_rooty() + max(
            0, (self.root.winfo_height() - dlg.winfo_height()) // 3)
        dlg.geometry(f'+{x}+{y}')
        dlg.grab_set()
        dlg.focus_force()

    def _save_ops_day(self, day, scores, kind):
        """写入某交易日的完整评分（同日覆盖）；今天同时同步主界面评分。返回是否写入。"""
        if day == self.ops_today:
            if not self.ops_trading:
                return False
            for k, v in self.ops_vars.items():
                v.set(scores.get(k, OPS_UNSCORED))
            self.ops_kind_var.set(kind)
            self._on_ops_score_change()   # 复用当日流程：落盘 ui_cfg + 记录 + 刷表/走势图
            return True
        total = sum(scores.values())
        self.ops_history = [r for r in self.ops_history
                            if str(r.get('date', '')) != day]
        self.ops_history.append({
            'date': day,
            'total': total,
            'verdict': _ops_verdict(total),
            'scores': dict(scores),
            'kind': kind,
            'ts': datetime.now(TZ).strftime('%Y-%m-%d %H:%M:%S'),
        })
        self.ops_history.sort(key=lambda r: str(r.get('date', '')))
        self.ops_history = self.ops_history[-OPS_HISTORY_MAX:]
        _save_ops_history(self.ops_history)
        self._refresh_ops_history()
        self._set_status(f'{day} 评分已保存：合计 {total} 分（{_ops_verdict(total)}）')
        return True

    def _clear_ops_day(self, day):
        """清除某交易日的评分记录（恢复未评状态）；若清除的是今天，同步重置 ui_cfg 今日评分。"""
        had = any(isinstance(r, dict) and str(r.get('date', '')) == day
                  for r in self.ops_history)
        if not had:
            return False
        self.ops_history = [r for r in self.ops_history
                            if not (isinstance(r, dict) and str(r.get('date', '')) == day)]
        _save_ops_history(self.ops_history)
        if day == self.ops_today:
            for v in self.ops_vars.values():
                v.set(OPS_UNSCORED)
            self.ui_cfg['ops_scores'] = {k: OPS_UNSCORED for k in self.ops_vars}
            self.ui_cfg['ops_scores_date'] = day
            _save_ui_config(self.ui_cfg)
        self._refresh_ops_history()
        self._set_status(f'{day} 评分记录已清除')
        return True

    def _ops_watch_day(self):
        """跨天检查（常驻挂机友好）：日期变了就重置评分并重新判定交易日。

        评分是按交易日评的：隔夜还挂着昨天的分数会误导当天是否出手，
        旧分数已在 复盘_评分记录.json 里留档，这里只清界面上的当前评分。
        """
        try:
            today = datetime.now(TZ).strftime('%Y-%m-%d')
            if today != self.ops_today:
                self.ops_today = today
                for v in self.ops_vars.values():
                    v.set(OPS_UNSCORED)
                self.ui_cfg['ops_scores'] = {k: OPS_UNSCORED for k in self.ops_vars}
                self.ui_cfg['ops_scores_date'] = today
                _save_ui_config(self.ui_cfg)
                # 记录表的"截至今天"变了：新交易日的行要出现在表里，走势图同步刷新
                self._refresh_ops_history()
                # 新的一天可能正好是周末/节假日：重新判定并同步顶部状态与今日评分按钮
                self._refresh_ops_trading_day()
                if self.cur_src == SRC_OPS:
                    if self.ops_trading:
                        self._set_status(
                            f'已跨天切换到 {today}：今日评分已重置，双击今日行或点【今日评分】打分')
                    else:
                        self._set_status(f'已跨天切换到 {today}：非交易日，今日不评分')
        except Exception as e:
            _log(f'ops watch day ERR {e}')
        finally:
            if not self._stop:
                self.root.after(300000, self._ops_watch_day)
