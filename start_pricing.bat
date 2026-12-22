@echo off
rem Double-click to run the onboarding and pricing app on this computer (http://localhost:8002)
setlocal
cd /d "%~dp0"
if not exist "pricing_app\requirements.txt" (
  echo Extract the whole ZIP file to a folder first, then run this file from there.
  goto fail
)
set "PY=py -3"
%PY% --version >nul 2>&1 || set "PY=python"
%PY% -c "import sys; sys.exit(sys.version_info < (3, 11))" >nul 2>&1 || (
  echo Python 3.11 or newer is required. Install it from https://www.python.org/downloads/ and run this file again.
  goto fail
)
if not exist ".venv\ready" (
  echo First run: installing the required packages. This needs an internet connection.
  %PY% -m venv .venv || goto fail
  ".venv\Scripts\python.exe" -m pip install --disable-pip-version-check -q -r pricing_app\requirements.txt || goto fail
  echo ok> ".venv\ready"
)
".venv\Scripts\python.exe" -m pricing_app || goto fail
exit /b 0

:fail
echo.
echo The app did not start. See the message above.
pause
exit /b 1
