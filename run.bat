@echo off
setlocal
cd /d "%~dp0"

if not exist ".venv\Scripts\python.exe" (
    echo Virtual environment not found.
    echo Create it with:
    echo   "C:\Users\asus\AppData\Local\Programs\Python\Python312\python.exe" -m venv .venv
    echo   .venv\Scripts\python.exe -m pip install -r requirements.txt
    exit /b 1
)

".venv\Scripts\python.exe" "src\main.py" %*
exit /b %ERRORLEVEL%
