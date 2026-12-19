@echo off
setlocal
cd /d "%~dp0"
set "PYTHONUTF8=1"
set "PYTHONPATH=%CD%\.mgg-lib"
python tools\mgg\main.py %*
exit /b %errorlevel%
