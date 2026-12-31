# -*- coding: utf-8 -*-
"""PyInstaller spec 生成（v1.11.21，P2：复杂项目手工接 PyInstaller 的
起点模板）——产物为**已锁定**入口 + apelock_runtime 数据 + 常用
hiddenimports 占位，用户在此基础上手工调整（spec 本就是手工调优文件）。

诚实边界：生成的 spec 只保证"能作为起点"，复杂项目（动态 import、
插件目录、数据文件）仍需手工完善——这是 PyInstaller 的领域，不是
ApeLock 的保护范畴。
"""

import os

_SPEC_TEMPLATE = """\
# -*- mode: python ; coding: utf-8 -*-
# ApeLock PyInstaller spec（v1.11.21 自动生成起点，按项目手工调整）
# 入口为**已锁定**产物；运行时目录整包打入（rt=c 时必需）。

a = Analysis(
    [{entry!r}],
    pathex=[{cwd!r}],
    binaries=[],
    datas=[{datas}],
    hiddenimports=[],
    hookspath=[],
    runtime_hooks=[],
    excludes=[],
    noarchive=False,
)
pyz = PYZ(a.pure)

exe = EXE(
    pyz,
    a.scripts,
    a.binaries,
    a.datas,
    [],
    name={name!r},
    debug=False,
    upx=True,
    console=True,
)
"""


def write_spec(entry: str, spec_path: str, name: str = "") -> dict:
    """为已锁定入口生成 PyInstaller spec 模板。

    entry: 已锁定的 *_locked.py / *_enc.py；
    自动探测同目录 apelock_runtime/ 作为 datas 打入。
    """
    entry = os.path.abspath(entry)
    if not os.path.isfile(entry):
        raise ValueError("入口不存在: %s" % entry)
    d = os.path.dirname(entry) or "."
    datas = []
    rt = os.path.join(d, "apelock_runtime")
    if os.path.isdir(rt):
        datas.append("({!r}, 'apelock_runtime')".format(rt))
    lic = entry + ".lic"
    if os.path.isfile(lic):
        datas.append("({!r}, '.')".format(lic))
    name = name or os.path.splitext(os.path.basename(entry))[0]
    spec = _SPEC_TEMPLATE.format(entry=entry, cwd=d,
                                 datas=",".join(datas) if datas else "[]",
                                 name=name)
    os.makedirs(os.path.dirname(os.path.abspath(spec_path)) or ".",
                exist_ok=True)
    with open(spec_path, "w", encoding="utf-8") as f:
        f.write(spec)
    return {"spec": spec_path, "entry": entry, "datas": len(datas),
            "name": name}
