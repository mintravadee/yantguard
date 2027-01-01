# macOS builds two app bundles. Windows puts both programs in dist/YantGuard.
import sys
from pathlib import Path

from PyInstaller.utils.hooks import collect_submodules

root = str(Path(SPECPATH).parent)
macos = sys.platform == "darwin"
platform_imports = (
    ["webview.platforms.cocoa"]
    if macos
    else ["webview.platforms.edgechromium", "webview.platforms.winforms", "clr_loader", "pythonnet"]
)

hidden = (
    collect_submodules("uvicorn")
    + collect_submodules("app")
    + collect_submodules("scripts")
    + platform_imports
)

a = Analysis(
    [root + "/desktop/yantguard_desktop.py"],
    pathex=[root],
    datas=[(root + "/app/dashboard/static", "app/dashboard/static"),
           (root + "/app/userapp/static", "app/userapp/static"),
           (root + "/.env.example", ".")],
    hiddenimports=hidden,
    excludes=["tkinter", "pytest"],
)
pyz = PYZ(a.pure)
exe = EXE(pyz, a.scripts, [], exclude_binaries=True, name="YantGuard", console=False)
chat = EXE(pyz, a.scripts, [], exclude_binaries=True, name="YantChat", console=False)
if macos:
    coll = COLLECT(exe, a.binaries, a.datas, name="YantGuard")
    app = BUNDLE(
        coll,
        name="YantGuard.app",
        bundle_identifier="com.yantguard.desktop",
        version="0.4.0",
        info_plist={"CFBundleVersion": "0.4.0"},
    )
    chat_coll = COLLECT(chat, a.binaries, a.datas, name="YantChat")
    chat_app = BUNDLE(
        chat_coll,
        name="YantChat.app",
        bundle_identifier="com.yantguard.yantchat",
        version="0.4.0",
        info_plist={"CFBundleVersion": "0.4.0"},
    )
else:
    coll = COLLECT(exe, chat, a.binaries, a.datas, name="YantGuard")
