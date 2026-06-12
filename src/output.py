import os
import sys
import unicodedata

TRUE_VALUES = ("1", "true", "yes")
_compact: bool | None = None


def display_width(s: str) -> int:
    """字符串显示宽度"""
    return sum(2 if unicodedata.east_asian_width(c) in ("W", "F") else 1 for c in s)


def configure(*, verbose: bool = False, compact: bool | None = None) -> None:
    """配置输出详略"""
    global _compact
    if compact is not None:
        _compact = compact
        return
    env_compact = os.environ.get("LOG_TOOL_COMPACT", "").lower() in TRUE_VALUES
    _compact = env_compact or not verbose


def is_compact() -> bool:
    if _compact is None:
        configure(verbose=False)
    return _compact  # type: ignore[return-value]


def use_progress_bar() -> bool:
    isatty = getattr(sys.stdout, "isatty", None)
    return not is_compact() and bool(isatty and isatty())


def _emit(*args, **kwargs) -> None:
    kwargs.setdefault("flush", True)
    print(*args, **kwargs)


def title(text: str) -> None:
    _emit()
    _emit(text)


def line(text: str = "", indent: int = 0) -> None:
    if text:
        _emit("  " * indent + text)


# ok / warn / fail 与 line 等价；保留别名是为了调用处语义清晰
ok = warn = fail = line


def bullet(text: str, indent: int = 1) -> None:
    line(text, indent)


def detail(text: str, indent: int = 2) -> None:
    if not is_compact():
        line(text, indent)


def note(text: str, indent: int = 1) -> None:
    if not is_compact():
        line(text, indent)
