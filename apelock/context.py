# -*- coding: utf-8 -*-
"""v2 编排层 Context 契约（重构 S3.0 → P1 WP-1.2 补齐 9 个 Context）。

来源：docs/REFACTOR_TASK_BREAKDOWN.md §2 与 docs/ADR_V2_ARCHITECTURE.md：
8 个核心命令 + 编排层共用一套数据结构，命令数从 42 降到 8 不能只是表面统一。
本模块只承载**引用与结果**：

约束（测试锁定于 tests/test_context.py）：
1. 每个 Service 只接受一个 Context，不传十几个散参；
2. 每个 Service 提供「独立调用」（直接构造 Context）与「工作流调用」
   （由上层填充 Context）两种入口；
3. Context 只承载引用，私钥/明文密钥永不进入（keys/key_reference/crypto
   一律是 ``file:`` / ``env:`` / ``kms:`` 引用形式）；
4. 字段集合即契约：``__slots__`` 冻结，拼写错误立即暴露。

P1 补齐：RuntimeContext / UserContext / TaskContext（基线 8 Context +
TaskContext），并对齐已有 6 个 Context 的语义字段；字段映射表见
docs/CORE_MODELS.md。兼容 Python 3.6（普通类 + __slots__，无 dataclasses）。
"""


class ContextError(ValueError):
    """Context 构造/校验失败（例如把明文私钥塞进引用字段）。"""


def _require_ref(value):
    """许可/密钥字段只收 ``file:`` / ``env:`` / ``kms:`` 引用（§2 约束 3）。"""
    if not isinstance(value, str) or not value:
        return
    low = value.lower()
    if "-----begin" in low or "-----end" in low:
        raise ContextError(
            "Context 只承载引用：禁止把 PEM 私钥字面量放进密钥/引用字段"
            "（请用 file:/env:/kms: 引用）")
    if low.startswith(("file:", "env:", "kms:")):
        return
    # 64 位 hex 疑似裸密钥（Ed25519 私钥/种子），同样拒绝
    stripped = value.strip()
    if len(stripped) == 64:
        try:
            bytes.fromhex(stripped)
        except ValueError:
            return
        raise ContextError(
            "Context 只承载引用：64 位 hex 疑似裸密钥，请改用 file:/env:/"
            "kms: 引用")


class ProjectContext(object):
    """项目层：根目录、入口、生效配置与扫描结果。

    独立调用：``ProjectContext(root, name, entry, config=...)``
    工作流调用：``project scan`` 产出 modules/risks 后由上层填充。
    ``config`` 是 config_v2.load_config() 校验后的 dict（含 ``_meta``）。
    P1 对齐：project_id / config_path / python_version。
    """

    __slots__ = ("root", "name", "entry", "config", "modules", "risks",
                 "project_id", "config_path", "python_version")

    def __init__(self, root=None, name="", entry=None, config=None,
                 modules=None, risks=None, project_id=None, config_path="",
                 python_version=""):
        import os
        import sys
        from apelock.core_v2.models import new_id
        self.root = os.path.abspath(root) if root else os.getcwd()
        self.name = name or os.path.basename(self.root)
        self.entry = entry or ""
        self.config = config if config is not None else {}
        self.modules = list(modules) if modules else []
        self.risks = list(risks) if risks else []
        self.project_id = project_id or new_id("project")
        self.config_path = config_path or os.path.join(self.root,
                                                       "apelock.toml")
        self.python_version = python_version or "%d.%d" % sys.version_info[:2]

    def to_dict(self):
        return {
            "root": self.root, "name": self.name, "entry": self.entry,
            "modules": list(self.modules), "risks": list(self.risks),
            "project_id": self.project_id,
            "config_path": self.config_path,
            "python_version": self.python_version,
        }


class ProtectionContext(ProjectContext):
    """保护层：等级 / 配置档 / 保护计划 / 模块级策略（§2）。"""

    __slots__ = ("level", "profile", "plan", "policies")

    def __init__(self, level="L3", profile="", plan=None, policies=None,
                 **kw):
        ProjectContext.__init__(self, **kw)
        self.level = level
        self.profile = profile
        self.plan = plan if plan is not None else {}
        self.policies = policies if policies is not None else {}


class BuildContext(ProtectionContext):
    """构建层：目标平台 / 输出目录 / 阶段 / 产物清单 / 日志句柄。

    P1 对齐：build_id / target_platform / target_arch / build_mode /
    profile_id / runtime。
    """

    __slots__ = ("target", "output_dir", "stage", "artifacts", "logger",
                 "build_id", "target_platform", "target_arch", "build_mode",
                 "profile_id", "runtime")

    def __init__(self, target="", output_dir=None, stage="protect",
                 artifacts=None, logger=None, build_id=None,
                 target_platform="", target_arch="", build_mode="",
                 profile_id="", runtime="", **kw):
        import os
        ProtectionContext.__init__(self, **kw)
        self.target = target
        self.output_dir = os.path.abspath(output_dir) if output_dir else ""
        self.stage = stage
        self.artifacts = list(artifacts) if artifacts else []
        self.logger = logger
        self.build_id = build_id or ""
        self.target_platform = target_platform
        self.target_arch = target_arch
        self.build_mode = build_mode
        self.profile_id = profile_id
        self.runtime = runtime

    def add_artifact(self, path, kind=""):
        self.artifacts.append({"path": path, "kind": kind,
                               "stage": self.stage})


class LicenseContext(object):
    """许可层：产品 / 客户 / 密钥引用（禁止字面量）/ 许可证文件列表。

    ``keys`` 与 ``key_reference`` 的值必须是 ``file:`` / ``env:`` / ``kms:``
    引用；PEM 字面量与 64 位 hex 裸密钥在构造时即被拒绝（fail-closed）。
    """

    __slots__ = ("product", "customer", "keys", "license_files",
                 "product_id", "license_type", "machine_limit",
                 "expiry_policy", "feature_permissions", "key_reference")

    def __init__(self, product="", customer="", keys=None, license_files=None,
                 product_id="", license_type="", machine_limit=0,
                 expiry_policy="", feature_permissions=None,
                 key_reference=""):
        self.product = product or ""
        self.customer = customer or ""
        self.keys = dict(keys) if keys else {}
        for _k, _v in self.keys.items():
            _require_ref(_v)
        _require_ref(key_reference)
        self.key_reference = key_reference or ""
        self.license_files = list(license_files) if license_files else []
        self.product_id = product_id or ""
        self.license_type = license_type or ""
        self.machine_limit = int(machine_limit or 0)
        self.expiry_policy = expiry_policy or ""
        self.feature_permissions = list(feature_permissions or [])


class AssetContext(object):
    """资源层：容器清单与派生参数描述（不含明文密钥）。"""

    __slots__ = ("bundles", "crypto", "asset_set_id", "source_roots",
                 "include", "exclude", "encryption_profile", "binding_policy")

    def __init__(self, bundles=None, crypto=None, asset_set_id="",
                 source_roots=None, include=None, exclude=None,
                 encryption_profile="", binding_policy=""):
        self.bundles = list(bundles) if bundles else []
        self.crypto = dict(crypto) if crypto else {}
        _require_ref(self.crypto.get("outer_key", ""))
        _require_ref(self.crypto.get("code_seed", ""))
        self.asset_set_id = asset_set_id or ""
        self.source_roots = list(source_roots or [])
        self.include = list(include or [])
        self.exclude = list(exclude or [])
        self.encryption_profile = encryption_profile or ""
        self.binding_policy = binding_policy or ""


class RuntimeContext(object):
    """运行时层（P1 新增）：运行时构建/适配与能力描述。"""

    __slots__ = ("runtime_id", "runtime_type", "target_platform",
                 "target_arch", "abi", "version", "capabilities")

    def __init__(self, runtime_type="desktop", target_platform="desktop",
                 target_arch="", abi="", version="", capabilities=None,
                 runtime_id=""):
        from apelock.core_v2.models import new_id
        self.runtime_id = runtime_id or new_id("profile")
        self.runtime_type = runtime_type or "desktop"
        self.target_platform = target_platform or "desktop"
        self.target_arch = target_arch or ""
        self.abi = abi or ""
        self.version = version or ""
        self.capabilities = list(capabilities or [])

    def to_dict(self):
        return {
            "runtime_id": self.runtime_id, "runtime_type": self.runtime_type,
            "target_platform": self.target_platform,
            "target_arch": self.target_arch, "abi": self.abi,
            "version": self.version, "capabilities": list(self.capabilities),
        }


class DeliveryContext(BuildContext):
    """交付层：ABX 容器参数 / 交付清单 / 签名引用（§2）。

    P1 对齐：delivery_id / format / manifest_policy / signing_key_ref /
    output_path / verification_policy。
    """

    __slots__ = ("abx", "manifest", "signatures", "delivery_id", "format",
                 "manifest_policy", "signing_key_ref", "output_path",
                 "verification_policy")

    def __init__(self, abx=None, manifest=None, signatures=None,
                 delivery_id=None, format="", manifest_policy="",
                 signing_key_ref="", output_path="", verification_policy="",
                 **kw):
        from apelock.core_v2.models import new_id
        BuildContext.__init__(self, **kw)
        self.abx = dict(abx) if abx else {}
        self.manifest = dict(manifest) if manifest else {}
        self.signatures = list(signatures) if signatures else []
        self.delivery_id = delivery_id or new_id("delivery")
        self.format = format or ""
        _require_ref(signing_key_ref)
        self.signing_key_ref = signing_key_ref or ""
        self.manifest_policy = manifest_policy or ""
        self.output_path = output_path or ""
        self.verification_policy = verification_policy or ""


class UserContext(object):
    """用户/调用方层（P1 新增）：principal、角色、权限、会话与作用域。"""

    __slots__ = ("principal_id", "principal_type", "roles", "permissions",
                 "session_id", "scope")

    def __init__(self, principal_id="local", principal_type="cli",
                 roles=None, permissions=None, session_id="", scope=""):
        from apelock.core_v2.models import PRINCIPAL_TYPES, ROLES
        if not principal_id:
            raise ContextError("principal_id 不能为空")
        if principal_type not in PRINCIPAL_TYPES:
            raise ContextError("未知 principal_type: %r" % (principal_type,))
        roles = list(roles or ["viewer"])
        for role in roles:
            if role not in ROLES:
                raise ContextError("未知角色: %r" % (role,))
        self.principal_id = str(principal_id)
        self.principal_type = principal_type
        self.roles = roles
        self.permissions = list(permissions or [])
        self.session_id = session_id or ""
        self.scope = scope or ""

    def to_dict(self):
        return {
            "principal_id": self.principal_id,
            "principal_type": self.principal_type,
            "roles": list(self.roles),
            "permissions": list(self.permissions),
            "session_id": self.session_id, "scope": self.scope,
        }


class TaskContext(object):
    """任务层（P1 新增）：任务/工作流/阶段/重试序号/取消令牌引用/trace。"""

    __slots__ = ("task_id", "workflow_id", "stage", "attempt",
                 "cancel_token_ref", "trace_id")

    def __init__(self, task_id="", workflow_id="", stage="", attempt=1,
                 cancel_token_ref="", trace_id=""):
        if int(attempt) < 1:
            raise ContextError("attempt 必须 >= 1")
        _require_ref(cancel_token_ref)
        self.task_id = task_id
        self.workflow_id = workflow_id
        self.stage = stage
        self.attempt = int(attempt)
        self.cancel_token_ref = cancel_token_ref or ""
        self.trace_id = trace_id

    def to_dict(self):
        return {
            "task_id": self.task_id, "workflow_id": self.workflow_id,
            "stage": self.stage, "attempt": self.attempt,
            "cancel_token_ref": self.cancel_token_ref,
            "trace_id": self.trace_id,
        }


# 契约清单：8 个核心命令 → 责任 Context（REFACTOR_TASK_BREAKDOWN §2/§3 组 B）。
# P1 对齐：runtime 使用 RuntimeContext（不再借用 BuildContext）。
COMMAND_CONTEXTS = {
    "project": ProjectContext,
    "protect": ProtectionContext,
    "build": BuildContext,
    "license": LicenseContext,
    "asset": AssetContext,
    "runtime": RuntimeContext,
    "deliver": DeliveryContext,
    "doctor": ProjectContext,
}

CONTEXT_MODELS = ("ProjectContext", "ProtectionContext", "BuildContext",
                  "LicenseContext", "AssetContext", "RuntimeContext",
                  "DeliveryContext", "UserContext", "TaskContext")
