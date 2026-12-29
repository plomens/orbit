# -*- mode: python ; coding: utf-8 -*-
# Orbit desktop (Windows) — the web kit in a PySide6 WebEngine shell.
# The firmware engine is loaded by path at runtime, so its imports are listed
# explicitly; without this PyInstaller drops stdlib modules the engine needs.
from PyInstaller.utils.hooks import collect_submodules

ENGINE_MODULES = [
    'abc', 'asyncio', 'base64', 'binascii', 'csv', 'concurrent.futures',
    'contextlib', 'copy', 'ctypes', 'datetime', 'email', 'enum', 'fnmatch',
    'functools', 'getpass', 'glob', 'gzip', 'hashlib', 'hmac', 'html', 'http',
    'importlib', 'inspect', 'io', 'itertools', 'json', 'logging', 'math',
    'mimetypes', 'os', 'pathlib', 'platform', 'queue', 'random', 're',
    'secrets', 'select', 'shlex', 'shutil', 'signal', 'socket', 'sqlite3',
    'ssl', 'stat', 'struct', 'subprocess', 'sys', 'tarfile', 'tempfile',
    'threading', 'time', 'typing', 'urllib', 'uuid', 'warnings', 'zipfile',
    'zlib',
    'fusclient', 'fwstream', 'fwtarscan', 'safety', 'fwarchive',
]

a = Analysis(
    ['app.py'],
    pathex=['.', 'engine'],
    binaries=[],
    datas=[
        ('VERSION', '.'),
        ('suite-shell.css', '.'),
        ('suite-shell.js', '.'),
        ('suite-presets.js', '.'),
        ('suite-motion.js', '.'),
        ('i18n', 'i18n'),
        ('index.html', '.'),
        ('app.js', '.'),
        ('ui.css', '.'),
        ('bolt-splash.css', '.'),
        ('bolt-splash.js', '.'),
        ('platform-tools', 'platform-tools'),
        ('engine', 'engine'),
        ('tools', 'tools'),
        ('README.md', '.'),
        ('LICENSE', '.'),
    ],
    hiddenimports=ENGINE_MODULES + [
        'PySide6.QtWebEngineWidgets',
        'PySide6.QtWebEngineCore',
        'PySide6.QtWebChannel',
        'PySide6.QtWebEngineQuick',
        'PySide6.QtQml',
        'PySide6.QtQuick',
        'PySide6.QtQuickControls2',
    ],
    hookspath=[],
    hooksconfig={},
    runtime_hooks=['rthook.py'],
    excludes=['tkinter', 'customtkinter', 'darkdetect', 'Foundation', 'PyObjCTools', 'PIL'],
    noarchive=False,
    optimize=0,
)
pyz = PYZ(a.pure)

exe = EXE(
    pyz,
    a.scripts,
    [],
    exclude_binaries=True,
    name='Orbit',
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
    icon=['orbit.ico'],
    version='version_info.txt',
)
coll = COLLECT(
    exe,
    a.binaries,
    a.datas,
    strip=False,
    upx=False,
    name='Orbit',
)
