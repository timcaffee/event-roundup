# PyInstaller build recipe.  Build with:  pyinstaller EventRoundup.spec
# Windows -> dist/EventRoundup.exe (single file)
# Mac     -> dist/Event Roundup.app
# Linux   -> dist/EventRoundup (single file)
import sys
from PyInstaller.utils.hooks import collect_data_files, collect_submodules

datas = [("roundup/data", "roundup/data"), ("roundup/templates", "roundup/templates")]
datas += collect_data_files("spellchecker")
datas += collect_data_files("tzdata")
datas += collect_data_files("certifi")
hidden = collect_submodules("recurring_ical_events") + collect_submodules("x_wr_timezone") + ["tzdata"]

a = Analysis(
    ["EventRoundup.py"],
    pathex=["."],
    datas=datas,
    hiddenimports=hidden,
    excludes=["tkinter", "matplotlib", "numpy", "pandas", "PIL", "pytest"],
)
pyz = PYZ(a.pure)

if sys.platform == "darwin":
    exe = EXE(pyz, a.scripts, [], exclude_binaries=True, name="EventRoundup",
              console=False, icon="assets/icon.icns")
    coll = COLLECT(exe, a.binaries, a.datas, name="EventRoundup")
    app = BUNDLE(
        coll,
        name="Event Roundup.app",
        icon="assets/icon.icns",
        bundle_identifier="org.evanstonvineyard.eventroundup",
        info_plist={
            "CFBundleShortVersionString": "1.3.0",
            "CFBundleVersion": "1.3.0",
            "LSUIElement": False,
            "NSHighResolutionCapable": True,
        },
    )
else:
    exe = EXE(pyz, a.scripts, a.binaries, a.datas, [], name="EventRoundup",
              console=False, icon="assets/icon.ico" if sys.platform == "win32" else None,
              upx=False)
