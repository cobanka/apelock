@echo off
REM L2 source-level: L1 + dyn strict + private + anti-dump (rt py)
REM usage: lock-L2.bat SRC OUT [extra...]
call "%~dp0lock.bat" L2 %*
