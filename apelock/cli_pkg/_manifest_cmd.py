# -*- coding: utf-8 -*-
"""``apelock manifest``：构建清单（apelock_manifest.json）签名与校验。

背景（对标 PythonProtect V1.0 的 integrity.json）：``lock`` / ``dir`` /
``native --module`` 会写清单，但清单本身没有签名——中间人可以把产物
和清单一起替换。本命令让发布侧用 Ed25519 私钥给清单签名，客户或 CI
用公钥独立核对「清单未被改写 + 每个文件 SHA-256 未变」。

诚实边界：签名只防「清单/产物被替换」，不防掌握私钥者伪造；运行期
门禁仍在入口加载器，本命令是发布/交付侧核对工具。
"""

import json

from apelock.compat import subparsers


def cmd_manifest_sign(args) -> int:
    from apelock.manifest import sign_manifest
    try:
        path = sign_manifest(args.dir, args.key)
    except Exception as exc:            # noqa: BLE001
        print("❌ 清单签名失败: %s" % exc)
        return 1
    print("🔏 构建清单已签名: %s" % path)
    print("   公钥可随交付分发；私钥务必留在构建端。")
    return 0


def cmd_manifest_verify(args) -> int:
    from apelock.manifest import verify_manifest
    result = verify_manifest(args.dir, args.pubkey,
                             check_files=not args.no_files)
    if args.json:
        print(json.dumps(result, ensure_ascii=False, indent=2, sort_keys=True))
    else:
        mark = "✅" if result["ok"] else "❌"
        print("%s %s" % (mark, result["message"]))
        for rel in result["missing"][:20]:
            print("   缺失: %s" % rel)
        for rel in result["mismatched"][:20]:
            print("   哈希不符: %s" % rel)
        if len(result["missing"]) > 20 or len(result["mismatched"]) > 20:
            print("   （仅显示前 20 条，完整列表用 --json）")
    return 0 if result["ok"] else 1


def build_manifest_parser(sub) -> None:
    p = sub.add_parser(
        "manifest", help="构建清单签名/校验（apelock_manifest.json）")
    msub = subparsers(p, dest="manifest_cmd", required=True)

    ps = msub.add_parser(
        "sign", help="用 Ed25519 私钥签名构建清单（写 .sig）")
    ps.add_argument("dir", metavar="DIR", help="含 apelock_manifest.json 的目录")
    ps.add_argument("--key", required=True, metavar="PRIVATE.pem",
                    help="签发私钥（只读，不落盘）")
    ps.set_defaults(func=cmd_manifest_sign)

    pv = msub.add_parser(
        "verify", help="校验构建清单签名与文件 SHA-256")
    pv.add_argument("dir", metavar="DIR", help="含 apelock_manifest.json 的目录")
    pv.add_argument("--pubkey", default="", metavar="PUBLIC.pem",
                    help="验签公钥；清单带 .sig 时缺失即 fail-closed")
    pv.add_argument("--no-files", action="store_true",
                    help="只验签，不重算文件哈希")
    pv.add_argument("--json", action="store_true", help="机器可读输出")
    pv.set_defaults(func=cmd_manifest_verify)
