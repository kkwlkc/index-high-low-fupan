# -*- mode: python ; coding: utf-8 -*-
import os
import sysconfig

from PyInstaller.utils.hooks import collect_data_files

# site-packages 动态推导（原为写死本机绝对路径，换机器/换用户即打包失败）
_SITE = sysconfig.get_paths()['purelib']
datas = [
    ('sz50_cons.csv', '.'),
    ('sz300_cons.csv', '.'),
    ('zz2000_cons.csv', '.'),
    (os.path.join(_SITE, 'py_mini_racer'), 'py_mini_racer'),
    (os.path.join(_SITE, 'thsdk', 'libs'), 'thsdk/libs'),
]
# 运行数据副本（可选）：仅当本机存在时打包，便于首次打开即有行情缓存。
# 开源仓库不包含该约 40MB 的 klines_idx.db，缺失时跳过即可正常构建
_db = os.path.join('..', '运行版', 'klines_idx.db')
if os.path.exists(_db):
    datas.append((_db, '.'))
datas += collect_data_files('akshare')


# 工程根目录即 spec 所在目录（PyInstaller 注入 SPECPATH）：
# 计算核心已拆分为 core 包（server.py 只作兼容门面）、界面已拆分为 ui 包，
# 把源码目录加入模块搜索路径，保证 `from core import ...` / `from ui.* import ...`
# 在任意打包工作目录下都能被分析发现
_PATHEX = [SPECPATH]

a = Analysis(
    ['gui.py'],
    pathex=_PATHEX,
    binaries=[],
    datas=datas,
    hiddenimports=[
        # 显式列出 core / ui 子模块兜底，防止个别打包环境下未被静态分析收集
        'core',
        'core.config',
        'core.db_cal',
        'core.block_obv',
        'core.market_wencai',
        'core.margin',
        'core.index_basis',
        'ui',
        'ui.theme',
        'ui.charts',
        'ui.tables',
        'ui.ops_view',
    ],
    hookspath=[],
    hooksconfig={},
    runtime_hooks=[],
    excludes=[],
    noarchive=False,
    optimize=0,
)
pyz = PYZ(a.pure)

exe = EXE(
    pyz,
    a.scripts,
    [],
    exclude_binaries=True,
    name='复盘',
    debug=False,
    bootloader_ignore_signals=False,
    strip=False,
    upx=True,
    console=False,
    disable_windowed_traceback=False,
    argv_emulation=False,
    target_arch=None,
    codesign_identity=None,
    entitlements_file=None,
)
coll = COLLECT(
    exe,
    a.binaries,
    a.datas,
    strip=False,
    upx=True,
    upx_exclude=[],
    name='复盘',
)
