@echo off
setlocal EnableExtensions

set "APP_DIR=%~dp0"
if "%APP_DIR:~-1%"=="\" set "APP_DIR=%APP_DIR:~0,-1%"

set "VENV_PY=%APP_DIR%\.venv\Scripts\python.exe"
set "VENV_PYW=%APP_DIR%\.venv\Scripts\pythonw.exe"

if not exist "%VENV_PY%" (
    echo Error: Virtual environment not found at "%APP_DIR%\.venv".
    echo Please run install.bat first.
    pause
    exit /b 1
)

cd /d "%APP_DIR%"
if errorlevel 1 (
    echo Error: Could not change directory to "%APP_DIR%".
    pause
    exit /b 1
)

for /f "usebackq delims=" %%P in (`call "%VENV_PY%" -c "from resume_builder import settings; print(settings.port())"`) do set "PORT=%%P"
if errorlevel 1 (
    echo Error: Failed to read configured port.
    pause
    exit /b 1
)
if "%PORT%"=="" set "PORT=2006"

"%VENV_PY%" -c "import json, sys, urllib.request; port = sys.argv[1]; r = urllib.request.urlopen(f'http://127.0.0.1:{port}/api/health', timeout=1.5); data = json.loads(r.read().decode('utf-8')); sys.exit(0 if isinstance(data, dict) and data.get('app') == 'resume-builder' else 1)" "%PORT%" >nul 2>&1
if not errorlevel 1 (
    echo Resume Builder is already running at http://localhost:%PORT%
    start "" "http://localhost:%PORT%"
    exit /b 0
)

echo Starting Resume Builder server...
start "" /B "%VENV_PYW%" -m resume_builder serve
if errorlevel 1 (
    echo Error: Failed to start Resume Builder server.
    pause
    exit /b 1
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
    echo Error: Resume Builder failed to start on port %PORT% within 30 seconds.
    echo Run this to see any error output:
    echo   "%VENV_PY%" -m resume_builder serve
    pause
    exit /b 1
)

echo Resume Builder started at http://localhost:%PORT%
start "" "http://localhost:%PORT%"
if errorlevel 1 (
    echo Please open http://localhost:%PORT% in your browser.
)

endlocal
exit /b 0
