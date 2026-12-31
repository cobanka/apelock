# ApeLock K230 真机验证入口（保存到 /sdcard/main.py，重启或 IDE 运行）
import os
import sys
os.chdir('/sdcard')
if '/sdcard' not in sys.path:
    sys.path.insert(0, '/sdcard')
exec(open('/sdcard/apelock_test.py').read())
