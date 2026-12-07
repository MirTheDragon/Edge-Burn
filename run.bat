@echo off
REM Edge Burn launcher: first run creates a Python environment and a desktop shortcut, then starts the app.
cd /d "%~dp0"
if not exist ".venv\Scripts\python.exe" (
    echo [Edge Burn] First run: creating Python environment...
    where py >nul 2>nul && (py -3 -m venv .venv) || (python -m venv .venv)
    if not exist ".venv\Scripts\python.exe" (
        echo Python 3.10+ is required. Install it from https://www.python.org/downloads/ and tick "Add to PATH".
        pause
        exit /b 1
    )
    ".venv\Scripts\python.exe" -m pip install --upgrade pip
    ".venv\Scripts\python.exe" -m pip install -r requirements.txt
    call "%~dp0make_shortcut.bat"
) else (
    ".venv\Scripts\python.exe" -m pip install -q -r requirements.txt >nul 2>nul
)
start "" ".venv\Scripts\pythonw.exe" main.py %*
