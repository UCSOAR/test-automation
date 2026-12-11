@echo off
rem Rebuild the Python environment and web dashboard after pulling or editing files.
rem Usage:
rem   update.cmd            reinstall Python env + rebuild dashboard
rem   update.cmd --pull     git pull --ff-only first, then rebuild
setlocal
set "HERE=%~dp0"
set "REPO=%HERE:~0,-1%"
set "VENV=%HERE%.venv"
set "PYTHONUTF8=1"
set "PULL=0"

:parse_args
if "%~1"=="" goto args_done
if /i "%~1"=="--pull" (
  set "PULL=1"
  shift
  goto parse_args
)
if /i "%~1"=="-h" goto usage
if /i "%~1"=="--help" goto usage
echo [update] unknown option: %~1 ^(use --pull or --help^)
exit /b 1

:usage
echo Rebuild the Python environment and web dashboard after pulling or editing files.
echo   update.cmd            reinstall Python env + rebuild dashboard
echo   update.cmd --pull     git pull --ff-only first, then rebuild
exit /b 0

:args_done
if "%PULL%"=="1" (
  echo [update] pulling latest changes...
  git -C "%REPO%" pull --ff-only || exit /b 1
)

rem 1. Python environment: create .venv if missing, then reinstall soar-test
if exist "%VENV%\Scripts\python.exe" goto install_py
set "PY="
py -3 -c "import sys; assert sys.version_info >= (3, 9)" >nul 2>&1 && set "PY=py -3"
if not defined PY python -c "import sys; assert sys.version_info >= (3, 9)" >nul 2>&1 && set "PY=python"
if not defined PY (
  echo [update] need Python 3.9+ ^(python.org installer, tick "Add to PATH"^)
  exit /b 1
)
echo [update] setting up python env with %PY% ^(one time^)...
%PY% -m venv "%VENV%" || exit /b 1
"%VENV%\Scripts\python.exe" -m pip install -q --upgrade pip || exit /b 1

:install_py
echo [update] reinstalling soar-test into %VENV% ...
"%VENV%\Scripts\python.exe" -m pip install -q -e "%HERE%.[can]" || exit /b 1
type nul > "%VENV%\.stamp"

rem 2. Dashboard: npm install + npm run build
if not exist "%HERE%dashboard\package.json" goto done
where npm >nul 2>&1
if errorlevel 1 (
  echo [update] need Node.js ^(npm^) on PATH to build the dashboard ^(https://nodejs.org^)
  exit /b 1
)
pushd "%HERE%dashboard" || exit /b 1
echo [update] installing dashboard dependencies ^(npm install^)...
call npm install
if errorlevel 1 (
  popd
  exit /b 1
)
echo [update] building dashboard ^(npm run build^)...
call npm run build
if errorlevel 1 (
  popd
  exit /b 1
)
popd

:done
echo [update] done. Run sts.cmd to open the dashboard.
exit /b 0
