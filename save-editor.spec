# The recipe for PyInstaller, for Windows, Linux (and SteamOS) and a Mac:
#   python -m PyInstaller save-editor.spec --noconfirm
# On a Mac run scripts/build-macos.sh instead, which also signs the app.
import os
import re
import sys
from pathlib import Path

from PyInstaller.utils.hooks import collect_all, collect_data_files

ROOT = Path(SPECPATH)
MAC = sys.platform == "darwin"
sys.path.insert(0, str(ROOT / "src"))
from cdse import APP_NAME, __version__
from cdse.archive import exe_icon

frame_datas, frame_binaries, frame_imports = collect_all("qframelesswindow")
datas = [
    *collect_data_files("qfluentwidgets"), *frame_datas,
    ("src/cdse/translations", "cdse/translations"),
    ("schemas", "schemas"),
    ("assets", "assets"),
    ("licenses", "licenses"), ("LICENSE", "."), ("THIRD-PARTY.md", "."),
]

# The game's own icon, from the game folder in CDSE_GAME_DIR. It is never in
# the source: without a game the app has its own drawing as the file's icon,
# and reads the game's when it starts.
icon = ROOT / "assets" / "icon" / ("app.icns" if MAC else "app.ico")
if game := os.environ.get("CDSE_GAME_DIR"):
    if MAC:
        icon = Path(game).parent / "CrimsonDesert_AppIcon.icns"
    else:
        icon = Path(workpath) / "game.ico"
        icon.parent.mkdir(parents=True, exist_ok=True)
        icon.write_bytes(
            exe_icon.read(Path(game) / "bin64" / "CrimsonDesert.exe"))
        datas.append((str(icon), "assets/icon"))

# Nexus Mods allows no program that updates itself. With the address of the
# app's page there in CDSE_NEXUS_PAGE, it is made to only say that a new version
# is out and to open that page, see src/cdse/update.py.
if page := os.environ.get("CDSE_NEXUS_PAGE"):
    if not re.fullmatch(
            r"https://www\.nexusmods\.com/crimsondesert/mods/\d+", page):
        raise SystemExit(f"Not a page on Nexus Mods: {page}")
    mark = Path(workpath) / "nexus.txt"
    mark.parent.mkdir(parents=True, exist_ok=True)
    mark.write_text(page + "\n", encoding="utf-8")
    datas.append((str(mark), "."))

binaries = list(frame_binaries)
version = None
if sys.platform == "win32":
    # What Windows shows as the file's details. Without them, virus scanners
    # trust a program less.
    from PyInstaller.utils.win32 import versioninfo as V
    numbers = (*map(int, __version__.split(".")), 0, 0, 0)[:4]
    version = V.VSVersionInfo(
        ffi=V.FixedFileInfo(filevers=numbers, prodvers=numbers),
        kids=[V.StringFileInfo([V.StringTable("040904B0", [
            V.StringStruct(name, text) for name, text in (
                ("CompanyName", "AgentKush"), ("FileDescription", APP_NAME),
                ("FileVersion", __version__), ("ProductName", APP_NAME),
                ("ProductVersion", __version__),
                ("OriginalFilename", f"{APP_NAME}.exe"),
                ("LegalCopyright", "AgentKush, GPL 3"),
                ("Comments",
                 "https://github.com/AgentKush/cd-save-editor"))])]),
              V.VarFileInfo([V.VarStruct("Translation", [0x409, 1200])])])
    # Qt asks for icuuc.dll, which is a part of Windows but not of Wine
    binaries += [(f"vendor/icu/{n}.dll", "PySide6")
                 for n in ("icu", "icuuc", "icuin")]

a = Analysis(
    ["src/cdse/__main__.py"], pathex=["src"], binaries=binaries, datas=datas,
    hiddenimports=["PySide6.QtSvg", "PySide6.QtXml", *frame_imports],
    excludes=[
        "PySide6.QtQuick", "PySide6.QtQml", "PySide6.QtMultimedia",
        "PySide6.QtMultimediaWidgets", "PySide6.QtWebEngineCore",
        "PySide6.QtWebEngineWidgets", "PySide6.QtPdf", "PySide6.QtTest",
        "PySide6.QtOpenGLWidgets", "PySide6.QtNetwork",
        "PySide6.Qt3DCore", "PySide6.QtCharts", "PySide6.QtDBus",
        "numpy", "scipy", "colorthief", "tkinter", "setuptools",
        "pkg_resources", "pytest"],
)

# what the hooks bring along and nothing here asks for
UNUSED = {
    "opengl32sw.dll", "qt6pdf.dll", "qt6quick.dll", "qt6qml.dll",
    "qt6qmlmodels.dll", "qt6qmlmeta.dll", "qt6qmlworkerscript.dll",
    "qt6virtualkeyboard.dll", "qt6network.dll",
    "qdirect2d.dll", "qtvirtualkeyboardplugin.dll", "qpdf.dll", "qtiff.dll",
    "qwebp.dll", "qicns.dll", "qtga.dll", "qwbmp.dll"}
# On Linux a graphics driver is loaded into the app, and it needs these from the
# computer it is on. With the older ones from here it can't be loaded, and there
# is no OpenGL. Every desktop has them.
SYSTEM = (
    "libstdc++.so", "libgcc_s.so", "libx11.so", "libx11-xcb.so", "libxcb.so",
    "libxcb-dri", "libxcb-glx.so", "libxcb-present.so", "libxcb-randr.so",
    "libxcb-shm.so", "libxcb-sync.so", "libxcb-xfixes.so", "libxext.so",
    "libxfixes.so", "libxshmfence.so", "libdrm", "libexpat.so", "libz.so",
    "libwayland-client.so", "libwayland-server.so", "libgl.so", "libglx.so",
    "libegl.so", "libopengl.so", "libgldispatch.so", "libgbm.so"
) if sys.platform.startswith("linux") else ()
CODECS = ("_avif", "_webp", "_imagingcms")
LANGUAGES = {"ar", "de", "en", "es", "fr", "id", "it", "ja", "ko", "pl", "pt",
             "ru", "tr", "uk", "zh"}


def wanted(name: str) -> bool:
    file = name.replace("\\", "/").rsplit("/", 1)[-1].lower()
    if file.endswith(".qm"):
        words = file[:-3].split("_")
        return bool(LANGUAGES & set(words[1:]))
    return file not in UNUSED and not file.startswith((*CODECS, *SYSTEM))


a.binaries = [b for b in a.binaries if wanted(b[0])]
a.datas = [d for d in a.datas if wanted(d[0])]
pyz = PYZ(a.pure)

if MAC:
    exe = EXE(pyz, a.scripts, [], exclude_binaries=True, name=APP_NAME,
              console=False, upx=False, target_arch="arm64")
    files = COLLECT(exe, a.binaries, a.datas, name=APP_NAME, upx=False)
    app = BUNDLE(
        files, name=f"{APP_NAME}.app", icon=str(icon),
        bundle_identifier="io.github.agentkush.cd-save-editor",
        version=__version__,
        info_plist={
            "CFBundleShortVersionString": __version__,
            "LSMinimumSystemVersion": "15.0",      # as the game itself
            "NSHighResolutionCapable": True,
            "LSApplicationCategoryType": "public.app-category.utilities"})
else:
    exe = EXE(pyz, a.scripts, a.binaries, a.datas,
              name=APP_NAME if sys.platform == "win32"
              else "crimson-desert-save-editor",
              console=False, upx=False, icon=str(icon), version=version)
