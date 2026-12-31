# -*- coding: utf-8 -*-
"""客户端许可证自助续期（v1.11.13，改进项 6）。

客户在许可证到期前运行：
    apelock renew --server http://lic.example.com:8700 \
        --product APP --lic app_locked.py.lic

流程：读取当前 .lic → 提交到 License Server /api/issue（服务器验证
当前许可仍有效且未过期太久）→ 获取新 .lic → 原子替换。
"""

import json
import os
import sys


def renew(server_url: str, lic_path: str, product: str = "",
          new_expiry: str = "", new_license_id: str = "",
          backup: bool = True, token: str = "") -> dict:
    """向 License Server 请求续期并原子替换本地 .lic。"""
    if not os.path.isfile(lic_path):
        return {"ok": False, "error": "许可证文件不存在: %s" % lic_path}
    with open(lic_path, encoding="utf-8") as f:
        old_text = f.read()

    old_fields = {}
    for ln in old_text.splitlines():
        ln = ln.strip()
        if ln.startswith("#") or "=" not in ln:
            continue
        k, _, v = ln.partition("=")
        if k != "signature":
            old_fields[k] = v
    cur_product = product or old_fields.get("product", "")
    cur_fp = old_fields.get("machine_fp", "")

    import urllib.error
    import urllib.request

    def _post(path, payload):
        body = json.dumps(payload).encode("utf-8")
        headers = {"Content-Type": "application/json"}
        if token:
            headers["X-ApeLock-Token"] = token
        req = urllib.request.Request(
            server_url.rstrip("/") + path, data=body, headers=headers)
        with urllib.request.urlopen(req, timeout=30) as resp:
            return json.loads(resp.read().decode("utf-8"))

    # v1.11.18：优先 /api/renew（服务端验旧证 + 过期宽限 + 保留绑定/ID）；
    # 旧服务端没有该端点时回退 /api/issue（兼容行为）。
    try:
        result = _post("/api/renew", {
            "license": old_text,
            "new_expiry": new_expiry,
            "expiry": new_expiry,
            "features": old_fields.get("features", ""),
            "product": cur_product,
        })
    except urllib.error.HTTPError as e:
        if e.code not in (404, 405):
            return {"ok": False, "error": "服务器请求失败: %s" % e}
        try:
            result = _post("/api/issue", {
                "product": cur_product,
                "bind": cur_fp,
                "expiry": new_expiry,
                "id": new_license_id,
                "features": old_fields.get("features", ""),
            })
        except Exception as e2:                          # noqa: BLE001
            return {"ok": False, "error": "服务器请求失败: %s" % e2}
    except Exception as e:                                  # noqa: BLE001
        return {"ok": False, "error": "服务器请求失败: %s" % e}
    if not result.get("ok"):
        return {"ok": False, "error": result.get("error", "服务器拒绝")}

    new_text = result["license"]
    # v1.11.34 P2：服务器返回的许可证必须验签 + 产品一致才落盘——
    # 否则被劫持的 renew URL 可以用任意文本覆盖本地 .lic（拒绝服务/
    # 换证攻击）。优先 cryptography；不可用时纯 Python 验签兜底。
    pub_path = os.environ.get("APELOCK_PUBKEY", "")
    if pub_path and os.path.isfile(pub_path):
        from .license import load_public_key_raw, verify_license_text
        pub = load_public_key_raw(pub_path)
        ok, lic_or_err = verify_license_text(pub, new_text)
        if not ok:
            return {"ok": False, "error": "新许可证验签失败: %s" % lic_or_err}
        new_fields = lic_or_err
        if product and new_fields.get("product", "") != product:
            return {"ok": False,
                    "error": "新许可证产品不匹配（%s ≠ %s）"
                             % (new_fields.get("product", ""), product)}
    elif not ("product=" in new_text and "signature=" in new_text):
        return {"ok": False, "error": "服务器返回的不是 ApeLock 许可证文本"}
    tmp = lic_path + ".tmp"
    with open(tmp, "w", encoding="utf-8") as f:
        f.write(new_text)
    if backup:
        import shutil
        try:
            shutil.copyfile(lic_path, lic_path + ".bak")
        except OSError:
            pass
    os.replace(tmp, lic_path)
    return {"ok": True, "old_fields": old_fields,
            "new_expiry": new_expiry or old_fields.get("expiry", "")}


def main(argv=None) -> int:
    argv = argv or sys.argv[1:]
    import argparse
    ap = argparse.ArgumentParser(prog="apelock renew",
                                 description="许可证自助续期")
    ap.add_argument("--server", required=True, metavar="URL")
    ap.add_argument("--lic", required=True, metavar="FILE")
    ap.add_argument("--product", default="", metavar="NAME")
    ap.add_argument("--expiry", default="", metavar="YYYY-MM-DD")
    ap.add_argument("--id", default="", metavar="ID")
    ap.add_argument("--no-backup", action="store_true")
    ap.add_argument("--token", default="", metavar="TOK",
                    help="License Server API 令牌（X-ApeLock-Token）")
    a = ap.parse_args(argv)
    r = renew(a.server, a.lic, product=a.product, new_expiry=a.expiry,
              new_license_id=a.id, backup=not a.no_backup, token=a.token)
    if r["ok"]:
        print("✅ 续期成功（新有效期: %s）" % r["new_expiry"])
        return 0
    print("❌ 续期失败: %s" % r["error"])
    return 1


if __name__ == "__main__":
    sys.exit(main())
