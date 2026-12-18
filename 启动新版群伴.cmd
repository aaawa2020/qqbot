@echo off
setlocal
set "ROOT=%USERPROFILE%\Desktop\QunBan-LLBot"
if not exist "%ROOT%\cloud-package.json" goto missing
if not exist "%ROOT%\runtime-llbot\" goto missing
if not exist "%ROOT%\data\qunban.db" goto missing
cd /d "%ROOT%"
start "" "%~dp0release\QunBan\QunBan.exe" --cloud-root "%ROOT%"
exit /b
:missing
echo Cannot find the existing QunBan-LLBot installation and data in "%ROOT%".
pause
exit /b 1
