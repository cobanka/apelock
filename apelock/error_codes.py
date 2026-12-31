# -*- coding: utf-8 -*-
"""统一错误码体系（随 v1.11.91 发布）。"""
import enum


class ExitCode(enum.IntEnum):
    """标准化退出码（跨 apebox/apelock/C 统一口径）。"""
    OK = 0
    GENERIC = 1              # 通用错误
    USAGE = 2                # 参数/用法错误
    GATE_LICENSE = 3         # 许可证门禁（缺证/过期/绑错/吊销）
    GATE_INTEGRITY = 4       # 完整性校验失败（载荷/容器）
    GATE_DEBUGGER = 5        # 调试器检测
    GATE_ENVIRONMENT = 6     # 环境完整性（anti-hook）
    GATE_FINGERPRINT = 7     # 机器指纹不匹配
    GATE_TIME = 8            # 外部时间源/时钟回拨
    RUNTIME_REPLACED = 9     # 运行中许可证/产物被更换
    GATE_VM = 10             # 虚拟机/沙箱检测
    KEY_MISSING = 11         # 外部密钥缺失
    ASSET_DECRYPT = 12       # 资源解密失败
    DYN_DECRYPT = 13         # dyn 条目解密失败
    VM_ERROR = 14            # VM 执行错误
    # ---- 打包平台（M4 诊断码，2026-12）----
    PACK_SCAN = 40           # 依赖扫描/源码语法问题
    PACK_PLAN = 41           # 参数生成/规划失败（入口/图标/参数冲突）
    PACK_COMPILE = 42        # Nuitka 编译失败（工具链/网络/编译错误）
    PACK_VERIFY = 43         # 产物校验失败（冒烟/产物缺失）


# 反向映射：字符串原因 → 标准码
# 顺序即优先级：更具体的短语必须先于宽泛词（许可证包含“许可证与本机
# 不匹配”，因此“本机不匹配”先行匹配为指纹类）。
_GATE_PATTERNS = [
    # ---- 中文（默认）----
    ("本机不匹配", ExitCode.GATE_FINGERPRINT),
    ("机器指纹", ExitCode.GATE_FINGERPRINT),
    ("时钟回拨", ExitCode.GATE_TIME),
    ("外部时间源", ExitCode.GATE_TIME),
    ("授权有效期", ExitCode.GATE_TIME),
    ("调试器", ExitCode.GATE_DEBUGGER),
    ("虚拟机", ExitCode.GATE_VM),
    ("沙箱", ExitCode.GATE_VM),
    ("外部密钥", ExitCode.KEY_MISSING),
    ("环境完整性", ExitCode.GATE_ENVIRONMENT),
    ("完整性", ExitCode.GATE_INTEGRITY),
    ("资源", ExitCode.ASSET_DECRYPT),
    ("许可证", ExitCode.GATE_LICENSE),
    # ---- 英文（--msg-lang en；顺序=优先级，具体短语先于宽泛词）----
    ("not issued for this machine", ExitCode.GATE_FINGERPRINT),
    ("fingerprint mismatch", ExitCode.GATE_FINGERPRINT),
    ("rolled back", ExitCode.GATE_TIME),
    ("external time source", ExitCode.GATE_TIME),
    ("authorization period expired", ExitCode.GATE_TIME),
    ("hardware breakpoint", ExitCode.GATE_DEBUGGER),
    ("debugger", ExitCode.GATE_DEBUGGER),
    ("tracer", ExitCode.GATE_DEBUGGER),
    ("virtual machine", ExitCode.GATE_VM),
    ("sandbox", ExitCode.GATE_VM),
    ("external key", ExitCode.KEY_MISSING),
    ("dyn", ExitCode.DYN_DECRYPT),
    ("vm integrity", ExitCode.VM_ERROR),
    ("vm:", ExitCode.VM_ERROR),
    ("environment integrity", ExitCode.GATE_ENVIRONMENT),
    ("integrity", ExitCode.GATE_INTEGRITY),
    ("license", ExitCode.GATE_LICENSE),
]

# 匹配统一小写（中文不受影响）；模式同步降写
_GATE_PATTERNS_L = [(pat.lower(), code) for pat, code in _GATE_PATTERNS]


def classify_error(message: str) -> ExitCode:
    """从错误消息推断标准错误码（中英双语模式，大小写不敏感）。"""
    msg = (message or "").lower()
    for pattern, code in _GATE_PATTERNS_L:
        if pattern in msg:
            return code
    return ExitCode.GENERIC


def error_json(code: ExitCode, message: str) -> str:
    """标准化 JSON 错误输出（CI 可读）。"""
    import json
    return json.dumps({"ok": False, "code": int(code),
                       "code_name": code.name, "message": message},
                      ensure_ascii=False)
