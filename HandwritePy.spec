# -*- mode: python ; coding: utf-8 -*-
import json
import os

from PyInstaller.utils.hooks import collect_all

datas = [('ui', 'ui'), ('assets/demo_profile', 'assets/demo_profile'), ('assets/icon.ico', 'assets')]
binaries = []
hiddenimports = ['pypdf', 'cv2', 'bottle', 'handwrite.bridge']
build_channel = os.environ.get('HANDWRITE_BUILD_CHANNEL', '').strip().lower()
if build_channel:
    if build_channel not in {'github', 'itch'}:
        raise ValueError(
            "HANDWRITE_BUILD_CHANNEL must be either 'github' or 'itch'."
        )
    build_dir = os.path.join(SPECPATH, 'build')
    os.makedirs(build_dir, exist_ok=True)
    channel_file = os.path.join(build_dir, '_channel.json')
    with open(channel_file, 'w', encoding='utf-8') as file:
        json.dump({'channel': build_channel}, file)
    datas.append((channel_file, '.'))

tmp_ret = collect_all('webview')
datas += tmp_ret[0]; binaries += tmp_ret[1]; hiddenimports += tmp_ret[2]
tmp_ret = collect_all('pythonnet')
datas += tmp_ret[0]; binaries += tmp_ret[1]; hiddenimports += tmp_ret[2]
tmp_ret = collect_all('clr_loader')
datas += tmp_ret[0]; binaries += tmp_ret[1]; hiddenimports += tmp_ret[2]
tmp_ret = collect_all('pypdfium2')
datas += tmp_ret[0]; binaries += tmp_ret[1]; hiddenimports += tmp_ret[2]
tmp_ret = collect_all('pypdfium2_raw')
datas += tmp_ret[0]; binaries += tmp_ret[1]; hiddenimports += tmp_ret[2]


a = Analysis(
    ['main.py'],
    pathex=['src'],
    binaries=binaries,
    datas=datas,
    hiddenimports=hiddenimports,
    hookspath=[],
    hooksconfig={},
    runtime_hooks=[],
    excludes=['unittest', 'pydoc', 'tkinter', 'customtkinter', 'pymupdf', 'fitz'],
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
    name='HandwritePy',
    debug=False,
    bootloader_ignore_signals=False,
    strip=False,
    upx=False,
    upx_exclude=[],
    runtime_tmpdir=None,
    console=False,
    disable_windowed_traceback=False,
    argv_emulation=False,
    target_arch=None,
    codesign_identity=None,
    entitlements_file=None,
    icon=['assets/icon.ico'],
)
