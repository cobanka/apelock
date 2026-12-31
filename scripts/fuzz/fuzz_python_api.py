# -*- coding: utf-8 -*-
"""Python API 模糊测试（P4：hwroot / SSE 鉴权 / lic_parse）。

只调用纯函数或进程内 EventHub，不启动服务、不碰真实硬件、不写文件。
固定 seed 可复现；任何 AssertionError / BaseException 视为失败并以退出码 1 结束。

用法：python scripts/fuzz/fuzz_python_api.py --iterations 2000 --seed 20261210
"""

import argparse
import json
import os
import random
import re
import string
import sys
import time

ROOT = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
if ROOT not in sys.path:
    sys.path.insert(0, ROOT)

from apelock import hwroot, hwroot_attest, license, license_policy, licauth  # noqa: E402
from apelock import license_stream, se_helper  # noqa: E402

ALPHABET = string.printable + "\x00\x01\xff中文"
HEX = re.compile(r"^[0-9a-f]{64}$")


def mutate(rng, max_len=300):
    n = rng.randint(0, max_len)
    return "".join(rng.choice(ALPHABET) for _ in range(n))


def mutate_bytes(rng, max_len=300):
    return mutate(rng, max_len).encode("utf-8", "replace")


def run(iterations=2000, seed=20261210) -> dict:
    rng = random.Random(seed)
    stats = {"iterations": int(iterations), "seed": seed, "calls": 0,
             "expected_rejects": 0, "targets": {}}
    rejected = object()
    hub = license_stream.EventHub(max_queue=3)
    tenant = hub.subscribe("t-fuzz")

    def call(name, fn):
        stats["calls"] += 1
        stats["targets"][name] = stats["targets"].get(name, 0) + 1
        try:
            return fn()
        except (hwroot.HwRootError, se_helper.HelperError, ValueError,
                TypeError, UnicodeError):
            stats["expected_rejects"] += 1
            return rejected

    try:
        for i in range(int(iterations)):
            text = mutate(rng)
            raw = mutate_bytes(rng)

            # --- hwroot 参数面 -------------------------------------------
            handles = call("parse_persistent_handles",
                           lambda: hwroot.parse_persistent_handles(text))
            if handles is not rejected:
                assert isinstance(handles, list) and all(
                    isinstance(x, str) and x.startswith("0x") for x in handles)
            call("parse_ioreg_uuid", lambda: hwroot.parse_ioreg_uuid(text))
            call("parse_machine_guid", lambda: hwroot.parse_machine_guid(text))
            pcrs = call("parse_pcr_spec",
                        lambda: hwroot_attest.parse_pcr_spec(text))
            if pcrs is not rejected:
                assert all(0 <= k <= 23 and HEX.match(v)
                           for k, v in pcrs.items())
            call("parse_checkquote",
                 lambda: hwroot_attest.parse_checkquote(text))
            call("quote_from_json",
                 lambda: hwroot_attest.quote_from_json(text))

            # 强制走随机 dict 分支：只放 0..23 与 64 hex 值
            if i % 17 == 0:
                spec = {"0": "a" * 64, "23": "b" * 64}
                value = hwroot_attest.format_pcr_spec(
                    hwroot_attest.parse_pcr_spec(
                        "|".join("%s:%s" % (k, v) for k, v in spec.items())))
                assert value == "0:%s|23:%s" % ("a" * 64, "b" * 64)

            # --- SE helper 协议面 ---------------------------------------
            try:
                call("decode_response",
                     lambda: se_helper.decode_response(raw))
            except se_helper.HelperError:
                stats["expected_rejects"] += 1
            try:
                call("encode_request",
                     lambda: se_helper.encode_request(mutate(rng, 12)))
            except se_helper.HelperError:
                stats["expected_rejects"] += 1

            # --- 许可证解析面（lic_parse） ------------------------------
            call("parse_features", lambda: license.parse_features(text))
            call("license_payload_without_sig",
                 lambda: license.license_payload_without_sig(text))
            ent = call("parse_entitlements",
                       lambda: license_policy.parse_entitlements(text))
            assert isinstance(ent, dict)
            pol = call("resolve_policy",
                       lambda: license_policy.resolve_policy(
                           {"features": text, "product": mutate(rng, 32)}))
            assert isinstance(pol.get("features"), dict)

            # --- SSE 鉴权面（licauth + EventHub） -----------------------
            tenant_tok = {"t-%d" % (i % 3): "tenant-%d" % (i % 3)}
            scope = call("resolve_scope",
                         lambda: licauth.resolve_scope(
                             mutate(rng, 40), tenant_tok,
                             "admin-token" if i % 2 else ""))
            assert scope in set(tenant_tok.values()) | {"*", ""}
            ok, who = call("tenant_allowed",
                           lambda: licauth.tenant_allowed(scope, mutate(rng, 24)))
            assert isinstance(ok, bool)
            if ok and who:
                assert scope == "*" or scope == who
            call("token_allowed",
                 lambda: licauth.token_allowed(
                     mutate(rng, 40), rng.choice(("admin", "client")),
                     "admin-token", "client-token", tenant_tok, i % 5 == 0))

            if i % 7 == 0:
                frame = call("publish", lambda: hub.publish(
                    rng.choice(("issued", "revoked", "heartbeat")),
                    {"i": i}, tenant="t-fuzz"))
                assert frame in (0, 1)
            if i % 101 == 0:
                got = tenant.get_nowait() if not tenant.empty() else ""
                for line in got.splitlines():
                    assert not line or line.startswith(
                        ("id: ", "event: ", "data: ", ": "))
    finally:
        hub.unsubscribe(tenant, "t-fuzz")
    return stats


def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("--iterations", type=int, default=2000)
    ap.add_argument("--seed", type=int, default=20261210)
    args = ap.parse_args(argv)
    started = time.time()
    result = run(args.iterations, args.seed)
    result["elapsed_s"] = round(time.time() - started, 3)
    print(json.dumps(result, ensure_ascii=False, sort_keys=True))
    return 0


if __name__ == "__main__":
    sys.exit(main())
