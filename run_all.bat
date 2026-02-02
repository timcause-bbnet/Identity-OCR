@echo off
cd /d "%~dp0"
set PATH=%~dp0node;%PATH%

start "Backend Server" /D "%~dp0" cmd /k "set PATH=%~dp0node;%PATH% && run_server.bat"
start "Frontend App" /D "%~dp0" cmd /k "set PATH=%~dp0node;%PATH% && npm run dev"

echo Services starting...
echo Backend: http://localhost:58998/docs
echo Frontend: http://localhost:5173

timeout /t 3
start http://localhost:5173
pause
