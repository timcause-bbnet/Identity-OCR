@echo off
set PATH=%~dp0node;%PATH%
echo Using Local Node.js:
node -v
echo Installing dependencies...
npm install
if %ERRORLEVEL% NEQ 0 (
    echo NPM Install Failed!
    pause
    exit /b %ERRORLEVEL%
)
echo Dependencies installed.
