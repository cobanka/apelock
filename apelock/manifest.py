# -*- coding: utf-8 -*-
"""ApeLock 猿锁 · 构建产物清单与 merge（迭代 4 / 方案 D）

诚实边界：
* manifest 只做**收纳与分派**，不解除“Python 产物必须与构建解释器
  同 minor”的 marshal/ABI 限制——这是把多版本产物组织成一棵可分发
  目录树，不是跨版本兼容；
* ``run.py`` 分派器不是安全边界（它运行的是已保护产物），仅下发便利。
"""

import hashlib
import json
import os
import re
import sys

from .packer import VERSION

MANIFEST_NAME = "apelock_manifest.json"
MANIFEST_SIG_NAME = "apelock_manifest.sig"
TRACE_NAME = "apelock.trace.log"
ANY_DIR_NAME = "any"        # rft-only 产物目录（与解释器无关）

# v1.11.87：构建清单 Ed25519 签名（对标 PythonProtect integrity.json）。
# 清单本身只做收纳；一旦签名，就能在没有交付向导（deliver）的场景——
# `lock` / `dir` / `native --module`——独立证明「产物文件未被替换」。
SIG_MAGIC = "apelock-manifest-sig-v1"
SIG_ALG = "Ed25519"

__all__ = ["MANIFEST_NAME", "MANIFEST_SIG_NAME", "SIG_MAGIC", "SIG_ALG",
           "TRACE_NAME", "ANY_DIR_NAME",
           "write_manifest", "read_manifest", "guess_build_version",
           "summary_files", "manifest_canonical", "sign_manifest",
           "verify_manifest"]


_SENSITIVE_OPTS = frozenset((
    # v1.11.34 P2：低熵机密不进选项指纹——16 位摘要可被离线暴力枚举
    # 当校验 oracle（如短密码 outer_key、盐、绑定指纹）。
    "salt", "outer_key", "bind_fp", "bind_data", "lic_wrap",
    "passphrase", "password", "token"))


def _options_digest(opts) -> str:
    """选项指纹（sha256 前 16 位；机密字段剔除，不落原文也不做 oracle）。"""
    d = getattr(opts, "__dict__", None) or {}
    blob = "\n".join("%s=%r" % (k, v) for k, v in sorted(d.items())
                     if k not in _SENSITIVE_OPTS)
    return hashlib.sha256(blob.encode("utf-8")).hexdigest()[:16]


# v1.11.65：保护画像——产物**实际生效**的档位，明文写进清单。
# 此前清单只有 ``rt`` / ``rft_only`` 两个保护相关字段：字符串加密、平坦化、
# VM、BCC、dyn、payload_mode 是否真的生效，从产物里完全看不出来。而
# ``--rt c`` 是默认值、自测不通过会静默降级成 ``--rt py``——交付复盘时
# "这份产物到底拿到了哪一档保护"恰恰是第一问。
_PROT_KEYS = ("rt", "cipher", "rounds", "dyn", "vm", "flatten",
              "rft_all", "rename_global", "anti_vm", "anti_dump",
              "private", "freeze", "wrap_mode", "obf_code",
              "payload_mode", "platform")


def _protection(opts) -> dict:
    """提取保护画像（只含档位/布尔，绝不含盐、密钥、指纹等机密）。"""
    out = {}
    for k in _PROT_KEYS:
        v = getattr(opts, k, None)
        if v in (None, "", (), [], {}, False):
            continue
        out[k] = v
    if getattr(opts, "strings", False) or getattr(opts, "mix_str", False):
        out["strings"] = "mix" if getattr(opts, "mix_str", False) else True
    bcc = getattr(opts, "bcc_functions", None)
    if bcc:
        out["bcc"] = len(bcc) if not isinstance(bcc, str) else bcc
    # v1.11.69：运行包改名只在非默认时记录——默认产物清单保持逐字节不变。
    _rn = getattr(opts, "runtime_name", "") or ""
    if _rn and _rn != "apelock_runtime":
        out["runtime_name"] = _rn
    return out


def _excluded_from_manifest(name: str) -> bool:
    """构建端机密/临时产物不进清单（v1.11.31）。

    ``salt.bin`` 能离线解出全部同盐产物；``*.bak*`` 会泄露旧二进制；
    ``*.pyc`` 无分发价值且可能暴露构建路径。清单签名件自身同样排除，
    否则「先签名、后重建清单」会把签名文件也纳入被签名集合。
    """
    return (name == "salt.bin"
            or name == MANIFEST_SIG_NAME
            or ".bak" in name
            or name.endswith((".pyc", ".pyo")))


def summary_files(outdir: str) -> list:
    """递归收集 outdir 产物清单（name/size/sha256），排除 trace 与 manifest。"""
    files = []
    for root, dirs, names in os.walk(outdir):
        dirs[:] = [d for d in dirs if d != "__pycache__"]
        for n in sorted(names):
            if n in (MANIFEST_NAME, TRACE_NAME):
                continue
            if _excluded_from_manifest(n):
                continue
            p = os.path.join(root, n)
            try:
                with open(p, "rb") as f:
                    data = f.read()
            except OSError:
                continue
            files.append({
                "name": os.path.relpath(p, outdir).replace("\\", "/"),
                "size": len(data),
                "sha256": hashlib.sha256(data).hexdigest(),
            })
    return files


def write_manifest(outdir: str, kind: str, opts, extra=None) -> str:
    """把 apelock_manifest.json 写进 outdir；返回路径。记录**构建端**解释器版本。

    v0.8 多态默认化：每次构建生成唯一 build_id（随机 16 hex）写入清单——
    同一源码的两次构建产物不同（seed/nonce 随机 + build_id），泄露样本可
    溯源到具体构建批次。
    """
    import secrets
    data = {
        "apelock": VERSION,
        "kind": kind,
        "lang": getattr(opts, "lang", "python"),
        "python": "%d.%d" % sys.version_info[:2],
        "python_info": list(sys.version_info[:2]),
        "options_digest": _options_digest(opts),
        "protection": _protection(opts),
        "build_id": secrets.token_hex(8),
        "files": summary_files(outdir),
    }
    if extra:
        data.update(extra)
    path = os.path.join(outdir, MANIFEST_NAME)
    tmp = path + ".tmp"
    with open(tmp, "w", encoding="utf-8") as f:
        json.dump(data, f, ensure_ascii=False, indent=1, sort_keys=True)
    os.replace(tmp, path)
    return path


def read_manifest(indir: str):
    """读取并返回 manifest dict；缺失/损坏返回 None。"""
    path = os.path.join(indir, MANIFEST_NAME)
    if not os.path.isfile(path):
        return None
    try:
        with open(path, encoding="utf-8") as f:
            data = json.load(f)
    except (OSError, ValueError):
        return None
    if not isinstance(data, dict):
        return None
    return data


def manifest_canonical(manifest: dict) -> bytes:
    """清单签名的规范字节（排序键、紧凑分隔符、UTF-8）。"""
    return json.dumps(manifest, ensure_ascii=False, sort_keys=True,
                      separators=(",", ":")).encode("utf-8")


def sign_manifest(outdir: str, priv_path: str, *, manifest=None) -> str:
    """用 Ed25519 私钥签名 ``apelock_manifest.json``，写 detached .sig。

    与 ``deliver.sign_delivery_manifest`` 同思路：签名消息是清单的规范
    JSON 字节；.sig 内同时记录摘要（便于诊断「签名后清单被改」）与
    build_id（便于把签名件对应到具体构建批次）。私钥只读不落盘。
    """
    import base64

    from .license import load_private_key

    data = manifest if isinstance(manifest, dict) else read_manifest(outdir)
    if not data:
        raise ValueError("目录缺少或损坏 %s，无法签名" % MANIFEST_NAME)
    payload = manifest_canonical(data)
    priv = load_private_key(priv_path)
    meta = {
        "magic": SIG_MAGIC,
        "alg": SIG_ALG,
        "sha256": hashlib.sha256(payload).hexdigest(),
        "build_id": str(data.get("build_id") or ""),
        "signature": base64.b64encode(priv.sign(payload)).decode("ascii"),
    }
    path = os.path.join(outdir, MANIFEST_SIG_NAME)
    tmp = path + ".tmp"
    with open(tmp, "w", encoding="utf-8") as f:
        json.dump(meta, f, ensure_ascii=False, indent=1, sort_keys=True)
    os.replace(tmp, path)
    return path


def _safe_manifest_rel(root: str, rel: str):
    """把清单内相对路径解析到 root 下；越界/绝对路径返回 None。"""
    if not rel or os.path.isabs(rel) or rel.startswith(("/", "\\")):
        return None
    parts = rel.replace("\\", "/").split("/")
    if any(p in ("..", "") for p in parts):
        return None
    target = os.path.abspath(os.path.join(root, *parts))
    try:
        if os.path.commonpath([root, target]) != root:
            return None
    except ValueError:              # 不同盘符
        return None
    return target


def verify_manifest(outdir: str, pub_path: str = "", *,
                    check_files: bool = True) -> dict:
    """校验构建清单：可选 Ed25519 验签 + 逐文件 SHA-256。

    返回 dict：``ok`` / ``signed`` / ``message`` / ``checked`` /
    ``missing`` / ``mismatched``。

    诚实边界：清单签名只证明「清单内容与签名时一致」；它能发现产物被
    替换、清单被改写，但无法阻止攻击者连同私钥一起伪造（私钥必须留在
    构建端）。运行期是否强制校验由使用方决定——ApeLock 的门禁仍在入口
    加载器，本函数是发布/交付侧的核对工具。
    """
    result = {
        "ok": False,
        "signed": False,
        "message": "",
        "checked": 0,
        "missing": [],
        "mismatched": [],
    }
    root = os.path.abspath(outdir)
    data = read_manifest(outdir)
    if not data:
        result["message"] = "缺少或损坏 %s" % MANIFEST_NAME
        return result

    sig_path = os.path.join(outdir, MANIFEST_SIG_NAME)
    if os.path.isfile(sig_path):
        if not pub_path:
            result["message"] = ("清单已签名但未提供 --pubkey，"
                                 "按 fail-closed 拒绝")
            return result
        try:
            import base64

            from .license import _ed25519_verify_raw, load_public_key_raw

            with open(sig_path, encoding="utf-8") as f:
                meta = json.load(f)
            if not isinstance(meta, dict) or meta.get("magic") != SIG_MAGIC:
                result["message"] = "签名件格式无效（magic 不匹配）"
                return result
            payload = manifest_canonical(data)
            want = hashlib.sha256(payload).hexdigest()
            if meta.get("sha256") != want:
                result["message"] = "清单摘要与签名记录不符（清单已被改写）"
                return result
            pub = load_public_key_raw(pub_path)
            sig = base64.b64decode(meta.get("signature", ""), validate=True)
            if len(pub) != 32 or len(sig) != 64:
                result["message"] = "公钥或签名长度无效"
                return result
            if not _ed25519_verify_raw(pub, payload, sig):
                result["message"] = "Ed25519 验签失败"
                return result
            result["signed"] = True
        except Exception as exc:            # noqa: BLE001
            result["message"] = "清单验签异常: %s" % exc
            return result

    if not check_files:
        result["ok"] = True
        result["message"] = "仅校验签名（未重算文件哈希）" if result["signed"] \
            else "清单未签名（仅加载）"
        return result

    entries = data.get("files")
    if not isinstance(entries, list):
        result["message"] = "清单 files 字段无效"
        return result

    for ent in entries:
        if not isinstance(ent, dict):
            continue
        rel = str(ent.get("name") or "")
        want = str(ent.get("sha256") or "").lower()
        target = _safe_manifest_rel(root, rel)
        if target is None:
            result["missing"].append(rel or "<空路径>")
            continue
        if not os.path.isfile(target):
            result["missing"].append(rel)
            continue
        h = hashlib.sha256()
        try:
            with open(target, "rb") as f:
                for chunk in iter(lambda: f.read(1 << 20), b""):
                    h.update(chunk)
        except OSError:
            result["missing"].append(rel)
            continue
        result["checked"] += 1
        if h.hexdigest() != want:
            result["mismatched"].append(rel)

    result["ok"] = not result["missing"] and not result["mismatched"]
    if result["ok"]:
        result["message"] = ("校验通过（%d 个文件%s）"
                            % (result["checked"],
                               "，已验签" if result["signed"] else "，未签名"))
    else:
        bits = []
        if result["missing"]:
            bits.append("缺失 %d" % len(result["missing"]))
        if result["mismatched"]:
            bits.append("哈希不符 %d" % len(result["mismatched"]))
        result["message"] = "校验失败：" + "、".join(bits)
    return result


def _valid_build_version(ver) -> bool:
    if not isinstance(ver, tuple) or len(ver) != 2:
        return False
    major, minor = ver
    return major in (3, 4) and 0 <= minor <= 30


def _manifest_version(data) -> tuple:
    """从 manifest 提取 (major, minor)；不可信返回 None。"""
    info = data.get("python_info")
    if isinstance(info, (list, tuple)) and len(info) >= 2:
        try:
            ver = (int(info[0]), int(info[1]))
        except (TypeError, ValueError):
            ver = None
        if ver and _valid_build_version(ver):
            return ver
    s = str(data.get("python") or "")
    m = re.match(r"(\d)\.(\d{1,2})", s)
    if m:
        ver = (int(m.group(1)), int(m.group(2)))
        if _valid_build_version(ver):
            return ver
    return None


def guess_build_version(dirname: str):
    """无 manifest 时按目录名猜测构建 minor（best-effort，可失败）。

    命中形如 ``dist38`` / ``py313`` / ``release-3.8``；猜不出返回 None。
    """
    base = os.path.basename(os.path.abspath(dirname.rstrip("\\/") or "."))
    m = re.search(r"(\d)\.(\d{1,2})$", base)
    if m:
        ver = (int(m.group(1)), int(m.group(2)))
        if _valid_build_version(ver):
            return ver
    m = re.search(
        r"(?:py|python|dist|rel|release|build|out)[._-]?(\d)(\d{1,2})$",
        base, re.I)
    if m:
        ver = (int(m.group(1)), int(m.group(2)))
        if _valid_build_version(ver):
            return ver
    return None
