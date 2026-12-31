# -*- coding: utf-8 -*-
"""ProjectService（S2.3）：``project`` 命令的 Python API。

CLI（``apelock/cli_pkg/_project_cmd.py``）只做参数解析与输出格式化；
GUI / Center / 自动化脚本可直接调用本模块。扫描复用 ``depscan`` 与
``packmap``，默认只读；``scan(..., write=True)`` 才写回建议配置。
"""
import os
import shutil

from apelock import config_v2
from apelock.depscan import DependencyScanner
from apelock.packmap import (build_nuitka_args, project_info, sanitize_name,
                             validate_args)

_SKIP_DIRS = frozenset((
    ".git", "__pycache__", ".venv", "venv", "env", "tests", "test",
    "build", "dist", "node_modules", ".tox", ".mypy_cache", ".pytest_cache",
))


def _rel(path, root):
    if not path:
        return ""
    try:
        rel = os.path.relpath(path, root)
    except ValueError:
        return path.replace("\\", "/")
    if rel == ".":
        return ""
    return rel.replace("\\", "/")


class ProjectService(object):
    """项目初始化、扫描分析、配置解释与迁移。"""

    def __init__(self, root="."):
        self.root = os.path.abspath(root or ".")

    # ------------------------------------------------------------ init
    def init(self, path="", force=False, name="", entry="",
             language="python"):
        target = os.path.abspath(path or self.root)
        if os.path.isfile(target):
            return {"ok": False,
                    "error": "目标路径是文件，无法作为项目目录: %s" % target}
        os.makedirs(target, exist_ok=True)
        cfg_path = os.path.join(target, "apelock.toml")
        if os.path.exists(cfg_path) and not force:
            return {"ok": False, "path": cfg_path,
                    "error": "已存在 %s（--force 覆盖）" % cfg_path}
        proj_name = name or sanitize_name(
            os.path.basename(target.rstrip("\\/")) or "app")
        cfg = config_v2.default_config()
        cfg["project"]["name"] = proj_name
        cfg["project"]["entry"] = entry or "main.py"
        cfg["project"]["language"] = language or "python"
        text = config_v2.render_v2(
            cfg, header="ApeLock 项目配置（apelock project init 生成，"
                         "schema v2）")
        with open(cfg_path, "w", encoding="utf-8", newline="\n") as f:
            f.write(text)
        return {"ok": True, "path": cfg_path, "root": target,
                "name": proj_name}

    # ------------------------------------------------------------ scan
    @staticmethod
    def detect_entry(root):
        """识别目录项目候选入口（返回绝对路径，找不到返回空串）。"""
        cands = ("main.py", "app.py", "__main__.py",
                 os.path.join("src", "main.py"),
                 os.path.join("src", "app.py"))
        for c in cands:
            p = os.path.join(root, c)
            if os.path.isfile(p):
                return p
        base = os.path.basename(root.rstrip("\\/"))
        if base:
            for c in (os.path.join(base, "__main__.py"),
                      os.path.join(base, "main.py")):
                p = os.path.join(root, c)
                if os.path.isfile(p):
                    return p
        for dp, dns, fns in os.walk(root):
            dns[:] = sorted(d for d in dns if d not in _SKIP_DIRS)
            for fn in sorted(fns):
                if fn.endswith(".py"):
                    return os.path.join(dp, fn)
        return ""

    @staticmethod
    def _project_type(target, kind):
        if kind != "directory":
            return "single_file"
        for marker in ("__init__.py", "pyproject.toml", "setup.py",
                       "setup.cfg"):
            if os.path.isfile(os.path.join(target, marker)):
                return "python_package"
        return "python_project"

    @staticmethod
    def _risks(scan, diags, language):
        risks = []
        for d in diags or []:
            sev = d.get("severity")
            if sev in ("ERROR", "FATAL", "WARNING"):
                risks.append({"code": d.get("code", "DIAG"),
                              "severity": sev, "msg": d.get("msg", "")})
        for dyn in scan.get("dynamic") or []:
            risks.append({
                "code": "DYNAMIC_IMPORT", "severity": "WARNING",
                "msg": "检测到动态导入/反射：%s（保护/打包前请人工确认）"
                       % dyn})
        for f in scan.get("files") or []:
            if not f.get("ok"):
                risks.append({
                    "code": "SYNTAX_ERROR", "severity": "ERROR",
                    "msg": "源码解析失败（已用正则兜底）: %s"
                           % f.get("path", "")})
        if language != "python":
            risks.append({
                "code": "NON_PYTHON", "severity": "INFO",
                "msg": "非 Python 项目（%s）：仅做基础识别，跳过 depscan"
                       % language})
        return risks

    def scan(self, path="", entry="", name="", write=False):
        target = os.path.abspath(path or self.root)
        if not os.path.exists(target):
            return {"ok": False, "error": "路径不存在: %s" % target}
        kind = "directory" if os.path.isdir(target) else "file"
        root = target if kind == "directory" else os.path.dirname(target)
        language = "python"
        if kind == "file":
            ext = os.path.splitext(target)[1].lower()
            language = {".java": "java", ".cs": "csharp"}.get(ext,
                                                              "python")

        scanner = DependencyScanner()
        if language != "python":
            scan = {"entry": target, "pyqt": None, "third_party": {},
                    "stdlib": [], "dynamic": [], "files": []}
            detected_entry = target
            report = ("非 Python 项目（%s）：依赖扫描仅覆盖 Python，"
                      "已跳过 depscan" % language)
            diags = []
            nuitka_args = []
            proj = {"entry": target, "root": root,
                    "name": name or sanitize_name(
                        os.path.splitext(os.path.basename(target))[0]),
                    "icon": "", "onefile": True, "console": None,
                    "outdir": ""}
        else:
            if kind == "directory":
                detected_entry = entry or self.detect_entry(target)
                if entry and not os.path.isfile(entry):
                    return {"ok": False,
                            "error": "--entry 不存在: %s" % entry}
                scan = scanner.scan_dir(target, entry=detected_entry)
            else:
                detected_entry = target
                scan = scanner.scan_file(target)
            proj = project_info(scan, name=name, onefile=True)
            nuitka_args = build_nuitka_args(scan, proj)
            diags = validate_args(nuitka_args, proj)
            report = scanner.get_report()

        risks = self._risks(scan, diags, language)
        entry_rel = _rel(detected_entry, root)
        if name:
            proj_name = name
        elif kind == "directory":
            proj_name = sanitize_name(
                os.path.basename(root.rstrip("\\/")) or "app")
        else:
            proj_name = proj.get("name") or sanitize_name(
                os.path.basename(root.rstrip("\\/")) or "app")
        suggestions = {
            "project": {
                "name": proj_name,
                "entry": entry_rel,
                "language": language,
            },
            "build": {"output": "dist"},
        }
        result = {
            "ok": True,
            "root": root,
            "path": target,
            "kind": kind,
            "project_type": self._project_type(target, kind),
            "language": language,
            "entry": detected_entry,
            "entry_rel": entry_rel,
            "name": proj_name,
            "scan": scan,
            "report": report,
            "plan": {"args": nuitka_args, "project": proj,
                     "diagnostics": diags},
            "risks": risks,
            "suggestions": suggestions,
        }
        if write:
            wr = self._write_suggestions(root, suggestions)
            result["write"] = wr
            if not wr.get("ok"):
                result["ok"] = False
                result["error"] = wr.get("error", "写入建议配置失败")
        return result

    def _write_suggestions(self, root, suggestions):
        path = os.path.join(root, "apelock.toml")
        sug = suggestions.get("project") or {}
        if os.path.isfile(path):
            try:
                data = config_v2.load_toml_file(path)
            except config_v2.ConfigError as e:
                return {"ok": False, "path": path, "error": str(e)}
            if not isinstance(data, dict) or "config_version" not in data:
                return {"ok": False, "path": path,
                        "error": "已存在旧版 apelock.toml，请先运行 "
                                 "apelock project migrate"}
            try:
                cfg = config_v2.load_config(path=path)
            except config_v2.ConfigError as e:
                return {"ok": False, "path": path, "error": str(e)}
            cfg.pop("_meta", None)
            changed = []
            for k in ("name", "entry", "language"):
                v = sug.get(k)
                if v and not (cfg.get("project") or {}).get(k):
                    cfg.setdefault("project", {})[k] = v
                    changed.append("project.%s" % k)
            if not changed:
                return {"ok": True, "path": path, "changed": [],
                        "written": False, "backup": ""}
            backup = path + ".bak"
            shutil.copy2(path, backup)
            text = config_v2.render_v2(
                cfg, header="ApeLock 项目配置（project scan --write 更新，"
                            "schema v2）")
            with open(path, "w", encoding="utf-8", newline="\n") as f:
                f.write(text)
            return {"ok": True, "path": path, "changed": changed,
                    "written": True, "backup": backup}
        cfg = config_v2.default_config()
        changed = []
        for k in ("name", "entry", "language"):
            if sug.get(k):
                cfg["project"][k] = sug[k]
                changed.append("project.%s" % k)
        text = config_v2.render_v2(
            cfg, header="ApeLock 项目配置（project scan --write 生成，"
                        "schema v2）")
        with open(path, "w", encoding="utf-8", newline="\n") as f:
            f.write(text)
        return {"ok": True, "path": path, "changed": changed,
                "written": True, "backup": ""}

    # ------------------------------------------------------------ config
    def load_config(self, path="", start="", cli=None, profile_name="",
                    global_path=None):
        return config_v2.load_config(
            path=path, start=start or self.root, cli=cli,
            profile_name=profile_name, global_path=global_path)

    def explain(self, path="", start="", cli=None, profile_name="",
                global_path=None):
        return config_v2.explain_config(
            path=path, start=start or self.root, cli=cli,
            profile_name=profile_name, global_path=global_path)

    def validate_config(self, cfg):
        return config_v2.validate(cfg)

    def migrate(self, path="", accept_hooks=False, dry_run=False):
        return config_v2.migrate_config(
            start=path or self.root, accept_hooks=accept_hooks,
            dry_run=dry_run)
