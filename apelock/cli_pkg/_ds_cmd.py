# -*- coding: utf-8 -*-
"""``apelock ds``：Java 动态解密 spike（实验功能，勿直接生产使用）"""

import json

from apelock import ds_java
from apelock.compat import subparsers


def cmd_ds(args) -> int:
    action = getattr(args, "ds_action", "")
    try:
        if action == "probe":
            print(json.dumps(ds_java.probe_toolchain(), sort_keys=True))
            return 0
        if action == "pack":
            env = args.secret_env or ds_java.DEFAULT_KEY_ENV
            if args.secret_file:
                with open(args.secret_file, "rb") as f:
                    secret = f.read().strip()
            elif args.generate_secret:
                secret = ds_java.generate_secret().encode("ascii")
                print("⚠️  生成的新密钥只在此处输出一次，请妥善保存并设置运行环境：")
                print("export %s='%s'" % (env, secret.decode()))
            else:
                secret = ds_java.load_secret(env)
            info = ds_java.pack_jar(
                args.jar, args.output, base64_decode(secret),
                main_class=args.main or "", env_name=env)
            print("✅ DS 原型已打包：%d 个 class → %s"
                  % (info["classes"], info["output"]))
            print("   运行：java -Dapelock.main=%s -jar %s"
                  % (info["main"], info["output"]))
            print("   边界：内存 dump / JVM Agent / 读取环境变量均可绕过，"
                  "详见 docs/DS_JAVA_SPIKE.md")
            return 0
        return 1
    except (ds_java.DsError, OSError, ValueError) as exc:
        print("❌ " + str(exc))
        return 1


def base64_decode(raw: bytes) -> bytes:
    import base64
    try:
        return base64.b64decode(raw, validate=True)
    except Exception:
        raise ds_java.DsError("密钥不是合法 base64（请用 --generate-secret 生成）")


def build_ds_parser(sub) -> None:
    p = sub.add_parser("ds", help="Java 动态解密架构 spike（实验，非生产加固）")
    ds_sub = subparsers(p, dest="ds_action", required=True)
    ds_sub.add_parser("probe", help="检查 java/javac/jar 是否就绪").set_defaults(
        func=cmd_ds)
    pk = ds_sub.add_parser("pack", help="加密 jar 内 class 并注入启动 loader")
    pk.add_argument("jar", metavar="INPUT.jar")
    pk.add_argument("-o", "--output", required=True, metavar="OUTPUT.jar")
    pk.add_argument("--main", default="", help="主类（默认读 MANIFEST 的 Main-Class）")
    pk.add_argument("--secret-env", default="APELOCK_DS_KEY",
                    help="运行 jar 时读取密钥的环境变量名")
    pk.add_argument("--secret-file", default="", metavar="FILE",
                    help="从文件读取 base64 密钥（文件权限建议 0600）")
    pk.add_argument("--generate-secret", action="store_true",
                    help="现场生成密钥并打印；需自行设置到运行环境")
    pk.set_defaults(func=cmd_ds)
