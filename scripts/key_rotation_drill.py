# -*- coding: utf-8 -*-
"""S6.3 密钥轮换演练（信任环重叠 → 新 kid 签发 → 旧钥 retired → KRL 吊销）。

全程在临时目录执行，不触碰真实密钥；任一步骤不符合预期即非零退出。
用法：python scripts/key_rotation_drill.py
"""
import datetime
import os
import sys
import tempfile

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
if ROOT not in sys.path:
    sys.path.insert(0, ROOT)

from apelock import krl as K                       # noqa: E402
from apelock.license import (                      # noqa: E402
    generate_keypair, kid_from_pubkey, load_private_key,
    sign_license,
)


def _write(path, data, binary=False):
    with open(path, "wb" if binary else "w",
              **({} if binary else {"encoding": "utf-8"})) as f:
        f.write(data)


def _put_pub(trust_dir, kid, raw):
    _write(os.path.join(trust_dir, kid + ".pub"), raw, binary=True)


def _expect(ok, what, detail):
    if not ok:
        print("❌ %s：%s" % (what, detail))
        raise SystemExit(1)
    print("✅ %s" % what)


def run_drill():
    today = datetime.date.today()
    with tempfile.TemporaryDirectory(prefix="apelock_rotate_") as td:
        old_priv_path, _old_pub, old_raw = generate_keypair(
            os.path.join(td, "old"))
        new_priv_path, _new_pub, new_raw = generate_keypair(
            os.path.join(td, "new"))
        root_priv_path, _root_pub, root_raw = generate_keypair(
            os.path.join(td, "root"))
        old_priv = load_private_key(old_priv_path)
        new_priv = load_private_key(new_priv_path)
        root_priv = load_private_key(root_priv_path)
        old_kid = kid_from_pubkey(old_raw)
        new_kid = kid_from_pubkey(new_raw)

        trust = os.path.join(td, "trust")
        os.makedirs(trust)
        _put_pub(trust, old_kid, old_raw)
        state = os.path.join(td, "krl_epoch.state")
        old_lic = sign_license(
            old_priv, product="APP", expiry="2030-01-01",
            license_id="L-OLD", version=4)
        new_lic = sign_license(
            new_priv, product="APP", expiry="2030-01-01",
            license_id="L-NEW", version=4)

        def check(lic, krl_text=None, require=False):
            return K.verify_license_in_ring(
                lic, trust, krl_text=krl_text, root_pub32=root_raw,
                product="APP", today=today, state_path=state,
                require_krl=require)

        # 1) 初始信任环只有旧钥
        ok, out, info = check(old_lic)
        _expect(ok and info.get("state") == "active",
                "1. 初始：旧 kid active", out)

        # 2) 重叠期：新旧公钥同时在信任环
        _put_pub(trust, new_kid, new_raw)
        ring = K.load_keyring(trust)
        _expect(old_kid in ring and new_kid in ring,
                "2. 重叠：信任环含新旧两把公钥", sorted(ring))
        ok, out, info = check(new_lic)
        _expect(ok and info.get("state") == "active",
                "2. 重叠：新 kid 签发并验过", out)
        ok, out, info = check(old_lic)
        _expect(ok and info.get("state") == "active",
                "2. 重叠：旧许可证仍可用", out)

        # 3) 旧钥转 retired（not_after 覆盖许可证有效期）
        not_after = (today + datetime.timedelta(days=30)).isoformat()
        _write(os.path.join(trust, "retired.txt"),
               "%s %s\n" % (old_kid, not_after))
        ok, out, info = check(old_lic)
        _expect(ok and info.get("state") == "retired",
                "3. retired：旧证在 not_after 内仍接受", out)
        ok, out, info = check(new_lic)
        _expect(ok and info.get("state") == "active",
                "3. retired：新证不受影响", out)

        # 4) KRL 吊销旧 kid（根密钥签名，epoch 单调）
        krl_text = K.sign_krl(
            root_priv, [(old_kid, today.isoformat(), "compromised")],
            epoch=1, issued_at=today.isoformat())
        ok, out, info = check(old_lic, krl_text=krl_text, require=True)
        _expect(not ok and info.get("state") == "revoked",
                "4. KRL：旧 kid 被吊销拒绝", out)
        ok, out, info = check(new_lic, krl_text=krl_text, require=True)
        _expect(ok and info.get("state") == "active",
                "4. KRL：新 kid 不受影响", out)

        # 5) 过渡期结束：从信任环移除旧公钥
        os.remove(os.path.join(trust, old_kid + ".pub"))
        ok, out, info = check(old_lic)
        _expect(not ok and ("未知" in out or "unknown" in out.lower()),
                "5. 移除旧公钥：旧证因未知 kid 拒绝", out)
        ok, out, info = check(new_lic)
        _expect(ok and info.get("state") == "active",
                "5. 移除旧公钥：新证继续通过", out)
    print("🎉 密钥轮换演练全部通过")


if __name__ == "__main__":
    run_drill()
