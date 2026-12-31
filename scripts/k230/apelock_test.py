# -*- coding: utf-8 -*-
# ApeLock K230 真机测试编排器 v2（多文件工程 + AI 模型资产）
# 场景: T1 工程载荷运行 / T2 缺 lic / T3 篡改 wrap / T4 他人 lic /
#       T5 资产读取 / T6 大模型流式解密（asset_unpack + SHA 校验）
# CanMV v1.6 适配: 无 append（日志整文件重写）、无 sys.stdout
# （builtins.print 捕获）、无 os.path（try/except open）
import sys
import os

_RESULT = '/sdcard/apelock_result.txt'
_LINES = []


def _log(s):
    _LINES.append(str(s))
    try:
        with open(_RESULT, 'w') as f:
            f.write('\n'.join(_LINES) + '\n')
    except OSError:
        pass


def _run_payload():
    """执行 proj_enc.py（工程容器解密 + import 钩子 + 入口运行）。"""
    src = open('/sdcard/proj_enc.py').read()
    import builtins
    cap = []
    orig = builtins.print

    def _p(*a, **kw):
        cap.append(' '.join(str(x) for x in a))

    builtins.print = _p
    try:
        exec(src, {'__name__': '__main__'})
    finally:
        builtins.print = orig
    return '\n'.join(cap)


def _swap_lic(text):
    with open('/sdcard/app.lic', 'w') as f:
        f.write(text)


def _read_lic():
    with open('/sdcard/app.lic') as f:
        return f.read()


try:
    os.chdir('/sdcard')
    if '/sdcard' not in sys.path:
        sys.path.insert(0, '/sdcard')
    _log('orch=start')

    try:
        _good = _read_lic()
    except OSError:
        _good = ''
    try:
        with open('/sdcard/app_wrong.lic') as f:
            _wrong = f.read()
    except OSError:
        _wrong = ''

    # T1) 正确 lic + 本机：工程载荷运行（多模块 import 钩子）
    _swap_lic(_good)
    _out = _run_payload()
    _log('T1_payload_out=' + repr(_out))

    # T2) 缺 lic：应拒绝
    os.rename('/sdcard/app.lic', '/sdcard/app.lic.bak')
    try:
        _run_payload()
        _log('T2_no_lic=FAIL(ran)')
    except Exception as e:
        _log('T2_no_lic=refused:' + repr(e))
    os.rename('/sdcard/app.lic.bak', '/sdcard/app.lic')

    # T3) 篡改 wrap（翻转信封一个字符）：应完整性失败
    _lines = []
    for _ln in _good.splitlines():
        if _ln.startswith('wrap='):
            _w = _ln[5:]
            _ch = 'A' if _w[0] != 'A' else 'B'
            _ln = 'wrap=' + _ch + _w[1:]
        _lines.append(_ln)
    _swap_lic('\n'.join(_lines) + '\n')
    try:
        _run_payload()
        _log('T3_tamper=FAIL(ran)')
    except Exception as e:
        _log('T3_tamper=refused:' + repr(e))

    # T4) 他人 lic（别的 uid 签发）：应指纹不匹配
    if _wrong:
        _swap_lic(_wrong)
        try:
            _run_payload()
            _log('T4_wrong_lic=FAIL(ran)')
        except Exception as e:
            _log('T4_wrong_lic=refused:' + repr(e))
        _swap_lic(_good)

    import apelock_mcu

    # T5) 资产绑定读取（整文件入内存路径）
    _data = apelock_mcu.asset_read('/sdcard/model.ape', 'model.kmodel')
    _log('T5_asset_read len=%d' % len(_data))

    # T6) 大模型流式解密（asset_unpack，O(chunk) 内存）+ SHA 校验
    _exp = {}
    try:
        import json as _json
        with open('/sdcard/expected.json') as f:
            _exp = _json.loads(f.read())
    except OSError:
        pass
    _out_m = '/sdcard/model.dec.kmodel'
    _n = apelock_mcu.asset_unpack('/sdcard/model.ape', 'model.kmodel',
                                  _out_m, chunk=65536)
    _log('T6_unpack len=%d' % _n)
    import uhashlib as _uh
    _h = _uh.sha256()
    with open(_out_m, 'rb') as f:
        while True:
            _b = f.read(65536)
            if not _b:
                break
            _h.update(_b)
    _sha = __import__('binascii').hexlify(_h.digest()).decode()
    _log('T6_sha=' + _sha)
    if _exp.get('model_sha'):
        _log('T6_sha_match=' + str(_sha == _exp['model_sha']))
    # 明文即用即删（诚实边界：明文不该留在卡上）
    os.remove(_out_m)
    _log('T6_plaintext_removed=True')

    _log('ALL-DONE')
except Exception as e:
    _log('ORCH-FAIL')
    sys.print_exception(e, sys.stdout)
