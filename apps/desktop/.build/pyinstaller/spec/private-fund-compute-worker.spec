# -*- mode: python ; coding: utf-8 -*-


a = Analysis(
    ['/Users/Admin/project/private_fund_ai_research/apps/desktop/python/desktop_compute_entry.py'],
    pathex=['/Users/Admin/project/private_fund_ai_research/python/compute-worker'],
    binaries=[],
    datas=[],
    hiddenimports=['fitz', 'openpyxl', 'reportlab', 'akshare'],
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
    a.binaries,
    a.datas,
    [],
    name='private-fund-compute-worker',
    debug=False,
    bootloader_ignore_signals=False,
    strip=False,
    upx=True,
    upx_exclude=[],
    runtime_tmpdir=None,
    console=True,
    disable_windowed_traceback=False,
    argv_emulation=False,
    target_arch=None,
    codesign_identity=None,
    entitlements_file=None,
)
