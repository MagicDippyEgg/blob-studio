# PyInstaller build: one folder with the app and everything it needs.
# Run from the repo root:  pyinstaller packaging/blob-studio.spec
import sys
from PyInstaller.utils.hooks import collect_data_files, collect_submodules

ROOT = SPECPATH + "/.."
datas = collect_data_files("blobstudio", includes=["templates/*", "icons/*"])
hidden = collect_submodules("pyqtgraph.opengl") + ["OpenGL.platform.egl", "OpenGL.platform.glx",
                                                   "OpenGL.platform.win32", "OpenGL.arrays.numpymodule"]
# Qt parts the app never uses (keeps the download smaller)
excludes = ["tkinter", "PySide6.QtWebEngineCore", "PySide6.QtWebEngineWidgets", "PySide6.QtQml",
            "PySide6.QtQuick", "PySide6.Qt3DCore", "PySide6.QtMultimedia", "PySide6.QtCharts",
            "PySide6.QtDataVisualization", "PySide6.QtPdf", "PySide6.QtBluetooth",
            "PySide6.QtNetworkAuth", "PySide6.QtSql", "PySide6.QtTest", "PySide6.QtDesigner",
            "matplotlib", "scipy", "pandas", "IPython"]

a = Analysis([ROOT + "/packaging/launch.py"], pathex=[ROOT], datas=datas,
             hiddenimports=hidden, excludes=excludes)
pyz = PYZ(a.pure)
exe = EXE(pyz, a.scripts, [], exclude_binaries=True, name="blob-studio",
          console=False, icon=ROOT + "/blobstudio/icons/blob-studio.ico")
COLLECT(exe, a.binaries, a.datas, name="blob-studio", strip=False, upx=False)
