# -*- coding: utf-8 -*-
"""--obf-mode arith：AST 级整数常量算术混淆（对标 PyArmor obf-mode arith 的
“常量不再以明文出现在字节码里”这一层能力）。

做法：
    LOAD_CONST 100  ->  _D(<index>)     # marshal 里只有编码表 + 索引

编码表每一项是 ``(a, b, op)``，运行时用一条算术式还原：

    op=0:  a ^ b
    op=1:  a + b
    op=2:  a - b

为什么不直接写 ``100 ^ 0x5a``：CPython 会做常量折叠，编译后仍是明文。
必须把运算藏进运行时函数调用，才能在 marshal/co_consts 中只留下编码表。

安全边界（保守跳过的位置，保证语义不变）：
- bool / None / float / complex / bytes / str：不是整数常量；
- 绝对值 < 2 的整数（0/1/-1）：出现频率过高，混淆收益低、开销大；
- 类型注解、类型别名、match/case 模式：表达式可能被延迟求值或要求
  字面量，改写会改变 ``__annotations__`` / 模式匹配语义；
- 出现在 ``is`` / ``is not`` 任一操作数表达式里的整数值：CPython 会把
  同一代码对象内的同值常量合并成同一个对象，改写其中一个出现位置会
  让身份比较结果变化。这里做**全模块值级排除**，不只是跳过 ``is`` 的
  直接操作数——否则 ``x = 1000; x is 1000`` 会从 True 变成 False。

同一个值在一个模块内复用同一个索引并缓存解码结果，尽量保持 CPython
对重复常量的“同一对象”行为；但通过 ``id()`` / 不在 ``is`` 上下文中的
间接身份比较仍可能观察到差异——这是 AST 级常量混淆的诚实边界。

诚实说明：这是 **AST/序列化层** 的常量混淆，不是 PyArmor 在指令级做
的完整 arith 变换；不改变控制流，也不提供抗动态分析保证。
"""

import ast

from .compat import ast_const as _ast_const
from .transforms import rand_name

_MIN_ABS = 2


def _is_int(value):
    """只处理真正的 int；bool 是 int 子类，必须排除。"""
    return isinstance(value, int) and not isinstance(value, bool)


def _const_int(node):
    """读取常量节点的整数值（兼容 3.6/3.7 的 ast.Num）；否则 None。"""
    _missing = object()
    value = getattr(node, "value", _missing)
    if value is _missing:
        value = getattr(node, "n", None)
    if value is None:
        return None
    return value if _is_int(value) else None


def _identity_values(tree):
    """收集 ``is`` / ``is not`` 操作数表达式里出现的所有整数值。

    这些值在全模块都保持字面量，避免 CPython 常量合并/折叠带来的身份
    语义差异（例如 ``x = 1000; x is 1000``）。
    """
    vals = set()
    for node in ast.walk(tree):
        if not isinstance(node, ast.Compare):
            continue
        exprs = [node.left] + list(node.comparators)
        for i, op in enumerate(node.ops):
            if not isinstance(op, (ast.Is, ast.IsNot)):
                continue
            for expr in (exprs[i], exprs[i + 1]):
                for sub in ast.walk(expr):
                    v = _const_int(sub)
                    if v is not None:
                        vals.add(v)
    return vals


class ArithmeticObfuscator(ast.NodeTransformer):
    """把整数常量替换成解码函数调用。"""

    def __init__(self, rng, decode_fn, identity_values=()):
        self.rng = rng
        self.decode_fn = decode_fn
        self.table = []             # [(a, b, op), ...]
        self.index = {}             # value -> index（同值复用）
        self.count = 0
        self.identity_values = set(identity_values)
        self.skipped = {"bool": 0, "small": 0, "is": 0}

    # ---------------------------------------------------------- 编码

    def _encode(self, value):
        idx = self.index.get(value)
        if idx is not None:
            return idx
        # 位宽至少 32，并加一点随机余量，避免编码值过短被猜到
        bits = max(32, abs(value).bit_length() + 8)
        a = self.rng.getrandbits(bits)
        op = self.rng.randrange(3)
        if op == 0:
            b = a ^ value
        elif op == 1:
            b = value - a
        else:
            b = a - value
        idx = len(self.table)
        self.table.append((a, b, op))
        self.index[value] = idx
        return idx

    def _call(self, node, value):
        self.count += 1
        idx = self._encode(value)
        return ast.copy_location(
            ast.Call(func=ast.Name(id=self.decode_fn, ctx=ast.Load()),
                     args=[_ast_const(idx)], keywords=[]),
            node)

    # ---------------------------------------------------------- 作用域

    def _visit_body(self, body):
        out = []
        for stmt in body:
            result = self.visit(stmt)
            if result is None:
                continue
            if isinstance(result, list):
                out.extend(result)
            else:
                out.append(result)
        return out

    def visit_Module(self, node):
        node.body = self._visit_body(node.body)
        return node

    def visit_ClassDef(self, node):
        node.decorator_list = [self.visit(d) for d in node.decorator_list]
        node.bases = [self.visit(b) for b in node.bases]
        node.keywords = [self.visit(k) for k in node.keywords]
        node.body = self._visit_body(node.body)
        return node

    def _visit_function(self, node):
        # 装饰器/默认值在定义处求值，正常改写；注解由 visit_arg 跳过
        node.decorator_list = [self.visit(d) for d in node.decorator_list]
        node.args = self.visit(node.args)
        node.body = self._visit_body(node.body)
        return node

    def visit_FunctionDef(self, node):
        return self._visit_function(node)

    def visit_AsyncFunctionDef(self, node):
        return self._visit_function(node)

    def visit_Lambda(self, node):
        node.args = self.visit(node.args)
        node.body = self.visit(node.body)
        return node

    def visit_arg(self, node):
        return node                     # 参数注解不改写

    def visit_AnnAssign(self, node):
        # 注解表达式保持原样（PEP 563 下会进入 __annotations__）
        if isinstance(node.target, ast.Attribute):
            node.target.value = self.visit(node.target.value)
        elif isinstance(node.target, ast.Subscript):
            node.target.value = self.visit(node.target.value)
            node.target.slice = self.visit(node.target.slice)
        else:
            node.target = self.visit(node.target)
        if node.value is not None:
            node.value = self.visit(node.value)
        return node

    def visit_TypeAlias(self, node):    # Python 3.12+ 的 type X = ...
        return node

    def visit_Match(self, node):        # Python 3.10+
        node.subject = self.visit(node.subject)
        for case in node.cases:
            if case.guard is not None:
                case.guard = self.visit(case.guard)
            case.body = self._visit_body(case.body)
        return node                     # 模式本身（pattern）不改写

    # ---------------------------------------------------------- 表达式

    def visit_Compare(self, node):
        """``is`` / ``is not`` 的操作数保持字面量：整数身份语义可能变化。"""
        ops = list(node.ops)
        if ops and isinstance(ops[0], (ast.Is, ast.IsNot)):
            self.skipped["is"] += 1
        else:
            node.left = self.visit(node.left)
        comparators = []
        for i, op in enumerate(ops):
            expr = node.comparators[i]
            if isinstance(op, (ast.Is, ast.IsNot)):
                self.skipped["is"] += 1
                comparators.append(expr)
            else:
                comparators.append(self.visit(expr))
        node.comparators = comparators
        return node

    def visit_Constant(self, node):
        value = node.value
        if isinstance(value, bool):
            self.skipped["bool"] += 1
            return node
        if _is_int(value):
            return self._visit_int(node, value)
        return node

    def visit_Num(self, node):
        """Python 3.6/3.7 的旧式数字节点（3.8+ 由 visit_Constant 接管）。"""
        value = node.n
        if isinstance(value, bool):
            self.skipped["bool"] += 1
            return node
        if _is_int(value):
            return self._visit_int(node, value)
        return node

    def _visit_int(self, node, value):
        if abs(value) < _MIN_ABS:
            self.skipped["small"] += 1
            return node
        if value in self.identity_values:
            # 该值出现在 is/is not 的操作数表达式里：全模块保留字面量，
            # 保证 CPython 常量合并后的身份比较语义不变。
            self.skipped["is"] += 1
            return node
        return self._call(node, value)


def apply_arithmetic_obfuscation(tree, rng, opts, trace=None, src_name=""):
    """对 AST 施加 --obf-mode arith，返回 ``(tree, prefix, rewritten)``。"""
    decode_fn = rand_name(rng)
    identity_values = _identity_values(tree)
    obf = ArithmeticObfuscator(rng, decode_fn, identity_values)
    tree = obf.visit(tree)
    ast.fix_missing_locations(tree)

    if trace is not None:
        trace.append(
            "trace.arith %s constants=%d skipped-bool=%d skipped-small=%d "
            "skipped-is=%d"
            % (src_name, obf.count, obf.skipped["bool"],
               obf.skipped["small"], obf.skipped["is"]))

    if not obf.count:
        return tree, "", 0

    table_name = rand_name(rng)
    cache_name = rand_name(rng)
    rows = ",\n".join("    (%r, %r, %d)" % row for row in obf.table)
    prefix = (
        "\n# ---- ApeLock arith: 整数常量算术解码表（AST 级混淆）----\n"
        "%s = (\n%s,\n)\n"
        "%s = [None] * %d\n"
        "def %s(_i):\n"
        "    _v = %s[_i]\n"
        "    if _v is None:\n"
        "        _a, _b, _o = %s[_i]\n"
        "        if _o == 0:\n"
        "            _v = _a ^ _b\n"
        "        elif _o == 1:\n"
        "            _v = _a + _b\n"
        "        else:\n"
        "            _v = _a - _b\n"
        "        %s[_i] = _v\n"
        "    return _v\n\n"
        % (table_name, rows, cache_name, len(obf.table),
           decode_fn, cache_name, table_name, cache_name))
    return tree, prefix, obf.count
