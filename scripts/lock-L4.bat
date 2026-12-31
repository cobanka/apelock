@echo off
REM L4 deliver/license-tier: L3 + license + keybind + anti-debug
REM One machine one license: moving artifact fails closed - removing the
REM gate rows does not help (outer payload keys are fingerprint-coupled).
REM prepare:  apelock genkeys KEYSDIR
REM           apelock ops issue --key KEYSDIR\private.pem --product NAME ^
REM                --expiry YYYY-MM-DD --id ID --bind FP --lic-dir issued
REM get FP:   apebox fingerprint   or   apelock fingerprint
REM usage: lock-L4.bat SRC OUT pub.pem bindFP --product NAME --lic-name X.lic
REM ship: artifact + SAME-NAME .lic in the same folder
call "%~dp0lock.bat" L4 %*
