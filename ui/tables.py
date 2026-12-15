# -*- coding: utf-8 -*-
"""Treeview 通用体验（隔行底色/表头排序/右键复制）与大盘 Canvas 表格、行悬停/点击、大盘明细弹窗。"""
import threading
import traceback
import tkinter as tk
from tkinter import ttk

import server  # 复用计算核心

from .theme import COLOR_HEADER, COLOR_LOW, COLOR_PANEL, COLOR_RED, COLOR_TEXT, COLOR_TOOLBAR, MARKET_COLS, MARKET_HEAD_H, MARKET_ROW_H, SRC_MARKET, _log


class TablesMixin:
    """表格通用体验与大盘 Canvas 表格（由 gui.App 混入）：隔行底色、表头排序、右键复制、大盘表格与明细弹窗。"""

    # ---------- 表格通用体验：隔行底色 / 表头排序 / 右键复制 ----------
    @staticmethod
    def _stripe(tree):
        """按当前行序重设隔行底色标签（保留行上已有的前景色等其它标签）"""
        for i, iid in enumerate(tree.get_children('')):
            tags = [t for t in tree.item(iid, 'tags') or [] if t != 'odd']
            if i % 2 == 1:
                tags.append('odd')
            tree.item(iid, tags=tags)

    def _attach_sort(self, tree):
        """表头点击排序：自动识别数值列（缺失值'-'排在末尾），再点一次反向"""
        for col in tree['columns']:
            tree.heading(col, command=lambda c=col, t=tree: self._sort_tree(t, c))

    def _sort_tree(self, tree, col):
        items = tree.get_children('')
        if not items:
            return
        # 以控件对象本身为键（而非 id()）：大盘明细弹窗的 Treeview 会频繁
        # 创建销毁，id 被新控件复用时，旧排序状态会污染新表格的表头文字还原
        orig = self._sort_orig.setdefault(tree, {})
        if col not in orig:
            orig[col] = tree.heading(col, 'text')
        state = self._sort_state.setdefault(tree, {})
        prev = state.get('last')
        if prev and prev != col:
            tree.heading(prev, text=orig.get(prev, prev))
        desc = not state.get(col, False)
        state[col] = desc
        state['last'] = col
        tree.heading(col, text=f'{orig[col]}{" ▼" if desc else " ▲"}')

        def _key(iid):
            s = str(tree.set(iid, col)).replace(',', '').replace('%', '').strip()
            if s in ('', '-'):
                return (0, 0)
            try:
                return (1, float(s))
            except ValueError:
                return (2, s)

        for idx, iid in enumerate(sorted(items, key=_key, reverse=desc)):
            tree.move(iid, '', idx)      # move 而非重建：保留选中状态与前景色标签
        self._stripe(tree)

    def _reset_sort(self, tree):
        """数据重渲染后清除排序箭头（行序已恢复为数据序，箭头不再成立）"""
        orig = self._sort_orig.get(tree) or {}
        state = self._sort_state.get(tree)
        if not state:
            return
        last = state.get('last')
        if last and last in orig:
            tree.heading(last, text=orig[last])
        state.pop('last', None)

    def _attach_copy_menu(self, tree):
        """右键菜单 / Ctrl+C 复制选中行（制表符分隔，可直接粘贴进 Excel）"""
        def _do_copy(_e=None):
            sel = tree.selection()
            if not sel:
                return
            lines = ['\t'.join(str(v) for v in tree.item(i, 'values')) for i in sel]
            self.root.clipboard_clear()
            self.root.clipboard_append('\n'.join(lines))
            self._set_status(f'已复制 {len(sel)} 行到剪贴板')
            return 'break'

        menu = tk.Menu(tree, tearoff=0)
        menu.add_command(label='复制选中行 (Ctrl+C)', command=_do_copy)

        def _popup(e):
            iid = tree.identify_row(e.y)
            if iid and iid not in tree.selection():
                tree.selection_set(iid)
            try:
                menu.tk_popup(e.x_root, e.y_root)
            finally:
                menu.grab_release()

        tree.bind('<Button-3>', _popup)
        tree.bind('<Control-c>', _do_copy)

    def _render_market(self):
        """大盘视图：12列每日情绪统计表直接绘制在 Canvas 上
        （表头深色，数据行红绿着色，最新日期在最上面，隔行底色）"""
        if self.cur_src != SRC_MARKET:
            return
        view = self._current_view()
        canvas = view['canvas']
        result = self._current_result()
        if result is None:
            # 数据未就绪/已失败：在表格区绘制可读提示。
            # 原实现直接清空画布，用户看到纯白区域无法区分"正在加载"与"加载失败"。
            # 同时清掉旧行命中数据：否则加载失败后悬停高亮/点击仍会命中
            # 上一次渲染的日期行，弹出已不属于当前状态的明细
            self._market_days = None
            if canvas.winfo_width() < 2 or canvas.winfo_height() < 2:
                self.root.after(80, self._render_market)
                return
            ph_key = ('placeholder', canvas.winfo_width(), canvas.winfo_height(),
                      self.market_loading, self.market_err, self.db_err)
            if ph_key != self._market_key:
                canvas.delete('all')
                self._draw_market_placeholder(canvas)
                self._market_key = ph_key
            return
        # 数据对象与画布尺寸均未变化时跳过重绘（窗口拖动不再反复全量重画）。
        # 注意：这里必须叫 cache_key。原实现用 key 命名，随后被下方列元组的解包变量
        # key 覆盖，导致最后写入 self._market_key 的是最后一个列名（'high_lb'），
        # 缓存键永远匹配不上，去重优化彻底失效、每次刷新都全量重绘。
        cache_key = (id(result), canvas.winfo_width(), canvas.winfo_height())
        if cache_key == self._market_key:
            return
        if canvas.winfo_width() < 2 or canvas.winfo_height() < 2:
            # 首次启动窗口尚未完成布局时 winfo_width 会返回 1（未映射），
            # 此时绘制内容落在不可见区域导致空白；延迟到布局完成后重绘
            self.root.after(80, self._render_market)
            return
        canvas.delete('all')
        self._market_hover_row = -1
        canvas.config(cursor='')
        F = ('Microsoft YaHei UI', 10)
        FB = ('Microsoft YaHei UI', 10, 'bold')
        HEAD_H, ROW_H = MARKET_HEAD_H, MARKET_ROW_H
        total_w = sum(w for _, _, w, _ in MARKET_COLS)
        days = list(reversed(result['days']))  # 最新在最上方
        self._market_days = days  # 供行点击命中检测（最新在索引0）
        total_h = HEAD_H + ROW_H * len(days)
        # 窗口比表格宽时按比例拉伸列宽铺满，避免右侧留白
        cw = canvas.winfo_width()
        factor = max(1.0, cw / total_w) if total_w else 1.0
        xs, widths, x = [], [], 0.0
        for _, _, w, _ in MARKET_COLS:
            cw0 = w * factor
            xs.append(x)
            widths.append(cw0)
            x += cw0
        # 表头行（先画深色背景矩形，再画白色表头文字；缺背景矩形会让白字溶于白底）
        canvas.create_rectangle(0, 0, x, HEAD_H, fill=COLOR_HEADER, outline='')
        for (col_key, head, _w, _fg), x0, cw0 in zip(MARKET_COLS, xs, widths):
            canvas.create_text(x0 + cw0 / 2, HEAD_H / 2, text=head,
                               fill='white', font=FB)
        # 数据行，隔行浅灰底
        for r, day in enumerate(days):
            y0 = HEAD_H + r * ROW_H
            bg = 'white' if r % 2 == 0 else '#f2f5f8'
            canvas.create_rectangle(0, y0, x, y0 + ROW_H, fill=bg, outline='')
            prev_vol = days[r + 1].get('vol') if r + 1 < len(days) else None
            for (col_key, _head, _w, _fg), x0, cw0 in zip(MARKET_COLS, xs, widths):
                v = day.get(col_key)
                if col_key == 'vol':
                    txt = '-' if v is None else f'{v:.2f}'
                elif col_key == 'date':
                    parts = str(v).split('-')
                    txt = (f'{int(parts[0])}/{int(parts[1])}/{int(parts[2])}'
                           if len(parts) == 3 else str(v))
                else:
                    txt = '-' if v is None else str(v)
                # 红盘/绿盘数量超过 3000 时给单元格加底色
                try:
                    n = int(v)
                    if col_key == 'red' and n > 3000:
                        canvas.create_rectangle(x0, y0, x0 + cw0, y0 + ROW_H,
                                                fill='#ffd9d9', outline='')
                    elif col_key == 'green' and n > 3000:
                        canvas.create_rectangle(x0, y0, x0 + cw0, y0 + ROW_H,
                                                fill='#c9ecc9', outline='')
                    elif col_key == 'lb':
                        canvas.create_rectangle(x0, y0, x0 + cw0, y0 + ROW_H,
                                                fill='#fff59d', outline='')
                except (TypeError, ValueError):
                    pass
                # 非一字涨停=红字，跌停=绿字，其余列黑字；成交总额比昨日增红减绿
                if col_key == 'vol' and v is not None and prev_vol is not None:
                    if v > prev_vol:
                        fill = COLOR_RED
                    elif v < prev_vol:
                        fill = COLOR_LOW
                    else:
                        fill = 'black'
                elif col_key == 'fzt':
                    fill = COLOR_RED
                elif col_key == 'dt':
                    fill = COLOR_LOW
                else:
                    fill = 'black'
                canvas.create_text(x0 + cw0 / 2, y0 + ROW_H / 2, text=txt,
                                   fill=fill, font=F)
        canvas.configure(scrollregion=(0, 0, x, total_h))
        canvas.yview_moveto(0)
        self._market_width = x
        self._market_key = cache_key
        self._redraw_market_charts()

    def _draw_market_placeholder(self, canvas):
        """数据未就绪时在表格区显示状态提示：加载中 / 加载失败（含原因）/ 暂无数据。"""
        w = max(canvas.winfo_width(), 200)
        if self.db_err:
            title, sub, color = '数据库初始化失败', self.db_err, COLOR_RED
        elif self.market_err:
            title, sub, color = '数据加载失败', f'{self.market_err}（可点【立即刷新】重试）', COLOR_RED
        elif self.market_loading:
            title, sub, color = '正在加载数据…', '首次打开或需联网补齐时约 1~3 分钟，请稍候', COLOR_HEADER
        else:
            title, sub, color = '暂无数据', '请点击工具栏【立即刷新】', COLOR_HEADER
        canvas.create_text(w / 2, 48, text=title,
                           font=('Microsoft YaHei UI', 12, 'bold'), fill=color)
        canvas.create_text(w / 2, 78, text=sub,
                           font=('Microsoft YaHei UI', 9), fill='#666666')
        canvas.configure(scrollregion=(0, 0, w, 110))

    def _on_market_row_click(self, event):
        """大盘表格行点击：按 y 坐标命中数据行，弹出当日涨停/跌停/炸板/连板明细窗口"""
        if self.cur_src != SRC_MARKET or not getattr(self, '_market_days', None):
            return
        canvas = self._current_view()['canvas']
        y = canvas.canvasy(event.y)  # 换算画布坐标，兼容纵向滚动
        HEAD_H, ROW_H = MARKET_HEAD_H, MARKET_ROW_H
        if y < HEAD_H:
            return
        r = int((y - HEAD_H) // ROW_H)
        if 0 <= r < len(self._market_days):
            self._show_market_detail(self._market_days[r]['date'])

    def _on_market_hover(self, event):
        """大盘表格行悬停高亮 + 手型光标：提示整行可点击查看当日明细。
        高亮矩形画在文字之上、用 50% 抖动位图（stipple）半透明着色，
        行内文字仍清晰可读。"""
        if self.cur_src != SRC_MARKET:
            return
        canvas = self._current_view()['canvas']
        if event is None or not getattr(self, '_market_days', None):
            self._market_hover_clear(canvas)
            return
        y = canvas.canvasy(event.y)
        r = int((y - MARKET_HEAD_H) // MARKET_ROW_H) if y >= MARKET_HEAD_H else -1
        if not (0 <= r < len(self._market_days)):
            self._market_hover_clear(canvas)
            return
        if r == self._market_hover_row:
            return
        self._market_hover_row = r
        canvas.delete('hover')
        y0 = MARKET_HEAD_H + r * MARKET_ROW_H
        canvas.create_rectangle(0, y0, max(self._market_width, canvas.winfo_width()),
                                y0 + MARKET_ROW_H, fill='#bcd4ea', outline='#7f9cc0',
                                stipple='gray50', tags=('hover',))
        canvas.config(cursor='hand2')

    def _market_hover_clear(self, canvas):
        """清除悬停高亮（移出表格/数据重绘时）"""
        if self._market_hover_row != -1:
            self._market_hover_row = -1
            canvas.delete('hover')
            canvas.config(cursor='')

    def _show_market_detail(self, date_str):
        """大盘某交易日明细弹窗：涨停/连板/跌停/炸板四页签（连板=涨停中连续涨停>=2）。
        后台线程查 server.get_market_day_detail（缓存命中秒出，首次联网较慢）"""
        win = tk.Toplevel(self.root)
        win.title(f'大盘明细 {date_str}')
        win.geometry('780x540')
        win.transient(self.root)
        nb = ttk.Notebook(win)
        nb.pack(fill='both', expand=True, padx=8, pady=(8, 2))
        spec = [('涨停', ('code', 'name', 'lb', 'xtype')),
                ('连板', ('code', 'name', 'lb')),
                ('跌停', ('code', 'name')),
                ('炸板', ('code', 'name'))]
        headers = {'code': '代码', 'name': '名称', 'lb': '连板天数', 'xtype': '涨停类型'}
        widths = {'code': 100, 'name': 130, 'lb': 90, 'xtype': 200}
        trees = {}
        for label, cols in spec:
            f = tk.Frame(nb, bg=COLOR_PANEL)
            nb.add(f, text=label)
            tv = ttk.Treeview(f, columns=cols, show='headings')
            for c in cols:
                tv.heading(c, text=headers[c])
                tv.column(c, width=widths[c], anchor='center')
            vsb = ttk.Scrollbar(f, orient='vertical', command=tv.yview)
            tv.configure(yscrollcommand=vsb.set)
            tv.pack(side='left', fill='both', expand=True)
            vsb.pack(side='right', fill='y')
            tv.tag_configure('odd', background='#f2f5f8')
            self._attach_sort(tv)
            self._attach_copy_menu(tv)
            trees[label] = tv
        status = tk.Label(win, text='正在加载明细（首次联网约10秒）…', anchor='w',
                          bg=COLOR_TOOLBAR, fg=COLOR_TEXT,
                          font=('Microsoft YaHei UI', 9))
        status.pack(fill='x', side='bottom')

        def _on_win_close():
            # 弹窗销毁前清掉其表格的排序状态：字典以控件为键会一直引用已销毁
            # 的 Treeview，长开会话反复开弹窗会缓慢累积内存
            try:
                for tv in trees.values():
                    self._sort_state.pop(tv, None)
                    self._sort_orig.pop(tv, None)
            except Exception:
                pass
            win.destroy()

        win.protocol('WM_DELETE_WINDOW', _on_win_close)

        def _load():
            try:
                d = server.get_market_day_detail(date_str)
            except Exception:
                _log(f'market_detail {date_str} ERR\n{traceback.format_exc()}')
                d = None
            self._ui_call(lambda: _fill(d))

        def _fill(d):
            # 弹窗可能在后台查询期间被用户关闭：此时 treeview/status 已被销毁，
            # 再访问会抛 TclError("invalid command name")。先判活，避免异步回调竞态。
            if not win.winfo_exists():
                return
            if d is None:
                status.config(text=f'{date_str} 明细查询失败，请稍后重试')
                return
            if d.get('skip'):
                status.config(text=f'{date_str} 非交易日，无明细数据')
                return
            for zt in d['zt']:
                trees['涨停'].insert('', 'end',
                                     values=(zt['code'], zt['name'], zt['lb_days'], zt['xtype']))
            for zt in sorted((x for x in d['zt'] if x['lb_days'] >= 2),
                             key=lambda x: (-x['lb_days'], x['code'])):
                trees['连板'].insert('', 'end',
                                     values=(zt['code'], zt['name'], zt['lb_days']))
            for it in d['dt']:
                trees['跌停'].insert('', 'end', values=(it['code'], it['name']))
            for it in d['zb']:
                trees['炸板'].insert('', 'end', values=(it['code'], it['name']))
            for tv in trees.values():
                self._stripe(tv)
                self._reset_sort(tv)
            status.config(text=f'{date_str}：涨停 {len(d["zt"])} / 跌停 {len(d["dt"])} / 炸板 {len(d["zb"])} 只')

        threading.Thread(target=_load, daemon=True).start()
