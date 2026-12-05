# -*- mode: python ; coding: utf-8 -*-
"""PyInstaller spec file for building the standalone Windows executable."""

import os
import sys

from PyInstaller.utils.hooks import collect_all, collect_data_files, collect_submodules
from PyInstaller.utils.win32 import versioninfo

sys.path.insert(0, os.path.abspath("."))
from version import APP_NAME, APP_TITLE, APP_VERSION, APP_VERSION_TUPLE

textual_datas, textual_binaries, textual_hiddenimports = collect_all("textual")
certifi_datas = collect_data_files("certifi")
rich_hiddenimports = collect_submodules("rich")
pygments_hiddenimports = collect_submodules("pygments")

win_version_info = versioninfo.VSVersionInfo(
    ffi=versioninfo.FixedFileInfo(
        filevers=APP_VERSION_TUPLE,
        prodvers=APP_VERSION_TUPLE,
        mask=0x3F,
        flags=0x0,
        OS=0x40004,
        fileType=0x1,
        subtype=0x0,
        date=(0, 0),
    ),
    kids=[
        versioninfo.StringFileInfo(
            [
                versioninfo.StringTable(
                    "040904B0",
                    [
                        versioninfo.StringStruct("CompanyName", "Shadow-sama287"),
                        versioninfo.StringStruct("FileDescription", APP_TITLE),
                        versioninfo.StringStruct("FileVersion", f"{APP_VERSION}.0"),
                        versioninfo.StringStruct("InternalName", APP_NAME),
                        versioninfo.StringStruct("OriginalFilename", f"{APP_NAME}.exe"),
                        versioninfo.StringStruct("ProductName", APP_NAME),
                        versioninfo.StringStruct("ProductVersion", f"{APP_VERSION}.0"),
                    ],
                )
            ]
        ),
        versioninfo.VarFileInfo([versioninfo.VarStruct("Translation", [1033, 1200])]),
    ],
)

a = Analysis(
    ["app.py"],
    pathex=[os.path.abspath(".")],
    binaries=textual_binaries,
    datas=textual_datas + certifi_datas,
    hiddenimports=textual_hiddenimports + rich_hiddenimports + pygments_hiddenimports + ["checker", "exporter", "version"],
    hookspath=[],
    hooksconfig={},
    runtime_hooks=[],
    excludes=[],
    noarchive=False,
)
pyz = PYZ(a.pure)

exe = EXE(
    pyz,
    a.scripts,
    a.binaries,
    a.datas,
    [],
    name=APP_NAME,
    debug=False,
    bootloader_ignore_signals=False,
    strip=False,
    upx=False,
    upx_exclude=[],
    runtime_tmpdir=None,
    console=True,
    disable_windowed_traceback=False,
    argv_emulation=False,
    target_arch=None,
    codesign_identity=None,
    entitlements_file=None,
    version=win_version_info,
)
