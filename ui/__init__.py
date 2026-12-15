# -*- coding: utf-8 -*-
"""界面子包：由 gui.py 按职责拆分的视图与工具模块（由 gui.App 混入/调用）。

模块划分（依赖自底向上，无循环导入）：
    theme       颜色/表头常量、日志 _log/_err_text、UI 配置读写、单实例互斥体守卫
    charts      Canvas 折线图绘制与悬停读数
    tables      Treeview 通用体验（隔行底色/排序/复制）、大盘 Canvas 表格与明细弹窗
    ops_view    「操作」页签、5 项评分逻辑、交易日校验、评分记录读写与补录弹窗
"""
