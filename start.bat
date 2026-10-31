@echo off
setlocal
cd /d "%~dp0"
title Nebraska Bill Packet
set "VENV=%~dp0.venv"
set "PY=%VENV%\Scripts\python.exe"

if /i "%~1"=="--reinstall" if exist "%VENV%\installed.flag" del "%VENV%\installed.flag"
if exist "%PY%" goto have_venv

set "BASEPY="
py -3 -c "import sys; raise SystemExit(0 if sys.version_info >= (3, 11) else 1)" >nul 2>nul
if not errorlevel 1 set "BASEPY=py -3"
if defined BASEPY goto create_venv
python -c "import sys; raise SystemExit(0 if sys.version_info >= (3, 11) else 1)" >nul 2>nul
if not errorlevel 1 set "BASEPY=python"
if not defined BASEPY goto no_python

:create_venv
echo Creating a private Python environment in .venv ...
%BASEPY% -m venv "%VENV%"
if errorlevel 1 goto venv_failed

:have_venv
if exist "%VENV%\installed.flag" goto run_app
echo Installing required packages. This happens once and needs internet access ...
"%PY%" -m pip install --disable-pip-version-check -e "%~dp0."
if errorlevel 1 goto pip_failed
echo installed> "%VENV%\installed.flag"

:run_app
"%PY%" "%~dp0run.py" %*
if errorlevel 1 goto app_failed
exit /b 0

:no_python
echo.
echo Python 3.11 or newer was not found.
echo Install it from https://www.python.org/downloads/ ^(tick "Add python.exe to PATH"^),
echo then double-click start.bat again.
goto fail

:venv_failed
echo.
echo Could not create the .venv folder. Check that this folder is writable.
goto fail

:pip_failed
echo.
echo Package installation failed. Check your internet connection and run start.bat again.
goto fail

:app_failed
echo.
echo The app did not start or stopped with an error. The message above explains why.
goto fail

:fail
echo.
pause
exit /b 1
