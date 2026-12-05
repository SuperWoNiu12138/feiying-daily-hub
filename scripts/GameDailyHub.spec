# -*- mode: python ; coding: utf-8 -*-
from pathlib import Path
from PyInstaller.utils.hooks import copy_metadata, collect_data_files, collect_dynamic_libs

root = Path(SPECPATH).parent
VERSION = {} 
exec((root / 'game_hub' / 'version.py').read_text(encoding='utf-8'), VERSION)
VERSION = VERSION['VERSION']
a = Analysis(
    [str(root / 'desktop_entry.py')], pathex=[str(root)],
    binaries=collect_dynamic_libs('maa'),
    datas=[(str(root / 'frontend' / 'dist'), 'frontend/dist'),
           (str(root / 'assets' / 'hub.ico'), 'assets'),
           (str(root / 'assets' / 'native'), 'assets/native'),
           *collect_data_files('maa', includes=['bin/**/*']),
           *copy_metadata('mcp')],
    hiddenimports=['webview.platforms.winforms', 'webview.platforms.edgechromium',
                   'pystray._win32', 'uvicorn.logging', 'uvicorn.loops.asyncio',
                   'uvicorn.protocols.http.h11_impl', 'uvicorn.lifespan.on'],
    hookspath=[], hooksconfig={}, runtime_hooks=[],
    excludes=['PyQt5', 'PyQt6', 'PySide2', 'PySide6', 'webview.platforms.qt',
              'webview.platforms.gtk', 'webview.platforms.cocoa', 'webview.platforms.android',
              'pystray._darwin', 'pystray._gtk', 'pystray._appindicator', 'pystray._xorg',
              'pytest', 'tkinter', 'IPython', 'matplotlib'],
    noarchive=False,
)
pyz = PYZ(a.pure)
desktop = EXE(pyz, a.scripts, [], exclude_binaries=True, name='GameDailyHub',
              debug=False, bootloader_ignore_signals=False, strip=False, upx=False,
              console=False, uac_admin=True, icon=str(root / 'assets' / 'hub.ico'))
# MCP uses pipe stdio, while the user-facing executable has no console window.
mcp = EXE(pyz, a.scripts, [], exclude_binaries=True, name='GameDailyHubMCP',
          debug=False, bootloader_ignore_signals=False, strip=False, upx=False,
          console=True, icon=str(root / 'assets' / 'hub.ico'))
coll = COLLECT(desktop, mcp, a.binaries, a.datas, strip=False, upx=False, name='GameDailyHub-v' + VERSION)
