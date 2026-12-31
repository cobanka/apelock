# -*- coding: utf-8 -*-
"""机密扫描（v1.11.34 P0-4 配套，零依赖）。

扫描暂存区（或指定路径）中的高置信度机密模式：
  - PEM 私钥块 / 私钥 material
  - 64-hex 盐 / API 令牌形态
  - 明文口令赋值（password="..." 等，排除测试/文档白名单）

用法：
    python scripts/check_secrets.py              # 扫描 git 暂存区
    python scripts/check_secrets.py PATH...      # 扫描指定路径
    python scripts/check_secrets.py --strict-pem .  # 全库零豁免，只扫 PEM 私钥块

--strict-pem 不受 PATH_DENY 目录白名单（docs/、release/、keys/、apelock_runtime/ 等）
与内容语境豁免影响，仅豁免代码中的检测正则字面量与显式 LINE_ALLOW 标注，
用来兜住「真实私钥被放进白名单目录」这一漏检面；零误报，适合 CI 常驻。

退出码：0=干净，1=发现疑似机密。CI 与 pre-commit 均可直接挂。
"""
import os
import re
import subprocess
import sys

# 高置信度模式（避免误报：不用宽松的 "password=" 一刀切，排除声明/占位）
PATTERNS = [
    (re.compile(r"-----BEGIN (RSA |EC |OPENSSH |PGP )?PRIVATE KEY-----"),
     "PEM 私钥块"),
    (re.compile(r"\b[0-9a-f]{64}\b"),
     "64-hex（疑似盐/密钥）"),
    (re.compile(r"""(?i)\b(password|passwd|pwd|secret)\s*[=:]\s*["'][^"']{6,}["']"""),
     "明文口令赋值"),
    (re.compile(r"\bAKIA[0-9A-Z]{16}\b"),
     "AWS AccessKey"),
    (re.compile(r"-----BEGIN[A-Z ]*PRIVATE KEY-----"),
     "私钥块（通用）"),
]

# 白名单：测试样例、文档、生成物、已知占位
PATH_DENY = re.compile(
    r"(^|/)(\.git/|\.workbuddy/|tests/|docs/|node_modules/|\.zcode/|"
    r"dist/|build/|apelock_runtime/|\.tmp_|data/|keys/|release/|target/)")
# 哈希载体：锁文件校验和、签名附属文件天然是 64-hex，不是机密
PATH_DENY_FILE = re.compile(r"(Cargo\.lock|package-lock\.json|\.sig|\.sha256)$")
# 占位/示例形态
CONTENT_ALLOW = re.compile(
    r"(^0+$|^x+$|0{16,}|x{8,}|<[^>]+>| example |placeholder|dummy|"
    r"changeme|YOUR_|sample|redacted)")
# 64 位同字符重复串 / Ed25519 基点 y 坐标（0x58 ‖ 0x66×31）等公开常量
REPEATED_HEX = re.compile(r"([0-9a-f])\1{63}|58(?:66){31}")
# 哈希语境：校验和、摘要、测试向量的比较行，不当作盐/密钥
CONTENT_HASH = re.compile(
    r"(checksum|sha-?256|sha512|digest|hex::encode|sha\s*[!=]=|assert_eq!|"
    r"assert |test vector|测试向量)", re.I)
# 显式豁免：行尾标注即可（用于公钥常量、检测模式串等已复核内容）
LINE_ALLOW = re.compile(
    r"(#\s*noqa:\s*secret|#\s*allowlist secret|#\s*pragma:\s*allowlist secret)",
    re.I)
# 检测模式串本身：PEM 头被引号包起来 = 代码里的匹配常量，不是真私钥
PATTERN_LITERAL = re.compile(r"""-----BEGIN[^"']*PRIVATE KEY-----["']""")
# Rust 单测约定：`#[cfg(test)] mod tests` 位于文件尾部，其中的 RFC 测试
# 向量（64-hex）不是机密，遇到该标记即停止扫描本文件剩余部分。
RUST_TEST_GATE = re.compile(r"^\s*#\[cfg\(test\)\]")
# 严格模式：PEM 私钥头 + 有效 base64 正文（≥40 字符）才算真私钥块，
# 避免测试夹具里的单行 PEM 头加换行字面量误报。
STRICT_PEM = re.compile(
    r"-----BEGIN[A-Z ]*PRIVATE KEY-----\r?\n[ \t]*[A-Za-z0-9+/=]{40,}")


def _staged_files():
    r = subprocess.run(["git", "diff", "--cached", "--name-only", "--diff-filter=ACM"],
                       capture_output=True, text=True)
    return [ln for ln in r.stdout.splitlines() if ln.strip()]


def _tracked_files():
    r = subprocess.run(["git", "ls-files", "-z"], capture_output=True)
    return [p.decode("utf-8", "replace") for p in r.stdout.split(b"\0") if p]


def _walk(paths):
    for p in paths:
        if os.path.isfile(p):
            yield p
        elif os.path.isdir(p):
            for root, dirs, files in os.walk(p):
                dirs[:] = [d for d in dirs
                           if d not in (".git", "__pycache__", "node_modules")]
                for f in files:
                    yield os.path.join(root, f)


def main(argv):
    strict_pem = "--strict-pem" in argv
    argv = [a for a in argv if a != "--strict-pem"]
    if strict_pem:
        # 默认（含显式 "."）扫 Git 跟踪文件全库（覆盖 docs/release/keys 等白名单目录），
        # 不扫本机 gitignored 的开发私钥；显式传具体路径时按路径扫描。
        paths = _tracked_files() if (not argv or argv == ["."]) else argv
        patterns = []
    else:
        paths = _staged_files() if not argv else list(argv)
        patterns = PATTERNS
    if not paths:
        print("check_secrets: 暂存区为空，无事可做")
        return 0
    hits = 0
    scanned = 0
    for path in _walk(paths):
        norm = path.replace("\\", "/")
        if not strict_pem and (PATH_DENY.search(norm)
                               or PATH_DENY_FILE.search(norm)):
            continue
        try:
            with open(path, "rb") as f:
                blob = f.read()
        except OSError:
            continue
        try:
            text = blob.decode("utf-8")
        except UnicodeDecodeError:
            continue                      # 二进制文件跳过
        scanned += 1
        if strict_pem:
            for m in STRICT_PEM.finditer(text):
                lineno = text.count("\n", 0, m.start()) + 1
                print("❌ %s:%d  PEM 私钥块（strict）  %s"
                      % (path, lineno, m.group(0).splitlines()[0][:70]))
                hits += 1
            continue
        is_rust = norm.endswith(".rs")
        for lineno, ln in enumerate(text.splitlines(), 1):
            if is_rust and RUST_TEST_GATE.match(ln):
                break                     # 进入 Rust 单测模块，其后为测试向量
            if (LINE_ALLOW.search(ln) or PATTERN_LITERAL.search(ln)
                    or CONTENT_ALLOW.search(ln) or CONTENT_HASH.search(ln)
                    or REPEATED_HEX.search(ln)):
                continue
            for pat, label in patterns:
                if pat.search(ln):
                    print("❌ %s:%d  %s  %s" % (path, lineno, label,
                                                ln.strip()[:70]))
                    hits += 1
    if hits:
        print("\n发现 %d 处疑似机密——提交前请移除/替换（误报请加白名单）"
              % hits)
        return 1
    print("check_secrets%s: 扫描 %d 个文件，未发现机密"
          % (" (strict-pem)" if strict_pem else "", scanned))
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
