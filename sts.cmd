@echo off
rem Zero-setup launcher for cmd / PowerShell:  tools\soar-test\sts run -p smoke
setlocal
set "HERE=%~dp0"
set "VENV=%HERE%.venv"
set "PYTHONUTF8=1"
if exist "%VENV%\Scripts\python.exe" if exist "%VENV%\.stamp" goto run

set "PY="
py -3 -c "import sys; assert sys.version_info >= (3, 9)" >nul 2>&1 && set "PY=py -3"
if not defined PY python -c "import sys; assert sys.version_info >= (3, 9)" >nul 2>&1 && set "PY=python"
if not defined PY (
  echo [sts] need Python 3.9+ ^(python.org installer, tick "Add to PATH"^)
  exit /b 1
)
echo [sts] setting up python env with %PY% ^(one time^)...
%PY% -m venv "%VENV%" || exit /b 1
"%VENV%\Scripts\python.exe" -m pip install -q --upgrade pip
"%VENV%\Scripts\python.exe" -m pip install -q -e "%HERE%.[can]" || exit /b 1
type nul > "%VENV%\.stamp"

:run
"%VENV%\Scripts\python.exe" -m soartest %*
exit /b %ERRORLEVEL%
