# -*- mode: python ; coding: utf-8 -*-
#
# One-file build (GUI + worker):
#   pyinstaller AutoWifi.spec
#

from PyInstaller.utils.hooks import collect_data_files, collect_submodules

block_cipher = None

hiddenimports = []
hiddenimports += collect_submodules("playwright")
hiddenimports += collect_submodules("pystray")
hiddenimports += collect_submodules("PIL")

datas = []
datas += collect_data_files("playwright")
datas += [
    ("config.example.json", "."),
    ("README.md", "."),
]

a = Analysis(
    ["app_main.py"],
    pathex=[],
    binaries=[],
    datas=datas,
    hiddenimports=hiddenimports,
    hookspath=[],
    hooksconfig={},
    runtime_hooks=[],
    excludes=[],
    win_no_prefer_redirects=False,
    win_private_assemblies=False,
    cipher=block_cipher,
    noarchive=False,
)
pyz = PYZ(a.pure, a.zipped_data, cipher=block_cipher)
exe = EXE(
    pyz,
    a.scripts,
    a.binaries,
    a.zipfiles,
    a.datas,
    [],
    name="AutoWifi",
    debug=False,
    bootloader_ignore_signals=False,
    strip=False,
    upx=True,
    console=False,
    disable_windowed_traceback=False,
    onefile=True,
)
