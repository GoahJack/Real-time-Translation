# -*- mode: python ; coding: utf-8 -*-
"""PyInstaller 打包配置。

    .venv\\Scripts\\python.exe -m PyInstaller --noconfirm --clean packaging\\TimelyTranslation.spec
    设置环境变量 TT_ONEFILE=1 可产出单文件 exe（启动要解压，慢 10 秒左右）。

产物：dist\\TimelyTranslation\\TimelyTranslation.exe（默认，目录版）
      dist\\TimelyTranslation.exe（TT_ONEFILE=1）
"""

import os

from PyInstaller.utils.hooks import collect_all, collect_submodules

ROOT = os.path.dirname(os.path.abspath(SPECPATH))
ONEFILE = os.environ.get("TT_ONEFILE") == "1"

datas, binaries, hiddenimports = [], [], []

# OCR 模型（config.yaml + 3 个 onnx）和 onnxruntime 的 dll 必须整包带上
for pkg in ("rapidocr_onnxruntime", "onnxruntime"):
    pkg_datas, pkg_binaries, pkg_hidden = collect_all(pkg)
    datas += pkg_datas
    binaries += pkg_binaries
    hiddenimports += pkg_hidden

hiddenimports += collect_submodules("app")
hiddenimports += ["cv2", "shapely", "pyclipper", "yaml", "PIL.Image", "PIL.ImageDraw"]

excludes = [
    "tkinter",
    "pytest",
    "matplotlib",
    "scipy",
    "pandas",
    "torch",
    "IPython",
    "PySide6.QtWebEngineCore",
    "PySide6.QtWebEngineWidgets",
]

a = Analysis(
    [os.path.join(SPECPATH, "entry.py")],
    pathex=[ROOT],
    binaries=binaries,
    datas=datas,
    hiddenimports=hiddenimports,
    hookspath=[],
    hooksconfig={},
    runtime_hooks=[],
    excludes=excludes,
    noarchive=False,
    optimize=0,
)
pyz = PYZ(a.pure)

common = dict(
    name="TimelyTranslation",
    debug=False,
    bootloader_ignore_signals=False,
    strip=False,
    upx=False,
    console=False,
    icon=os.path.join(SPECPATH, "app.ico"),
    version=os.path.join(SPECPATH, "version_info.txt"),
    disable_windowed_traceback=False,
    argv_emulation=False,
    target_arch=None,
    codesign_identity=None,
    entitlements_file=None,
)

if ONEFILE:
    exe = EXE(pyz, a.scripts, a.binaries, a.datas, [], runtime_tmpdir=None, **common)
else:
    exe = EXE(pyz, a.scripts, [], exclude_binaries=True, **common)
    coll = COLLECT(
        exe,
        a.binaries,
        a.datas,
        strip=False,
        upx=False,
        name="TimelyTranslation",
    )
