# -*- coding: utf-8 -*-
"""A股复盘计算核心 —— 兼容门面（facade）。

原 server.py（约 2769 行）已按职责拆分到 core 包，本文件只做门面，
保证 `import server` 与 `from server import xxx` 的用法、属性读写语义 100% 不变，
gui.py 与 tests/ 无需改动任何 import：

    core.config         运行环境/路径常量/日志 _dbg/时区/thsdk 串行会话/to_ths/基础常量
    core.db_cal         SQLite 初始化、K线/后复权缓存读写合并、交易日历
    core.block_obv      板块列表与成分、OBV 强势统计、同花顺当日增量补齐
    core.market_wencai  大盘情绪（问财）、成交总额回填、涨停/连板/跌停/炸板明细
    core.margin         沪深京三市两融（融资余额）
    core.index_basis    指数成分/K线/复权/后台增量/新高新低/期货基差

为什么不用简单的 `from core.xxx import *`：
    原代码把模块级可变状态（锁、后台标志、缓存 dict、日历）和可被外部替换的
    符号（测试会用 server.DB = tmp、server._latest_trading_date = ... 等方式
    打桩隔离）都当成普通全局名。若门面持有一份静态副本，`server.X = ...` 只会
    改门面自己的副本，core 模块里的函数读到的仍是旧值（数据写进真实 DB、
    日期桩不生效等）。因此这里用模块子类：
      - 读：__getattr__ 转发到定义该名字的 core 模块（始终读真身，不缓存副本）；
      - 写：__setattr__ 同步到所有导入过该名字的 core 模块（真身与各模块的引用一起改）。
    模块级可变状态（_CAL_DAYS / _RAW_CACHE / _BG_* / _BLOCK_* / _VOL_BG_* /
    _MARGIN_* 等）在拆分后都只被定义它的那一个模块读写，不存在多份副本。
"""
import sys
import types

from core import config, db_cal, block_obv, market_wencai, margin, index_basis

# 导入顺序即依赖拓扑序（低层在前）：config -> db_cal -> block_obv / market_wencai
# -> margin -> index_basis。各 core 模块之间无循环导入（db_cal 对 index_basis 的
# _purge_basis_today_once / load_cons 两处引用放在函数体内延迟导入）。
_CORE_MODULES = (config, db_cal, block_obv, market_wencai, margin, index_basis)

# 公开符号清单（供 `from server import *` 与 dir() 使用，等价于原来的模块命名空间）
__all__ = sorted({name for mod in _CORE_MODULES for name in mod.__dict__
                  if not name.startswith('_')})


class _FacadeModule(types.ModuleType):
    """门面模块类型：读属性转发到 core 模块，写属性扇出到所有持有该名字的 core 模块。"""

    def __getattr__(self, name):
        # 仅当门面自身 __dict__ 中没有该名字时才会进入这里（例如 server.compute）
        for mod in _CORE_MODULES:
            if name in mod.__dict__:
                return mod.__dict__[name]
        raise AttributeError(f'module {self.__name__!r} has no attribute {name!r}')

    def __setattr__(self, name, value):
        # server.DB = tmp / server._latest_trading_date = ... 等打桩写法：
        # 同步写入每个持有该名字的 core 模块，保证“改了副本，真身也变”
        hit = False
        for mod in _CORE_MODULES:
            if name in mod.__dict__:
                setattr(mod, name, value)
                hit = True
        if not hit:
            super().__setattr__(name, value)

    def __delattr__(self, name):
        hit = False
        for mod in _CORE_MODULES:
            if name in mod.__dict__:
                delattr(mod, name)
                hit = True
        if not hit:
            super().__delattr__(name)

    def __dir__(self):
        names = set(super().__dir__())
        for mod in _CORE_MODULES:
            names.update(k for k in mod.__dict__ if not k.startswith('__'))
        return sorted(names)


sys.modules[__name__].__class__ = _FacadeModule
