# -*- coding: utf-8 -*-
"""S8.3 V2 迁移/回滚发布演练。

在临时目录依次验证：
  1. v2 路径：`license keygen` → `license issue` 默认签发 LIC4 → `license verify`；
  2. 回滚签发：`--lic-version 3` 产出 LIC3，旧验证端可验；
  3. 旧别名兼容：`sign` 仍可用并给弃用提示；`APELOCK_NO_DEPRECATION=1` 可关闭；
  4. 旧配置迁移预演：`project migrate --dry-run` 产出 schema v2 TOML；
  5. 失败即非零退出；全程不触碰真实密钥与仓库文件。

用法：python scripts/rollout_rollback_drill.py
"""
import json
import os
import subprocess
import sys
import tempfile

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))


def _expect(ok, what, detail=""):
    if not ok:
        print("❌ %s：%s" % (what, detail))
        raise SystemExit(1)
    print("✅ %s" % what)


def _run(args, cwd, extra_env=None):
    env = dict(os.environ)
    env["PYTHONPATH"] = ROOT + os.pathsep + env.get("PYTHONPATH", "")
    if extra_env:
        env.update(extra_env)
    return subprocess.run(
        [sys.executable, "-m", "apelock"] + list(args),
        cwd=cwd, env=env,
        stdout=subprocess.PIPE, stderr=subprocess.PIPE,
        universal_newlines=True, encoding="utf-8", errors="replace",
        timeout=180)


def _read(path):
    with open(path, encoding="utf-8") as f:
        return f.read()


def run_drill():
    try:
        import cryptography  # noqa: F401
    except Exception:                                   # noqa: BLE001
        print("❌ 需要 cryptography 才能执行签发演练")
        return 1
    with tempfile.TemporaryDirectory(prefix="apelock_rollout_") as td:
        # 1) v2 路径：keygen + 默认 v4 签发 + 校验
        r = _run(["license", "keygen", "-d", "keys"], td)
        _expect(r.returncode == 0, "1. license keygen", r.stderr[-300:])
        priv = os.path.join(td, "keys", "private.pem")
        pub = os.path.join(td, "keys", "public.pem")
        _expect(os.path.isfile(priv) and os.path.isfile(pub),
                "1. 密钥对落盘", "缺少 private.pem / public.pem")

        v4_path = os.path.join(td, "app_v4.lic")
        r = _run(["license", "issue", "--key", priv, "--product", "APP",
                  "--expiry", "2030-01-01", "--license-id", "L-V4",
                  "-o", v4_path], td)
        _expect(r.returncode == 0, "1. 默认签发 v4", r.stderr[-300:])
        text4 = _read(v4_path)
        _expect("# ApeLock License v4\nformat=4\n" in text4 and "kid=" in text4
                and "min_abx_version=" in text4,
                "1. LIC4 头/字段完整（kid/min_abx_version）", text4[:120])

        r = _run(["license", "verify", v4_path, "--pubkey", pub,
                  "--product", "APP", "--bound"], td)
        _expect(r.returncode == 0 and "校验通过" in r.stdout,
                "1. LIC4 校验通过", r.stdout[-200:] + r.stderr[-200:])

        # 2) 回滚签发 v3，并确认 v3 仍可验
        v3_path = os.path.join(td, "app_v3.lic")
        r = _run(["license", "issue", "--key", priv, "--product", "APP",
                  "--expiry", "2030-01-01", "--license-id", "L-V3",
                  "--lic-version", "3", "-o", v3_path], td)
        _expect(r.returncode == 0, "2. --lic-version 3 回退签发", r.stderr[-300:])
        text3 = _read(v3_path)
        _expect("# ApeLock License v3\nformat=3\n" in text3
                and "format=4\n" not in text3,
                "2. LIC3 头/字段正确", text3[:120])
        r = _run(["license", "verify", v3_path, "--pubkey", pub,
                  "--product", "APP", "--bound"], td)
        _expect(r.returncode == 0 and "校验通过" in r.stdout,
                "2. LIC3 旧证继续可验", r.stdout[-200:] + r.stderr[-200:])

        # 3) 旧别名仍可用 + 弃用提示可关（只影响提示，不影响映射）
        legacy_path = os.path.join(td, "legacy.lic")
        r = _run(["sign", "--key", priv, "--product", "APP",
                  "--expiry", "2030-01-01", "--license-id", "L-OLD",
                  "-o", legacy_path], td)
        _expect(r.returncode == 0, "3. 旧别名 sign 仍可签发", r.stderr[-300:])
        _expect("弃用提示" in r.stderr and "license issue" in r.stderr,
                "3. 旧别名给出弃用提示", r.stderr[-300:])
        _expect("# ApeLock License v4\n" in _read(legacy_path),
                "3. 旧别名沿用默认 v4", _read(legacy_path)[:80])

        legacy2 = os.path.join(td, "legacy2.lic")
        r = _run(["sign", "--key", priv, "--product", "APP",
                  "--expiry", "2030-01-01", "--license-id", "L-OLD2",
                  "-o", legacy2], td,
                 {"APELOCK_NO_DEPRECATION": "1"})
        _expect(r.returncode == 0, "3. APELOCK_NO_DEPRECATION=1 下 sign 可用",
                r.stderr[-300:])
        _expect("弃用提示" not in r.stderr,
                "3. APELOCK_NO_DEPRECATION=1 关闭提示", r.stderr[-300:])

        # 4) 旧配置迁移预演（不写文件）
        old_cfg = os.path.join(td, "apelock.yaml")
        with open(old_cfg, "w", encoding="utf-8") as f:
            json.dump({"project": "DEMO", "level": "L4",
                       "product": "DEMO"}, f)
        r = _run(["project", "migrate", "--dry-run"], td)
        _expect(r.returncode == 0 and "config_version = 2" in r.stdout
                and "[protection]" in r.stdout,
                "4. 旧配置迁移预演（schema v2）",
                r.stdout[-200:] + r.stderr[-200:])
        _expect(not os.path.exists(os.path.join(td, "apelock.toml")),
                "4. --dry-run 不写 apelock.toml", "出现未预期文件")

    print("🎉 V2 迁移/回滚演练全部通过")
    return 0


if __name__ == "__main__":
    sys.exit(run_drill())
