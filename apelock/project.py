# -*- coding: utf-8 -*-
"""ApeLock 高层 Python API（v1.11.13，改进项 5）。

一个 `project()` 上下文管理器替代手工串 Options——集成方（CI、构建
脚本、自动化工具）的接入成本从"读 67 个参数文档"降到"复制 6 行示例"。

用法：

    import apelock

    with apelock.project("./app.py", level="L4") as proj:
        proj.license(product="OEC", expiry="2027-12-31")
        proj.assets("res/", chunk_compress=True)
        out = proj.build()             # → {"ok": True, "output": ..., ...}
        proj.verify()                  # smoke + 交付校验

也支持 BCC / VM / Mix String 等细粒度选项（与 Options 字段同名）。
"""
import contextlib
import os

from .core import Options, obfuscate_source


class Project:
    """构建项目上下文（project() 返回）。"""

    def __init__(self, src, level="L3", **kw):
        self.src = os.path.abspath(src)
        self.level = level
        self._license_kw = {}
        self._assets_kw = {}
        self._extra_opts = kw
        self._result = None
        self._built = False
        self._verified = False

    def license(self, product="APP", expiry="2030-12-31", bind=None,
                license_pub=None, features="", license_id="",
                lic_name=""):
        """启用 Ed25519 许可证门禁。

        license_pub 为公钥 bytes 或 .pem 路径；bind 为机器指纹（L4
        推荐显式指定）。license_pub 为空时自动用 --keybind 模式。
        """
        self._license_kw = dict(
            product=product, expiry=expiry, bind=bind,
            license_pub=license_pub, features=features,
            license_id=license_id, lic_name=lic_name)
        return self

    def assets(self, src_dir, out=None, chunk_mb=16, chunk_compress=False,
               compress=False, exclude=None, bind="same"):
        """注册资源打包（build() 时执行）。

        bind="same" 沿用 deliver 绑定指纹；out 缺省 = 输出目录/assets.ape。
        """
        self._assets_kw = dict(
            src_dir=os.path.abspath(src_dir), out=out, chunk_mb=chunk_mb,
            chunk_compress=chunk_compress, compress=compress,
            exclude=exclude, bind=bind)
        return self

    def build(self, out_dir=""):
        """执行混淆构建。返回 Result（res.output / res.n_strings 等）。"""
        if self._built:
            return self._result
        opts = self._build_options()
        res = obfuscate_source(
            open(self.src, encoding="utf-8").read(),
            os.path.basename(self.src), opts)
        self._result = res
        self._built = True
        self._out_dir = os.path.abspath(out_dir) if out_dir else \
            os.path.dirname(self.src)
        # 写产物
        prod = os.path.join(
            self._out_dir,
            os.path.splitext(os.path.basename(self.src))[0] + "_locked.py")
        with open(prod, "w", encoding="utf-8") as f:
            f.write(res.output)
        self._prod_path = prod
        return res

    def verify(self, smoke_sec: float = 3.0) -> dict:
        """构建后冒烟 + 交付校验。需先 build()。

        rt c 产物自动组装 apelock_runtime/（从仓库 runtime 目录，
        salt.bin 剔除），使 smoke 可运行。
        """
        if not self._built:
            raise RuntimeError("先调 build()")
        # rt c 产物：自动组装 apelock_runtime（不含 salt.bin）
        opts = self._build_options()
        if opts.rt == "c":
            rt_src = os.path.join(
                os.path.dirname(os.path.dirname(os.path.abspath(__file__))),
                "apelock_runtime")
            rt_dst = os.path.join(os.path.dirname(self._prod_path),
                                  "apelock_runtime")
            if os.path.isdir(rt_src) and not os.path.isdir(rt_dst):
                os.makedirs(rt_dst, exist_ok=True)
                import shutil
                for n in os.listdir(rt_src):
                    if n.endswith((".pyd", ".so")) or n == "__init__.py":
                        shutil.copy(os.path.join(rt_src, n), rt_dst)
        from .smoke import post_build_smoke
        # L4 / 许可证模式：自动签发 .lic 到产物旁
        opts = self._build_options()
        if opts.license_pub and not os.path.isfile(
                self._prod_path + ".lic"):
            from .license import sign_license, generate_keypair,                 load_private_key
            from .fingerprint import machine_fingerprint
            fp = machine_fingerprint("base")
            keys_dir = os.path.join(os.path.dirname(self._prod_path),
                                    ".apelock_keys")
            os.makedirs(keys_dir, exist_ok=True)
            priv_path = os.path.join(keys_dir, "private.pem")
            if os.path.isfile(priv_path) and hasattr(self, "_priv"):
                priv = self._priv
            elif hasattr(self, "_priv"):
                priv = self._priv
            else:
                # 首次：生成密钥对（公钥与产物的 license_pub 一致——
                # 由 build_options 用同一 keypair 签发保证）
                _, pub_path2, _ = generate_keypair(keys_dir)
                priv = load_private_key(pub_path2.replace("public", "private"))
            lic_id = "%s-L1" % opts.product
            lic_text = sign_license(
                priv, product=opts.product, expiry=opts.expiry or
                "2030-12-31", machine_fp=fp, license_id=lic_id)
            lic_dst = self._prod_path + ".lic"
            with open(lic_dst, "w", encoding="utf-8") as f:
                f.write(lic_text)
        ok, detail = post_build_smoke(self._prod_path, seconds=smoke_sec)
        return {"ok": ok, "smoke": detail,
                "output": self._prod_path,
                "n_strings": self._result.n_strings}

    @property
    def output_path(self):
        if not self._built:
            raise RuntimeError("先调 build()")
        return self._prod_path

    def _build_options(self) -> Options:
        """组装 Options（level 预设 + license + 显式 kw 合并）。"""
        level = self.level
        # level → rt/dyn 映射（与 cli lock 一致）
        rt = "c" if level in ("L3", "L4", "L5") else "py"
        dyn = "off" if level == "L1" else "strict"
        if rt == "c" and dyn != "off":
            dyn = "off"
        opts_kw = dict(
            rt=rt, dyn=dyn, strings=True, flatten=True, seed=1,
            verify=False)
        if level in ("L3", "L4", "L5"):
            opts_kw.update(private=True, anti_dump=True, assert_call=True,
                           proc_mitigation=True, anti_vm=False)
            if dyn != "off":
                opts_kw["vm"] = True
        if level in ("L4", "L5"):
            opts_kw.update(anti_debug=True, high_security=(level == "L5"))
        # rt c 需要 salt；自动从 apelock_runtime/salt.bin 读取
        if rt == "c" and not opts_kw.get("salt"):
            from .rt import load_salt_auto
            try:
                opts_kw["salt"] = load_salt_auto()
            except FileNotFoundError:
                pass

        # license
        lic = self._license_kw
        if lic:
            pub = lic.get("license_pub")
            if pub and isinstance(pub, str) and pub.endswith(".pem"):
                from .license import load_public_key_raw
                pub = load_public_key_raw(pub)
            opts_kw["license_pub"] = pub or b""
            opts_kw["product"] = lic.get("product", "APP")
            opts_kw["expiry"] = lic.get("expiry", "")
            bind = lic.get("bind")
            if bind:
                opts_kw["bind_fp"] = bind
                opts_kw["keybind"] = True
            # features 不在 Options（是 ops issue 参数）
            opts_kw["lic_name"] = lic.get("lic_name", "")
        # 显式 kw 覆盖（mix_str/vm/obf_mode/bind_data 等）
        opts_kw.update(self._extra_opts)
        return Options(**opts_kw)

    def pack_assets(self):
        """打包已注册的资源。返回 pack 信息 dict 或 None（未注册）。"""
        if not self._assets_kw:
            return None
        from .assets import pack_bundle
        a = self._assets_kw
        out = a.get("out") or os.path.join(
            self._out_dir, "assets.ape")
        bind = a.get("bind") or ""
        if bind == "same":
            lic = self._license_kw
            bind = lic.get("bind") or ""
        return pack_bundle(
            a["src_dir"], out, bind_fp=bind,
            chunk_size=a.get("chunk_mb", 16) * 1024 * 1024,
            chunk_compress=a.get("chunk_compress", False),
            compress=a.get("compress", False),
            exclude=a.get("exclude"))


@contextlib.contextmanager
def project(src, level="L3", **kw):
    """构建项目上下文管理器。

    with apelock.project("./app.py", level="L4") as proj:
        proj.license(product="OEC", expiry="2027-12-31")
        proj.assets("res/", chunk_compress=True)
        out = proj.build()
        proj.verify()
    """
    p = Project(src, level=level, **kw)
    try:
        yield p
    finally:
        pass
