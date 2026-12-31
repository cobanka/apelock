@echo off
REM L3 process-hard: rt c + strings/flatten/private/anti-dump
REM                  + dyn strict + assert-call + proc-mitigation + vm
REM NOTE: rt c 原生支持 dyn 解密/门禁与 C-VM 函数体（P0-A 后 opcode 全覆盖），
REM       默认 --level L3 即 rt c + dyn strict + vm，无需切 --rt py。
REM       --dyn off 时按设计跳过 --vm（VM 化要求 dyn != off）。
REM needs apelock_runtime/ near build machine (build-runtime.bat once)
REM usage: lock-L3.bat SRC OUT [extra...]
call "%~dp0lock.bat" L3 %*
