# ==== ApeLock K230 真机验证 · 在 IDE 里整段粘贴运行 ====
import machine
import socket
import sys
import os


def _cid():
    c = machine.chipid()
    if isinstance(c, (bytes, bytearray)):
        import binascii
        c = binascii.hexlify(c).decode()
    return c


cid = _cid()
print('chipid:', cid)
_HOST = '192.168.1.6'

# ---- 激活 WiFi（IDE 接管后 µPy 侧 NIC 需重新拉起）----
# 凭据来源（优先级）：环境变量 APELOCK_K230_SSID/PWD（µPy unix 端口）
# → 设备 /sdcard/wifi_config.json 第一条有效项（不再硬编码明文）
def _wifi_creds():
    import os as _os
    _sid = getattr(_os, 'environ', {}).get('APELOCK_K230_SSID', '')
    _pwd = getattr(_os, 'environ', {}).get('APELOCK_K230_PWD', '')
    if _sid:
        return _sid, _pwd
    try:
        import json as _json
        with open('/sdcard/wifi_config.json') as _f:
            _cfg = _json.load(_f)
        for _w in _cfg.get('network', {}).get('wifi_list', []):
            _ssid = _w.get('ssid', '')
            if _ssid and _ssid not in ('a-wifi', 'b-wifi') and \
                    _w.get('pwd'):
                return _ssid, _w['pwd']
    except Exception:
        pass
    return None


_creds = _wifi_creds()
import network
_sta = network.WLAN(network.STA_IF)
try:
    _sta.active(True)
except Exception:
    pass
if not _sta.isconnected():
    if not _creds:
        raise OSError('wifi 凭据缺失：设备 wifi_config.json 无有效项，'
                      '或设置 APELOCK_K230_SSID/PWD')
    print('wifi connecting to', _creds[0], '...')
    _sta.connect(_creds[0], _creds[1])
    import time
    _t0 = time.time()
    while not _sta.isconnected() and time.time() - _t0 < 25:
        time.sleep(0.5)
if not _sta.isconnected():
    raise OSError('wifi connect failed')
print('wifi ok, ip:', _sta.ifconfig()[0])


def _rxn(s, n):
    b = b''
    while len(b) < n:
        c = s.recv(n - len(b))
        if not c:
            raise OSError('eof')
        b += c
    return b


s = socket.socket()
s.settimeout(240)
s.connect((_HOST, 8899))
m = ('HELLO ' + cid).encode()
s.send(len(m).to_bytes(4, 'big') + m)
while True:
    n = int.from_bytes(_rxn(s, 4), 'big')
    fn = _rxn(s, n).decode()
    if fn == '#DONE':
        break
    n2 = int.from_bytes(_rxn(s, 4), 'big')
    buf = b''
    while len(buf) < n2:
        buf += _rxn(s, min(4096, n2 - len(buf)))
    with open('/sdcard/' + fn, 'wb') as f:
        f.write(buf)
    print('got', fn, n2)
s.close()
print('files ok, running tests...')
os.chdir('/sdcard')
if '/sdcard' not in sys.path:
    sys.path.insert(0, '/sdcard')
try:
    exec(open('/sdcard/apelock_test.py').read())
except Exception as e:
    sys.print_exception(e)
res = open('/sdcard/apelock_result.txt').read()
print('=== APELOCK-RESULT-BEGIN ===')
print(res)
print('=== APELOCK-RESULT-END ===')
try:
    s2 = socket.socket()
    s2.settimeout(30)
    s2.connect((_HOST, 8899))
    s2.send(len(res).to_bytes(4, 'big') + res.encode())
    s2.close()
except Exception as e:
    print('result upload skipped:', e)
