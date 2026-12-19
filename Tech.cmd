@echo off
setlocal
cd /d "%~dp0" || exit /b 1
set "PYTHONUTF8=1"
set "PYTHONPATH=%CD%\.mgg-lib;%CD%\tools\mgg"
set "MAAFW_BINARY_PATH="
if not exist ".mgg-lib\maa\bin\MaaFramework.dll" (
    echo Missing MaaFW. Run install.cmd first.
    exit /b 1
)
python tools\tech\main.py %*
exit /b %errorlevel%
