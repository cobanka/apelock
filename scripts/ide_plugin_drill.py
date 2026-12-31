#!/usr/bin/env python
# -*- coding: utf-8 -*-
"""P8（M8）：Host 与 IDE 插件安装 / 升级 / 回滚演练。

用法::

    python scripts/ide_plugin_drill.py --out .tmpcheck/drill --json
    python scripts/ide_plugin_drill.py --require-complete

演练内容（全部在临时/指定目录内，不触碰真实 IDE/用户目录）：
  1. VS Code 插件（纯 Python，必跑）：
     - 构建 2.0.0 VSIX 并校验清单 → 解包“安装”到模拟扩展目录；
     - 复制 `ide/vscode` 改版本 2.0.1 构建升级 VSIX → 升级覆盖并备份旧版；
     - 回滚恢复旧版并校验字节与版本；
     - 损坏/缺文件 VSIX 必须被拒绝且不破坏已安装版本。
  2. PyCharm 插件（需要 JDK 17 + PyCharm 平台 jars）：
     - 编译 2.0.0 插件包并“安装” `ApeLock/lib/apelock-ide.jar`，校验
       plugin.xml 版本与核心类存在；
     - 以 2.0.1 plugin.xml 重打包升级 → 回滚恢复旧 jar；
     - 工具链缺失时记 `skipped-env`（不冒充通过，`--require-complete` 时失败）。
  3. Service Host 升级/回滚：
     - 启动 Host 创建工作流与产物（SQLite WAL）；停止；
     - 升级：同 home 重新启动（模拟新版本进程）并验证数据/会话/校验值；
     - 回滚：恢复升级前 home 备份再启动，验证工作流与产物仍可读。

退出码：0 所有已执行步骤通过 / 1 有失败 / 2 输入错误。
"""
import argparse
import hashlib
import io
import json
import os
import shutil
import sys
import tempfile
import zipfile

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
if ROOT not in sys.path:
    sys.path.insert(0, ROOT)


def _write(path, text):
    parent = os.path.dirname(path)
    if parent and not os.path.isdir(parent):
        os.makedirs(parent, exist_ok=True)
    with open(path, "w", encoding="utf-8", newline="\n") as f:
        f.write(text)


def _project(root):
    _write(os.path.join(root, "app.py"), "print('p8-drill')\n")
    _write(os.path.join(root, "apelock.toml"),
           'config_version = 2\n[project]\nentry = "app.py"\n'
           '[protection]\nlevel = "L1"\n')


def _sha256_bytes(data):
    return hashlib.sha256(data).hexdigest()


def _safe_extract(zf, dest):
    base = os.path.abspath(dest)
    for name in zf.namelist():
        target = os.path.abspath(os.path.join(base, name))
        if not (target == base or target.startswith(base + os.sep)):
            raise ValueError("压缩包包含越界路径: %s" % name)
        if name.endswith("/"):
            os.makedirs(target, exist_ok=True)
            continue
        os.makedirs(os.path.dirname(target), exist_ok=True)
        with open(target, "wb") as f:
            f.write(zf.read(name))


def _load_registry(path):
    if os.path.isfile(path):
        with open(path, encoding="utf-8") as f:
            return json.load(f)
    return {}


def _save_registry(path, data):
    _write(path, json.dumps(data, ensure_ascii=False, indent=2,
                            sort_keys=True) + "\n")


# ------------------------------------------------------------ VS Code
def _install_vsix(vsix_path, ext_root, registry_path, expect_version):
    """模拟 VS Code 安装：校验 vsixmanifest/package.json 后解包 extension/。"""
    with zipfile.ZipFile(vsix_path) as zf:
        names = set(zf.namelist())
        for need in ("[Content_Types].xml", "extension.vsixmanifest",
                     "extension/package.json", "extension/src/extension.js",
                     "extension/src/rpc.js",
                     "extension/src/generated/rpcClient.js"):
            if need not in names:
                raise ValueError("VSIX 缺少 %s" % need)
        manifest = zf.read("extension.vsixmanifest").decode("utf-8")
        pkg = json.loads(zf.read("extension/package.json").decode("utf-8"))
        if 'Id="apelock-vscode"' not in manifest:
            raise ValueError("VSIX Identity 非 apelock-vscode")
        if 'Version="%s"' % expect_version not in manifest:
            raise ValueError("VSIX manifest 版本非 %s" % expect_version)
        if pkg.get("version") != expect_version:
            raise ValueError("package.json 版本非 %s" % expect_version)
        if pkg.get("publisher") != "apelock":
            raise ValueError("package.json publisher 非 apelock")
        ext_id = "%s.%s" % (pkg["publisher"], pkg["name"])
        target = os.path.join(ext_root, "%s-%s" % (ext_id, expect_version))
        dest_tmp = target + ".tmp"
        if os.path.isdir(dest_tmp):
            shutil.rmtree(dest_tmp)
        os.makedirs(dest_tmp)
        for name in sorted(names):
            if not name.startswith("extension/"):
                continue
            rel = name[len("extension/"):]
            if not rel or rel.endswith("/"):
                continue
            out = os.path.abspath(os.path.join(dest_tmp, rel))
            if not out.startswith(os.path.abspath(dest_tmp) + os.sep):
                raise ValueError("VSIX 路径越界: %s" % name)
            parent = os.path.dirname(out)
            if parent and not os.path.isdir(parent):
                os.makedirs(parent, exist_ok=True)
            with open(out, "wb") as f:
                f.write(zf.read(name))
        if os.path.isdir(target):
            shutil.rmtree(target)
        os.replace(dest_tmp, target)
    reg = _load_registry(registry_path)
    backups = reg.get("backups")
    if reg.get("active_version") and reg.get("active_version") != expect_version:
        old_dir = reg.get("active_dir")
        if old_dir and os.path.isdir(old_dir):
            bak_root = os.path.join(os.path.dirname(registry_path),
                                    "rollback")
            os.makedirs(bak_root, exist_ok=True)
            bak_dir = os.path.join(
                bak_root, "%s-%s" % (ext_id, reg["active_version"]))
            if os.path.isdir(bak_dir):
                shutil.rmtree(bak_dir)
            shutil.copytree(old_dir, bak_dir)
            backups = backups or {}
            backups[reg["active_version"]] = bak_dir
    reg.update({"ext_id": ext_id, "active_version": expect_version,
                "active_dir": target, "backups": backups or {}})
    _save_registry(registry_path, reg)
    return {"ext_id": ext_id, "version": expect_version, "dir": target}


def _rollback_vscode(registry_path):
    reg = _load_registry(registry_path)
    old_ver = reg.get("previous_version")
    backups = reg.get("backups") or {}
    if not old_ver or old_ver not in backups:
        raise ValueError("没有可回滚的旧版本备份")
    bak_dir = backups[old_ver]
    if not os.path.isdir(bak_dir):
        raise ValueError("旧版本备份不存在: %s" % bak_dir)
    current = reg.get("active_dir")
    if current and os.path.isdir(current):
        shutil.rmtree(current)
    restore = os.path.join(os.path.dirname(bak_dir),
                           os.path.basename(current or ("tmp-" + old_ver)))
    shutil.copytree(bak_dir, restore)
    # 校验恢复后的版本
    pkg_path = os.path.join(restore, "package.json")
    with open(pkg_path, encoding="utf-8") as f:
        pkg = json.load(f)
    if pkg.get("version") != old_ver:
        raise ValueError("回滚后版本不符: %r != %s"
                         % (pkg.get("version"), old_ver))
    reg.update({"active_dir": restore, "active_version": old_ver,
                "previous_version": None})
    _save_registry(registry_path, reg)
    return {"version": old_ver, "dir": restore}


def drill_vscode(out_dir, steps):
    from apelock.ide import build, catalog
    work = os.path.join(out_dir, "vscode")
    os.makedirs(work, exist_ok=True)
    ext_root = os.path.join(work, "extensions")
    reg_path = os.path.join(ext_root, "extensions.json")
    os.makedirs(ext_root, exist_ok=True)
    cur_ver = catalog.IDE_PLUGIN_VERSION

    vsix_cur = build.build_vscode_vsix(work)
    installed = _install_vsix(vsix_cur, ext_root, reg_path, cur_ver)
    pkg_installed = open(os.path.join(installed["dir"], "package.json"),
                         encoding="utf-8").read()
    steps.append({"name": "vscode-install", "ok": True,
                  "detail": "安装 %s（版本 %s）"
                            % (installed["ext_id"], cur_ver)})

    # 升级包：复制扩展目录改版本为 2.0.1
    next_ver = "2.0.1"
    src_copy = os.path.join(work, "vscode-src-next")
    shutil.copytree(os.path.join(ROOT, "ide", "vscode"), src_copy)
    pkg_file = os.path.join(src_copy, "package.json")
    with open(pkg_file, encoding="utf-8") as f:
        pkg = json.load(f)
    pkg["version"] = next_ver
    _write(pkg_file, json.dumps(pkg, ensure_ascii=False, indent=2) + "\n")
    vsix_next = build.build_vscode_vsix(os.path.join(work, "next"),
                                        vscode_dir=src_copy)
    reg = _load_registry(reg_path)
    reg["previous_version"] = reg.get("active_version")
    _save_registry(reg_path, reg)
    upgraded = _install_vsix(vsix_next, ext_root, reg_path, next_ver)
    if upgraded["version"] != next_ver:
        raise ValueError("升级后版本不符")
    steps.append({"name": "vscode-upgrade", "ok": True,
                  "detail": "升级 %s → %s（旧版本已备份）"
                            % (cur_ver, next_ver)})

    # 损坏 VSIX 必须被拒绝且保留当前版本
    bad = os.path.join(work, "broken.vsix")
    with open(bad, "wb") as f:
        f.write(b"not-a-zip")
    rejected = False
    try:
        _install_vsix(bad, ext_root, reg_path, next_ver)
    except (zipfile.BadZipFile, ValueError, OSError):
        rejected = True
    if not rejected:
        raise ValueError("损坏 VSIX 未被拒绝")
    reg = _load_registry(reg_path)
    if reg.get("active_version") != next_ver or not os.path.isfile(
            os.path.join(reg["active_dir"], "package.json")):
        raise ValueError("损坏 VSIX 破坏了当前安装")
    steps.append({"name": "vscode-reject-broken", "ok": True,
                  "detail": "损坏 VSIX 被拒绝，当前安装保持 %s" % next_ver})

    rolled = _rollback_vscode(reg_path)
    with open(os.path.join(rolled["dir"], "package.json"),
              encoding="utf-8") as f:
        restored_pkg = json.load(f)
    if restored_pkg.get("version") != cur_ver:
        raise ValueError("回滚版本不符")
    if open(os.path.join(rolled["dir"], "src", "extension.js"),
            encoding="utf-8").read() != open(
            os.path.join(ROOT, "ide", "vscode", "src", "extension.js"),
            encoding="utf-8").read():
        raise ValueError("回滚后扩展内容与原始版本不一致")
    steps.append({"name": "vscode-rollback", "ok": True,
                  "detail": "回滚回 %s（内容校验一致）" % cur_ver})
    return {"installed": installed["ext_id"],
            "rolled_back_to": cur_ver,
            "package_sha_before": _sha256_bytes(pkg_installed.encode("utf-8"))}


# ------------------------------------------------------------ PyCharm
def drill_pycharm(out_dir, steps, skipped):
    from apelock.ide import build, catalog
    cur_ver = catalog.IDE_PLUGIN_VERSION
    work = os.path.join(out_dir, "pycharm")
    os.makedirs(work, exist_ok=True)
    try:
        zip_cur = build.compile_pycharm_plugin(os.path.join(work, "cur"))
    except build.ToolchainMissing as e:
        skipped.append({"component": e.component, "reason": e.reason})
        steps.append({"name": "pycharm-install", "ok": None,
                      "detail": "skipped-env: %s" % e.reason})
        return {"skipped": True}
    plugin_root = os.path.join(work, "plugins")
    installed_dir = os.path.join(plugin_root, "ApeLock", "lib")
    os.makedirs(installed_dir, exist_ok=True)

    def _install(zip_path, expect_ver):
        with zipfile.ZipFile(zip_path) as zf:
            names = zf.namelist()
            if "ApeLock/lib/apelock-ide.jar" not in names:
                raise ValueError("PyCharm 插件包缺少 ApeLock/lib/apelock-ide.jar")
            jar = zf.read("ApeLock/lib/apelock-ide.jar")
        with zipfile.ZipFile(io.BytesIO(jar)) as jf:
            jnames = set(jf.namelist())
            if "META-INF/plugin.xml" not in jnames:
                raise ValueError("插件 jar 缺少 META-INF/plugin.xml")
            xml = jf.read("META-INF/plugin.xml").decode("utf-8")
            if "<version>%s</version>" % expect_ver not in xml:
                raise ValueError("plugin.xml 版本不是 %s" % expect_ver)
            for cls in ("com/apelock/ide/ApeLockToolWindowFactory.class",
                        "com/apelock/ide/ApeLockCore.class",
                        "com/apelock/ide/ApeLockCli.class"):
                if cls not in jnames:
                    raise ValueError("插件 jar 缺少类 %s" % cls)
        out_jar = os.path.join(installed_dir, "apelock-ide.jar")
        with open(out_jar, "wb") as f:
            f.write(jar)
        return out_jar, _sha256_bytes(jar)

    jar0, sha0 = _install(zip_cur, cur_ver)
    steps.append({"name": "pycharm-install", "ok": True,
                  "detail": "安装 ApeLock（版本 %s）" % cur_ver})

    # 升级包：给 plugin.xml 打 2.0.1 版本重打包（保留已编译类）
    next_ver = "2.0.1"
    with zipfile.ZipFile(zip_cur) as zf:
        jar_bytes = zf.read("ApeLock/lib/apelock-ide.jar")
    jar_next = os.path.join(work, "apelock-ide-next.jar")
    with zipfile.ZipFile(io.BytesIO(jar_bytes)) as src, \
            zipfile.ZipFile(jar_next, "w", zipfile.ZIP_DEFLATED) as dst:
        for name in sorted(src.namelist()):
            data = src.read(name)
            if name == "META-INF/plugin.xml":
                data = data.replace(
                    ("<version>%s</version>" % cur_ver).encode("utf-8"),
                    ("<version>%s</version>" % next_ver).encode("utf-8"))
            zi = zipfile.ZipInfo(name, date_time=(1980, 1, 1, 0, 0, 0))
            zi.compress_type = zipfile.ZIP_DEFLATED
            zi.external_attr = 0
            dst.writestr(zi, data)
    zip_next = os.path.join(work, "next", "apelock-pycharm-%s.zip" % next_ver)
    os.makedirs(os.path.dirname(zip_next), exist_ok=True)
    with zipfile.ZipFile(zip_next, "w", zipfile.ZIP_DEFLATED) as outer:
        zi = zipfile.ZipInfo("ApeLock/lib/apelock-ide.jar",
                             date_time=(1980, 1, 1, 0, 0, 0))
        zi.external_attr = 0
        outer.writestr(zi, open(jar_next, "rb").read())
    backup_jar = os.path.join(work, "rollback", "apelock-ide.jar")
    os.makedirs(os.path.dirname(backup_jar), exist_ok=True)
    shutil.copy2(jar0, backup_jar)
    _install(zip_next, next_ver)
    steps.append({"name": "pycharm-upgrade", "ok": True,
                  "detail": "升级 %s → %s" % (cur_ver, next_ver)})

    # 回滚
    shutil.copy2(backup_jar, jar0)
    with zipfile.ZipFile(jar0) as jf:
        xml = jf.read("META-INF/plugin.xml").decode("utf-8")
    if "<version>%s</version>" % cur_ver not in xml:
        raise ValueError("PyCharm 回滚后 plugin.xml 版本不符")
    if _sha256_bytes(open(jar0, "rb").read()) != sha0:
        raise ValueError("PyCharm 回滚后 jar 字节不一致")
    steps.append({"name": "pycharm-rollback", "ok": True,
                  "detail": "回滚回 %s（jar SHA-256 一致）" % cur_ver})
    return {"installed_sha256": sha0}


# ------------------------------------------------------------ Host
def drill_host(out_dir, steps):
    from apelock.rpc_client import RpcClient
    from apelock.service_host.host import ServiceHost
    work = os.path.join(out_dir, "host")
    home = os.path.join(work, "home")
    ws = os.path.join(work, "ws")
    os.makedirs(home)
    os.makedirs(ws)
    _project(ws)

    # 1) 初始版本：创建工作流/产物
    host1 = ServiceHost(home=home, workspace=ws, auto_recover=False)
    host1.start()
    try:
        cli = RpcClient(home=home, workspace=ws, role="developer",
                        principal_id="cli:drill", auto_start=False)
        created = cli.call(
            "workflow.create", {"project_path": ws, "run": False},
            meta={"idempotency_key": "drill-host-upgrade"})
        wid = created["workflow"]["workflow_id"]
        protected = cli.call("protect.execute", {"project_path": ws})
        artifact = protected["artifacts"][0]
        health1 = cli.call("system.health")
    finally:
        host1.stop()
    steps.append({"name": "host-seed", "ok": True,
                  "detail": "工作流 %s + 产物 %s"
                            % (wid, artifact["artifact_id"])})

    # 升级前备份 home（回滚点）
    backup = os.path.join(work, "home-backup")
    shutil.copytree(home, backup)

    # 2) 升级：同 home 启动新 Host（模拟新版本进程），旧 state 已被 stop 清理
    _write(os.path.join(home, "service_host.json"),
           json.dumps({"pid": 999999, "port": 1, "token": "x" * 64}))
    host2 = ServiceHost(home=home, workspace=ws, auto_recover=False)
    host2.start()
    try:
        cli2 = RpcClient(home=home, workspace=ws, role="developer",
                         principal_id="cli:drill-upgrade", auto_start=False)
        health2 = cli2.call("system.health")
        got = cli2.call("workflow.get", {"workflow_id": wid})
        if got["workflow"]["status"] != "created":
            raise ValueError("升级后工作流状态丢失: %r"
                             % got["workflow"].get("status"))
        listed = cli2.call("artifact.list", {"limit": 50})
        ids = [a["artifact_id"] for a in listed.get("artifacts", [])]
        if artifact["artifact_id"] not in ids:
            raise ValueError("升级后产物登记丢失")
        ver = cli2.call("artifact.verify",
                        {"artifact_id": artifact["artifact_id"]})
        if not ver.get("ok"):
            raise ValueError("升级后产物校验失败: %r" % ver)
        if health2.get("schema_db_version") != health1.get(
                "schema_db_version"):
            raise ValueError("升级改变了 schema_db_version")
    finally:
        host2.stop()
    steps.append({"name": "host-upgrade", "ok": True,
                  "detail": "同 home 升级启动：工作流/产物/schema_db_version "
                            "保持一致（%s）"
                            % health2.get("schema_db_version")})

    # 3) 回滚：恢复备份 home，再启动并验证数据
    rollback_home = os.path.join(work, "home-rollback")
    shutil.copytree(backup, rollback_home)
    host3 = ServiceHost(home=rollback_home, workspace=ws,
                        auto_recover=False)
    host3.start()
    try:
        cli3 = RpcClient(home=rollback_home, workspace=ws,
                         role="developer", principal_id="cli:drill-rollback",
                         auto_start=False)
        got3 = cli3.call("workflow.get", {"workflow_id": wid})
        if got3["workflow"]["status"] != "created":
            raise ValueError("回滚后工作流不可读")
        ver3 = cli3.call("artifact.verify",
                         {"artifact_id": artifact["artifact_id"]})
        if not ver3.get("ok"):
            raise ValueError("回滚后产物校验失败")
    finally:
        host3.stop()
    steps.append({"name": "host-rollback", "ok": True,
                  "detail": "恢复升级前 home 备份：工作流 %s 与产物仍可读/可校验"
                            % wid})
    return {"workflow_id": wid, "artifact_id": artifact["artifact_id"]}


def run_drill(out_dir):
    out_dir = os.path.abspath(out_dir)
    os.makedirs(out_dir, exist_ok=True)
    steps = []
    skipped = []
    errors = []
    detail = {}
    for name, fn in (
            ("vscode", lambda: drill_vscode(out_dir, steps)),
            ("pycharm", lambda: drill_pycharm(out_dir, steps, skipped)),
            ("host", lambda: drill_host(out_dir, steps))):
        try:
            detail[name] = fn()
        except Exception as e:                            # noqa: BLE001
            errors.append("%s 演练失败: %s" % (name, e))
            steps.append({"name": name + "-error", "ok": False,
                          "detail": str(e)})
    ok = not errors and all(s["ok"] is not False for s in steps)
    return {"ok": ok, "out": out_dir, "steps": steps,
            "skipped": skipped, "errors": errors,
            "complete": ok and not skipped, "detail": detail}


def main(argv=None):
    ap = argparse.ArgumentParser(description="Host/插件安装升级回滚演练")
    ap.add_argument("--out", default="",
                    help="演练工作目录（默认临时目录，结束后清理）")
    ap.add_argument("--require-complete", action="store_true",
                    help="有 skipped-env 时也判失败（发布门槛）")
    ap.add_argument("--json", action="store_true")
    args = ap.parse_args(argv)
    tmp = None
    out = args.out
    if not out:
        tmp = tempfile.mkdtemp(prefix="apelock_drill_")
        out = tmp
    try:
        result = run_drill(out)
    finally:
        if tmp:
            shutil.rmtree(tmp, ignore_errors=True)
    rc = 0 if result["ok"] else 1
    if args.require_complete and result["skipped"]:
        result["complete"] = False
        rc = 1
    if args.json:
        print(json.dumps(result, ensure_ascii=False, indent=2))
    else:
        for step in result["steps"]:
            mark = "✅" if step["ok"] is True else (
                "⏭" if step["ok"] is None else "❌")
            print("%s %-24s %s" % (mark, step["name"], step["detail"]))
        for item in result["skipped"]:
            print("⏭ skipped-env %s: %s"
                  % (item["component"], item["reason"]))
        for err in result["errors"]:
            print("错误: %s" % err)
        print("结果: %s" % ("全部通过" if result["ok"] else "有失败"))
    return rc


if __name__ == "__main__":
    sys.exit(main())
