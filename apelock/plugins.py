# -*- coding: utf-8 -*-
"""ApeLock 猿锁 · AST Plugin 系统（v1.11.8，对标 PyArmor --plugin）。

在 ``apelock.json`` 中配置 Python 插件（模块路径或文件路径），构建时
自动加载并调用 ``transform(tree, ctx)`` 函数修改 AST：

    {
      "plugins": [
        {"path": "plugins/my_check.py"},
        {"path": "my_pkg.plugins.other", "options": {"level": 3}}
      ]
    }

插件模块需要导出 ``transform(tree: ast.Module, ctx: dict) -> ast.Module``
（可以原地修改后返回，也可以返回新 tree）。ctx 包含::

    ctx = {
        "src_name": ..., "lang": ...,
        "options": <插件自身的 options dict>,
    }

也兼容无 ``transform`` 的模块——此时把模块当函数体（``def transform``）
或 ``class MyPlugin`` 带静态方法均可，只要可调用（``plugin.transform(tree, ctx)``）。

失败（找不到文件/抛异常）会中止构建（fail-closed）。
"""

import ast
import os
import sys


def load_plugins(config: dict) -> list:
    """从 apelock.json 读 plugins 列表。返回 [{module, options, source}]。"""
    plugins = config.get("plugins") or []
    if isinstance(plugins, str):
        plugins = [plugins]
    result = []
    for spec in plugins:
        if isinstance(spec, str):
            spec = {"path": spec}
        if not isinstance(spec, dict) or not spec.get("path"):
            raise ValueError("plugins 条目格式：{path, options?}，当前：%r" % spec)
        result.append(spec)
    return result


def _load_module(path_or_module: str):
    """按路径或模块名加载 Python 插件模块。"""
    if path_or_module.endswith(".py"):
        # 文件路径模式
        abspath = os.path.abspath(path_or_module)
        if not os.path.isfile(abspath):
            raise FileNotFoundError("plugin 文件不存在: %s" % abspath)
        mod_name = "__apelock_plugin_" + os.path.splitext(
            os.path.basename(abspath))[0]
        import importlib.util
        spec = importlib.util.spec_from_file_location(mod_name, abspath)
        mod = importlib.util.module_from_spec(spec)
        if mod_name not in sys.modules:
            spec.loader.exec_module(mod)
            sys.modules[mod_name] = mod
        else:
            mod = sys.modules[mod_name]
        return mod
    else:
        # 包模块模式
        return importlib.import_module(path_or_module)


def run_ast_plugins(tree: ast.Module, config: dict, src_name: str,
                    lang: str = "python", trace=None) -> ast.Module:
    """执行 ast_pre 插件链。失败即中止构建。

    返回（可能被修改的）ast.Module。
    """
    plugins = load_plugins(config)
    for i, spec in enumerate(plugins):
        mod = _load_module(spec["path"])
        options = spec.get("options") or {}
        ctx = {
            "src_name": src_name,
            "lang": lang,
            "plugin_index": i,
            "options": options,
        }
        transform = getattr(mod, "transform", None)
        if not callable(transform):
            raise TypeError(
                "plugin %s 缺少可调用的 transform(tree, ctx)" % spec["path"])
        result = transform(tree, ctx)
        if result is not None:
            tree = result
        if trace is not None:
            trace.append("trace.plugin %s plugin[%d]=%s applied"
                         % (src_name, i, spec["path"]))
    return tree


def run_hook(hook, config, ctx, *args, **kwargs):
    """调用所有插件里名为 ``hook`` 的函数（v1.11.69）。

    对标 PyArmor 的插件生命周期挂载点：

        post_runtime(ctx, source, target, platform)   运行包生成之后
        post_key(ctx, keyfile, **keyinfo)             密钥/许可证签发之后

    与 AST 阶段的关键区别：**hook 是可选的**。插件只实现自己关心的阶段，
    没有同名属性就跳过——否则每个插件都得写一堆空函数。

    失败即抛出（fail-closed）：产物后处理出错却继续交付，等于给客户
    一个"看起来改过、其实没改"的包，比直接失败更难排查。

    返回被调用的插件路径列表（便于日志与断言）。
    """
    if not config:
        return []
    specs = config.get("plugins") or []
    if isinstance(specs, str):
        specs = [specs]
    called = []
    for i, spec in enumerate(specs):
        if isinstance(spec, str):
            spec = {"path": spec}
        path = spec.get("path", "")
        if not path:
            continue
        mod = _load_module(path)
        fn = getattr(mod, hook, None)
        if not callable(fn):
            continue
        hook_ctx = dict(ctx or {})
        hook_ctx.setdefault("plugin_index", i)
        hook_ctx.setdefault("options", spec.get("options") or {})
        hook_ctx["hook"] = hook
        fn(hook_ctx, *args, **kwargs)
        called.append(path)
    return called


def run_ast_post_plugins(tree: ast.Module, config: dict, src_name: str,
                         lang: str = "python", trace=None) -> ast.Module:
    """执行 ast_post 插件链（全部变换之后、compile 之前）。"""
    plugins = config.get("ast_post") or []
    if isinstance(plugins, str):
        plugins = [plugins]
    for i, spec in enumerate(plugins):
        path = spec if isinstance(spec, str) else spec.get("path", "")
        if not path:
            continue
        mod = _load_module(path)
        options = spec.get("options", {}) if isinstance(spec, dict) else {}
        ctx = {"src_name": src_name, "lang": lang,
               "plugin_index": i, "options": options}
        transform = getattr(mod, "transform", None)
        if not callable(transform):
            raise TypeError("ast_post plugin %s 缺少 transform" % path)
        result = transform(tree, ctx)
        if result is not None:
            tree = result
        if trace is not None:
            trace.append("trace.plugin_post %s plugin[%d]=%s applied"
                         % (src_name, i, path))
    return tree
