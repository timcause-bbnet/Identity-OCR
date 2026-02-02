@echo off
echo.
echo ===================================================
echo   OCR2 Demo Launcher (NPM Not Required)
echo   Opening Backend Server & Static Client...
echo ===================================================
echo.

start cmd /k "run_server.bat"

echo Waiting for server to initialize...
timeout /t 5

start "" "static_client.html"

echo.
echo System started!
echo 1. Backend API is running on port 58998
echo 2. Browser should have opened the client interface
echo.
pause
