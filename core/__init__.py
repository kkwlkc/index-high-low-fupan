# -*- coding: utf-8 -*-
"""计算核心子包：由原 server.py 按职责拆分而来，对外统一经 server.py 门面导出。

模块划分（依赖自底向上，无循环导入）：
    config          运行环境、路径常量、日志、thsdk 串行会话、基础常量
    db_cal          SQLite 初始化、行情缓存读写合并、交易日历
    block_obv       板块列表/成分、板块 OBV 强势统计、同花顺当日增量补齐
    market_wencai   大盘情绪（问财）、成交总额回填、涨停等个股明细
    margin          沪深京三市两融（融资余额）
    index_basis     指数成分、K线/后复权拉取、新高新低计算、期货基差
"""
