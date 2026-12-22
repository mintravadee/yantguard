@echo off
cd /d "%~dp0.."
if not exist ".venv\Scripts\python.exe" (
  echo No .venv yet. Start the gateway once with scripts\run_gateway.bat first.
  pause
  exit /b 1
)
echo Installing build tools ...
.venv\Scripts\python.exe -m pip install pyinstaller pywebview
if errorlevel 1 goto fail
.venv\Scripts\python.exe -m PyInstaller desktop\yantguard.spec --noconfirm --clean
if errorlevel 1 goto fail
echo.
echo Done. Administrator: dist\YantGuard\YantGuard.exe   Employees: dist\YantGuard\YantChat.exe
echo Add API keys in the dashboard ^(Manage ^> AI providers^). No .env is needed.
echo Before giving YantChat.exe to employees, put a file server.txt next to it with the server address, e.g. http://192.168.1.20:8000
pause
exit /b 0
:fail
echo.
echo Build failed. Copy the last 20 lines above and send them to Claude.
pause
exit /b 1
