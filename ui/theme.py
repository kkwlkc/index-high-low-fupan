# -*- coding: utf-8 -*-
"""界面基础层：颜色/表头常量、日志 _log/_err_text、UI 配置读写（复盘_ui.json）、单实例互斥体守卫、共享格式化工具。"""
import hashlib
import json
import os
import sys
from datetime import datetime
from zoneinfo import ZoneInfo


TZ = ZoneInfo('Asia/Shanghai')
APP_TITLE = '复盘'   # 窗口标题/提示框/日志统一用名（原「指数新高新低复盘」）


# 日志文件：frozen 时放 exe 同目录，源码运行放同目录
if getattr(sys, 'frozen', False):
    _LOG_FILE = os.path.join(os.path.dirname(os.path.abspath(sys.executable)), '复盘_gui.log')
else:
    # theme.py 位于 源码/ui/ 下：非打包运行时日志/配置/评分记录仍放工程根目录（源码/）
    _LOG_FILE = os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))),
                             '复盘_gui.log')


def _log(msg):
    try:
        with open(_LOG_FILE, 'a', encoding='utf-8') as f:
            f.write(f'{datetime.now(TZ).strftime("%Y-%m-%d %H:%M:%S")} {msg}\n')
    except Exception:
        pass


def _err_text(e, limit=120):
    """异常转单行可读文本（界面提示用，过长截断避免撑爆状态栏/画布）。"""
    s = f'{type(e).__name__}: {e}'.replace('\n', ' ').strip()
    return s if len(s) <= limit else s[:limit] + '…'


# UI 偏好配置（窗口大小/位置、上次数据源等）：与日志同目录，损坏时静默回退默认
_CFG_FILE = os.path.join(os.path.dirname(_LOG_FILE), '复盘_ui.json')


def _load_ui_config():
    try:
        with open(_CFG_FILE, 'r', encoding='utf-8') as f:
            cfg = json.load(f)
        return cfg if isinstance(cfg, dict) else {}
    except Exception:
        return {}


def _save_ui_config(cfg):
    try:
        with open(_CFG_FILE, 'w', encoding='utf-8') as f:
            json.dump(cfg, f, ensure_ascii=False, indent=1)
    except Exception:
        pass


# 单实例互斥体句柄：进程存活期间必须保持引用，否则句柄被回收、互斥体失效。
_MUTEX_HANDLE = None


def _focus_existing_window():
    """把已运行实例的主窗口恢复并激活到前台（重复启动时给出明确反馈）。"""
    try:
        import ctypes
        from ctypes import wintypes
        u32 = ctypes.WinDLL('user32', use_last_error=True)
        found = []
        cb_type = ctypes.WINFUNCTYPE(wintypes.BOOL, wintypes.HWND, wintypes.LPARAM)

        def _cb(hwnd, _lparam):
            if not u32.IsWindowVisible(hwnd):
                return True
            n = u32.GetWindowTextLengthW(hwnd)
            if n <= 0:
                return True
            buf = ctypes.create_unicode_buffer(n + 1)
            u32.GetWindowTextW(hwnd, buf, n + 1)
            # 标题格式为「复盘  vX.Y.Z」：带两个空格做前缀，避免误认其它以
            # 「复盘」开头的窗口（改名后前缀变短，单独「复盘」会命中别的程序）
            if buf.value.startswith(f'{APP_TITLE}  '):
                found.append(hwnd)
            return True

        u32.EnumWindows(cb_type(_cb), 0)
        if found:
            u32.ShowWindow(found[0], 9)          # SW_RESTORE：从最小化恢复
            u32.SetForegroundWindow(found[0])
        return bool(found)
    except Exception:
        return False


def _single_instance_guard():
    """单实例守卫：返回 True 表示本进程可以继续启动，False 表示已有实例在运行。

    原实现允许无限多开，实测同时开 3 个实例时，其中一个实例的三个预加载线程会
    全部静默失败（界面永久空白、连启动日志都写不进去），用户只能看到白屏。
    这里用命名互斥体（按 exe 所在目录区分，不同副本互不影响）拦截重复启动，
    并把已有窗口激活到前台，给出明确反馈。
    """
    global _MUTEX_HANDLE
    if not sys.platform.startswith('win'):
        return True
    try:
        import ctypes
        from ctypes import wintypes
        k32 = ctypes.WinDLL('kernel32', use_last_error=True)
        k32.CreateMutexW.restype = wintypes.HANDLE
        k32.CreateMutexW.argtypes = [wintypes.LPVOID, wintypes.BOOL, wintypes.LPCWSTR]
        key = hashlib.md5(
            os.path.normcase(os.path.dirname(_LOG_FILE)).encode('utf-8')).hexdigest()[:12]
        _MUTEX_HANDLE = k32.CreateMutexW(None, False, f'zshxwxl_fupan_{key}')
        if not _MUTEX_HANDLE:
            return True                      # 创建失败不阻塞启动
        if ctypes.get_last_error() == 183:   # ERROR_ALREADY_EXISTS
            k32.CloseHandle(_MUTEX_HANDLE)
            _MUTEX_HANDLE = None
            if not _focus_existing_window():
                ctypes.windll.user32.MessageBoxW(
                    None,
                    '程序已经在运行了（窗口可能被其他窗口挡住或已最小化）。\n'
                    '请在任务栏中查看「复盘」窗口。',
                    APP_TITLE, 0x40)
            return False
        return True
    except Exception:
        return True                          # 守卫自身异常不影响正常启动


# 传统Windows灰蓝配色
COLOR_BG = '#eef1f5'
COLOR_PANEL = '#f7f9fb'
COLOR_TOOLBAR = '#dde3ea'
COLOR_HEADER = '#4a5a6a'
COLOR_RED = '#d64541'
COLOR_RED_DARK = '#b03a37'
COLOR_TEXT = '#1c1f26'
COLOR_HIGH = '#c0392b'
COLOR_LOW = '#1e8449'

INDEX_NAMES = {'000016': '上证50', '000300': '沪深300', '932000': '中证2000'}
INDEX_CODES = list(INDEX_NAMES.keys())
SRC_INDEX, SRC_BLOCK, SRC_MARKET, SRC_MARGIN = '指数', '板块', '大盘', '两融'
# 操作纪律页：短线试错/投入仓位 + 市场环境 5 项评分（满分 10 分）。
# 纯静态规则卡，不依赖行情数据，因此不参与预加载、不参与刷新。
SRC_OPS = '操作'
CHART_DAYS = 30  # 折线图仅显示最近 N 个交易日
PRELOAD_LABELS = ('上证50', '沪深300', '中证2000', '板块', '大盘', '两融')


def _fmt_amount(v, signed=False):
    """金额格式化（亿元，千分位）；None 显示 '-'，signed=True 带正负号"""
    if v is None:
        return '-'
    return f'{v:+,.2f}' if signed else f'{v:,.2f}'


def _weekday_cn(d=None):
    """日期 -> 周几中文（默认今天）。"""
    d = d or datetime.now(TZ).date()
    return '周' + '一二三四五六日'[d.weekday()]

# 大盘情绪统计表：列key/表头/列宽/前景色
MARKET_COLS = [
    ('date', '日期', 92, COLOR_TEXT),
    ('vol', '成交总额', 88, COLOR_TEXT),
    ('red', '红盘', 70, COLOR_RED),
    ('green', '绿盘', 70, COLOR_LOW),
    ('zt', '实际涨停', 82, COLOR_RED),
    ('fzt', '非一字涨停', 88, COLOR_RED),
    ('dt', '跌停', 64, COLOR_LOW),
    ('zhaban', '炸板', 64, '#c87f0a'),
    ('lb', '连板', 64, COLOR_RED),
    ('lb2', '二连板', 72, COLOR_RED),
    ('lb3', '三连板', 72, COLOR_RED),
    ('lb3p', '三连板以上', 84, COLOR_RED),
    ('high_lb', '最高板(非ST)', 92, COLOR_HIGH),
]
MARKET_HEAD_H, MARKET_ROW_H = 30, 25  # 大盘 Canvas 表格：表头高/行高（渲染、行点击、悬停共用）
