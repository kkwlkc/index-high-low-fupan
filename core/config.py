# -*- coding: utf-8 -*-
"""运行环境与基础配置：路径常量、日志 _dbg、时区、thsdk 串行会话、代码映射 to_ths、版本号与全局常量。"""
import contextlib
import os
import sys
import threading
from datetime import datetime
from zoneinfo import ZoneInfo


TZ = ZoneInfo('Asia/Shanghai')


# 运行环境适配：exe 打包后资源在 _MEIPASS/_internal（只读），
# 数据文件（DB缓存/成分股csv）优先放 exe 同目录，便于用户替换更新
_FROZEN = getattr(sys, 'frozen', False)
if _FROZEN:
    EXE_DIR = os.path.dirname(os.path.abspath(sys.executable))
    RES_DIR = getattr(sys, '_MEIPASS', EXE_DIR)
    DATA_DIR = EXE_DIR
    if os.path.exists(os.path.join(EXE_DIR, 'sz50_cons.csv')):
        CONS_DIR = EXE_DIR
    else:
        CONS_DIR = RES_DIR
else:
    # config.py 位于 源码/core/ 下：非打包运行时 RES_DIR 必须是工程根目录（源码/）
    RES_DIR = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
    DATA_DIR = RES_DIR
    CONS_DIR = RES_DIR

DB = os.path.join(DATA_DIR, 'klines_idx.db')

# windowed 打包（无控制台）时 sys.stdout/sys.stderr 为 None，
# akshare 内部 tqdm 会向 stderr 写入而报 'NoneType' has no attribute 'write'，
# 导致板块数据拉取失败。这里防御性重定向到 exe 同目录日志文件。
if sys.stdout is None:
    try:
        sys.stdout = open(os.path.join(DATA_DIR, '复盘_stdout.log'), 'a', encoding='utf-8', buffering=1)
    except Exception:
        pass
if sys.stderr is None:
    try:
        sys.stderr = open(os.path.join(DATA_DIR, '复盘_stderr.log'), 'a', encoding='utf-8', buffering=1)
    except Exception:
        pass


def _dbg(msg):
    """调试日志：frozen 时写 exe 同目录 复盘_debug.log，源码运行写同目录"""
    try:
        with open(os.path.join(DATA_DIR, '复盘_debug.log'), 'a', encoding='utf-8') as f:
            f.write(f'[{datetime.now(TZ).strftime("%Y-%m-%d %H:%M:%S")}] {msg}\n')
    except Exception:
        pass


# ---- thsdk 连接互斥（重要）----
# thsdk 通过 ctypes.CDLL 加载 hq.dll。Windows 的 LoadLibrary 对同一路径返回同一个
# 模块句柄，因此 dll 内部的连接状态是「进程级共享」的，而不是每个 THS() 实例一份。
# 后果：A 线程调用 disconnect()，会把 B 线程正在使用的连接一起断掉，B 的后续查询
# 报 "[thsdk]请先连接服务"（该字符串来自 dll 本身）。
# 表现：大盘问财回填与板块/指数拉取并发时，问财连续失败、当日数据缺失。
# 对策：所有 THS 会话统一走 ths_session()，全程串行化，杜绝交叉断连。
_THS_LOCK = threading.RLock()


@contextlib.contextmanager
def ths_session():
    """串行化的 thsdk 会话：进入时 connect，退出时 disconnect。

    全程持有 _THS_LOCK，保证同一时刻只有一个线程在使用底层 dll 连接。
    调用方不要自行创建 THS() 实例，否则会破坏串行化。
    """
    from thsdk import THS
    with _THS_LOCK:
        ths = THS()
        try:
            ths.connect()
            yield ths
        finally:
            try:
                ths.disconnect()
            except Exception:
                pass


INDEXES = {
    '000016': ('上证50', os.path.join(CONS_DIR, 'sz50_cons.csv')),
    '000300': ('沪深300', os.path.join(CONS_DIR, 'sz300_cons.csv')),
    '932000': ('中证2000', os.path.join(CONS_DIR, 'zz2000_cons.csv')),
}

# K线拉取起点（需早于统计起点至少20个交易日，作新高/新低基准）
START_BENCH = datetime(2023, 11, 27, tzinfo=TZ)
# 统一统计区间起点（指数新高/新低、基差、板块、大盘、两融共用）
TARGET_FROM = '2024-01-01'
# 大盘问财回填连续失败熔断阈值：THS/问财不可用时立即中止本轮，避免空转上百个日期
MARKET_MAX_CONSEC_FAIL = 3
# 成分股缓存落后最新交易日达到该交易日数时，视为长期停牌/终止上市，
# 后台增量刷新不再每日重试（thsdk 对此类标的历史接口持续 30s 超时，
# 重试只会空等并占用网络锁）；手动 force 刷新不受此限。
STALE_SKIP_TRADE_DAYS = 20


# 每日基差：基差 = 现货收盘 - 期货全合约持仓量加权价
# 中证2000(932000)页展示中证1000(IM)的基差；000016->IH, 000300->IF
FUTURE_PREFIX = {'000016': 'IH', '000300': 'IF', '932000': 'IM'}
SPOT_MAP = {'000016': 'sh000016', '000300': 'sh000300', '932000': 'sh000852'}


# 程序版本：修改代码后须重新打包，并以窗口标题/日志中的版本号核对实际运行程序，
# 避免"源码已修复、仍在跑旧 exe"的部署错位（曾让基差错误长时间未被修复）。
APP_VERSION = 'v1.6.4'


def to_ths(code):
    c = str(code).strip().zfill(6)
    if c.startswith(('60', '68', '51', '58', '56', '50')):
        return 'USHA' + c
    if c.startswith(('00', '30', '15', '16')):
        return 'USZA' + c
    if c.startswith(('8', '4', '92')):
        return 'USTM' + c
    return 'USHA' + c
