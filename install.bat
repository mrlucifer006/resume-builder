@echo off
setlocal EnableExtensions

set "APP_DIR=%~dp0"
if "%APP_DIR:~-1%"=="\" set "APP_DIR=%APP_DIR:~0,-1%"

cd /d "%APP_DIR%"
if errorlevel 1 (
    echo Error: Could not change directory to "%APP_DIR%".
    pause
    exit /b 1
)

set "PY_CMD="
py -3 -c "import sys; sys.exit(0 if sys.version_info >= (3, 10) else 1)" >nul 2>&1
if not errorlevel 1 (
    set "PY_CMD=py -3"
) else (
    python -c "import sys; sys.exit(0 if sys.version_info >= (3, 10) else 1)" >nul 2>&1
    if not errorlevel 1 (
        set "PY_CMD=python"
    )
)

if "%PY_CMD%"=="" (
    where winget >nul 2>&1
    if errorlevel 1 (
        echo Python 3.10 or newer is required, and winget was not found.
        echo Please download and install Python 3.12 from:
        echo   https://www.python.org/downloads/
        echo Make sure to check "Add python.exe to PATH" during setup.
        pause
        exit /b 1
    )
    echo Python 3.10+ not found. Installing Python 3.12 via winget...
    winget install -e --id Python.Python.3.12 --scope user --accept-source-agreements --accept-package-agreements
    if errorlevel 1 (
        echo Error: winget failed to install Python 3.12.
        echo Please install it manually from https://www.python.org/downloads/
        pause
        exit /b 1
    )
    echo.
    echo Python 3.12 was installed successfully.
    echo Please close this window, open a new terminal, and run install.bat again
    echo so Windows picks up the updated PATH.
    pause
    exit /b 0
)

set "VENV_DIR=%APP_DIR%\.venv"
set "VENV_PY=%VENV_DIR%\Scripts\python.exe"
set "VENV_PYW=%VENV_DIR%\Scripts\pythonw.exe"

if not exist "%VENV_PY%" (
    echo Creating virtual environment in "%VENV_DIR%"...
    %PY_CMD% -m venv "%VENV_DIR%"
    if errorlevel 1 (
        echo Error: Failed to create virtual environment.
        pause
        exit /b 1
    )
)

echo Installing required Python packages...
"%VENV_PY%" -m pip install -r "%APP_DIR%\requirements.txt"
if errorlevel 1 (
    echo Error: Failed to install packages from requirements.txt.
    pause
    exit /b 1
)

set "STARTUP_DIR=%APPDATA%\Microsoft\Windows\Start Menu\Programs\Startup"
set "STARTUP_VBS=%STARTUP_DIR%\ResumeBuilder.vbs"

echo Registering Windows startup entry...
"%VENV_PY%" -m resume_builder.autostart vbs "%STARTUP_VBS%" "%APP_DIR%" "%VENV_PY%" 2006
if errorlevel 1 (
    echo Error: Failed to write "%STARTUP_VBS%".
    pause
    exit /b 1
)

for /f "usebackq delims=" %%P in (`call "%VENV_PY%" -c "from resume_builder import settings; print(settings.port())"`) do set "PORT=%%P"
if errorlevel 1 (
    echo Error: Failed to determine server port.
    pause
    exit /b 1
)
if "%PORT%"=="" set "PORT=2006"

"%VENV_PY%" -c "import json, sys, urllib.request; port = sys.argv[1]; r = urllib.request.urlopen(f'http://127.0.0.1:{port}/api/health', timeout=1.5); data = json.loads(r.read().decode('utf-8')); sys.exit(0 if isinstance(data, dict) and data.get('app') == 'resume-builder' else 1)" "%PORT%" >nul 2>&1
if errorlevel 1 (
    echo Starting Resume Builder server...
    start "" /B "%VENV_PYW%" -m resume_builder serve
    if errorlevel 1 (
        echo Error: Failed to launch Resume Builder server.
        pause
        exit /b 1
    )
)

set "READY=0"
for /l %%I in (1,1,30) do (
    "%VENV_PY%" -c "import json, sys, urllib.request; port = sys.argv[1]; r = urllib.request.urlopen(f'http://127.0.0.1:{port}/api/health', timeout=1.5); data = json.loads(r.read().decode('utf-8')); sys.exit(0 if isinstance(data, dict) and data.get('app') == 'resume-builder' else 1)" "%PORT%" >nul 2>&1
    if not errorlevel 1 (
        set "READY=1"
        goto :server_ready
    )
    "%VENV_PY%" -c "import time; time.sleep(1)" >nul 2>&1
)

:server_ready
if "%READY%"=="0" (
    echo Error: Resume Builder did not answer on http://127.0.0.1:%PORT% within 30 seconds.
    echo Try running manually to see errors:
    echo   "%VENV_PY%" -m resume_builder serve
    pause
    exit /b 1
)

echo Resume Builder is running at http://localhost:%PORT%
start "" "http://localhost:%PORT%"
if errorlevel 1 (
    echo Please open http://localhost:%PORT% in your browser.
)

endlocal
exit /b 0
