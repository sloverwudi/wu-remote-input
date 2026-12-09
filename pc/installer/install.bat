@echo off
title WuInput Setup

REM ==== Wu Input PC installer (ASCII only, avoid codepage issues) ====

net session >nul 2>&1
if %errorlevel% neq 0 (
    echo Administrator rights required. Please click YES on the UAC popup...
    powershell -NoProfile -Command "Start-Process -FilePath '%~f0' -Verb RunAs"
    exit /b
)

set "DEST=C:\WuInput"
echo Installing to %DEST% ...
xcopy /E /I /Y "%~dp0app" "%DEST%" >nul
if errorlevel 1 (
    echo Install failed: copy error.
    pause
    exit /b 1
)

REM ==== Firewall rules (idempotent) ====
netsh advfirewall firewall delete rule name="WuInput HTTP" >nul 2>&1
netsh advfirewall firewall delete rule name="WuInput ASR" >nul 2>&1
netsh advfirewall firewall delete rule name="WuInput Discovery" >nul 2>&1
netsh advfirewall firewall add rule name="WuInput HTTP" dir=in action=allow protocol=TCP localport=18555 >nul
netsh advfirewall firewall add rule name="WuInput ASR" dir=in action=allow protocol=TCP localport=18556 >nul
netsh advfirewall firewall add rule name="WuInput Discovery" dir=in action=allow protocol=UDP localport=18557 >nul

REM ==== Startup shortcut (current user) ====
powershell -NoProfile -Command "$ws = New-Object -ComObject WScript.Shell; $lnk = $ws.CreateShortcut([Environment]::GetFolderPath('Startup') + '\WuInputWatchdog.lnk'); $lnk.TargetPath = '%DEST%\WuInputWatchdog.exe'; $lnk.WorkingDirectory = '%DEST%'; $lnk.Save()"

REM ==== Start server and watchdog ====
taskkill /F /IM WuInputServer.exe >nul 2>&1
taskkill /F /IM WuInputWatchdog.exe >nul 2>&1
start "" "%DEST%\WuInputServer\WuInputServer.exe"
start "" "%DEST%\WuInputWatchdog.exe"

echo.
echo ============================================
echo  Install complete!
echo  - Tray icon at bottom-right (green = phone online)
echo  - Phone App: Settings - Scan QR code to pair
echo  - Voice model auto-downloads on first use (~450MB, once)
echo  - Uninstall: delete C:\WuInput and the Startup
echo    shortcut WuInputWatchdog.lnk
echo ============================================
pause
