@echo off
chcp 65001 >nul
cd /d "%~dp0"
rem Prefer the bundled runtime (from setup_portable.ps1) so agents calling python/claude use it too
if exist "%~dp0runtime\bin" set "PATH=%~dp0runtime\bin;%PATH%"
if exist "%~dp0runtime\python\python.exe" set "PATH=%~dp0runtime\python;%PATH%"
python server.py --port 4041 --open %*
if errorlevel 1 pause
