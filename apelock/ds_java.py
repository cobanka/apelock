# -*- coding: utf-8 -*-
"""Java DS（动态解密）架构 spike — 原型，不是加固产品
=======================================================
构建后把 jar 里的 ``.class`` 换成认证加密 blob，注入自定义 ClassLoader，
启动时从环境变量取密钥并在 ``defineClass`` 前解密。

**明确定位**：这是 P3 决策门的原型与绕过演示底座，**不建议直接用于生产**。
可绕过路径见 docs/DS_JAVA_SPIKE.md：进程内存 dump、JVM TI/Agent、替换
ClassLoader、读取进程环境拿密钥，都能恢复明文 class。保留它是为了量化
「启动开销 / 兼容矩阵 / 维护成本」，并支撑 Go/No-Go 结论。

加密格式 ``APELOCK-DS1``：16B nonce + 32B HMAC tag + HMAC-CTR 密文；
enc/mac 两个子密钥由环境变量中的 base64 secret 派生（HMAC-SHA256）。
Java 侧只用 JDK 自带 Mac/Base64，无第三方依赖。
"""

import base64
import hashlib
import hmac
import json
import os
import shutil
import subprocess
import tempfile
import zipfile

MAGIC = b"APELOCK-DS1"
NONCE_LEN = 16
TAG_LEN = 32
LOADER_CLASS = "apelock.ds.Loader"
MANIFEST_PATH = "META-INF/apelock_ds/manifest.json"
DEFAULT_KEY_ENV = "APELOCK_DS_KEY"


class DsError(Exception):
    """DS 原型构建/配置失败。"""


def _subkey(secret: bytes, label: bytes) -> bytes:
    return hmac.new(secret, b"apelock-ds1/" + label, hashlib.sha256).digest()


def _keystream(key: bytes, nonce: bytes, length: int) -> bytes:
    out = bytearray()
    counter = 0
    while len(out) < length:
        out += hmac.new(key, nonce + counter.to_bytes(4, "big"),
                        hashlib.sha256).digest()
        counter += 1
    return bytes(out[:length])


def encrypt_class(data: bytes, secret: bytes, nonce: bytes = b"") -> bytes:
    """明文 class → 带认证标签的 blob（nonce 留空则随机）。"""
    if not isinstance(data, (bytes, bytearray)) or not data:
        raise DsError("class 内容为空")
    if not isinstance(secret, (bytes, bytearray)) or len(secret) < 16:
        raise DsError("DS 密钥至少 16 字节")
    nonce = bytes(nonce) if nonce else os.urandom(NONCE_LEN)
    if len(nonce) != NONCE_LEN:
        raise DsError("nonce 必须 16 字节")
    ct = bytes(a ^ b for a, b in zip(
        data, _keystream(_subkey(secret, b"enc"), nonce, len(data))))
    tag = hmac.new(_subkey(secret, b"mac"), nonce + ct, hashlib.sha256).digest()
    return MAGIC + nonce + tag + ct


def decrypt_class(blob: bytes, secret: bytes) -> bytes:
    """Python 侧对偶实现，供差分测试与 bypass 演示使用。"""
    if not blob.startswith(MAGIC) or len(blob) < len(MAGIC) + NONCE_LEN + TAG_LEN:
        raise DsError("不是合法的 APELOCK-DS1 blob")
    nonce = blob[len(MAGIC):len(MAGIC) + NONCE_LEN]
    tag = blob[len(MAGIC) + NONCE_LEN:len(MAGIC) + NONCE_LEN + TAG_LEN]
    ct = blob[len(MAGIC) + NONCE_LEN + TAG_LEN:]
    expected = hmac.new(_subkey(secret, b"mac"), nonce + ct,
                        hashlib.sha256).digest()
    if not hmac.compare_digest(tag, expected):
        raise DsError("DS blob 认证失败（篡改或密钥错误）")
    return bytes(a ^ b for a, b in zip(
        ct, _keystream(_subkey(secret, b"enc"), nonce, len(ct))))


def load_secret(env_name: str = DEFAULT_KEY_ENV) -> bytes:
    """从环境变量读取 base64 密钥（不落入命令行参数）。"""
    raw = os.environ.get(env_name, "")
    if not raw:
        raise DsError("环境变量 %s 未设置（请先生成并用它运行 jar）" % env_name)
    try:
        secret = base64.b64decode(raw, validate=True)
    except Exception:
        raise DsError("%s 不是合法 base64" % env_name)
    if len(secret) < 16:
        raise DsError("%s 解码后不足 16 字节" % env_name)
    return secret


def generate_secret() -> str:
    return base64.b64encode(os.urandom(32)).decode("ascii")


def loader_source(main_class: str, env_name: str = DEFAULT_KEY_ENV) -> str:
    """生成 JDK8 兼容的 Loader.java（主类名与环境变量名由 JSON 字面量注入）。"""
    return '''package apelock.ds;

import java.io.ByteArrayOutputStream;
import java.io.InputStream;
import java.lang.reflect.Method;
import java.security.MessageDigest;
import java.util.Base64;
import javax.crypto.Mac;
import javax.crypto.spec.SecretKeySpec;

/** ApeLock P3 spike: decrypt .class blobs immediately before defineClass. */
public final class Loader {
    private static final String MAIN = %s;
    private static final String ENV = %s;

    public static void main(final String[] args) throws Exception {
        final byte[] secret = Base64.getDecoder().decode(
                System.getenv(ENV) == null ? "" : System.getenv(ENV));
        if (secret.length < 16) {
            throw new IllegalStateException("missing/short key in env " + ENV);
        }
        ClassLoader cl = new ClassLoader(Loader.class.getClassLoader()) {
            @Override
            protected Class<?> findClass(String name) throws ClassNotFoundException {
                String path = name.replace('.', '/') + ".class.ape";
                InputStream in = getResourceAsStream(path);
                if (in == null) { throw new ClassNotFoundException(name); }
                try {
                    byte[] plain = Decrypt.open(readAll(in), secret);
                    return defineClass(name, plain, 0, plain.length);
                } catch (Exception e) {
                    throw new ClassNotFoundException(name, e);
                }
            }
        };
        String target = System.getProperty("apelock.main", MAIN);
        Class<?> main = Class.forName(target, true, cl);
        Method m = main.getMethod("main", String[].class);
        m.invoke(null, (Object) args);
    }

    private static byte[] readAll(InputStream in) throws Exception {
        ByteArrayOutputStream out = new ByteArrayOutputStream();
        byte[] buf = new byte[8192];
        int n;
        while ((n = in.read(buf)) > 0) { out.write(buf, 0, n); }
        in.close();
        return out.toByteArray();
    }

    static final class Decrypt {
        static byte[] subkey(byte[] key, String label) throws Exception {
            Mac mac = Mac.getInstance("HmacSHA256");
            mac.init(new SecretKeySpec(key, "HmacSHA256"));
            mac.update("apelock-ds1/".getBytes("UTF-8"));
            return mac.doFinal(label.getBytes("UTF-8"));
        }

        static byte[] stream(byte[] key, byte[] nonce, int length) throws Exception {
            byte[] out = new byte[length];
            int at = 0;
            int counter = 0;
            while (at < length) {
                byte[] input = new byte[nonce.length + 4];
                System.arraycopy(nonce, 0, input, 0, nonce.length);
                input[nonce.length] = (byte) (counter >>> 24);
                input[nonce.length + 1] = (byte) (counter >>> 16);
                input[nonce.length + 2] = (byte) (counter >>> 8);
                input[nonce.length + 3] = (byte) counter;
                Mac mac = Mac.getInstance("HmacSHA256");
                mac.init(new SecretKeySpec(key, "HmacSHA256"));
                mac.update(input);
                byte[] block = mac.doFinal();
                int take = Math.min(block.length, length - at);
                System.arraycopy(block, 0, out, at, take);
                at += take;
                counter++;
            }
            return out;
        }

        static byte[] open(byte[] blob, byte[] secret) throws Exception {
            byte[] magic = "APELOCK-DS1".getBytes("UTF-8");
            if (blob.length < magic.length + 48) { throw new Exception("short blob"); }
            for (int i = 0; i < magic.length; i++) {
                if (blob[i] != magic[i]) { throw new Exception("bad magic"); }
            }
            byte[] nonce = new byte[16];
            byte[] tag = new byte[32];
            System.arraycopy(blob, magic.length, nonce, 0, 16);
            System.arraycopy(blob, magic.length + 16, tag, 0, 32);
            int ctLen = blob.length - magic.length - 48;
            byte[] ct = new byte[ctLen];
            System.arraycopy(blob, magic.length + 48, ct, 0, ctLen);
            Mac mac = Mac.getInstance("HmacSHA256");
            mac.init(new SecretKeySpec(subkey(secret, "mac"), "HmacSHA256"));
            mac.update(nonce);
            mac.update(ct);
            if (!MessageDigest.isEqual(tag, mac.doFinal())) {
                throw new Exception("auth failed");
            }
            byte[] ks = stream(subkey(secret, "enc"), nonce, ctLen);
            byte[] plain = new byte[ctLen];
            for (int i = 0; i < ctLen; i++) { plain[i] = (byte) (ct[i] ^ ks[i]); }
            return plain;
        }
    }
}
''' % (json.dumps(main_class), json.dumps(env_name))


def _read_main_class(zf: zipfile.ZipFile) -> str:
    try:
        text = zf.read("META-INF/MANIFEST.MF").decode("utf-8", "replace")
    except KeyError:
        return ""
    for line in text.splitlines():
        if line.lower().startswith("main-class:"):
            return line.split(":", 1)[1].strip()
    return ""


def _compile_loader(source: str, workdir: str, javac: str = "") -> dict:
    javac = javac or shutil.which("javac")
    if not javac:
        raise DsError("本机没有 javac（P3 原型需要 JDK 编译 loader）")
    src = os.path.join(workdir, "apelock", "ds", "Loader.java")
    os.makedirs(os.path.dirname(src), exist_ok=True)
    with open(src, "w", encoding="utf-8") as f:
        f.write(source)
    classes = os.path.join(workdir, "classes")
    os.makedirs(classes, exist_ok=True)
    proc = subprocess.run([javac, "-d", classes, src],
                          stdout=subprocess.PIPE, stderr=subprocess.STDOUT)
    if proc.returncode != 0:
        raise DsError("javac 编译 loader 失败：%s"
                      % proc.stdout.decode("utf-8", "replace")[:400])
    out = {}
    for root, _dirs, files in os.walk(classes):
        for fn in files:
            if not fn.endswith(".class"):
                continue
            path = os.path.join(root, fn)
            rel = os.path.relpath(path, classes).replace(os.sep, "/")
            with open(path, "rb") as f:
                out[rel] = f.read()
    return out


def pack_jar(jar_path: str, out_path: str, secret: bytes,
             main_class: str = "", env_name: str = DEFAULT_KEY_ENV,
             javac: str = "") -> dict:
    """加密 jar 内全部 class，注入 loader；返回构建摘要。"""
    if not os.path.isfile(jar_path):
        raise DsError("输入 jar 不存在：%s" % jar_path)
    with zipfile.ZipFile(jar_path) as zf:
        names = zf.namelist()
        main = main_class or _read_main_class(zf)
        if not main:
            raise DsError("无法从 MANIFEST 读到 Main-Class，请显式 --main")
        encrypted = []
        entries = {}
        for name in names:
            if name == "META-INF/MANIFEST.MF":
                continue                       # 由 loader 重写 Main-Class
            if name.startswith("META-INF/") and name.upper().endswith(
                    (".SF", ".RSA", ".DSA")):
                continue                       # 签名必然因重打包失效，明确剔除
            if name == LOADER_CLASS.replace(".", "/") + ".class":
                raise DsError("输入 jar 已含 apelock.ds.Loader，拒绝覆盖")
            data = zf.read(name)
            if name.endswith(".class"):
                entries[name + ".ape"] = encrypt_class(data, secret)
                encrypted.append(name)
            else:
                entries[name] = data

    work = tempfile.mkdtemp(prefix="apelock-ds-")
    try:
        classes = _compile_loader(loader_source(main, env_name), work, javac)
        for rel, data in classes.items():
            entries[rel] = data
        entries[MANIFEST_PATH] = json.dumps(
            {"format": "APELOCK-DS1", "main": main, "env": env_name,
             "classes": sorted(encrypted)}, ensure_ascii=False,
            sort_keys=True).encode("utf-8")
        os.makedirs(os.path.dirname(os.path.abspath(out_path)) or ".",
                    exist_ok=True)
        with zipfile.ZipFile(out_path, "w", zipfile.ZIP_DEFLATED) as zf:
            for name in sorted(entries):
                zf.writestr(name, entries[name])
            zf.writestr("META-INF/MANIFEST.MF",
                        "Manifest-Version: 1.0\nMain-Class: %s\n\n" % LOADER_CLASS)
        return {"main": main, "env": env_name, "classes": len(encrypted),
                "loader": sorted(classes), "output": out_path}
    finally:
        shutil.rmtree(work, ignore_errors=True)


def probe_toolchain() -> dict:
    return {name: bool(shutil.which(name)) for name in ("java", "javac", "jar")}
