@echo off
REM L1 read-protect (lightest): strings + flatten
REM usage: lock-L1.bat SRC OUT [extra...]   e.g. lock-L1.bat app.py app_l1.py --seed 1
call "%~dp0lock.bat" L1 %*
