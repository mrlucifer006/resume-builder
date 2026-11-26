@echo off
setlocal EnableExtensions

set "APP_DIR=%~dp0"
if "%APP_DIR:~-1%"=="\" set "APP_DIR=%APP_DIR:~0,-1%"

set "STARTUP_VBS=%APPDATA%\Microsoft\Windows\Start Menu\Programs\Startup\ResumeBuilder.vbs"
if exist "%STARTUP_VBS%" (
    del /f /q "%STARTUP_VBS%"
    if errorlevel 1 (
        echo Error: Could not remove startup file "%STARTUP_VBS%".
        pause
        exit /b 1
    )
    echo Removed Windows startup entry: "%STARTUP_VBS%"
)

echo Stopping running Resume Builder server ^(if any^)...
for /f "usebackq delims=" %%P in (`powershell -NoProfile -Command "Get-CimInstance Win32_Process -Filter \"Name='pythonw.exe' OR Name='python.exe'\" | Where-Object { $_.CommandLine -like '*resume_builder*' } | Select-Object -ExpandProperty ProcessId" 2^>nul`) do (
    taskkill /F /PID %%P >nul 2>&1
    if not errorlevel 1 (
        echo Stopped Resume Builder process PID %%P
    )
)

if defined RB_HOME (
    set "DATA_DIR=%RB_HOME%"
) else (
    set "DATA_DIR=%APPDATA%\ResumeBuilder"
)

if not exist "%DATA_DIR%" goto :after_data
set "CONFIRM="
set /p "CONFIRM=Delete your saved settings and profile? [y/N] "
if /i "%CONFIRM%"=="y" goto :delete_data
if /i "%CONFIRM%"=="yes" goto :delete_data
echo Kept saved settings and profile in: "%DATA_DIR%"
goto :after_data

:delete_data
rmdir /s /q "%DATA_DIR%"
if errorlevel 1 (
    echo Error: Failed to delete "%DATA_DIR%".
    pause
    exit /b 1
)
echo Deleted data directory: "%DATA_DIR%"

:after_data

echo.
echo Uninstall complete. Generated resumes in Documents were kept.
pause
endlocal
exit /b 0
