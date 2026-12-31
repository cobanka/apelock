# -*- coding: utf-8 -*-
"""ApeLock 原生启动器（v1.11.60，Nuitka-free 交付路线）。

设计目标
--------
把一条已锁定的 Python 加载器（``--rt c`` / ``--rt py``）嵌入一个普通
C 程序，链接当前 CPython 的 ``pythonXY``，生成原生 EXE。运行端：

1. 计算 EXE 所在目录；
2. 依次尝试 ``APELOCK_PYTHON_HOME``、``<exe_dir>/python``、
   ``<exe_dir>``、构建期内嵌 home，设置 ``PYTHONHOME``；
3. 把 EXE 目录加入 ``sys.path``（``apelock_runtime`` / 第三方依赖）；
4. 设置 ``__main__.__file__`` 为 ``<exe_dir>/<locked_name>``（许可证
   发现与 outer-key 相对路径依赖它）；
5. 执行内嵌加载器字节码，并刷新 stdout/stderr。

诚实边界
--------
- 这不是「Python → 机器码」编译器；用户逻辑仍是加密字节码，由
  ``--rt c`` 的 C 运行时解密执行。EXE 是原生的，门禁在 C 里。
- 默认不复制 CPython 运行时：目标机需要同 minor 版本 Python。需要
  免装 Python 时用 ``--bundle-python``（可用 ``--bundle-stdlib-only`` /
  ``--bundle-exclude`` 裁剪；不做依赖分析，排除的第三方包运行期会
  ``ImportError``）。
- 加载器源码以字节数组嵌入 EXE；它不是密码学机密（可被 dump），
  真正的密钥仍应在外部/票据/服务端。
- Windows（MSVC）已实测；Linux 使用 cc + libpython。macOS framework
  链接尚未验证，建议该平台继续用 nuitka/pyinstaller 路线。
"""

import fnmatch
import hashlib
import os
import shutil
import struct
import subprocess
import sys
import sysconfig
import tempfile

from .compat import run_proc

__all__ = ["build_launcher_exe", "generate_launcher_source",
           "generate_version_rc", "launcher_candidates"]


# ================================================================ C 模板

_C_TEMPLATE = r'''/* ApeLock native launcher（auto-generated, v1.11.60） */
#include <Python.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>

#ifdef _WIN32
#include <windows.h>
#else
#include <unistd.h>
#include <limits.h>
#endif

/* 已锁定加载器（UTF-8 源码，末尾带 NUL） */
static const unsigned char APELOCK_LOADER[] = {
__APELOCK_LOADER_BYTES__
};
static const size_t APELOCK_LOADER_LEN = sizeof(APELOCK_LOADER) - 1;
static const char APELOCK_LOCKED_NAME[] = "__APELOCK_LOCKED_NAME__";
static const char APELOCK_DEFAULT_HOME[] = "__APELOCK_DEFAULT_HOME__";
static const char APELOCK_PY_PROBE[] = "__APELOCK_PY_PROBE__";

static int ap_join(char *out, size_t cap, const char *dir, const char *name)
{
    int n = snprintf(out, cap, "%s%c%s", dir,
#ifdef _WIN32
                     '\\',
#else
                     '/',
#endif
                     name);
    return (n > 0 && (size_t)n < cap) ? 0 : -1;
}

#ifdef _WIN32
static int ap_exists(const char *p)
{
    wchar_t w[32768];
    int n = MultiByteToWideChar(CP_UTF8, 0, p, -1, w,
                                (int)(sizeof(w) / sizeof(w[0])));
    if (n <= 0) return 0;
    return GetFileAttributesW(w) != INVALID_FILE_ATTRIBUTES;
}
#else
static int ap_exists(const char *p)
{
    return access(p, F_OK) == 0;
}
#endif

#ifdef _WIN32
static FILE *ap_open_loader(const char *p)
{
    wchar_t w[32768];
    if (MultiByteToWideChar(CP_UTF8, 0, p, -1, w,
                            (int)(sizeof(w) / sizeof(w[0]))) <= 0) {
        return NULL;
    }
    return _wfopen(w, L"rb");
}
#else
static FILE *ap_open_loader(const char *p)
{
    return fopen(p, "rb");
}
#endif

/* v1.11.58：在解释器启动前校验磁盘上的加载器与 EXE 内嵌字节一致。
 * 归一化 CRLF（与 Python 端基线自哈希一致），但不依赖 Python——
 * 即使攻击者用被 hook 的解释器/PYTHONPATH 注入，也先在这里失败。
 * 返回 0=一致，-1=缺失/不一致。 */
static int ap_check_loader(const char *path)
{
    FILE *f = ap_open_loader(path);
    size_t i = 0;
    int ch;
    int pending_cr = 0;
    if (!f) return -1;
    while ((ch = fgetc(f)) != EOF) {
        if (pending_cr) {
            pending_cr = 0;
            if (ch == '\n') {
                if (i >= APELOCK_LOADER_LEN ||
                    APELOCK_LOADER[i] != (unsigned char)'\n') {
                    fclose(f);
                    return -1;
                }
                i++;
                continue;
            }
            if (i >= APELOCK_LOADER_LEN ||
                APELOCK_LOADER[i] != (unsigned char)'\r') {
                fclose(f);
                return -1;
            }
            i++;
        }
        if (ch == '\r') {
            pending_cr = 1;
            continue;
        }
        if (i >= APELOCK_LOADER_LEN ||
            APELOCK_LOADER[i] != (unsigned char)ch) {
            fclose(f);
            return -1;
        }
        i++;
    }
    if (pending_cr) {
        if (i >= APELOCK_LOADER_LEN ||
            APELOCK_LOADER[i] != (unsigned char)'\r') {
            fclose(f);
            return -1;
        }
        i++;
    }
    fclose(f);
    return (i == APELOCK_LOADER_LEN) ? 0 : -1;
}

static void ap_harden_env(void)
{
#ifdef _WIN32
    SetEnvironmentVariableW(L"PYTHONNOUSERSITE", L"1");
    SetEnvironmentVariableW(L"PYTHONDONTWRITEBYTECODE", L"1");
    SetEnvironmentVariableW(L"PYTHONPATH", NULL);
#else
    setenv("PYTHONNOUSERSITE", "1", 1);
    setenv("PYTHONDONTWRITEBYTECODE", "1", 1);
    unsetenv("PYTHONPATH");
#endif
}

static int ap_exe_dir(char *out, size_t cap)
{
#ifdef _WIN32
    wchar_t wbuf[32768];
    DWORD n = GetModuleFileNameW(NULL, wbuf,
                                 (DWORD)(sizeof(wbuf) / sizeof(wbuf[0])));
    if (n == 0 || n >= sizeof(wbuf) / sizeof(wbuf[0])) return -1;
    DWORD i = n;
    while (i > 0 && wbuf[i - 1] != L'\\' && wbuf[i - 1] != L'/') i--;
    if (i == 0) return -1;
    DWORD dlen = i - 1;
    int need = WideCharToMultiByte(CP_UTF8, 0, wbuf, (int)dlen, NULL, 0,
                                   NULL, NULL);
    if (need <= 0 || (size_t)need >= cap) return -1;
    WideCharToMultiByte(CP_UTF8, 0, wbuf, (int)dlen, out, need, NULL, NULL);
    out[need] = '\0';
    return 0;
#else
    ssize_t n = readlink("/proc/self/exe", out, cap - 1);
    if (n <= 0) return -1;
    out[n] = '\0';
    char *slash = strrchr(out, '/');
    if (!slash) return -1;
    *slash = '\0';
    return 0;
#endif
}

static int ap_pick_home(const char *exe_dir, char *out, size_t cap)
{
    char cand[32768];
    char probe[32768];
    const char *env = getenv("APELOCK_PYTHON_HOME");
    if (env && env[0]) {
        /* 只接受结构完整的 Python home（含 ABI 探针文件），避免把
         * 任意目录/半成品目录塞给解释器。 */
        if (ap_join(probe, sizeof(probe), env, APELOCK_PY_PROBE) == 0 &&
            ap_exists(probe)) {
            snprintf(out, cap, "%s", env);
            return 0;
        }
    }
    if (ap_join(cand, sizeof(cand), exe_dir, "python") == 0 &&
        ap_exists(cand)) {
        if (ap_join(probe, sizeof(probe), cand, APELOCK_PY_PROBE) == 0 &&
            ap_exists(probe)) {
            snprintf(out, cap, "%s", cand);
            return 0;
        }
    }
    if (ap_join(probe, sizeof(probe), exe_dir, APELOCK_PY_PROBE) == 0 &&
        ap_exists(probe)) {
        snprintf(out, cap, "%s", exe_dir);
        return 0;
    }
    if (APELOCK_DEFAULT_HOME[0] && ap_exists(APELOCK_DEFAULT_HOME)) {
        snprintf(out, cap, "%s", APELOCK_DEFAULT_HOME);
        return 0;
    }
    return -1;
}

static void ap_set_home(const char *home)
{
#ifdef _WIN32
    wchar_t wh[32768];
    if (MultiByteToWideChar(CP_UTF8, 0, home, -1, wh,
                            (int)(sizeof(wh) / sizeof(wh[0]))) > 0) {
        SetEnvironmentVariableW(L"PYTHONHOME", wh);
    }
#else
    setenv("PYTHONHOME", home, 1);
#endif
}

static int ap_push_path(const char *dir)
{
    PyObject *path = PySys_GetObject("path"); /* borrowed */
    PyObject *obj = PyUnicode_DecodeFSDefault(dir);
    int rc = 0;
    if (!path || !obj || !PyList_Check(path)) {
        Py_XDECREF(obj);
        return -1;
    }
    if (PyList_Insert(path, 0, obj) != 0) rc = -1;
    Py_DECREF(obj);
    return rc;
}

int main(int argc, char **argv)
{
    char exe_dir[32768];
    char home[32768];
    char locked[32768];
    int rc = 0;

    if (ap_exe_dir(exe_dir, sizeof(exe_dir)) != 0) {
        fprintf(stderr, "ApeLock launcher: cannot locate EXE directory\n");
        return 1;
    }
    if (ap_join(locked, sizeof(locked), exe_dir, APELOCK_LOCKED_NAME) != 0) {
        fprintf(stderr, "ApeLock launcher: path too long\n");
        return 1;
    }
    /* 原生完整性门禁：先于解释器启动，避免 Python 层被 hook 后绕过。 */
    if (ap_check_loader(locked) != 0) {
        fprintf(stderr,
                "ApeLock launcher: loader file missing or modified\n");
        return 9;
    }
    ap_harden_env();
    if (ap_pick_home(exe_dir, home, sizeof(home)) == 0) {
        ap_set_home(home);
    }

    PyConfig config;
    PyConfig_InitPythonConfig(&config);
    config.parse_argv = 0;
    PyStatus st = PyConfig_SetBytesArgv(&config, argc, argv);
    if (PyStatus_Exception(st)) {
        PyConfig_Clear(&config);
        return 1;
    }
    st = Py_InitializeFromConfig(&config);
    PyConfig_Clear(&config);
    if (PyStatus_Exception(st)) {
        return 1;
    }

    ap_push_path(exe_dir);

    PyObject *main_mod = PyImport_AddModule("__main__");
    PyObject *globals = PyModule_GetDict(main_mod);
    PyObject *file_obj = PyUnicode_DecodeFSDefault(locked);
    if (globals && file_obj) {
        PyDict_SetItemString(globals, "__file__", file_obj);
    }
    Py_XDECREF(file_obj);

    PyObject *res = PyRun_StringFlags((const char *)APELOCK_LOADER,
                                      Py_file_input, globals, globals, NULL);
    if (res == NULL) {
        PyErr_Print();
        rc = 1;
    } else {
        Py_DECREF(res);
    }
    PyRun_SimpleString("import sys\n"
                       "for _s in (sys.stdout, sys.stderr):\n"
                       "    try: _s.flush()\n"
                       "    except Exception: pass\n");
    /* 不调用 Py_Finalize：嵌入式解释器在进程退出时由 OS 回收，
     * 避免部分 standalone DLL 在 finalize 阶段崩溃。 */
    return rc;
}
'''


# ================================================================ 版本资源

def _numeric_version(text: str) -> tuple:
    """``1.11.60`` → ``(1, 11, 60, 0)``；非数字段按 0，钳制到 0..65535。"""
    parts = []
    for chunk in (text or "").split("."):
        digits = ""
        for ch in chunk:
            if not ch.isdigit():
                break
            digits += ch
        parts.append(int(digits) if digits else 0)
    parts = (parts + [0, 0, 0, 0])[:4]
    return tuple(max(0, min(65535, p)) for p in parts)


def _rc_escape(text: str) -> str:
    """把元数据写成 RC 字符串字面量内容（去引号/控制字符，反斜杠转斜杠）。

    RC 字符串不允许未转义的双引号；元数据只用于展示，替换成单引号即可。
    """
    out = []
    for ch in str(text or ""):
        if ch == '"':
            out.append("'")
        elif ch == "\\":
            out.append("/")
        elif ord(ch) < 0x20:
            out.append(" ")
        else:
            out.append(ch)
    return "".join(out)


def generate_version_rc(exe_name: str, metadata=None) -> str:
    """生成 Windows VERSIONINFO 资源脚本（EXE 属性 → 详细信息）。

    不使用 ``#include``：``VERSIONINFO`` 常量以数值书写，因此可以脱离
    vcvars 直接调用 ``rc.exe``。调用方需以 UTF-16LE + BOM 写入，才能保留
    中文等非 ASCII 名称。
    """
    meta = dict(metadata or {})
    stem = os.path.splitext(os.path.basename(exe_name))[0]
    try:
        from .packer import VERSION
    except Exception:                       # noqa: BLE001
        VERSION = "1.0.0"
    version = str(meta.get("version") or VERSION)
    nums = _numeric_version(version)
    version_text = ".".join(str(n) for n in nums[:3])
    product = _rc_escape(meta.get("product") or stem)
    company = _rc_escape(meta.get("company") or "ApeLock")
    desc = _rc_escape(meta.get("description") or stem)
    internal = _rc_escape(meta.get("internal_name") or stem)
    original = _rc_escape(os.path.basename(exe_name))
    copyright_text = _rc_escape(meta.get("copyright") or "")
    lines = [
        "1 VERSIONINFO",
        "FILEVERSION %d,%d,%d,%d" % nums,
        "PRODUCTVERSION %d,%d,%d,%d" % nums,
        "FILEFLAGSMASK 0x3fL",
        "FILEFLAGS 0x0L",
        "FILEOS 0x40004L",            # VOS_NT_WINDOWS32
        "FILETYPE 0x1L",              # VFT_APP
        "FILESUBTYPE 0x0L",
        "BEGIN",
        '    BLOCK "StringFileInfo"',
        "    BEGIN",
        '        BLOCK "040904b0"',
        "        BEGIN",
        '            VALUE "CompanyName", "%s"' % company,
        '            VALUE "FileDescription", "%s"' % desc,
        '            VALUE "FileVersion", "%s"' % version_text,
        '            VALUE "InternalName", "%s"' % internal,
        '            VALUE "OriginalFilename", "%s"' % original,
        '            VALUE "ProductName", "%s"' % product,
        '            VALUE "ProductVersion", "%s"' % version_text,
    ]
    if copyright_text:
        lines.append('            VALUE "LegalCopyright", "%s"'
                     % copyright_text)
    lines += [
        "        END",
        "    END",
        '    BLOCK "VarFileInfo"',
        "    BEGIN",
        '        VALUE "Translation", 0x409, 1200',
        "    END",
        "END",
        "",
    ]
    return "\r\n".join(lines)


def _find_rc_tool() -> str:
    """定位 Windows 资源编译器 ``rc.exe``（优先 PATH，再 Windows SDK）。"""
    direct = shutil.which("rc")
    if direct:
        return direct
    arch = "x64" if struct.calcsize("P") == 8 else "x86"
    roots = []
    sdk = os.environ.get("WindowsSdkDir", "")
    if sdk:
        roots.append(os.path.join(sdk, "bin"))
    for key in ("ProgramFiles(x86)", "ProgramFiles"):
        base = os.environ.get(key, "")
        if base:
            roots.append(os.path.join(base, "Windows Kits", "10", "bin"))
    for root in roots:
        if not os.path.isdir(root):
            continue
        try:
            versions = sorted(os.listdir(root), reverse=True)
        except OSError:
            continue
        for name in versions:
            cand = os.path.join(root, name, arch, "rc.exe")
            if os.path.isfile(cand):
                return cand
    return ""


def _c_string(data: str) -> str:
    """把 Python 字符串转成 C 字符串字面量内容（ASCII/八进制转义）。"""
    out = []
    for b in data.encode("utf-8"):
        if b == 0x5C:
            out.append("\\\\")
        elif b == 0x22:
            out.append('\\"')
        elif 0x20 <= b < 0x7F:
            out.append(chr(b))
        else:
            out.append("\\%03o" % b)
    return "".join(out)


def _c_array(data: bytes, per_line: int = 16) -> str:
    rows = []
    for i in range(0, len(data), per_line):
        chunk = data[i:i + per_line]
        rows.append("    " + ", ".join("0x%02x" % b for b in chunk) + ",")
    # 末尾补 NUL：PyRun_String 需要 C 字符串
    rows.append("    0x00")
    return "\n".join(rows)


def generate_launcher_source(loader_text: str, locked_name: str,
                             default_home: str = "") -> str:
    """生成 C 启动器源码。loader_text 为已锁定加载器的 UTF-8 文本。"""
    data = loader_text.encode("utf-8")
    src = _C_TEMPLATE
    src = src.replace("__APELOCK_LOADER_BYTES__", _c_array(data))
    src = src.replace("__APELOCK_LOCKED_NAME__", _c_string(locked_name))
    src = src.replace("__APELOCK_DEFAULT_HOME__", _c_string(default_home))
    if sys.platform == "win32":
        probe = "python%d%d.dll" % sys.version_info[:2]
    else:
        probe = "lib/libpython%d.%d.so" % sys.version_info[:2]
    src = src.replace("__APELOCK_PY_PROBE__", _c_string(probe))
    return src


# ================================================================ 编译器

def _vcvars_candidates() -> list:
    bits = struct.calcsize("P") * 8
    bat = "vcvars64.bat" if bits == 64 else "vcvars32.bat"
    roots = []
    env_root = os.environ.get("APELOCK_VS_ROOT", "")
    if env_root:
        roots.append(env_root)
    for key in ("ProgramFiles", "ProgramFiles(x86)"):
        base = os.environ.get(key, "")
        if not base:
            continue
        for year in ("2022", "2019", "2017"):
            roots.append(os.path.join(
                base, "Microsoft Visual Studio", year,
                "BuildTools" if year == "2022" else "Community"))
    roots.extend([
        r"C:\Program Files\Microsoft Visual Studio\2022\BuildTools",
        r"C:\Program Files (x86)\Microsoft Visual Studio\2022\BuildTools",
        r"C:\Program Files\Microsoft Visual Studio\2022\Community",
        r"C:\Program Files (x86)\Microsoft Visual Studio\2022\Community",
    ])
    out = []
    for root in roots:
        p = os.path.join(root, "VC", "Auxiliary", "Build", bat)
        if os.path.isfile(p):
            out.append(p)
    return out


def _find_msvc_vcvars() -> str:
    env = os.environ.get("APELOCK_VCVARS", "")
    if env and os.path.isfile(env):
        return env
    # vswhere 是最可靠的探测方式
    pf86 = os.environ.get("ProgramFiles(x86)", r"C:\Program Files (x86)")
    vswhere = os.path.join(pf86, "Microsoft Visual Studio", "Installer",
                           "vswhere.exe")
    if os.path.isfile(vswhere):
        r = run_proc([vswhere, "-latest", "-products", "*",
                      "-requires", "Microsoft.VisualStudio.Component.VC.Tools."
                      "x86.x64", "-property", "installationPath"])
        if r.returncode == 0:
            for line in (r.stdout or "").splitlines():
                line = line.strip()
                if not line:
                    continue
                cands = _vcvars_candidates()
                direct = os.path.join(line, "VC", "Auxiliary", "Build",
                                      "vcvars64.bat"
                                      if struct.calcsize("P") == 8
                                      else "vcvars32.bat")
                if os.path.isfile(direct):
                    return direct
                if cands:
                    return cands[0]
    cands = _vcvars_candidates()
    return cands[0] if cands else ""


def _python_include() -> str:
    return sysconfig.get_paths()["include"]


def _python_libdir() -> str:
    libdir = sysconfig.get_config_var("LIBDIR")
    if libdir and os.path.isdir(libdir):
        return libdir
    return os.path.join(sys.base_prefix, "libs")


def _win_shell_arg(value, label: str) -> str:
    """校验拼进 cmd.exe 命令串的路径参数。

    vcvars 路径含空格，必须走 shell 字符串（见 _compile_launcher 注释）；
    但路径里若出现引号、百分号、启用了延迟展开时的感叹号或控制字符，
    就会改变命令语义。这里 fail-closed 拒绝，避免“路径名即命令注入”。
    """
    text = str(value)
    for ch in ('"', "%", "!", "\r", "\n", "\t", "\x00"):
        if ch in text:
            raise RuntimeError(
                "启动器编译路径含 shell 危险字符（%s，字符 %r）：%s"
                % (label, ch, text))
    return text


def _compile_posix(c_path: str, exe_path: str) -> list:
    cc = (os.environ.get("CC") or shutil.which("cc")
          or shutil.which("gcc") or shutil.which("clang") or "")
    if not cc:
        raise RuntimeError("缺少 C 编译器（cc/gcc/clang）")
    inc = _python_include()
    libdir = sysconfig.get_config_var("LIBDIR") or ""
    ldlib = sysconfig.get_config_var("LDLIBRARY") or ""
    ver = "%d.%d" % sys.version_info[:2]
    flags = ["-O2", "-o", exe_path, c_path, "-I", inc]
    if libdir:
        flags += ["-L", libdir]
    if ldlib.startswith("lib") and ldlib.endswith(".so"):
        flags.append("-l" + ldlib[3:-3])
    else:
        flags.append("-lpython" + ver)
    flags += ["-ldl", "-lm", "-lpthread", "-lutil"]
    return [cc] + flags


def _compile_launcher(c_path: str, exe_path: str) -> dict:
    # v1.11.60：同目录若有 version.rc（build_launcher_exe 生成），先编译成
    # .res 再交给链接器。rc.exe 用绝对路径调用且脚本无 #include，因此不需要
    # 额外初始化 vcvars 环境；失败时降级为「无版本资源」，不阻断构建。
    rc_info = {"version_resource": False}
    res_path = ""
    rc_path = os.path.join(os.path.dirname(c_path), "version.rc")
    if sys.platform == "win32" and os.path.isfile(rc_path):
        rc = _find_rc_tool()
        res_path = os.path.join(os.path.dirname(c_path), "version.res")
        if rc:
            try:
                r = run_proc([rc, "/nologo", "/fo", res_path, rc_path])
            except OSError as e:
                rc_info["version_resource_error"] = str(e)
            else:
                if r.returncode == 0 and os.path.isfile(res_path):
                    rc_info["version_resource"] = True
                    rc_info["version_resource_tool"] = rc
                else:
                    rc_info["version_resource_error"] = (
                        (r.stderr or r.stdout or "").strip()[-500:]
                        or "rc.exe 返回 %d" % r.returncode)
        else:
            rc_info["version_resource_error"] = "未找到 rc.exe（跳过版本资源）"
    res_arg = ""
    if rc_info["version_resource"] and res_path:
        res_arg = ' "%s"' % _win_shell_arg(res_path, "res")

    if sys.platform == "win32":
        inc = _win_shell_arg(_python_include(), "include")
        libdir = _win_shell_arg(_python_libdir(), "libdir")
        lib = "python%d%d.lib" % sys.version_info[:2]
        bat = _find_msvc_vcvars()
        if bat:
            bat = _win_shell_arg(bat, "vcvars")
            c_path = _win_shell_arg(c_path, "source")
            exe_path = _win_shell_arg(exe_path, "output")
            inner = ('cl /nologo /O2 /GS /guard:cf /DYNAMICBASE /NXCOMPAT '
                     '/utf-8 /I"%s" "%s"%s /link /GUARD:CF /HIGHENTROPYVA '
                     '/DYNAMICBASE /NXCOMPAT /MANIFEST:EMBED '
                     '/MANIFESTUAC:"level=\'asInvoker\' uiAccess=\'false\'" '
                     '/LIBPATH:"%s" %s /OUT:"%s"'
                     % (inc, c_path, res_arg, libdir, lib, exe_path))
            # vcvars 路径通常含空格；用 shell 字符串 + call 才能让 cmd
            # 正确解析。用列表传给 cmd /c 时 list2cmdline 会把整串
            # 再包一层引号并转义，cmd 反而找不到脚本（实测）。
            cmdline = 'call "%s" >nul && %s' % (bat, inner)
            r = subprocess.run(cmdline, shell=True, stdout=subprocess.PIPE,
                               stderr=subprocess.PIPE, universal_newlines=True,
                               errors="replace", timeout=900)
            cmd = cmdline
        else:
            cl = shutil.which("cl")
            if not cl:
                raise RuntimeError(
                    "缺少 MSVC（cl/vcvars64.bat）。安装 VS Build Tools 或"
                    "设置 APELOCK_VCVARS 指向 vcvars64.bat")
            cmd = [cl, "/nologo", "/O2", "/GS", "/guard:cf", "/DYNAMICBASE",
                   "/NXCOMPAT", "/utf-8", "/I" + inc, c_path]
            if res_path and rc_info["version_resource"]:
                cmd.append(res_path)
            cmd += ["/link", "/GUARD:CF", "/HIGHENTROPYVA",
                    "/DYNAMICBASE", "/NXCOMPAT", "/MANIFEST:EMBED",
                    "/MANIFESTUAC:level='asInvoker' uiAccess='false'",
                    "/LIBPATH:" + libdir, lib, "/OUT:" + exe_path]
            r = run_proc(cmd, timeout=900)
    else:
        cmd = _compile_posix(c_path, exe_path)
        r = run_proc(cmd, timeout=900)
    if r.returncode != 0:
        tail = ((r.stderr or "") + (r.stdout or ""))[-3000:]
        raise RuntimeError("启动器编译失败（退出码 %d）：\n%s"
                           % (r.returncode, tail))
    if not os.path.isfile(exe_path):
        raise RuntimeError("编译器返回成功但未找到产物: %s" % exe_path)
    info = {"command": cmd}
    info.update(rc_info)
    return info


# ================================================================ 运行时复制

# 标准库里明确不需要随包分发的内容（按 basename 匹配）。
_PY_IGNORE_BASE = (
    "__pycache__", "*.pyc", "*.pyo", "test", "tests", "tkinter",
    "turtledemo", "idlelib", "ensurepip", "lib2to3", "pydoc_data")

# --bundle-stdlib-only 额外排除的第三方包目录。
_STDLIB_ONLY_EXCLUDES = ("site-packages", "dist-packages")


def _norm_rel(path: str) -> str:
    return path.replace("\\", "/").strip("/")


def _pattern_hits(name: str, rel: str, pattern: str) -> bool:
    """目录/文件名或相对 home 的路径命中；目录命中即排除整棵子树。"""
    pat = _norm_rel(pattern)
    if not pat:
        return False
    if fnmatch.fnmatch(name, pat) or fnmatch.fnmatch(rel, pat):
        return True
    # "Lib/site-packages/torch" 同时排除其后代，即使写成非通配前缀
    return rel == pat or rel.startswith(pat + "/")


def _make_ignore(home: str, patterns):
    """构造 shutil.copytree 的 ignore 回调（支持相对路径与目录前缀）。"""
    pats = tuple(_PY_IGNORE_BASE) + tuple(patterns)

    def _ignore(src_dir, names):
        rel_dir = _norm_rel(os.path.relpath(src_dir, home))
        ignored = set()
        for name in names:
            rel = name if rel_dir in ("", ".") else rel_dir + "/" + name
            for pat in pats:
                if _pattern_hits(name, rel, pat):
                    ignored.add(name)
                    break
        return ignored

    return _ignore


def _tree_stats(root: str):
    """返回 (文件数, 总字节)。只读元数据，不解压/打开文件。"""
    files = 0
    total = 0
    for base, _dirs, names in os.walk(root):
        for name in names:
            try:
                total += os.path.getsize(os.path.join(base, name))
                files += 1
            except OSError:
                pass
    return files, total


def _runtime_sanity(dest: str) -> list:
    """复制后最小可用性检查：缺了解释器 DLL / 标准库就明确失败。"""
    missing = []
    has_zip = any(
        name.lower().startswith("python") and name.lower().endswith(".zip")
        for name in (os.listdir(dest) if os.path.isdir(dest) else []))
    if sys.platform == "win32":
        dll = "python%d%d.dll" % sys.version_info[:2]
        if not os.path.isfile(os.path.join(dest, dll)):
            missing.append(dll)
        stdlib = os.path.join(dest, "Lib")
    else:
        stdlib = os.path.join(dest, "lib",
                              "python%d.%d" % sys.version_info[:2])
        libdir = os.path.join(dest, "lib")
        names = os.listdir(libdir) if os.path.isdir(libdir) else []
        if not any(name.startswith("libpython")
                   and (".so" in name or ".dylib" in name)
                   for name in names):
            missing.append("libpython*.so")
    # zip 标准库发行版没有可读的 Lib/os.py，用 zip 存在性代替文件检查
    if not has_zip:
        if not os.path.isfile(os.path.join(stdlib, "os.py")):
            missing.append("os.py")
        if not os.path.isdir(os.path.join(stdlib, "encodings")):
            missing.append("encodings/")
    return missing


def copy_python_runtime(home: str, dest: str, *, exclude=(),
                        stdlib_only: bool = False) -> dict:
    """复制一个可重定位的 CPython 运行时到 dest。

    Windows 布局: dest/pythonXY.dll, dest/Lib, dest/DLLs
    POSIX 布局  : dest/lib/pythonX.Y, dest/lib/libpythonX.Y.so*

    ``exclude`` 为相对 home 的路径或目录/文件名 glob（可重复）；
    ``stdlib_only`` 额外排除 ``site-packages``/``dist-packages``，
    把「整目录复制」压到标准库体量（第三方依赖需另行随包）。
    """
    home = os.path.abspath(home)
    dest = os.path.abspath(dest)
    os.makedirs(dest, exist_ok=True)
    patterns = []
    for pat in list(exclude or ()) + (
            list(_STDLIB_ONLY_EXCLUDES) if stdlib_only else []):
        if pat not in patterns:
            patterns.append(pat)
    ignore = _make_ignore(home, patterns)
    copied = 0
    if sys.platform == "win32":
        wanted = ("python%d%d.dll" % sys.version_info[:2], "python3.dll",
                  "vcruntime140.dll", "vcruntime140_1.dll",
                  "msvcp140.dll")
        for name in wanted:
            src = os.path.join(home, name)
            if os.path.isfile(src):
                shutil.copy2(src, os.path.join(dest, name))
                copied += 1
        # pythonXY.zip（若发行版使用 zip 标准库）
        for name in os.listdir(home):
            if name.lower().startswith("python") and name.lower().endswith(
                    ".zip"):
                shutil.copy2(os.path.join(home, name),
                             os.path.join(dest, name))
                copied += 1
        for sub in ("DLLs", "Lib"):
            src = os.path.join(home, sub)
            if os.path.isdir(src):
                shutil.copytree(src, os.path.join(dest, sub),
                                ignore=ignore, dirs_exist_ok=True)
                copied += 1
    else:
        ver = "python%d.%d" % sys.version_info[:2]
        src_lib = os.path.join(home, "lib", ver)
        if os.path.isdir(src_lib):
            shutil.copytree(src_lib, os.path.join(dest, "lib", ver),
                            ignore=ignore, dirs_exist_ok=True)
            copied += 1
        libdir = os.path.join(home, "lib")
        if os.path.isdir(libdir):
            for name in os.listdir(libdir):
                if name.startswith("libpython") and (
                        ".so" in name or ".dylib" in name):
                    shutil.copy2(os.path.join(libdir, name),
                                 os.path.join(dest, "lib", name))
                    copied += 1
    missing = _runtime_sanity(dest)
    if missing:
        raise RuntimeError(
            "复制后的 Python 运行时缺少关键文件：%s。请检查 "
            "--bundle-exclude / --bundle-stdlib-only 是否排除了必需项，"
            "或源 Python home (%s) 是否完整" % ("、".join(missing), home))
    files, total = _tree_stats(dest)
    return {"home": home, "dest": dest, "copied": copied,
            "files": files, "bytes": total,
            "exclude": patterns, "stdlib_only": bool(stdlib_only)}


# ================================================================ 入口

def launcher_candidates(exe_dir: str) -> list:
    """运行端 Python home 候选（与 C 端 ap_pick_home 保持一致）。"""
    out = []
    env = os.environ.get("APELOCK_PYTHON_HOME", "")
    if env:
        out.append(env)
    out.append(os.path.join(exe_dir, "python"))
    out.append(exe_dir)
    out.append(sys.base_prefix)
    return out


def build_launcher_exe(loader_text: str, out_dir: str, exe_name: str, *,
                       locked_name: str = "", python_home: str = "",
                       bundle_python: bool = False,
                       bundle_exclude=(),
                       bundle_stdlib_only: bool = False,
                       keep_source: bool = False,
                       version_info=None) -> dict:
    """生成并编译原生启动器。返回构建信息 dict。

    ``version_info`` 可覆盖 EXE 版本资源（product/company/description/
    version/copyright），默认由输出文件名与 ApeLock 版本推导。
    C 端使用 ``PyConfig`` API，要求 CPython 3.8+。
    """
    if sys.version_info < (3, 8):
        raise RuntimeError("launcher 需要 CPython 3.8+（PyConfig API）")
    out_dir = os.path.abspath(out_dir)
    os.makedirs(out_dir, exist_ok=True)
    if not locked_name:
        locked_name = os.path.splitext(exe_name)[0] + "_locked.py"
    default_home = "" if bundle_python else (python_home or sys.base_prefix)
    src = generate_launcher_source(loader_text, locked_name, default_home)
    tmp = tempfile.mkdtemp(prefix="apelock_launcher_")
    c_path = os.path.join(tmp, "launcher.c")
    exe_path = os.path.join(out_dir, exe_name)
    try:
        with open(c_path, "w", encoding="utf-8", newline="\n") as f:
            f.write(src)
        if sys.platform == "win32":
            # UTF-16LE + BOM：rc.exe 可保留中文产品名。
            with open(os.path.join(tmp, "version.rc"), "w",
                      encoding="utf-16", newline="\n") as f:
                f.write(generate_version_rc(exe_name, version_info))
        if keep_source:
            shutil.copy2(c_path, os.path.join(
                out_dir, os.path.splitext(exe_name)[0] + "_launcher.c"))
            rc_src = os.path.join(tmp, "version.rc")
            if os.path.isfile(rc_src):
                shutil.copy2(rc_src, os.path.join(
                    out_dir, os.path.splitext(exe_name)[0] + "_version.rc"))
        info = _compile_launcher(c_path, exe_path)
    finally:
        shutil.rmtree(tmp, ignore_errors=True)
    info.setdefault("version_resource", False)

    if bundle_python:
        dest = os.path.join(out_dir, "python")
        rt = copy_python_runtime(python_home or sys.base_prefix, dest,
                                 exclude=bundle_exclude,
                                 stdlib_only=bundle_stdlib_only)
        info["bundled_python"] = rt
        # Windows 在 main() 之前解析 EXE 的导入表：pythonXY.dll 必须在
        # EXE 同目录（或在系统搜索路径），<out>/python 不会被自动搜索。
        # 运行时主体仍在 <out>/python；这里只额外放加载期 DLL 的副本。
        if sys.platform == "win32":
            for name in ("python%d%d.dll" % sys.version_info[:2],
                         "python3.dll", "vcruntime140.dll",
                         "vcruntime140_1.dll", "msvcp140.dll"):
                src = os.path.join(dest, name)
                if os.path.isfile(src):
                    shutil.copy2(src, os.path.join(out_dir, name))

    h = hashlib.sha256()
    with open(exe_path, "rb") as f:
        for chunk in iter(lambda: f.read(65536), b""):
            h.update(chunk)
    sha = h.hexdigest()
    with open(exe_path + ".sha256", "w", encoding="utf-8") as f:
        f.write(sha + "\n")
    info.update({"exe": exe_path, "sha256": sha, "locked_name": locked_name,
                 "default_home": default_home,
                 "version_info": dict(version_info or {})})
    return info
