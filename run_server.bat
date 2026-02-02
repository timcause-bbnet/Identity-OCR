@echo off
set PATH=%~dp0node;%~dp0tesseract;%PATH%
cd backend

if not exist venv (
    echo Creating Python Venv...
    python -m venv venv
)

call venv\Scripts\activate
echo Installing requirements...
pip install -r requirements.txt
echo Starting Backend Server...
uvicorn server:app --reload --port 58998 --host 0.0.0.0
