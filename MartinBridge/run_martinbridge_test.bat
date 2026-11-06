@echo off
setlocal EnableExtensions DisableDelayedExpansion

title MartinBridge Stage A-0 - Test profile New

rem MartinBridge is a BepInEx DLL. Run Valheim using r2modman Start modded.
rem This helper never builds OCRS and never launches or modifies the game automatically.
set "SOURCE=D:\Projects\Offline-Companions-Reborn\MartinBridge\bin\Release\net472\MartinBridge.dll"
set "PROFILE=%APPDATA%\r2modmanPlus-local\Valheim\profiles\New"
set "PLUGINS=%PROFILE%\BepInEx\plugins"
set "DEST=%PLUGINS%\MartinBridge"
set "LOG=%PROFILE%\BepInEx\LogOutput.log"

echo === MartinBridge Stage A-0 test helper ===
echo Source: "%SOURCE%"
echo Profile: "%PROFILE%"
echo.

if not exist "%SOURCE%" (
    echo ERROR: MartinBridge.dll not found. Build MartinBridge first using build.ps1.
    goto :fail
)
if not exist "%PLUGINS%\" (
    echo ERROR: Test profile plugins folder not found.
    echo Open r2modman and confirm that profile New exists.
    goto :fail
)

tasklist /FI "IMAGENAME eq valheim.exe" /NH 2>nul | find /I "valheim.exe" >nul
if not errorlevel 1 (
    echo ERROR: Valheim is running. Close it before copying the plugin.
    goto :fail
)

powershell -NoProfile -Command "if (Get-ChildItem -LiteralPath '%PLUGINS%' -Filter 'Companions.dll' -Recurse -File -ErrorAction SilentlyContinue | Select-Object -First 1) {exit 0} else {exit 1}"
if errorlevel 1 (
    echo WARNING: Companions.dll was not found in the test profile.
    echo Verify that OCRS is enabled in r2modman before starting Valheim.
    echo.
)

set /p "CONFIRM=Copy ONLY MartinBridge.dll into test profile New? [Y/N]: "
if /I not "%CONFIRM%"=="Y" (
    echo Cancelled. No files changed.
    exit /b 0
)

if not exist "%DEST%\" mkdir "%DEST%"
if errorlevel 1 (
    echo ERROR: Could not create destination directory.
    goto :fail
)

if exist "%DEST%\MartinBridge.dll" (
    copy /Y "%DEST%\MartinBridge.dll" "%DEST%\MartinBridge.dll.backup-%RANDOM%" >nul
    if errorlevel 1 (
        echo ERROR: Could not back up existing plugin. Copy cancelled.
        goto :fail
    )
)
copy /Y "%SOURCE%" "%DEST%\MartinBridge.dll" >nul
if errorlevel 1 (
    echo ERROR: Plugin copy failed.
    goto :fail
)

echo.
echo MartinBridge.dll copied to test profile New.
echo IMPORTANT: Start Valheim manually via r2modman ^> New ^> Start modded.
echo Do not copy Companions.dll or other game libraries to this folder.
echo.
set /p "OPENLOG=Open BepInEx log in Notepad (if it exists)? [Y/N]: "
if /I "%OPENLOG%"=="Y" (
    if exist "%LOG%" (
        start "" notepad.exe "%LOG%"
    ) else (
        echo Log not found yet. It is created when modded Valheim runs.
    )
)
exit /b 0

:fail
echo.
pause
exit /b 1
