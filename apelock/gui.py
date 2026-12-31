# -*- coding: utf-8 -*-
"""ApeLock 猿锁 · Tkinter GUI（v1.3）

包装单文件 Python 的常用保护流程，覆盖 v1.1/v1.2 主线选项：
动态加解密（--dyn/--vm）、字符串过滤、加固项（anti-dump/anti-vm/
private）、指纹组件、时间源、资产种子。批量/RFT/打包仍建议用 CLI。

结构：`build_options()` 是纯逻辑（可单测）；`main()` 只负责 Tk 布局
与把界面值喂给它。GUI 不改变任何保护语义，也不会把私钥或 salt.bin
写进产物。
"""

import os
import sys
import threading

from .core import Options, obfuscate_source, read_source
from .packer import VERSION

VM_BUILD = sys.version_info[:2] in ((3, 11), (3, 12), (3, 13), (3, 14))


def build_options(*, strings=False, rename=False, flatten=False,
                  assert_call=False, private=False, anti_debug=False,
                  anti_dump=False, anti_vm=False, expiry="", bind_fp="",
                  fp_components="base", license_pub=b"", dyn="off",
                  vm=False, strings_include="", strings_exclude="",
                  strings_min_len=1, rounds=2, time_source="system",
                  seed=None, verify=True, obf_code=1) -> Options:
    """把 GUI 界面值组装成 Options（纯逻辑，可单测）。

    校验与 CLI 同源：--vm 需 3.12/3.13 构建端；--vm 隐含 --dyn；
    指纹组件按 fp_components 归一。
    """
    if vm and not VM_BUILD:
        raise ValueError(
            "--vm 仅支持 3.11–3.14 构建端（当前 %d.%d）"
            % sys.version_info[:2])
    if vm and dyn == "off":
        dyn = "strict"                      # vm 白名单建立在 dyn 之上
    from .fingerprint import parse_components
    return Options(
        strings=strings, rename=rename, flatten=flatten,
        assert_call=assert_call, private=private,
        anti_debug=anti_debug, anti_dump=anti_dump, anti_vm=anti_vm,
        expiry=expiry.strip(), bind_fp=bind_fp.strip(),
        fp_components=",".join(parse_components(fp_components or "base")),
        license_pub=license_pub, dyn=dyn, vm=vm,
        strings_include=strings_include, strings_exclude=strings_exclude,
        strings_min_len=max(1, int(strings_min_len)),
        rounds=max(1, int(rounds)),
        obf_code=max(0, min(2, int(obf_code or 0))),
        time_source=time_source if time_source in ("system", "ntp", "http")
        else "system",
        seed=seed, verify=verify,
    )


def run_dir(src, out, strings, rename, quiet=True):
    """目录批量（v1.6 GUI 批量化）：直接调 apelock.cli dir。"""
    from .cli import main as cli_main
    argv = ["dir", src, "-d", out]
    if strings:
        argv.append("--strings")
    if rename:
        argv.append("--rename")
    if quiet:
        argv.append("--quiet")
    return cli_main(argv)


def main() -> int:
    try:
        import tkinter as tk
        from tkinter import filedialog, messagebox, ttk
    except Exception as e:      # noqa: BLE001
        print("当前 Python 没有 Tkinter，无法启动 GUI: %s" % e)
        return 2

    root = tk.Tk()
    root.title("ApeLock 猿锁 v%s" % VERSION)
    root.geometry("720x560")

    src_var = tk.StringVar()
    out_var = tk.StringVar()
    lic_var = tk.StringVar()
    exp_var = tk.StringVar()
    bind_var = tk.StringVar()
    fpcomp_var = tk.StringVar(value="base")
    strings_var = tk.BooleanVar(value=True)
    rename_var = tk.BooleanVar(value=False)
    flatten_var = tk.BooleanVar(value=True)
    assert_var = tk.BooleanVar(value=False)
    private_var = tk.BooleanVar(value=False)
    antidump_var = tk.BooleanVar(value=False)
    antidebug_var = tk.BooleanVar(value=False)
    antivm_var = tk.BooleanVar(value=False)
    dyn_var = tk.StringVar(value="off")
    vm_var = tk.BooleanVar(value=False)
    s_inc_var = tk.StringVar()
    s_exc_var = tk.StringVar()
    s_len_var = tk.StringVar(value="1")
    rounds_var = tk.StringVar(value="2")
    time_var = tk.StringVar(value="system")
    seed_var = tk.StringVar()

    frm = ttk.Frame(root, padding=12)
    frm.pack(fill="both", expand=True)

    def row(label, var, browse=None, r=0, width=58):
        ttk.Label(frm, text=label).grid(row=r, column=0, sticky="w", pady=3)
        ent = ttk.Entry(frm, textvariable=var, width=width)
        ent.grid(row=r, column=1, sticky="we", padx=6)
        if browse:
            ttk.Button(frm, text="浏览", command=browse).grid(row=r, column=2)
        return ent

    def pick_src():
        p = filedialog.askopenfilename(filetypes=[("Python", "*.py"), ("All", "*.*")])
        if p:
            src_var.set(p)
            if not out_var.get():
                base, ext = os.path.splitext(p)
                out_var.set(base + "_locked" + ext)

    def pick_out():
        p = filedialog.asksaveasfilename(defaultextension=".py")
        if p:
            out_var.set(p)

    def pick_lic():
        p = filedialog.askopenfilename(filetypes=[("PEM", "*.pem"), ("All", "*.*")])
        if p:
            lic_var.set(p)

    row("源码 .py", src_var, pick_src, 0)
    row("输出文件", out_var, pick_out, 1)
    row("公钥 .pem（可选）", lic_var, pick_lic, 2)
    row("有效期 YYYY-MM-DD", exp_var, None, 3)
    row("机器指纹（可选）", bind_var, None, 4)
    row("指纹组件 base,disk,ip,domain", fpcomp_var, None, 5)
    row("字符串包含正则（可空）", s_inc_var, None, 6)
    row("字符串排除正则（可空）", s_exc_var, None, 7)
    row("最短加密长度", s_len_var, None, 8, width=20)
    row("加壳轮数", rounds_var, None, 9, width=20)
    row("随机种子（复现构建，可空）", seed_var, None, 10, width=20)

    def check(parent, text, var, side="left"):
        return ttk.Checkbutton(parent, text=text, variable=var).pack(
            side=side, padx=4)

    opts = ttk.Frame(frm)
    opts.grid(row=11, column=0, columnspan=3, sticky="w", pady=6)
    check(opts, "字符串加密", strings_var)
    check(opts, "本地重命名", rename_var)
    check(opts, "控制流平坦化", flatten_var)
    check(opts, "调用令牌断言", assert_var)
    check(opts, "private", private_var)
    check(opts, "反调试", antidebug_var)
    check(opts, "擦除缓冲", antidump_var)
    check(opts, "反虚拟机", antivm_var)

    opts2 = ttk.Frame(frm)
    opts2.grid(row=12, column=0, columnspan=3, sticky="w", pady=6)
    ttk.Label(opts2, text="动态加解密").pack(side="left", padx=4)
    ttk.Combobox(opts2, textvariable=dyn_var, width=8, state="readonly",
                 values=("off", "cache", "strict")).pack(side="left")
    vm_btn = ttk.Checkbutton(opts2, text="VM 化（3.12/3.13 构建端）",
                             variable=vm_var)
    vm_btn.pack(side="left", padx=4)
    if not VM_BUILD:
        vm_btn.state(["disabled"])
    ttk.Label(opts2, text="时间源").pack(side="left", padx=4)
    ttk.Combobox(opts2, textvariable=time_var, width=8, state="readonly",
                 values=("system", "ntp", "http")).pack(side="left")

    log = tk.Text(frm, height=9, width=86)
    log.grid(row=13, column=0, columnspan=3, sticky="we", pady=8)

    def run():
        if not src_var.get() or not out_var.get():
            messagebox.showerror("缺少参数", "请选择源码和输出文件")
            return
        try:
            pub = b""
            if lic_var.get():
                from .license import load_public_key_raw
                pub = load_public_key_raw(lic_var.get())
            opt = build_options(
                strings=strings_var.get(), rename=rename_var.get(),
                flatten=flatten_var.get(), assert_call=assert_var.get(),
                private=private_var.get(), anti_debug=antidebug_var.get(),
                anti_dump=antidump_var.get(), anti_vm=antivm_var.get(),
                expiry=exp_var.get(), bind_fp=bind_var.get(),
                fp_components=fpcomp_var.get(), license_pub=pub,
                dyn=dyn_var.get(), vm=vm_var.get(),
                strings_include=s_inc_var.get(),
                strings_exclude=s_exc_var.get(),
                strings_min_len=s_len_var.get() or "1",
                rounds=rounds_var.get() or "2",
                time_source=time_var.get(),
                seed=int(seed_var.get()) if seed_var.get().strip() else None,
                verify=False,
            )
            res = obfuscate_source(read_source(src_var.get()), src_var.get(), opt)
            with open(out_var.get(), "w", encoding="utf-8") as f:
                f.write(res.output)
            log.insert("end", "完成: %s\n字符串×%d 平坦化×%d 断言×%d dyn×%d VM×%d\n"
                       % (out_var.get(), res.n_strings, res.n_flattened,
                          res.n_asserted, res.n_dyn, res.n_vm))
            for w in res.warnings:
                log.insert("end", "⚠️ %s\n" % w)
            log.see("end")
        except Exception as e:      # noqa: BLE001
            log.insert("end", "失败: %s\n" % e)
            log.see("end")
            messagebox.showerror("失败", str(e))

    # ---- v1.6 目录批量化 ----
    dirfrm = ttk.LabelFrame(frm, text="目录批量（dir 模式）", padding=6)
    dirfrm.grid(row=15, column=0, columnspan=3, sticky="we", pady=6)
    dsrc_var = tk.StringVar()
    dout_var = tk.StringVar()
    dstr_var = tk.BooleanVar(value=True)
    dren_var = tk.BooleanVar(value=False)
    ttk.Label(dirfrm, text="源目录").grid(row=0, column=0, sticky="w")
    ttk.Entry(dirfrm, textvariable=dsrc_var, width=52).grid(
        row=0, column=1, padx=4)
    ttk.Button(dirfrm, text="浏览",
               command=lambda: dsrc_var.set(
                   tk.filedialog.askdirectory() or dsrc_var.get())
    ).grid(row=0, column=2)
    ttk.Label(dirfrm, text="输出目录").grid(row=1, column=0, sticky="w")
    ttk.Entry(dirfrm, textvariable=dout_var, width=52).grid(
        row=1, column=1, padx=4)
    ttk.Checkbutton(dirfrm, text="字符串加密",
                    variable=dstr_var).grid(row=2, column=0)
    ttk.Checkbutton(dirfrm, text="本地重命名",
                    variable=dren_var).grid(row=2, column=1, sticky="w")

    def pick_out_dir():
        p = tk.filedialog.askdirectory()
        if p:
            dout_var.set(p)

    ttk.Button(dirfrm, text="浏览", command=pick_out_dir).grid(
        row=1, column=2)

    def run_batch():
        if not dsrc_var.get() or not dout_var.get():
            messagebox.showerror("缺少参数", "请选择源目录与输出目录")
            return
        try:
            rc = run_dir(dsrc_var.get(), dout_var.get(),
                         dstr_var.get(), dren_var.get())
            log.insert("end", "目录批量完成（退出码 %s）→ %s\n"
                       % (rc, dout_var.get()))
        except Exception as e:      # noqa: BLE001
            log.insert("end", "目录批量失败: %s\n" % e)
            messagebox.showerror("失败", str(e))
        log.see("end")

    ttk.Button(dirfrm, text="🚀 批量混淆", command=lambda: threading.Thread(
        target=run_batch, daemon=True).start()).grid(row=3, column=0,
                                                     pady=4)

    ttk.Button(frm, text="开始混淆", command=lambda: threading.Thread(
        target=run, daemon=True).start()).grid(row=14, column=0, pady=4,
                                               sticky="w")
    ttk.Button(frm, text="关闭", command=root.destroy).grid(row=14, column=2,
                                                            pady=4, sticky="e")
    root.mainloop()
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
