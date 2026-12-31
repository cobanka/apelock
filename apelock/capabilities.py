# -*- coding: utf-8 -*-
"""V2.0 静态能力清单与状态治理（P0 WP-0.2；未来 CapabilityRegistry 数据源）。

单一真源：`docs/CAPABILITIES.md` 的表格、`apelock doctor capabilities`
与 MCP `service_info.capability_registry` 均源自本模块；`tests/
test_p0_capabilities.py` 锁定字段、状态口径与文档同步。

状态口径（docs/ADR_V2_ARCHITECTURE.md D-A9）：
  * verified       已实现且有可复现测试证据；
  * implemented    已实现，但受灰度开关/外部 SDK/真机条件限制；
  * partial        部分实现（存在明确未完成边界）；
  * planned        规划中，尚未实现；
  * skipped-env    依赖环境缺失，本机跳过（不得计入已通过）。

字段（基线 CapabilityInfo 对齐 + P0 扩展）：
  id / name / available / enabled / platforms / required_license /
  required_permission / status + category / risk_level / provider_version /
  evidence / note / unavailable_reason。
  * available：当前主机可调用（平台匹配 + 可选依赖探测 + 非 planned）；
  * enabled：当前默认启用（灰度开关关闭或不可用时为 False）。

约束：能力查询不替代权限校验；每次执行仍由服务端重新复核（ADR-010）。
本模块只依赖标准库，Python 3.6+ 兼容。
"""
import os
import shutil
import sys

STATUS_VERIFIED = "verified"
STATUS_IMPLEMENTED = "implemented"
STATUS_PARTIAL = "partial"
STATUS_PLANNED = "planned"
STATUS_SKIPPED_ENV = "skipped-env"
STATUSES = (STATUS_VERIFIED, STATUS_IMPLEMENTED, STATUS_PARTIAL,
            STATUS_PLANNED, STATUS_SKIPPED_ENV)

DESKTOP_PLATFORMS = ("windows", "linux", "macos")
# 产品授权位：当前无分档，统一 none；字段保留给未来 LicenseService 解释。
LICENSE_NONE = "none"
LICENSES = (LICENSE_NONE,)

CATEGORIES = ("cli", "config", "project", "protect", "build", "license",
              "asset", "runtime", "deliver", "doctor", "mcp", "platform")

# 基线四角色（ADR D-A3）；R0–R4 为操作风险等级。
ROLES = ("viewer", "developer", "release_manager", "administrator")

PERMISSIONS = (
    "cli.invoke", "mcp.invoke", "ide.connect", "ui.access",
    "project.read", "project.write", "doctor.run", "audit.read",
    "protect.execute", "build.execute", "build.cancel",
    "asset.read", "asset.pack", "runtime.build", "task.execute",
    "delivery.create", "delivery.verify", "delivery.audit",
    "license.read", "license.issue", "license.revoke", "license.keygen",
    "service.read", "service.admin",
)

_VIEWER_PERMS = (
    "cli.invoke", "mcp.invoke", "ide.connect", "ui.access",
    "project.read", "doctor.run", "asset.read", "delivery.verify",
    "license.read", "service.read",
)
_DEVELOPER_PERMS = _VIEWER_PERMS + (
    "project.write", "protect.execute", "build.execute", "build.cancel",
    "asset.pack", "runtime.build", "task.execute",
)
_RELEASE_PERMS = _DEVELOPER_PERMS + (
    "delivery.create", "delivery.audit", "audit.read",
)
_ADMIN_PERMS = _RELEASE_PERMS + (
    "license.issue", "license.revoke", "license.keygen", "service.admin",
)

ROLE_PERMISSIONS = {
    "viewer": _VIEWER_PERMS,
    "developer": _DEVELOPER_PERMS,
    "release_manager": _RELEASE_PERMS,
    "administrator": _ADMIN_PERMS,
}

# 现有 Web 打包分发中心（SaaS）角色 → Service Host 基线角色（D-A3）。
# customer 仅保留在 SaaS 账号域，不作为 Host principal 角色。
LEGACY_ROLE_MAP = {
    "admin": "administrator",
    "tenant_admin": "administrator",
    "operator": "developer",
    "viewer": "viewer",
    "customer": None,
}

_TRUE_ENV = ("1", "true", "yes", "on")
_GRAY_ABX_V3_ENV = "APELOCK_ABX_V3"


def current_platform():
    """当前主机平台名（windows / linux / macos）。"""
    if os.name == "nt":
        return "windows"
    if sys.platform == "darwin":
        return "macos"
    return "linux"


def _module_available(name):
    try:
        import importlib.util
        return importlib.util.find_spec(name) is not None
    except Exception:                                   # noqa: BLE001
        return False


def _has_compiler():
    for name in ("cc", "gcc", "clang", "cl"):
        if shutil.which(name):
            return True
    return False


def _probe_ok(probe):
    """探测可选依赖；返回 (可用, 不可用原因)。probe=None 表示无依赖。"""
    if not probe:
        return True, ""
    if probe == "compiler":
        if _has_compiler():
            return True, ""
        return False, "未找到 C 编译器（cc/gcc/clang/cl）"
    if isinstance(probe, tuple) and probe and probe[0] == "module":
        mods = probe[1:]
        if any(_module_available(m) for m in mods):
            return True, ""
        return False, "缺少可选依赖：%s" % " / ".join(mods)
    return True, ""


def _abx_v3_enabled(env):
    return str(env.get(_GRAY_ABX_V3_ENV, "")).strip().lower() in _TRUE_ENV


def _provider_version():
    try:
        from apelock.packer import VERSION
        return VERSION
    except Exception:                                   # noqa: BLE001
        return ""


class CapabilityInfo(object):
    """单条能力（不可变用途；字段集合即契约）。"""

    __slots__ = ("id", "name", "category", "status", "platforms",
                 "required_license", "required_permission", "risk_level",
                 "provider_version", "available", "enabled", "evidence",
                 "note", "unavailable_reason")

    def __init__(self, spec, version="", available=False, enabled=False,
                 unavailable_reason=""):
        self.id = spec["id"]
        self.name = spec["name"]
        self.category = spec["category"]
        self.status = spec["status"]
        self.platforms = tuple(spec["platforms"])
        self.required_license = spec["required_license"]
        self.required_permission = spec["required_permission"]
        self.risk_level = spec["risk_level"]
        self.provider_version = version
        self.available = bool(available)
        self.enabled = bool(enabled)
        self.evidence = tuple(spec["evidence"])
        self.note = spec["note"]
        self.unavailable_reason = unavailable_reason

    def to_dict(self):
        return {
            "id": self.id,
            "name": self.name,
            "available": self.available,
            "enabled": self.enabled,
            "platforms": list(self.platforms),
            "required_license": self.required_license,
            "required_permission": self.required_permission,
            "status": self.status,
            "category": self.category,
            "risk_level": self.risk_level,
            "provider_version": self.provider_version,
            "evidence": list(self.evidence),
            "note": self.note,
            "unavailable_reason": self.unavailable_reason,
        }


def _c(cid, name, category, status, perm, risk, platforms=None, note="",
       evidence=(), probe=None, enabled_when=None):
    return {
        "id": cid, "name": name, "category": category, "status": status,
        "platforms": tuple(platforms or DESKTOP_PLATFORMS),
        "required_license": LICENSE_NONE, "required_permission": perm,
        "risk_level": risk, "note": note, "evidence": tuple(evidence),
        "probe": probe, "enabled_when": enabled_when,
    }


_DEFAULT = DESKTOP_PLATFORMS
_SPECS = (
    _c("cli.core-commands", "CLI v2 命令面（8 核心命令 + 42 兼容别名）", "cli",
       STATUS_VERIFIED, "cli.invoke", "R0",
       note="旧别名带弃用提示；APELOCK_NO_DEPRECATION=1 仅静默提示、不改映射",
       evidence=("apelock/cli_pkg/compat.py", "apelock/cli_pkg/parser_v2.py",
                 "docs/MIGRATION_GUIDE.md", "tests/test_s8_release_gate.py")),
    _c("config.v2", "apelock.toml schema v2（分层合并 / explain）", "config",
       STATUS_VERIFIED, "project.read", "R0",
       note="单一项目配置文件；[profiles.*] 为配置档，不等同 PackagingProfile",
       evidence=("apelock/config_v2.py", "docs/CONFIG_SCHEMA.md",
                 "tests/test_config_v2.py")),
    _c("config.migrate", "旧配置迁移为 v2（--dry-run / hooks 显式确认）",
       "config", STATUS_VERIFIED, "project.write", "R1",
       note="不静默执行旧 hooks/plugins；需 --accept-hooks 显式启用",
       evidence=("apelock/config_legacy.py",
                 "apelock/cli_pkg/_project_cmd.py",
                 "tests/test_config_v2.py")),
    _c("project.scan", "项目扫描与依赖/风险分析", "project",
       STATUS_VERIFIED, "project.read", "R1",
       evidence=("apelock/project_service.py", "apelock/depscan.py",
                 "tests/test_depscan.py")),
    _c("project.init", "项目初始化与 apelock.toml 模板", "project",
       STATUS_VERIFIED, "project.write", "R1",
       evidence=("apelock/project_service.py",
                 "apelock/cli_pkg/_project_cmd.py",
                 "tests/test_config_v2.py")),
    _c("protect.python", "Python 保护（L1 读取保护 / L2 源码级 / L3 进程加固 / L4 授权发版 / L5 高安全）",
       "protect", STATUS_VERIFIED, "protect.execute", "R2",
       evidence=("apelock/packer.py", "apelock/core.py",
                 "apelock/cli_pkg/_protect_cmd.py",
                 "tests/test_lock_levels.py")),
    _c("protect.harden", "外接加固后处理（ProGuard/R8/ConfuserEx/Dotfuscator）",
       "protect", STATUS_IMPLEMENTED, "protect.execute", "R2",
       note="工具由用户自备；缺失时报错或仅生成配置（--dry-run/--config-only）",
       evidence=("apelock/harden.py", "apelock/harden_keep.py",
                 "docs/USAGE.md")),
    _c("build.pipeline", "构建执行（native/cython/nuitka 与分阶段构建）",
       "build", STATUS_VERIFIED, "build.execute", "R2",
       evidence=("apelock/buildcmd.py", "apelock/native.py",
                 "apelock/nuitka_tool.py", "apelock/cython_tool.py",
                 "tests/test_buildscript.py")),
    _c("build.plan", "打包规划与预检（依赖/模块/诊断）", "build",
       STATUS_VERIFIED, "project.read", "R1",
       evidence=("apelock/packmap.py", "apelock/packdiag.py",
                 "apelock/cli_pkg/_packplan_cmd.py",
                 "tests/test_packplan_cli.py", "tests/test_packmap.py")),
    _c("build.remote-node", "远程构建节点（loopback HTTP Agent/任务下发/TaskEvent 回传）",
       "build", STATUS_VERIFIED, "build.execute", "R2",
       note="真实 loopback HTTP Agent：注册/心跳/测试连接/能力上报/平台标签匹配/"
            "产物回传 ArtifactRegistry；令牌仅允许 env:/file:/kms: 引用",
       evidence=("apelock/service_host/build_protocol.py",
                 "apelock/service_host/build_agent.py",
                 "apelock/service_host/build_nodes.py", "docs/SERVICE_HOST.md",
                 "tests/test_p2_host.py")),
    _c("license.issue", "许可证签发（LIC v4 默认，--lic-version 3 可回退）",
       "license", STATUS_VERIFIED, "license.issue", "R3",
       note="Java/C#/C 门禁仅做 LIC4 验签与 kid 一致性校验；"
            "签发属 R3，审批/二次确认已由 P2 权限中间件接入",
       evidence=("apelock/license.py", "docs/ABX_SPEC.md",
                 "tests/test_lic4_krl_vectors.py")),
    _c("license.verify", "许可证验签 / 离线激活 / 运行时门禁", "license",
       STATUS_VERIFIED, "license.read", "R0",
       evidence=("apelock/license.py", "apelock/license_offline.py",
                 "apelock/licgate.py", "tests/test_licgate.py")),
    _c("license.revoke", "许可证吊销与状态（KRL v1 + 信任环）", "license",
       STATUS_VERIFIED, "license.revoke", "R4",
       note="吊销为不可逆操作；批量撤销需管理员权限与二次确认"
            "（P2 权限中间件已接入）",
       evidence=("apelock/krl.py", "apelock/license_center.py",
                 "docs/KEY_MANAGEMENT.md", "tests/test_lic4_krl_vectors.py")),
    _c("license.keygen", "Ed25519 密钥生成与轮换演练", "license",
       STATUS_VERIFIED, "license.keygen", "R4",
       note="轮换与恢复演练见 scripts/key_rotation_drill.py",
       evidence=("scripts/key_rotation_drill.py", "docs/KEY_MANAGEMENT.md",
                 "tests/test_key_rotation_drill.py")),
    _c("asset.protocol", "APE-ASSET v1 逻辑协议与 Python 适配器", "asset",
       STATUS_VERIFIED, "asset.read", "R0",
       note="list/read/open/verify/manifest/close；物理容器仍为 "
            "APEASSET1/2/3",
       evidence=("apelock/asset_protocol.py", "docs/ASSET_PROTOCOL.md",
                 "tests/test_asset_protocol.py")),
    _c("asset.pack", "资源打包与容器 v1/v2/v3（分块/压缩/绑定/外部密钥）",
       "asset", STATUS_VERIFIED, "asset.pack", "R2",
       note="assets pack --target desktop/python/k230；k230 强制 APEASSET1",
       evidence=("apelock/assets.py", "apelock/cli_pkg/_assets_cmd.py",
                 "docs/ASSETS.md", "tests/test_assets_v2.py")),
    _c("asset.onnx-adapter", "ONNX Runtime 资源加载适配器（可选）", "asset",
       STATUS_IMPLEMENTED, "asset.read", "R0",
       note="SDK 缺失时抛 ImportError/跳过；优先内存字节，回退受限临时文件",
       evidence=("apelock/asset_adapters.py", "tests/test_asset_protocol.py"),
       probe=("module", "onnxruntime")),
    _c("asset.rknn-adapter", "RKNN 资源加载适配器（可选）", "asset",
       STATUS_IMPLEMENTED, "asset.read", "R0",
       note="只接受路径；0700 目录 + 0600 临时文件，加载后覆写删除",
       evidence=("apelock/asset_adapters.py", "tests/test_asset_protocol.py"),
       probe=("module", "rknnlite", "rknn")),
    _c("asset.c-loader", "C 轻量资源 Loader（APEASSET1）", "asset",
       STATUS_IMPLEMENTED, "asset.read", "R0",
       note="编译验证需 cc/gcc/clang/cl；不含 code_seed",
       evidence=("apelock/runtime_src/ape_asset_loader.c",
                 "apelock/runtime_src/ape_asset_loader.h",
                 "tests/test_asset_protocol.py"),
       probe="compiler"),
    _c("runtime.desktop", "桌面运行时构建/自检（C 运行时与 Rust 运行时）",
       "runtime", STATUS_VERIFIED, "runtime.build", "R2",
       evidence=("apelock/rt.py", "apelock/rtpack.py", "apelock/rust_rt.py",
                 "apelock/cli_pkg/_core_routes.py",
                 "tests/test_v1161_rust_rt.py")),
    _c("runtime.mcu", "K230/MCU 资源适配器（mcu-v1：read/verify/path_unpack）",
       "runtime", STATUS_IMPLEMENTED, "asset.read", "R1",
       note="夹具与 Python 协议对拍通过；真机回归需 K230 设备"
            "（见 COMPATIBILITY §7）",
       evidence=("mcu/apelock_mcu.py", "tests/test_asset_protocol.py")),
    _c("deliver.package", "交付容器 ABX v1/v2 与清单签名/打包", "deliver",
       STATUS_VERIFIED, "delivery.create", "R3",
       note="交付生成属 R3；交付前校验与审计另见 deliver.verify",
       evidence=("apelock/deliver.py", "apelock/manifest.py",
                 "apelock/cli_pkg/_build_cmd.py",
                 "tests/test_v1130_delivery_matrix.py")),
    _c("deliver.verify", "交付清单与产物校验（SHA-256 / 签名状态）",
       "deliver", STATUS_VERIFIED, "delivery.verify", "R0",
       evidence=("apelock/deliver.py", "apelock/manifest.py",
                 "docs/BUILD_MANIFEST_INTEGRITY.md",
                 "tests/test_v1187_manifest_integrity.py")),
    _c("deliver.abx-v3", "ABX v3 交付容器（灰度）", "deliver",
       STATUS_IMPLEMENTED, "delivery.create", "R3",
       note="灰度开关 APELOCK_ABX_V3=1 启用，默认关闭；回滚与差分见 "
            "MIGRATION_GUIDE",
       evidence=("apelock/abx_v3.py", "docs/ABX_SPEC.md",
                 "tests/test_abx_v3_pack.py"),
       enabled_when=_abx_v3_enabled),
    _c("doctor.diagnostics", "环境诊断与修复建议（doctor / env）", "doctor",
       STATUS_VERIFIED, "doctor.run", "R0",
       evidence=("apelock/doctor.py", "apelock/cli_pkg/_small_cmds.py",
                 "docs/USAGE.md")),
    _c("mcp.server-tools", "MCP Server stdio 工具接口（旧 13 工具兼容 + "
       "13 业务意图工具，本地/代理/Host）", "mcp", STATUS_VERIFIED,
       "mcp.invoke", "R1",
       note="旧 13 工具保留兼容别名与本地/代理语义，自 V2.0 GA 起标注弃用期"
            "（V2.1 移除，不早于 2027-06-30）；业务意图工具经 Host",

       evidence=("apelock/mcp_server.py", "docs/MCP_SERVER.md",
                 "tests/test_mcp_protocol.py")),
    _c("platform.capability-catalog", "静态能力清单与状态治理"
       "（doctor capabilities / service_info）", "platform",
       STATUS_VERIFIED, "doctor.run", "R0",
       note="静态清单为单一真源；运行时 CapabilityRegistry 见 "
            "platform.capability-registry（capability.list）",
       evidence=("apelock/capabilities.py",
                 "apelock/cli_pkg/_capabilities_cmd.py",
                 "docs/CAPABILITIES.md", "tests/test_p0_capabilities.py")),
    _c("platform.service-host", "本地 Service Host（生命周期/服务注册/健康检查）",
       "platform", STATUS_VERIFIED, "service.read", "R0",
       note="M2（P2）已落地：ADR-002 本机 IPC 优先（Windows 命名管道 / "
            "Unix domain socket）+ loopback HTTP 127.0.0.1 备选 + Host token "
            "+ state 0600；start/status/stop 见 cli service",
       evidence=("apelock/service_host/host.py", "apelock/cli_pkg/_service_cmd.py", "tests/test_p2_host.py")),
    _c("platform.rpc", "JSON-RPC 2.0 本地 RPC 与会话/版本协商", "platform",
       STATUS_VERIFIED, "service.read", "R0",
       note="M2（P2）：RpcClient 默认 IPC 优先、失败降级 loopback HTTP"
            "（APELOCK_RPC_TRANSPORT）；session.handshake 协商 api/protocol "
            "版本并上报 transports，自动拉起与断线重连",
       evidence=("apelock/rpc_client.py", "apelock/core_v2/schemas.py",
                 "apelock/service_host/host.py", "tests/test_p2_host.py")),
    _c("platform.workflow", "WorkflowEngine 状态机与任务持久化（十阶段/旧三阶段）", "platform",
       STATUS_VERIFIED, "task.execute", "R2",
       note="M3（P3）：SQLite WAL 持久化、串行阶段、取消/重试/恢复与幂等键；skipped 阶段登记 data/issues/result",
       evidence=("apelock/service_host/workflow.py", "apelock/service_host/workflow_skip.py",
                 "apelock/service_host/pipeline_stages.py", "tests/test_p3_workflow.py")),
    _c("platform.rbac-audit", "统一权限中间件与审计（4 角色 / R0–R4 / 审批）",
       "platform", STATUS_VERIFIED, "service.admin", "R4",
       note="M2/M5：权限中间件 + R3/R4 审批（职责分离/二次确认）+ 审计脱敏；"
            "Capability 不替代服务端每次执行的权限复核",
       evidence=("apelock/service_host/rbac.py", "apelock/service_host/host.py", "tests/test_p2_host.py")),
    _c("platform.capability-registry", "运行时 CapabilityRegistry"
       "（服务端登记与复核）", "platform", STATUS_VERIFIED, "service.admin",
       "R0", note="M2/M4：RuntimeCapabilityRegistry 汇总静态清单与运行时"
                  "服务/适配器登记（capability.list）",
       evidence=("apelock/service_host/registry.py", "apelock/service_host/host.py",
                 "tests/test_p4_services.py")),
    _c("service.lifecycle", "Host 生命周期（start/status/stop 与健康检查）",
       "platform", STATUS_VERIFIED, "service.admin", "R2",
       note="cli service start|status|stop；stop 需 administrator；"
            "auto-start 由 RpcClient.ensure_host 拉起守护进程",
       evidence=("apelock/cli_pkg/_service_cmd.py",
                 "apelock/rpc_client.py", "tests/test_p2_host.py")),
    _c("service.rpc-sdk", "统一 RPC 客户端 SDK（握手/版本协商/重连/事件）",
       "platform", STATUS_VERIFIED, "service.read", "R0",
       note="Python SDK：RpcClient.call/health/events；显式 _meta 审批/幂等/追踪",
       evidence=("apelock/rpc_client.py", "apelock/service_host/host.py", "tests/test_p2_host.py")),
    _c("service.workflow", "十阶段打包工作流编排（PROJECT_SCAN→…→DELIVERY_AUDIT）",
       "platform", STATUS_VERIFIED, "task.execute", "R2",
       note="workflow.create/run/cancel/retry/resume/recover；旧三阶段仍注册兼容；"
            "产物登记与 workflow_manifest.json",
       evidence=("apelock/service_host/pipeline_stages.py",
                 "apelock/service_host/workflow.py",
                 "tests/test_p3_workflow.py")),
    _c("service.domain-services", "八大业务 Service（project/protect/build/"
       "license/asset/runtime/deliver/doctor）", "platform", STATUS_VERIFIED,
       "service.read", "R0",
       note="M4（P4）：统一 MethodSpec（权限/风险/Schema）；CLI 兼容通道经 "
            "Host cli.run；Adapter/Engine 登记与差分测试",
       evidence=("apelock/service_host/services.py", "apelock/service_host/registry.py",
                 "tests/test_p4_services.py")),
    _c("platform.packaging-center-desktop", "本地桌面 Packaging Center 工作区"
       "（向导 + 高级模式）", "platform", STATUS_VERIFIED, "ui.access", "R0",
       note="M5（P6）：本地进程 + loopback 随机端口/随机令牌的 Web 视图，经 "
            "DesktopBridge/RpcClient 统一走 Host（方法白名单、角色启动时固定、"
            "R3/R4 审批与审计由 Host 执行）；不引入 Electron/Node，不内嵌引擎；"
            "与现有 Web 打包分发中心共存不合并",
       evidence=("apelock/desktop/workspace.py",
                 "apelock/desktop/bridge.py",
                 "apelock/desktop/ui/index.html",
                 "apelock/desktop/ui/app.js",
                 "apelock/cli_pkg/_desktop_cmd.py",
                 "tests/test_p6_desktop.py")),
    _c("platform.ide-vscode", "VS Code 插件", "platform", STATUS_VERIFIED,
       "ide.connect", "R0",
       note="M6（P7）：薄客户端经统一 Host（不内嵌引擎/不访问数据库）；"
            "8 命令/任务 TreeView/状态栏/日志/断连与协议不兼容提示；"
            "确定性 VSIX 构建",
       evidence=("apelock/ide/catalog.py", "apelock/ide/codegen.py",
                 "apelock/ide/build.py", "ide/vscode/package.json",
                 "ide/vscode/src/extension.js", "ide/vscode/src/rpc.js",
                 "tests/test_p7_ide.py")),
    _c("platform.ide-pycharm", "PyCharm 插件", "platform", STATUS_VERIFIED,
       "ide.connect", "R0",
       note="M6（P7）：共享 catalog/生成 Java 协议客户端；纯 JDK 核心 + "
            "PyCharm 平台 UI（缺平台 jars 记 skipped-env）；"
            "8 Action/工具窗口/状态栏/日志/审批提示",
       evidence=("apelock/ide/catalog.py", "apelock/ide/codegen.py",
                 "apelock/ide/build.py",
                 "ide/pycharm/src/main/java/com/apelock/ide/ApeLockCore.java",
                 "ide/pycharm/src/main/java/com/apelock/ide/ApeLockCli.java",
                 "ide/pycharm/src/main/resources/META-INF/plugin.xml",
                 "tests/test_p7_ide.py")),
    _c("platform.mcp-host", "MCP 接入 Service Host（业务意图工具 / "
       "Resources / Prompts / 审批）", "platform", STATUS_VERIFIED,
       "mcp.invoke", "R1",
       note="M7（P5）：12 个业务意图工具 + 5 Resources + 3 Prompts 经 Host；"
            "旧 13 工具保留兼容别名；远程模式仍需独立安全评审",
       evidence=("apelock/mcp_host_tools.py", "apelock/mcp_server.py",
                 "tests/test_p5_mcp_host.py")),
)


def catalog(env=None, platform=None, include_planned=True, version=None):
    """返回 CapabilityInfo 列表（按登记顺序；available/enabled 运行时计算）。"""
    env = os.environ if env is None else env
    platform = current_platform() if platform is None else platform
    version = _provider_version() if version is None else version
    out = []
    for spec in _SPECS:
        status = spec["status"]
        if status == STATUS_PLANNED:
            if include_planned:
                out.append(CapabilityInfo(
                    spec, version, False, False, "规划中（未实现）"))
            continue
        if platform not in spec["platforms"]:
            out.append(CapabilityInfo(
                spec, version, False, False,
                "当前平台（%s）不在支持列表" % platform))
            continue
        ok, reason = _probe_ok(spec["probe"])
        if not ok:
            out.append(CapabilityInfo(spec, version, False, False, reason))
            continue
        enabled = True
        if spec["enabled_when"] is not None:
            enabled = bool(spec["enabled_when"](env))
        out.append(CapabilityInfo(spec, version, True, enabled, ""))
    return out


def get(capability_id, env=None, platform=None):
    """按 id 查单条能力；未知 id 返回 None。"""
    for item in catalog(env=env, platform=platform):
        if item.id == capability_id:
            return item
    return None


def summary(caps):
    """按状态计数 + total/available/enabled 汇总。"""
    counts = dict((s, 0) for s in STATUSES)
    for cap in caps:
        counts[cap.status] = counts.get(cap.status, 0) + 1
    counts["total"] = len(caps)
    counts["available"] = sum(1 for c in caps if c.available)
    counts["enabled"] = sum(1 for c in caps if c.enabled)
    return counts


def service_info(version=None, env=None):
    """机器可读输出（doctor --json / MCP service_info / 未来 Host 共用）。"""
    caps = catalog(env=env, version=version)
    return {
        "service": "apelock",
        "version": version or _provider_version(),
        "registry_schema": 1,
        "statuses": list(STATUSES),
        "roles": list(ROLES),
        "summary": summary(caps),
        "capabilities": [c.to_dict() for c in caps],
    }


def format_report(show_all=False, env=None):
    """doctor capabilities 文本输出：已实现与规划中分区展示。"""
    caps = catalog(env=env)
    counts = summary(caps)
    lines = [
        "ApeLock 能力清单（v%s）" % (caps[0].provider_version
                                       if caps else ""),
        "汇总: verified=%d implemented=%d partial=%d planned=%d "
        "skipped-env=%d（total=%d，available=%d，enabled=%d）" % (
            counts[STATUS_VERIFIED], counts[STATUS_IMPLEMENTED],
            counts[STATUS_PARTIAL], counts[STATUS_PLANNED],
            counts[STATUS_SKIPPED_ENV], counts["total"],
            counts["available"], counts["enabled"]),
        "",
        "已实现（verified / implemented / partial）",
    ]
    for cap in caps:
        if cap.status == STATUS_PLANNED:
            continue
        tail = ""
        if not cap.available:
            tail = "  [不可用: %s]" % cap.unavailable_reason
        elif not cap.enabled:
            tail = "  [未启用]"
        lines.append("  [%s] %s — %s%s" % (cap.status, cap.id, cap.name,
                                            tail))
        if show_all:
            lines.append("      权限: %s / 风险: %s / 平台: %s" % (
                cap.required_permission, cap.risk_level,
                ",".join(cap.platforms)))
            if cap.note:
                lines.append("      说明: %s" % cap.note)
            if cap.evidence:
                lines.append("      证据: %s" % ", ".join(cap.evidence))
    lines.append("")
    lines.append("规划中（planned）")
    for cap in caps:
        if cap.status != STATUS_PLANNED:
            continue
        lines.append("  [planned] %s — %s" % (cap.id, cap.name))
        if show_all and cap.note:
            lines.append("      说明: %s" % cap.note)
    lines.append("")
    lines.append("详见 docs/CAPABILITIES.md；机器可读: "
                 "apelock doctor capabilities --json")
    return "\n".join(lines)
