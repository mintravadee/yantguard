@echo off
rem Usage: scripts\api_check.bat groq   |   scripts\api_check.bat gemini   (add --fake to skip real API calls)
cd /d "%~dp0.."
if "%~1"=="" (echo Usage: scripts\api_check.bat groq^|gemini [--fake] & exit /b 1)
if not exist ".venv\Scripts\python.exe" (echo .venv not found. Run scripts\run_gateway.bat once first. & exit /b 1)
".venv\Scripts\python.exe" scripts\api_check.py %*
echo.
pause
