@echo off
rem The simulated board for cmd / PowerShell:  sim (dashboard)  |  sim term  |  sim run cmd  |  sim com COM11
setlocal
set "HERE=%~dp0"
if "%~1"=="" ( call "%HERE%sts.cmd" dash --port sim & exit /b %ERRORLEVEL% )
if /i "%~1"=="term" ( call "%HERE%sts.cmd" sim & exit /b %ERRORLEVEL% )
if /i "%~1"=="tcp" (
  if "%~2"=="" ( call "%HERE%sts.cmd" sim --tcp 7000 ) else ( call "%HERE%sts.cmd" sim --tcp %2 )
  exit /b %ERRORLEVEL%
)
if /i "%~1"=="com" ( call "%HERE%sts.cmd" sim --com %2 %3 %4 & exit /b %ERRORLEVEL% )
set "CMD=%~1"
shift
call "%HERE%sts.cmd" %CMD% --port sim %1 %2 %3 %4 %5 %6 %7 %8
exit /b %ERRORLEVEL%
