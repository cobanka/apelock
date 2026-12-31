# -*- coding: utf-8 -*-
"""Python 3.6/3.7 数据类兼容层。

`dataclasses` 模块在 3.7+ 才进入标准库；这里在 3.7+ 直接复用标准库，
3.6 上提供一个最小实现，仅覆盖 ApeLock 用到的 ``@dataclass`` /
``@dataclass(frozen=True)`` / ``field(default_factory=...)`` / ``replace``。
"""

try:        # 3.7+
    from dataclasses import dataclass, field, replace  # noqa: F401

except ImportError:     # 3.6 fallback
    import copy

    class Field:
        """``field(default_factory=...)`` 的最小标记类型。"""

        def __init__(self, default=None, default_factory=None):
            self.default = default if default_factory is None else None
            self.default_factory = default_factory

    def field(default=None, default_factory=None):
        return Field(default, default_factory)

    def _fields_of(cls):
        # 不能用 cls.__dict__.get("__annotations__")：3.14 起（PEP 649）
        # 注解惰性求值，__dict__ 里可能没有物化的 "__annotations__"。
        ann = getattr(cls, "__annotations__", None)
        return list(ann) if ann else []

    def _make_init(cls, frozen=False):
        fields = _fields_of(cls)
        defaults = {n: getattr(cls, n, None) for n in fields}

        def __init__(self, *args, **kwargs):
            if len(args) > len(fields):
                raise TypeError("%s() too many arguments" % cls.__name__)
            for i, value in enumerate(args):
                kwargs[fields[i]] = value
            if set(kwargs) - set(fields):
                raise TypeError(
                    "%s() unexpected keyword arguments %r"
                    % (cls.__name__, tuple(set(kwargs) - set(fields))))
            for name in fields:
                value = kwargs.pop(name, defaults.get(name))
                field_obj = value if isinstance(value, Field) else None
                if field_obj is not None:
                    value = field_obj.default_factory()
                object.__setattr__(self, name, value) if frozen \
                    else setattr(self, name, value)
            return None
        return __init__

    def _make_repr(cls):
        fields = _fields_of(cls)
        defaults = {n: getattr(cls, n, None) for n in fields}

        def __repr__(self):
            parts = []
            for n in fields:
                value = getattr(self, n, None)
                base = defaults[n]
                if isinstance(base, Field):
                    parts.append("%s=%r" % (n, value))   # factory 默认必展示
                else:
                    try:
                        same = value == base
                    except Exception:   # noqa: BLE001
                        same = False
                    if not same:
                        parts.append("%s=%r" % (n, value))
            return "%s(%s)" % (cls.__name__, ", ".join(parts))
        return __repr__

    def _make_eq(cls):
        fields = _fields_of(cls)

        def __eq__(self, other):
            if other.__class__ is not self.__class__:
                return NotImplemented
            return all(getattr(self, n, None) == getattr(other, n, None)
                       for n in fields)
        return __eq__

    def _make_hash(cls):
        fields = _fields_of(cls)

        def __hash__(self):
            try:
                return hash(tuple(getattr(self, n) for n in fields))
            except TypeError:   # 含可散列性不齐的成员时退回身份哈希
                return object.__hash__(self)
        return __hash__

    def dataclass(cls=None, init=True, repr=True, eq=True, order=False,
                  frozen=False):
        def _wrap(c):
            return _apply(c, init=init, repr=repr, eq=eq, frozen=frozen)

        if cls is None:
            return _wrap
        return _apply(cls, init=init, repr=repr, eq=eq, frozen=frozen)

    def _apply(cls, init=True, repr=True, eq=True, frozen=False):
        if init:
            cls.__init__ = _make_init(cls, frozen=frozen)
        if repr:
            cls.__repr__ = _make_repr(cls)
        if eq:
            cls.__eq__ = _make_eq(cls)
            if not frozen:
                cls.__hash__ = None   # 与 3.7+ 行为一致：可 __eq__ 不可散列
        if frozen:
            cls.__setattr__ = _frozen_setattr
            cls.__delattr__ = _frozen_delattr
            if eq:
                cls.__hash__ = _make_hash(cls)  # 与 3.7+ 行为一致
        cls.__dataclass_fields__ = _fields_of(cls)
        return cls

    def _frozen_setattr(self, name, value):
        raise AttributeError("dataclass is frozen")

    def _frozen_delattr(self, name):
        raise AttributeError("dataclass is frozen")

    def replace(obj, **changes):
        new = copy.deepcopy(obj)
        fields = _fields_of(type(obj)) if hasattr(type(obj),
                                                 "__dataclass_fields__") \
            else None
        for k, v in changes.items():
            if fields is not None and k not in fields:
                raise TypeError(
                    "dataclasses.replace() got an unexpected argument %r" % k)
            try:
                object.__setattr__(new, k, v)
            except Exception:
                raise TypeError(
                    "dataclasses.replace() got an unexpected argument %r" % k)
        return new
