# -*- coding: utf-8 -*-
"""P7（M6）：IDE 插件契约（命令 / 方法白名单 / Schema 单一真源）。

VS Code 与 PyCharm 插件共享同一份命令与白名单定义：
  * 客户端生成（TS/JS/Java）读取这里的 `PLUGIN_COMMANDS`、协议常量与
    `export_schemas()`；
  * 白名单复用桌面桥接（`apelock.desktop.bridge`）的同一集合：允许只读
    系统方法 + 业务域前缀，明确禁止 `host.shutdown` / `cli.run` /
    `session.handshake`（生命周期与进程通道只能由 CLI/桌面显式发起）；
  * 插件不能直接调用 Host 引擎/数据库：只构造 JSON-RPC 参数并发送到
    loopback `/rpc`，权限/审批/审计仍由 Host 服务端每次复核。
"""
from apelock.core_v2.models import PROTOCOL_VERSION
from apelock.core_v2.schemas import API_VERSION, SCHEMA_VERSION
from apelock.core_v2.schemas import export_schemas
from apelock.desktop.bridge import (
    ALLOWED_EXACT as _BRIDGE_EXACT,
    ALLOWED_PREFIXES as _BRIDGE_PREFIXES,
    FORBIDDEN_EXACT as _BRIDGE_FORBIDDEN)

IDE_PROTOCOL = "apelock-ide/1"
IDE_PLUGIN_VERSION = "2.0.0"
IDE_CHANNELS = ("vscode", "pycharm")
ROLES = ("viewer", "developer", "release_manager", "administrator")

# 与桌面桥接共用同一白名单来源（避免 IDE/桌面各自漂移；排序保证生成物
# 跨进程/跨平台确定性）。
ALLOWED_EXACT = tuple(sorted(_BRIDGE_EXACT))
ALLOWED_PREFIXES = tuple(sorted(_BRIDGE_PREFIXES))
FORBIDDEN_EXACT = tuple(sorted(_BRIDGE_FORBIDDEN))


def is_allowed_method(method):
    """IDE 插件是否允许调用该 Host 方法。"""
    if not isinstance(method, str) or not method:
        return False
    if method in FORBIDDEN_EXACT:
        return False
    if method in ALLOWED_EXACT:
        return True
    return any(method.startswith(prefix) for prefix in ALLOWED_PREFIXES)


def _cmd(cid, title, method, permission, risk, params=(), optional=(),
         description=""):
    return {
        "id": cid, "title": title, "method": method,
        "permission": permission, "risk": risk,
        "params": tuple(params), "optional": tuple(optional),
        "description": description,
    }


# IDE 轻量命令面（与 Host MethodSpec 的权限/风险对齐；不含 R3/R4 直通）。
# R3/R4 操作（deliver.create / license.issue）在插件中只触发 Host
# APPROVAL_REQUIRED，并通过 approval 提示引导到 CLI/MCP/桌面走审批闭环。
PLUGIN_COMMANDS = (
    _cmd("status", "连接/状态", "system.health", "service.read", "R0",
         description="Host 健康检查与会话状态"),
    _cmd("inspectProject", "检查项目", "project.inspect", "project.read",
         "R0", params=("path",), description="扫描并登记项目"),
    _cmd("preflightCheck", "项目预检", "preflight.check", "project.read",
         "R1", params=("project_path",),
         description="统一 Preflight（ValidationIssue 列表）"),
    _cmd("createWorkflow", "创建打包工作流", "workflow.create",
         "task.execute", "R1", params=("project_path",),
         optional=("run", "stages", "profile_id", "options"),
         description="创建 workflow（可带幂等键；run=true 时同步执行）"),
    _cmd("listTasks", "任务列表", "workflow.list", "project.read", "R0",
         optional=("limit", "status"), description="列出工作流/任务"),
    _cmd("getWorkflow", "任务详情", "workflow.get", "project.read", "R0",
         params=("workflow_id",), description="查询工作流（含任务/产物）"),
    _cmd("runWorkflow", "运行工作流", "workflow.run", "task.execute", "R2",
         params=("workflow_id",), description="执行已创建的工作流"),
    _cmd("cancelWorkflow", "取消任务", "workflow.cancel", "build.cancel",
         "R2", params=("workflow_id",), optional=("reason",),
         description="取消工作流（含运行中）"),
    _cmd("verifyArtifact", "校验产物", "artifact.verify", "asset.read",
         "R0", params=("artifact_id",),
         description="按 SHA-256 校验已登记产物"),
    _cmd("listEvents", "事件游标", "event.list", "service.read", "R0",
         optional=("after_cursor", "limit"), description="按游标读取事件"),
    _cmd("listApprovals", "审批列表", "approval.list", "service.read",
         "R0", optional=("status", "limit"),
         description="列出 R3/R4 审批单"),
    _cmd("listAudit", "审计记录", "audit.list", "audit.read", "R0",
         optional=("limit",), description="查询已脱敏审计记录"),
)

COMMAND_BY_ID = dict((c["id"], c) for c in PLUGIN_COMMANDS)
COMMAND_METHODS = tuple(c["method"] for c in PLUGIN_COMMANDS)


def schema_bundle():
    """导出 Core Schema（供生成器与测试校验 TS/Java 客户端）。"""
    return export_schemas()


def protocol_constants():
    return {
        "ide_protocol": IDE_PROTOCOL,
        "plugin_version": IDE_PLUGIN_VERSION,
        "api_version": API_VERSION,
        "protocol_version": PROTOCOL_VERSION,
        "schema_version": SCHEMA_VERSION,
    }


def validate_contract():
    """静态自检：命令方法必须在白名单内且权限/风险在合法集合。"""
    from apelock import capabilities as cap_mod
    errors = []
    seen = set()
    for spec in PLUGIN_COMMANDS:
        cid = spec["id"]
        if cid in seen:
            errors.append("命令 id 重复: %s" % cid)
        seen.add(cid)
        if not is_allowed_method(spec["method"]):
            errors.append("命令 %s 方法不在白名单: %s"
                          % (cid, spec["method"]))
        if spec["permission"] not in cap_mod.PERMISSIONS:
            errors.append("命令 %s 权限非法: %s"
                          % (cid, spec["permission"]))
        if spec["risk"] not in ("R0", "R1", "R2", "R3", "R4"):
            errors.append("命令 %s 风险等级非法: %s"
                          % (cid, spec["risk"]))
    for forbidden in ("host.shutdown", "cli.run", "session.handshake"):
        if is_allowed_method(forbidden):
            errors.append("白名单泄漏禁止方法: %s" % forbidden)
    return errors
