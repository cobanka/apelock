# -*- coding: utf-8 -*-
"""--runtime-patch：运行期补丁点（v1.11.18 P2）。

构建期把补丁源码读入并内嵌进受保护载荷；载荷启动时（用户模块级代码
之前、dyn/字符串/属性解码器定义之后）执行一次：

    exec(compile(<patch>, '<apelock-patch>', 'exec'), globals())

补丁在载荷的全局命名空间里运行，因此可以：

* 包装/替换 dyn 运行时入口 ``_apDyn`` / ``_apDynA`` / ``_apUnlock``；
* 替换密钥派生/流加密/拒绝函数 ``_apDk`` / ``_apKs`` / ``_apRf``；
* 读写 ``_apGd`` / ``_apCtx`` / ``_apRt``（C 运行时模块）；
* 注入自己的插桩全局变量，供被保护代码读取。

诚实边界：
* 补丁是**构建期可信代码**，会被原样执行——不要接受不可信来源；
* 非 ``--dyn`` 产物没有 ``_apDyn`` 等符号，补丁应自行判断
  （``globals().get(...)``）；
* ``--rft-only`` / Java / C# / native 没有本加载器运行时，构建期直接拒绝；
* 不提供签名/加密保护补丁源码，它属于产物的一部分。
"""

from .transforms import rand_name


def build_runtime_patch_source(src: str, rng) -> str:
    """校验并生成把补丁注入载荷前缀的源码。"""
    if not src:
        return ""
    try:
        compile(src, "<runtime-patch>", "exec")
    except SyntaxError as e:
        raise ValueError("--runtime-patch 语法错误: %s" % e) from None
    name = rand_name(rng)
    return (
        "\n# ---- ApeLock runtime patch（--runtime-patch，构建期可信代码）----\n"
        "%s = %r\n"
        "exec(compile(%s, '<apelock-patch>', 'exec'), globals())\n"
        % (name, src, name))
