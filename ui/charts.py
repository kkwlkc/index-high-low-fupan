# -*- coding: utf-8 -*-
"""Canvas 折线图绘制与悬停读数：折线、25% 面积填充、末点高亮标签、悬停十字线与数值面板、重绘防抖。"""
from datetime import datetime

from .theme import COLOR_HIGH, COLOR_RED, SRC_INDEX, SRC_MARKET, SRC_OPS


class ChartsMixin:
    """Canvas 折线图绘制与悬停读数（由 gui.App 混入）：折线/25% 面积填充/末点高亮/十字线与数值面板。"""

    # ---------- 重绘防抖 ----------
    def _schedule_chart_redraw(self):
        """窗口拖动/缩放会连续触发多次 Configure，防抖 60ms 只重绘一次"""
        if self._chart_job:
            self.root.after_cancel(self._chart_job)
        self._chart_job = self.root.after(60, self._redraw_charts)

    def _schedule_market_redraw(self):
        """大盘视图（表格+折线图）重绘防抖：按当前 Canvas 宽度拉伸列宽重绘"""
        if self._market_job:
            self.root.after_cancel(self._market_job)
        self._market_job = self.root.after(60, self._render_market)

    def _schedule_margin_redraw(self):
        """两融折线图重绘防抖（窗口缩放/拖动会连续触发 Configure）"""
        if self._margin_job:
            self.root.after_cancel(self._margin_job)
        self._margin_job = self.root.after(60, self._redraw_margin_charts)

    def _schedule_ops_chart_redraw(self):
        """操作页评分走势图重绘防抖（窗口缩放/拖动连续触发 Configure，60ms 合并一次）"""
        job = getattr(self, '_ops_job', None)
        if job:
            try:
                self.root.after_cancel(job)
            except Exception:
                pass
        self._ops_job = self.root.after(60, self._redraw_ops_chart)

    # ---------- 折线图 ----------
    def _redraw_ops_chart(self, event=None):
        """操作页右侧「市场环境评分走势」：仅取已评分交易日（日期升序），
        受顶部工具栏图表周期 self.chart_days 控制；固定纵轴 0~10 分并画
        5 分投入线 / 2 分试错线；无任何评分记录时在画布居中画灰色占位提示。"""
        if self.cur_src != SRC_OPS:
            return
        view = getattr(self, 'ops_view', None) or {}
        canvas = view.get('chart')
        if canvas is None:
            return
        canvas.delete('all')
        self._chart_meta.pop(canvas, None)
        if canvas.winfo_width() < 60 or canvas.winfo_height() < 60:
            # 画布尚未完成布局（首次切到操作页）：延迟重绘，避免空白
            self.root.after(80, self._redraw_ops_chart)
            return
        from .ops_view import OPS_MAX          # 局部导入：charts 顶层不反向依赖 ops_view
        recs = []
        for r in self.ops_history:
            if not isinstance(r, dict):
                continue
            d = str(r.get('date', ''))
            try:
                datetime.strptime(d, '%Y-%m-%d')
            except ValueError:
                continue
            total = r.get('total')
            if d <= self.ops_today and isinstance(total, (int, float)) \
                    and not isinstance(total, bool):
                recs.append((d, float(total)))
        recs.sort(key=lambda x: x[0])
        if not recs:
            w, h = canvas.winfo_width(), canvas.winfo_height()
            canvas.create_text(w / 2, h / 2,
                               text='暂无评分记录，双击左侧交易日开始打分',
                               fill='#9aa5b1', font=('Microsoft YaHei UI', 10))
            return
        recs = recs[-self.chart_days:]
        dates = [d for d, _v in recs]
        vals = [v for _d, v in recs]
        self._draw_line(canvas, dates, [vals], ['评分'], [COLOR_HIGH],
                        title='市场环境评分走势（满分 10 分）', area=True,
                        y_range=(0, OPS_MAX),
                        hlines=[(5, COLOR_RED, '投入线 5'), (2, '#6b7684', '试错线 2')])
        meta = self._chart_meta.get(canvas)
        if meta is not None and len(dates) == 1:
            # 只有 1 个已评交易日：_draw_line 的折线/末点逻辑需要至少 2 个点，
            # 这里补画一个圆点与数值标签，避免首条记录时图上看不见任何数据
            x = meta['ml'] + meta['pw'] / 2
            span = meta['vmax'] - meta['vmin']
            if span > 0:
                y = meta['mt'] + meta['ph'] - meta['ph'] * (vals[0] - meta['vmin']) / span
                canvas.create_oval(x - 3, y - 3, x + 3, y + 3,
                                   fill=COLOR_HIGH, outline='white')
                canvas.create_text(x + 8, y - 12, text=self._fmt_chart_val(vals[0]),
                                   anchor='w', font=('Microsoft YaHei UI', 9, 'bold'),
                                   fill=COLOR_HIGH)

    def _redraw_market_charts(self, event=None):
        """大盘视图两张折线图：最高板（非ST）+ 连板家数（左=最早，右=最新）"""
        if self.cur_src != SRC_MARKET:
            return
        view = self._current_view()
        if 'chart_hlb' not in view or 'chart_lb' not in view:
            return
        result = self._current_result()
        ch, cl = view['chart_hlb'], view['chart_lb']
        ch.delete('all')
        cl.delete('all')
        self._chart_meta.pop(ch, None)
        self._chart_meta.pop(cl, None)
        if result is None or not result['days']:
            return
        # 折线图画布尚未完成布局（首次启动）时延迟重绘，避免空白
        if view['chart_hlb'].winfo_width() < 60 or view['chart_hlb'].winfo_height() < 60:
            self.root.after(80, self._redraw_market_charts)
            return
        days = list(result['days'])[-self.chart_days:]
        dates = [d['date'] for d in days]
        hlb = [d.get('high_lb', 0) for d in days]
        lb = [d.get('lb', 0) for d in days]
        self._draw_line(ch, dates, [hlb], ['最高板'],
                        ['#d0342c'], title='最高板（非ST）', floor_zero=True)
        self._draw_line(cl, dates, [lb], ['连板'],
                        ['#1f4e9c'], title='连板家数', floor_zero=True)

    def _on_chart_days_change(self):
        """图表周期切换：30/60/90 个交易日或全部，作用于四个数据源的全部折线图（含操作页评分走势）"""
        v = self.chart_days_combo.get()
        self.chart_days = {'30日': 30, '60日': 60, '90日': 90}.get(v, 10 ** 9)
        self._redraw_charts()
        self._redraw_block_charts()
        self._redraw_margin_charts()
        self._redraw_market_charts()
        self._redraw_ops_chart()

    def _schedule_block_redraw(self):
        """板块折线图随窗口缩放重绘（60ms 防抖，同其他图表策略一致）"""
        if self._block_job is not None:
            self.root.after_cancel(self._block_job)
        self._block_job = self.root.after(60, self._redraw_block_charts)

    def _redraw_block_charts(self):
        """板块 OBV 趋势：剔除后强势数 / 被剔除数（站上60日线）"""
        result = self.block_result
        view = self.block_view
        c1, c2 = view['chart_strong'], view['chart_above60']
        c1.delete('all')
        c2.delete('all')
        self._chart_meta.pop(c1, None)
        self._chart_meta.pop(c2, None)
        if result is None or not result['days']:
            return
        days = list(result['days'])[-self.chart_days:]
        dates = [d['date'] for d in days]
        self._draw_line(c1, dates, [[d['obv_strong'] for d in days]],
                        ['OBV强势数(剔除后)'], [COLOR_RED],
                        'OBV强势板块数（剔除60日线上方）', floor_zero=True, area=True)
        self._draw_line(c2, dates, [[d['obv_strong_above60'] for d in days]],
                        ['被剔除数'], [COLOR_HIGH],
                        '被剔除板块数（站上60日线）', floor_zero=True, area=True)

    def _redraw_charts(self, event=None):
        """指数子选项卡内两张折线图：创新高/新低数量（红/绿）+ 基差。
        仅指数源使用 high/low/basis 日结构；板块/大盘/两融各有独立重绘函数，
        误入时会因 d['high'] 键不存在抛 KeyError，故在入口按数据源隔离。"""
        if self.cur_src != SRC_INDEX:
            return
        view = self._current_view()
        if 'chart1' not in view or 'chart2' not in view:
            return
        result = self._current_result()
        c1, c2 = view['chart1'], view['chart2']
        c1.delete('all')
        c2.delete('all')
        self._chart_meta.pop(c1, None)
        self._chart_meta.pop(c2, None)
        if result is None or not result['days']:
            return
        # 折线图 x 轴按日期正序（左=最早，右=最新）；显示窗口由工具栏 chart_days 决定；表格仍保持最新在最上方
        days = list(result['days'])[-self.chart_days:]
        dates = [d['date'] for d in days]
        highs = [len(d['high']) for d in days]
        lows = [len(d['low']) for d in days]
        self._draw_line(c1, dates, [highs, lows], ['创新高', '创新低'],
                        ['#d0342c', '#1e8a3c'], title='创新高 / 创新低数量',
                        floor_zero=True)
        v_dates, bases = [], []
        for d in days:
            b = d.get('basis')
            if b is not None:
                v_dates.append(d['date'])
                bases.append(b)
        self._draw_line(c2, v_dates, [bases], ['基差'],
                        ['#1f4e9c'], title='基差')

    def _redraw_margin_charts(self):
        """两融折线图：左=三市合计融资余额走势，右=较前一日增减"""
        result = self.margin_result
        view = self.margin_view
        c1, c2 = view['chart1'], view['chart2']
        c1.delete('all')
        c2.delete('all')
        self._chart_meta.pop(c1, None)
        self._chart_meta.pop(c2, None)
        if result is None or not result['days']:
            return
        days = list(result['days'])[-self.chart_days:]
        t_dates, totals = [], []
        g_dates, chgs = [], []
        for d in days:
            if d['total'] is not None:
                t_dates.append(d['date'])
                totals.append(d['total'])
            if d['chg'] is not None:
                g_dates.append(d['date'])
                chgs.append(d['chg'])
        self._draw_line(c1, t_dates, [totals], ['合计融资余额'],
                        ['#1f4e9c'], title='沪深京融资余额合计（亿元）')
        self._draw_line(c2, g_dates, [chgs], ['较前一日'],
                        ['#d0342c'], title='融资余额日增减（亿元）', bold_zero=True)

    def _draw_line(self, canvas, dates, series_list, labels, colors, title='',
                   floor_zero=False, bold_zero=False, area=False,
                   y_range=None, hlines=None):
        """在 Canvas 上绘制单张折线图（传统 Windows 风格：白底、灰色网格、坐标轴）

        floor_zero=True 用于数量类指标（创新高/新低数量、最高板、连板家数）：
        纵轴下界固定为 0。原实现统一在最小值下留 8% 余量，当最小值为 0 时
        会算出负刻度（如 -8），而数量不可能为负。

        area=True 且单序列时，在折线下方填充淡色面积区域（25% 抖动半透明）。
        所有图统一带末点高亮圆点 + 最新数值标签。

        y_range=(lo, hi)：可选，固定纵轴范围（如操作页评分走势固定 0~10 分），
            为 None 时沿用原有"按数据最小/最大值 ±8% 余量"的自适应范围。
        hlines=[(值, 颜色, 文字), ...]：可选，画水平参考阈值线（虚线 + 右端标签），
            仅在值落在当前纵轴范围内时绘制；为 None 时行为与原实现完全一致。
        """
        # 旧悬停元数据先行失效：本次未成功绘制（尺寸不足/无数据）时，
        # 避免悬停提示引用过期的坐标变换与数值
        self._chart_meta.pop(canvas, None)
        w, h = canvas.winfo_width(), canvas.winfo_height()
        if w < 60 or h < 60:
            return
        ml, mr, mt, mb = 44, 12, 24, 26
        pw, ph = w - ml - mr, h - mt - mb
        if pw <= 0 or ph <= 0:
            return
        if title:
            canvas.create_text(w / 2, 12, text=title,
                               font=('Microsoft YaHei UI', 9, 'bold'), fill='#333333')
        all_vals = [v for s in series_list for v in s]
        if not all_vals or not dates:
            return
        vmin, vmax = min(all_vals), max(all_vals)
        if y_range and len(y_range) == 2 and y_range[1] > y_range[0]:
            # 固定纵轴范围（如评分 0~10 分）：不做 ±8% 留白，刻度稳定不随数据抖动
            vmin, vmax = float(y_range[0]), float(y_range[1])
        else:
            if vmin == vmax:
                vmin -= 1
                vmax += 1
            pad = (vmax - vmin) * 0.08
            vmin -= pad
            vmax += pad
            if floor_zero:
                vmin = 0.0
        n = len(dates)
        for i in range(6):
            y = mt + ph - ph * i / 5
            val = vmin + (vmax - vmin) * i / 5
            # bold_zero：仅把 0 刻度的文字加粗加深，让它更醒目（不是 0 轴，不动网格线）
            is_zero = bold_zero and abs(val) < max(abs(vmax), abs(vmin)) * 1e-6 + 1e-9
            canvas.create_line(ml, y, w - mr, y, fill='#e8e8e8')
            canvas.create_text(ml - 5, y, text=f'{val:.0f}', anchor='e',
                               font=('Microsoft YaHei UI', 9, 'bold') if is_zero
                               else ('Microsoft YaHei UI', 8),
                               fill='#333333' if is_zero else '#666666')
        # 水平参考阈值线（虚线 + 右端标签）：在网格之后、折线之前画，避免盖住曲线
        if hlines:
            for item in hlines:
                try:
                    lv, lcolor, ltext = item[0], item[1], item[2]
                    lv = float(lv)
                except (TypeError, ValueError, IndexError):
                    continue
                if vmax <= vmin or not (vmin <= lv <= vmax):
                    continue
                yh = mt + ph - ph * (lv - vmin) / (vmax - vmin)
                canvas.create_line(ml, yh, w - mr, yh, fill=lcolor, dash=(4, 3))
                if ltext:
                    # 标签放左侧：右侧留给末点高亮圆点/最新值标签，避免互相遮挡
                    canvas.create_text(ml + 6, yh - 8, text=str(ltext), anchor='w',
                                       font=('Microsoft YaHei UI', 8), fill=lcolor)
        # 0 位置的粗基准线 + 加粗的 0 标签（在折线之前画，避免盖住曲线）
        if bold_zero and vmin < 0 < vmax:
            span = vmax - vmin
            y0 = mt + ph - ph * (0 - vmin) / span
            canvas.create_line(ml, y0, w - mr, y0, fill='#999999', width=1.6)
            on_scale = any(abs(vmin + span * i / 5) < span * 0.02 for i in range(6))
            if not on_scale:      # 等分刻度未必落在 0 上（如 -358/…/188），补标一个
                canvas.create_text(ml - 5, y0, text='0', anchor='e',
                                   font=('Microsoft YaHei UI', 9, 'bold'), fill='#333333')
        # x 轴日期刻度：短格式(8-26)+刻度短线，均匀抽稀且首尾必取，避免拥挤
        def _fmt_date(d):
            s = str(d)
            parts = s.split('-') if '-' in s else []
            if len(parts) == 3:
                return f'{int(parts[1])}-{int(parts[2])}'
            return s

        max_labels = 7
        if n <= max_labels:
            idxs = list(range(n))
        else:
            idxs = sorted(set([0, n - 1] +
                              [int(round((n - 1) * k / (max_labels - 1)))
                               for k in range(1, max_labels - 1)]))
        for i in idxs:
            x = ml + pw * i / (n - 1) if n > 1 else ml + pw / 2
            canvas.create_line(x, h - mb, x, h - mb + 4, fill='#999999')
            canvas.create_text(x, h - mb + 10, text=_fmt_date(dates[i]),
                               font=('Microsoft YaHei UI', 8), fill='#4a5a6a')
        canvas.create_line(ml, mt, ml, h - mb, fill='#999999')
        canvas.create_line(ml, h - mb, w - mr, h - mb, fill='#999999')
        for series, label, color in zip(series_list, labels, colors):
            pts = []
            for i, v in enumerate(series):
                x = ml + pw * i / (n - 1) if n > 1 else ml + pw / 2
                y = mt + ph - ph * (v - vmin) / (vmax - vmin)
                pts.extend([x, y])
            if area and len(series_list) == 1 and len(pts) >= 4:
                # 面积填充：折线下方到 x 轴的淡色区域；先画面积再画折线，
                # 25% 抖动半透明，网格线与轴线仍可见
                poly = [pts[0], h - mb] + pts + [pts[-2], h - mb]
                canvas.create_polygon(*poly, fill=color, outline='', stipple='gray25')
            if len(pts) >= 4:
                canvas.create_line(*pts, fill=color, width=1.6, smooth=True)
        # 末点高亮 + 最新值标签：最新交易日数值一眼可读，不必再对照表格
        if n >= 2:
            for series, color in zip(series_list, colors):
                if not series:
                    continue
                v = series[-1]
                x = ml + pw
                y = mt + ph - ph * (v - vmin) / (vmax - vmin)
                canvas.create_oval(x - 3, y - 3, x + 3, y + 3, fill=color, outline='white')
                ty = y - 12 if y > mt + 22 else y + 12
                canvas.create_text(x - 8, ty, text=self._fmt_chart_val(v), anchor='e',
                                   font=('Microsoft YaHei UI', 9, 'bold'), fill=color)
        lx, ly = ml + 6, mt + 4
        for label, color in zip(labels, colors):
            canvas.create_line(lx, ly + 4, lx + 18, ly + 4, fill=color, width=2)
            canvas.create_text(lx + 22, ly + 4, text=label, anchor='w',
                               font=('Microsoft YaHei UI', 8), fill='#333333')
            lx += 22 + len(label) * 12 + 12
        # 悬停取值元数据：注册坐标变换与序列值，供 _on_chart_motion 绘制
        # 十字线 + 数值面板（所有走 _draw_line 的折线图自动获得该能力）
        self._chart_meta[canvas] = {
            'dates': dates, 'series': list(zip(series_list, labels, colors)),
            'ml': ml, 'mt': mt, 'pw': pw, 'ph': ph,
            'vmin': vmin, 'vmax': vmax,
        }
        canvas.bind('<Motion>', self._on_chart_motion)
        canvas.bind('<Leave>', lambda e, c=canvas: self._on_chart_leave(c))

    # ---------- 折线图悬停取值 ----------
    @staticmethod
    def _fmt_chart_val(v):
        """悬停数值格式：整数不带小数点，其余保留2位（千分位）"""
        if v is None:
            return '-'
        if abs(v - round(v)) < 1e-9:
            return f'{round(v):,d}'
        return f'{v:,.2f}'

    def _on_chart_leave(self, canvas):
        """移出折线图：清除十字线与数值面板"""
        canvas.delete('tooltip')

    def _on_chart_motion(self, event):
        """折线图悬停：竖向十字线吸附最近交易日 + 各序列标记点 + 数值面板。
        原来看图只能目测网格估算数值，复盘时想确认某个具体日期的数值
        只能对照表格逐行找；悬停即读数后（新高达 32 只这类问题）一眼可得。"""
        canvas = event.widget
        meta = self._chart_meta.get(canvas)
        if not meta:
            return
        dates = meta['dates']
        n = len(dates)
        if not n:
            return
        f = self._tip_font
        if f is None:
            return
        ml, mt, pw, ph = meta['ml'], meta['mt'], meta['pw'], meta['ph']
        span = meta['vmax'] - meta['vmin']
        if span <= 0:
            return
        if n > 1:
            i = int(round((event.x - ml) / pw * (n - 1)))
            i = max(0, min(n - 1, i))
            x = ml + pw * i / (n - 1)
        else:
            i, x = 0, ml + pw / 2
        canvas.delete('tooltip')
        canvas.create_line(x, mt, x, mt + ph, fill='#4a6ea9', dash=(2, 3),
                           tags=('tooltip',))
        lines = [str(dates[i])]
        for series, label, color in meta['series']:
            v = series[i] if i < len(series) else None
            if v is not None:
                y = mt + ph - ph * (v - meta['vmin']) / span
                canvas.create_oval(x - 3, y - 3, x + 3, y + 3, fill=color,
                                   outline='white', tags=('tooltip',))
            lines.append(f'{label}：{self._fmt_chart_val(v)}')
        # 数值面板放绘图区右上角（左上角有图例，跟随光标则容易被画布边缘裁剪）
        lh = f.metrics('linespace') + 2
        bw = max(f.measure(s) for s in lines) + 16
        bx = max(ml + 4, ml + pw - bw - 8)
        by = mt + 6
        canvas.create_rectangle(bx, by, bx + bw, by + lh * len(lines) + 6,
                                fill='#fffef2', outline='#b8b89a', tags=('tooltip',))
        for k, s in enumerate(lines):
            canvas.create_text(bx + 8, by + 5 + lh * k + lh / 2, text=s,
                               anchor='w', font=f, fill='#1c1f26', tags=('tooltip',))
