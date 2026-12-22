# PyInstaller recipe. Build with scripts\build_desktop.bat. One build gives two programs in dist\YantGuard:
#   YantGuard.exe  the administrator's app (dashboard, server)
#   YantChat.exe   the employees' app (sign up, sign in, chat); it only talks to the company server
from PyInstaller.utils.hooks import collect_submodules

root = SPECPATH.replace("\\desktop", "").replace("/desktop", "")

hidden = (
    collect_submodules("uvicorn")
    + collect_submodules("app")
    + collect_submodules("scripts")
    + ["webview.platforms.edgechromium", "webview.platforms.winforms", "clr_loader", "pythonnet"]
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
coll = COLLECT(exe, chat, a.binaries, a.datas, name="YantGuard")
