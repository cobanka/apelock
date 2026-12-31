# -*- coding: utf-8 -*-
"""P7（M6）IDE 插件构建：VS Code VSIX 与 PyCharm 插件包。

本模块不引入任何第三方构建工具：
  * VS Code：纯 Python 生成确定性 VSIX（zip + vsixmanifest），扩展本身零
    依赖、零构建（JS 运行时 + 生成的 TS 类型客户端）；
  * PyCharm：使用本机 JDK（`javac`/`java`）编译插件源码；核心协议/命令
    层不依赖 IntelliJ 平台，可在任意 JDK 编译与运行；完整插件（工具窗口
    与 Actions）需要 PyCharm 平台 jar（`APELOCK_PYCHARM_HOME`）编译打 jar。
工具链缺失时抛 `ToolchainMissing`（调用方记录 skipped-env，不冒充通过）；
真实编译错误抛 `BuildError`（必须失败）。
"""
import json
import os
import shutil
import subprocess
import zipfile

from apelock.ide import catalog

_ROOT = os.path.dirname(os.path.dirname(os.path.dirname(
    os.path.abspath(__file__))))
VSCODE_DIR = os.path.join(_ROOT, "ide", "vscode")
PYCHARM_DIR = os.path.join(_ROOT, "ide", "pycharm")
PYCHARM_JAVA = os.path.join(PYCHARM_DIR, "src", "main", "java")
PYCHARM_META = os.path.join(PYCHARM_DIR, "src", "main", "resources",
                            "META-INF", "plugin.xml")
_IDE_VERSION = catalog.IDE_PLUGIN_VERSION
_FIXED_DATE = (1980, 1, 1, 0, 0, 0)

_CORE_JAVA = (
    "com/apelock/ide/MiniJson.java",
    "com/apelock/ide/HostException.java",
    "com/apelock/ide/ApeLockHostClient.java",
    "com/apelock/ide/ApeLockCore.java",
    "com/apelock/ide/ApeLockCli.java",
    "com/apelock/ide/generated/RpcClient.java",
)


class ToolchainMissing(RuntimeError):
    """缺少 JDK/PyCharm 平台等外部工具链（跳过项，须记录原因）。"""

    def __init__(self, component, reason):
        RuntimeError.__init__(self, reason)
        self.component = component
        self.reason = reason


class BuildError(RuntimeError):
    """真实构建失败（编译错误/打包错误，必须失败）。"""


def _win_path(path):
    """兼容 MSYS 风格路径（/d/Dev/... → D:/Dev/...）。"""
    if not path:
        return path
    if os.name == "nt" and len(path) >= 3 and path[0] == "/" \
            and path[2] == "/" and path[1].isalpha():
        return path[1].upper() + ":" + path[2:]
    return path


def _exe(name):
    return name + (".exe" if os.name == "nt" else "")


def find_node():
    cand = _win_path(os.environ.get("APELOCK_NODE", ""))
    if cand and os.path.isfile(cand):
        return cand
    return shutil.which("node")


def find_pycharm_home():
    for key in ("APELOCK_PYCHARM_HOME", "PYCHARM_HOME"):
        home = _win_path(os.environ.get(key, ""))
        if home and os.path.isdir(os.path.join(home, "lib")):
            lib = os.path.join(home, "lib")
            if any(os.path.isfile(os.path.join(lib, name))
                   for name in ("app.jar", "util.jar")):
                return os.path.abspath(home)
    return None


def _jdk_bin_guess():
    out = []
    for key in ("APELOCK_JDK_HOME", "JAVA_HOME"):
        val = _win_path(os.environ.get(key, ""))
        if val:
            out.append(os.path.join(val, "bin"))
    for key in ("APELOCK_PYCHARM_HOME", "PYCHARM_HOME"):
        val = _win_path(os.environ.get(key, ""))
        if val:
            out.append(os.path.join(val, "jbr", "bin"))
    pyhome = find_pycharm_home()
    if pyhome:
        out.append(os.path.join(pyhome, "jbr", "bin"))
    return out


def find_javac():
    cand = _win_path(os.environ.get("APELOCK_JAVAC", ""))
    if cand and os.path.isfile(cand):
        return cand
    for folder in _jdk_bin_guess():
        p = os.path.join(folder, _exe("javac"))
        if os.path.isfile(p):
            return p
    return shutil.which("javac")


def find_java():
    cand = _win_path(os.environ.get("APELOCK_JAVA", ""))
    if cand and os.path.isfile(cand):
        return cand
    for folder in _jdk_bin_guess():
        p = os.path.join(folder, _exe("java"))
        if os.path.isfile(p):
            return p
    return shutil.which("java")


def find_toolchains():
    return {"node": find_node(), "javac": find_javac(),
            "java": find_java(), "pycharm_home": find_pycharm_home()}


def _write_zip(path, entries, compression=zipfile.ZIP_DEFLATED):
    """确定性 zip/jar：固定时间戳/权限/顺序（条目按 arcname 排序）。"""
    parent = os.path.dirname(path)
    if parent and not os.path.isdir(parent):
        os.makedirs(parent, exist_ok=True)
    tmp = path + ".tmp.%d" % os.getpid()
    with zipfile.ZipFile(tmp, "w", compression=compression) as zf:
        for arcname, data in sorted(entries, key=lambda item: item[0]):
            if isinstance(data, str):
                data = data.encode("utf-8")
            zi = zipfile.ZipInfo(arcname, date_time=_FIXED_DATE)
            zi.compress_type = compression
            zi.create_system = 0
            zi.external_attr = 0
            zf.writestr(zi, data)
    os.replace(tmp, path)
    return path


def _read_bytes(path):
    with open(path, "rb") as f:
        data = f.read()
    return data.replace(b"\r\n", b"\n") if path.endswith((".js", ".ts", ".json", ".md")) else data


# ------------------------------------------------------------ VS Code
def _vsix_manifest(version, engine="^1.85.0"):
    return (
        '<?xml version="1.0" encoding="utf-8"?>\n'
        '<PackageManifest Version="2.0.0" '
        'xmlns="http://schemas.microsoft.com/developer/vsx-schema/2011" '
        'xmlns:d="http://schemas.microsoft.com/developer/vsx-schema-design/'
        '2011">\n'
        '  <Metadata>\n'
        '    <Identity Language="en-US" Id="apelock-vscode" '
        'Version="%s" Publisher="apelock" />\n'
        '    <DisplayName>ApeLock</DisplayName>\n'
        '    <Description xml:space="preserve">ApeLock V2.0 IDE entry '
        '(Service Host client)</Description>\n'
        '    <Tags></Tags>\n'
        '    <Categories>Other</Categories>\n'
        '    <GalleryFlags>Public</GalleryFlags>\n'
        '    <Properties>\n'
        '      <Property Id="Microsoft.VisualStudio.Code.Engine" '
        'Value="%s" />\n'
        '      <Property Id="Microsoft.VisualStudio.Code.'
        'ExtensionDependencies" Value="" />\n'
        '      <Property Id="Microsoft.VisualStudio.Code.ExtensionPack" '
        'Value="" />\n'
        '      <Property Id="Microsoft.VisualStudio.Code.ExtensionKind" '
        'Value="workspace" />\n'
        '    </Properties>\n'
        '  </Metadata>\n'
        '  <Installation>\n'
        '    <InstallationTarget Id="Microsoft.VisualStudio.Code"/>\n'
        '  </Installation>\n'
        '  <Dependencies/>\n'
        '  <Assets>\n'
        '    <Asset Type="Microsoft.VisualStudio.Services.Content.Details" '
        'Path="extension/README.md" Addressable="true" />\n'
        '    <Asset Type="Microsoft.VisualStudio.Services.PackageManifest" '
        'Path="extension/package.json" Addressable="true" />\n'
        '  </Assets>\n'
        '</PackageManifest>\n' % (version, engine))


_CONTENT_TYPES = (
    '<?xml version="1.0" encoding="utf-8"?>\n'
    '<Types xmlns="http://schemas.openxmlformats.org/package/2006/'
    'content-types">\n'
    '  <Default Extension=".json" ContentType="application/json"/>\n'
    '  <Default Extension=".js" '
    'ContentType="application/javascript"/>\n'
    '  <Default Extension=".md" ContentType="text/markdown"/>\n'
    '  <Default Extension=".ts" ContentType="text/plain"/>\n'
    '  <Default Extension=".vsixmanifest" ContentType="text/xml"/>\n'
    '</Types>\n')


def vscode_package_files(vscode_dir=None):
    root = vscode_dir or VSCODE_DIR
    files = ["package.json", "README.md", "src/extension.js", "src/rpc.js"]
    gen_dir = os.path.join(root, "src", "generated")
    if os.path.isdir(gen_dir):
        for name in sorted(os.listdir(gen_dir)):
            if name.endswith((".js", ".ts")):
                files.append("src/generated/" + name)
    return files


def build_vscode_vsix(out_dir, vscode_dir=None):
    root = vscode_dir or VSCODE_DIR
    pkg_path = os.path.join(root, "package.json")
    try:
        with open(pkg_path, encoding="utf-8") as f:
            pkg = json.load(f)
    except (OSError, ValueError) as e:
        raise BuildError("无法读取 VS Code package.json: %s" % e)
    version = pkg.get("version") or _IDE_VERSION
    engine = ((pkg.get("engines") or {}).get("vscode") or "^1.85.0")
    entries = [("[Content_Types].xml", _CONTENT_TYPES),
               ("extension.vsixmanifest", _vsix_manifest(version, engine))]
    for rel in vscode_package_files(root):
        path = os.path.join(root, rel.replace("/", os.sep))
        if not os.path.isfile(path):
            raise BuildError("VS Code 插件缺少文件: %s" % rel)
        entries.append(("extension/" + rel, _read_bytes(path)))
    out_path = os.path.join(os.path.abspath(out_dir), "apelock-vscode-%s.vsix" % version)
    _write_zip(out_path, entries)
    return out_path


# ------------------------------------------------------------ PyCharm
def pycharm_core_sources():
    return [os.path.join(PYCHARM_JAVA, rel.replace("/", os.sep))
            for rel in _CORE_JAVA]


def pycharm_all_sources():
    out = []
    for folder, dirs, names in os.walk(PYCHARM_JAVA):
        dirs[:] = sorted(d for d in dirs if d != "__pycache__")
        for name in sorted(names):
            if name.endswith(".java"):
                out.append(os.path.join(folder, name))
    return sorted(out)


def _run_javac(javac, out_dir, sources, classpath=None, label="javac"):
    if not javac or not os.path.isfile(javac):
        raise ToolchainMissing(label, "缺少 javac（设置 APELOCK_JAVAC / "
                                      "JAVA_HOME 或 APELOCK_PYCHARM_HOME）")
    for src in sources:
        if not os.path.isfile(src):
            raise BuildError("缺少 Java 源文件: %s" % src)
    os.makedirs(out_dir, exist_ok=True)
    cmd = [javac, "-encoding", "UTF-8", "-d", out_dir]
    if classpath:
        cmd.extend(["-cp", classpath])
    cmd.extend(sources)
    try:
        proc = subprocess.run(cmd, stdout=subprocess.PIPE,
                              stderr=subprocess.PIPE, timeout=180)
    except OSError as e:
        raise ToolchainMissing(label, "无法执行 javac: %s" % e)
    except subprocess.TimeoutExpired:
        raise BuildError("%s 编译超时" % label)
    if proc.returncode != 0:
        err = (proc.stderr or b"").decode("utf-8", "replace")[-1800:]
        raise BuildError("%s 编译失败（rc=%s）: %s"
                         % (label, proc.returncode, err))
    return out_dir


def compile_pycharm_core(out_dir, javac=None):
    javac = javac or find_javac()
    return _run_javac(javac, out_dir, pycharm_core_sources(),
                      label="pycharm-core")


def compile_pycharm_plugin(out_dir, javac=None, java=None,
                           pycharm_home=None):
    """编译完整 PyCharm 插件并打成 `<plugin>/lib/apelock-ide.jar` 外层 zip。"""
    javac = javac or find_javac()
    java = java or find_java()
    if not javac or not os.path.isfile(javac):
        raise ToolchainMissing("pycharm-plugin",
                               "缺少 javac（需要 JDK 17；设置 APELOCK_JAVAC "
                               "或 JAVA_HOME）")
    if not java or not os.path.isfile(java):
        raise ToolchainMissing("pycharm-plugin",
                               "缺少 java 运行时（JRE/JDK 17）")
    home = pycharm_home or find_pycharm_home()
    if not home or not os.path.isdir(os.path.join(home, "lib")):
        raise ToolchainMissing(
            "pycharm-plugin",
            "缺少 PyCharm 平台 jars（设置 APELOCK_PYCHARM_HOME 指向 PyCharm "
            "安装目录；仅跳过完整 UI 编译，核心协议仍可在 JDK 上验证）")
    out_dir = os.path.abspath(out_dir)
    classes = os.path.join(out_dir, "classes")
    cp = os.path.join(home, "lib", "*")
    _run_javac(javac, classes, pycharm_all_sources(), classpath=cp,
               label="pycharm-plugin")
    if not os.path.isfile(PYCHARM_META):
        raise BuildError("缺少 plugin.xml: %s" % PYCHARM_META)
    jar_entries = []
    for folder, dirs, names in os.walk(classes):
        dirs[:] = sorted(dirs)
        for name in sorted(names):
            path = os.path.join(folder, name)
            rel = os.path.relpath(path, classes).replace(os.sep, "/")
            jar_entries.append((rel, _read_bytes(path)))
    jar_entries.append(("META-INF/plugin.xml", _read_bytes(PYCHARM_META)))
    jar_path = os.path.join(out_dir, "apelock-ide.jar")
    _write_zip(jar_path, jar_entries)
    outer = [("ApeLock/lib/apelock-ide.jar", _read_bytes(jar_path))]
    out_path = os.path.join(out_dir,
                            "apelock-pycharm-%s.zip" % _IDE_VERSION)
    _write_zip(out_path, outer)
    return out_path


def build_plugins(out_dir, build_vscode=True, build_pycharm=True):
    """构建插件包；返回 `{artifacts, skipped}`（工具链缺失记录为跳过）。"""
    out_dir = os.path.abspath(out_dir)
    os.makedirs(out_dir, exist_ok=True)
    artifacts, skipped = [], []
    if build_vscode:
        artifacts.append(build_vscode_vsix(out_dir))
    if build_pycharm:
        try:
            artifacts.append(compile_pycharm_plugin(out_dir))
        except ToolchainMissing as e:
            skipped.append({"component": e.component, "reason": e.reason})
    return {"artifacts": artifacts, "skipped": skipped}


def prepare_pycharm_cli(work_dir, javac=None, java=None):
    """编译 PyCharm 插件核心（纯 JDK）并返回可执行 harness 描述。"""
    javac = javac or find_javac()
    java = java or find_java()
    if not javac or not os.path.isfile(javac):
        raise ToolchainMissing("pycharm-core", "缺少 javac（设置 APELOCK_JAVAC / "
                                               "JAVA_HOME 或 APELOCK_PYCHARM_HOME）")
    if not java or not os.path.isfile(java):
        raise ToolchainMissing("pycharm-core", "缺少 java 运行时")
    classes = os.path.join(os.path.abspath(work_dir), "classes")
    compile_pycharm_core(classes, javac)
    return {"java": java, "javac": javac, "classes": classes,
            "classpath": classes}


def pycharm_cli_command(prepared, args):
    return [prepared["java"], "-Dfile.encoding=UTF-8", "-cp",
            prepared["classes"], "com.apelock.ide.ApeLockCli"] + list(args)


__all__ = ["ToolchainMissing", "BuildError", "find_node", "find_javac",
           "find_java", "find_pycharm_home", "find_toolchains",
           "build_vscode_vsix", "compile_pycharm_core",
           "compile_pycharm_plugin", "build_plugins",
           "prepare_pycharm_cli", "pycharm_cli_command"]
