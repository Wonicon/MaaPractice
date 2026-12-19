@echo off
setlocal
cd /d "%~dp0" || exit /b 1
set "PYTHONUTF8=1"
set "PYTHONPATH="
set "MAAFW_BINARY_PATH="

python -c "import sys; sys.exit(sys.version_info < (3, 11) or sys.maxsize <= 2**32)"
if errorlevel 1 (
    echo Python 3.11 or newer ^(64-bit^) is required on PATH.
    exit /b 1
)

python -m pip install --upgrade --target ".mgg-lib" -r requirements.txt || exit /b 1

rem PYTHONPATH alone does not process pywin32.pth in a pip --target directory.
if not exist ".mgg-lib\sitecustomize.py" echo import os, site; site.addsitedir(os.path.dirname(__file__))> ".mgg-lib\sitecustomize.py"
set "PYTHONPATH=%CD%\.mgg-lib"
python -s -c "import cv2, jsonc, jsonschema, numpy, win32api, win32event, win32gui, win32process; from maa.library import Library; print('MaaFW', Library.version())" || exit /b 1
echo Dependencies installed. Run MGG.cmd --help or Tech.cmd --help.
