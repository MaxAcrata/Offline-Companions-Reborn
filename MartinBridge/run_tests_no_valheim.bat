@echo off
setlocal EnableExtensions

rem ============================================================
rem  MartinBridge unit tests - NO Valheim required.
rem  Pure-logic suite (MartinBridge.Tests) + optional mock tests.
rem  Does NOT launch the game, does NOT copy files into profiles.
rem ============================================================

title MartinBridge tests (no Valheim)

set "ROOT=D:\Projects\MARTIN-BRIDGE-CONTEXT-02"
set "PLUGIN_DIR=%ROOT%\MartinBridge"
set "TESTS_PROJ=%ROOT%\MartinBridge.Tests\MartinBridge.Tests.csproj"
set "MOCK_DIR=D:\Projects\Martin-Bridge-Mock"
set "MOCK_PY=D:\Projects\Martin Unified\.venv\Scripts\python.exe"

echo === MartinBridge tests (no Valheim) ===
echo Root:  "%ROOT%"
echo.

rem Valheim is NOT needed. Warn only if it happens to be running.
tasklist /FI "IMAGENAME eq valheim.exe" /NH 2>nul | find /I "valheim.exe" >nul
if not errorlevel 1 (
    echo NOTE: Valheim is running. Tests still work; close the game before deploying DLL.
    echo.
)

if not exist "%TESTS_PROJ%" (
    echo ERROR: test project not found:
    echo   "%TESTS_PROJ%"
    goto :fail
)

echo [1/2] Build + run MartinBridge.Tests ...
dotnet run --project "%TESTS_PROJ%" -c Release --no-launch-profile -- "%PLUGIN_DIR%"
if errorlevel 1 (
    echo.
    echo ERROR: MartinBridge.Tests failed.
    goto :fail
)
echo.
echo MartinBridge.Tests OK.
echo.

echo [2/2] Martin-Bridge-Mock pytest ...
if not exist "%MOCK_DIR%\tests" (
    echo SKIP: mock tests not found at "%MOCK_DIR%\tests"
    goto :done
)
if not exist "%MOCK_PY%" (
    echo SKIP: python not found at "%MOCK_PY%"
    goto :done
)
pushd "%MOCK_DIR%"
"%MOCK_PY%" -m pytest tests -q --tb=line
if errorlevel 1 (
    popd
    echo.
    echo ERROR: mock tests failed.
    goto :fail
)
popd
echo Mock tests OK.

:done
echo.
echo === ALL TESTS PASSED (Valheim was not used) ===
exit /b 0

:fail
echo.
echo === TESTS FAILED ===
pause
exit /b 1
