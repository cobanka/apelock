@echo off
REM ============================================================
REM  apelock lock security-level one-shot wrapper (v1.10.2+)
REM  Usage:
REM    lock.bat L1 SRC OUT [extra...]
REM    lock.bat L2 SRC OUT [extra...]
REM    lock.bat L3 SRC OUT [extra...]
REM    lock.bat L4 SRC OUT pub.pem bindFP [extra...]
REM
REM  Levels:
REM    L1 read-protect : strings + flatten (fastest, static eyeballing)
REM    L2 source-level : L1 + dyn strict + private + anti-dump
REM    L3 process hard : rt c + vm + assert-call + proc-mitigation
REM    L4 deliver/lic  : L3 + license + keybind + anti-debug (1-machine-1-key)
REM
REM  Requires: pip install -e <apelock repo> first; python = that env
REM ============================================================
setlocal

if "%~3"=="" (
    echo usage: lock.bat LEVEL SRC OUT [extra...]  ^(L4 needs: pub.pem bindFP^)
    exit /b 2
)

set LEVEL=%1
set SRC=%2
set OUT=%3

if /I "%LEVEL%"=="L4" goto L4

REM ---- L1/L2/L3: forward from the 4th argument ----
shift
shift
shift
set PASS=
:COLLECT
if "%~1"=="" goto COLLECTED
set PASS=%PASS% %1
shift
goto COLLECT
:COLLECTED
python -m apelock.cli lock "%SRC%" -o "%OUT%" --level %LEVEL%%PASS%
exit /b %errorlevel%

:L4
if "%~5"=="" (
    echo L4 requires: pub.pem and bindFP arguments.
    exit /b 2
)
set PUB=%4
set FP=%5
shift
shift
shift
shift
shift
set PASS=
:COLLECT4
if "%~1"=="" goto COLLECTED4
set PASS=%PASS% %1
shift
goto COLLECT4
:COLLECTED4
python -m apelock.cli lock "%SRC%" -o "%OUT%" --level %LEVEL% --license "%PUB%" --bind %FP%%PASS%
exit /b %errorlevel%
