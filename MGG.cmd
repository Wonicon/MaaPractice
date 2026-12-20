@echo off
setlocal
cd /d "%~dp0" || exit /b 1
set "PYTHONUTF8=1"
set "PYTHONPATH=%CD%\.mgg-lib"
set "MAAFW_BINARY_PATH="
if not exist ".mgg-lib\maa\bin\MaaFramework.dll" (
    echo Missing MaaFW. Run install.cmd first.
    exit /b 1
)
if defined MGG_PYTHON (
    "%MGG_PYTHON%" tools\mgg\main.py %*
    goto :done
)
python -c "import cv2, win32api; from maa.library import Library" >nul 2>&1
if errorlevel 1 (
    for /d %%P in ("%USERPROFILE%\AppData\Local\Python\pythoncore-*-64") do (
        "%%P\python.exe" -c "import cv2, win32api; from maa.library import Library" >nul 2>&1
        if not errorlevel 1 (
            "%%P\python.exe" tools\mgg\main.py %*
            goto :done
        )
    )
)
python tools\mgg\main.py %*
:done
exit /b %errorlevel%
