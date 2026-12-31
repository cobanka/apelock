# -*- coding: utf-8 -*-
"""P7（M6）IDE 插件支持：Schema 客户端生成、插件构建与校验。

模块：
  * `catalog`   命令/方法白名单/Schema 契约（单一真源）；
  * `codegen`   由 Core Schema 生成 TypeScript / JavaScript / Java 客户端；
  * `build`     VS Code VSIX 与 PyCharm 插件包构建（JDK/PyCharm 工具链探测）。

IDE 插件只是 Service Host 的客户端：不内嵌引擎、不直接读写 SQLite，
全部业务调用经 loopback HTTP JSON-RPC（权限/审批/审计由 Host 执行）。
"""
