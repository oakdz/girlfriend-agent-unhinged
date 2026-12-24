@echo off
rem Installs into .venv on first run, then starts her.
cd /d "%~dp0"
if not exist .venv\ready (
    py -3 -m venv .venv || goto :fail
    .venv\Scripts\python -m pip install -r requirements.txt || goto :fail
    type nul > .venv\ready
)
start "" .venv\Scripts\pythonw -m waifu
exit /b 0
:fail
echo Setup failed. Is Python 3.10 or newer installed from python.org?
pause
exit /b 1
