# PyInstaller spec for the desktop app. Build from anywhere:  pyinstaller packaging/windows/cpinfo-viewer.spec
# One folder (fast start, fewer antivirus false alarms); the console window is the "server is running" window.
import os

from PyInstaller.utils.hooks import collect_data_files, collect_submodules

HERE = SPECPATH                                   # noqa: F821 (set by PyInstaller)
ROOT = os.path.abspath(os.path.join(HERE, "..", ".."))
PKG = os.path.join(ROOT, "cpinfo_viewer")
ICON = os.path.join(HERE, "cpinfo-viewer.ico")

datas = [(os.path.join(PKG, d), f"cpinfo_viewer/{d}") for d in ("web", "starter_profile", "global_profile", "history_charts")]
datas += collect_data_files("tzdata")             # Windows has no zone database: zoneinfo reads it from tzdata
hidden = collect_submodules("uvicorn") + collect_submodules("cpinfo_viewer") + collect_submodules("zstandard")

a = Analysis([os.path.join(HERE, "launcher.py")], pathex=[ROOT], datas=datas, hiddenimports=hidden,  # noqa: F821
             excludes=["tkinter", "pytest"])
pyz = PYZ(a.pure)  # noqa: F821
exe = EXE(pyz, a.scripts, [], exclude_binaries=True, name="cpinfo-viewer", console=True,  # noqa: F821
          icon=ICON if os.path.exists(ICON) else None)
coll = COLLECT(exe, a.binaries, a.datas, name="cpinfo-viewer")  # noqa: F821
