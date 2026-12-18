@echo off
cd /d "%~dp0"
py -3 -m venv .venv
if errorlevel 1 goto fail
.venv\Scripts\python.exe -m pip install -r requirements-lock.txt
if errorlevel 1 goto fail
echo Installed. Double click start.cmd to run.
pause
exit /b 0
:fail
echo Installation failed. Install Python 3.12 or newer, then retry.
pause
exit /b 1
