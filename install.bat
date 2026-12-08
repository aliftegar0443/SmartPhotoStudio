@echo off
setlocal
cd /d "%~dp0"

echo Smart Photo Studio - source installer
echo.
python --version
if errorlevel 1 goto python_missing

if not exist "venv\Scripts\python.exe" (
    echo Creating virtual environment...
    python -m venv venv
    if errorlevel 1 goto failed
)

echo Installing project dependencies...
"venv\Scripts\python.exe" -m pip install --upgrade pip
if errorlevel 1 goto failed
"venv\Scripts\python.exe" -m pip install -r requirements.txt
if errorlevel 1 goto failed

echo Creating Desktop shortcut...
"venv\Scripts\python.exe" install_desktop_shortcut.py
if errorlevel 1 goto failed

if not exist "venv\Scripts\pythonw.exe" goto failed
echo Starting Smart Photo Studio...
start "" "%CD%\venv\Scripts\pythonw.exe" "%CD%\main.py"
goto done

:python_missing
echo Python was not found. Install Python 3.10 or later and enable it on PATH.
pause
exit /b 1

:failed
echo Installation failed. Review the error messages above and try again.
pause
exit /b 1

:done
endlocal
