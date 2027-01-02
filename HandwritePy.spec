# -*- mode: python ; coding: utf-8 -*-
import json
import os

from PyInstaller.utils.hooks import collect_all

_EXCLUDED_WEBVIEW_MODULE_PREFIXES = (
    'webview.platforms.android',
    'webview.platforms.cocoa',
    'webview.platforms.gtk',
    'webview.platforms.qt',
    'webview.platforms.cef',
)

# Keep runtimes/win-arm64, win-x64, and win-x86: webview.platforms.edgechromium
# calls interop_dll_path() for all three at import time and fails if missing.
_EXCLUDED_WEBVIEW_PATH_TOKENS = (
    'webbrowserinterop.x86.dll',
    'pywebview-android.jar',
    'webview/platforms/android',
    'webview/platforms/cocoa',
    'webview/platforms/gtk',
    'webview/platforms/qt',
    'webview/platforms/cef',
)


def _is_excluded_webview_module(module_name):
    lowered = str(module_name).lower()
    return any(
        lowered == prefix or lowered.startswith(prefix + '.')
        for prefix in _EXCLUDED_WEBVIEW_MODULE_PREFIXES
    )


def _should_exclude_toc_entry(entry):
    dest = str(entry[0]).replace('\\', '/').lower()
    src = str(entry[1]).replace('\\', '/').lower() if len(entry) > 1 else ''
    joined = f'{dest} {src}'
    dest_name = os.path.basename(dest)
    src_name = os.path.basename(src)

    if 'opencv_videoio_ffmpeg' in joined:
        return True
    if dest_name.startswith('_avif') or src_name.startswith('_avif'):
        return True
    if 'webview' in joined and any(
        token in joined for token in _EXCLUDED_WEBVIEW_PATH_TOKENS
    ):
        return True
    return False


build_mode = os.environ.get('HANDWRITE_BUILD_MODE', 'onefile').strip().lower() or 'onefile'
if build_mode not in {'onefile', 'onedir'}:
    raise ValueError(
        "HANDWRITE_BUILD_MODE must be either 'onefile' or 'onedir'."
    )

version_file_env = os.environ.get('HANDWRITE_VERSION_FILE', '').strip()
version_file = (
    version_file_env
    if version_file_env and os.path.isfile(version_file_env)
    else None
)

datas = [('ui', 'ui'), ('assets/demo_profile', 'assets/demo_profile'), ('assets/demo_classic_profile', 'assets/demo_classic_profile'), ('assets/icon.ico', 'assets')]
binaries = []
hiddenimports = ['pypdf', 'cv2', 'bottle', 'handwrite.bridge']
# A2-07: handwrite.* modules are loaded lazily via importlib (strings), so
# PyInstaller cannot discover them (nor reportlab/numpy deps) statically.
_handwrite_src = os.path.join(SPECPATH, 'src', 'handwrite')
hiddenimports += [
    'handwrite.' + os.path.splitext(name)[0]
    for name in sorted(os.listdir(_handwrite_src) if os.path.isdir(_handwrite_src) else [])
    if name.endswith('.py') and not name.startswith('__')
]
tmp_ret = collect_all('reportlab')
datas += tmp_ret[0]; binaries += tmp_ret[1]; hiddenimports += tmp_ret[2]
build_channel = (
    os.environ.get('HANDWRITE_BUILD_CHANNEL', '').strip()
    or os.environ.get('HANDWRITE_CHANNEL', '').strip()
).lower()
if build_channel:
    if build_channel not in {'github', 'itch'}:
        raise ValueError(
            "HANDWRITE_BUILD_CHANNEL / HANDWRITE_CHANNEL must be either 'github' or 'itch'."
        )
    build_dir = os.path.join(SPECPATH, 'build')
    os.makedirs(build_dir, exist_ok=True)
    channel_file = os.path.join(build_dir, '_channel.json')
    with open(channel_file, 'w', encoding='utf-8') as file:
        json.dump({'channel': build_channel}, file)
    datas.append((channel_file, '.'))
    datas.append((channel_file, 'handwrite'))

tmp_ret = collect_all('webview')
datas += tmp_ret[0]
binaries += tmp_ret[1]
hiddenimports += [
    mod for mod in tmp_ret[2] if not _is_excluded_webview_module(mod)
]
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
    excludes=[
        'unittest',
        'pydoc',
        'tkinter',
        'customtkinter',
        'darkdetect',
        'pymupdf',
        'fitz',
        'PIL._avif',
        'setuptools',
        'pkg_resources',
        'webview.platforms.android',
        'webview.platforms.cocoa',
        'webview.platforms.gtk',
        'webview.platforms.qt',
        'webview.platforms.cef',
    ],
    noarchive=False,
    optimize=0,
)
a.binaries = [entry for entry in a.binaries if not _should_exclude_toc_entry(entry)]
a.datas = [entry for entry in a.datas if not _should_exclude_toc_entry(entry)]
pyz = PYZ(a.pure)

if build_mode == 'onedir':
    exe = EXE(
        pyz,
        a.scripts,
        [],
        exclude_binaries=True,
        name='HandwritePy',
        debug=False,
        bootloader_ignore_signals=False,
        strip=False,
        upx=False,
        console=False,
        disable_windowed_traceback=False,
        argv_emulation=False,
        target_arch=None,
        codesign_identity=None,
        entitlements_file=None,
        icon=['assets/icon.ico'],
        version=version_file,
    )
    coll = COLLECT(
        exe,
        a.binaries,
        a.datas,
        strip=False,
        upx=False,
        upx_exclude=[],
        name='HandwritePy',
    )
else:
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
        version=version_file,
    )
