from __future__ import annotations
from pathlib import Path
import output as out

_STORE = None


def default_msg_root() -> Path:
    """默认 common_pkg 消息目录"""
    return Path(__file__).resolve().parent / "common_pkg" / "msg"


def load_common_pkg_types(msg_dir: Path) -> dict:
    """扫描 msg_dir 下所有 .msg，注册为 common_pkg/msg/<Name>"""
    from rosbags.typesys import get_types_from_msg  # pyright: ignore[reportMissingImports]

    typs: dict = {}
    if not msg_dir.is_dir():
        raise FileNotFoundError(f"消息目录不存在: {msg_dir}")

    for path in sorted(msg_dir.glob("*.msg")):
        text = path.read_text(encoding="utf-8")
        if not text.strip():
            continue
        typename = f"common_pkg/msg/{path.stem}"
        try:
            typs.update(get_types_from_msg(text, typename))
        except Exception as e:
            out.detail(f"解析 {path.name} 失败: {e}")
    return typs


def get_common_typestore(*, msg_root: Path | str | None = None, reload: bool = False):
    """获取合并了 ROS1_NOETIC + common_pkg 的 Typestore"""
    global _STORE
    if _STORE is not None and not reload:
        return _STORE

    from rosbags.typesys.stores import Stores, get_typestore  # pyright: ignore[reportMissingImports]

    store = get_typestore(Stores.ROS1_NOETIC)
    root = Path(msg_root) if msg_root else default_msg_root()
    custom = load_common_pkg_types(root)
    if custom:
        store.register(custom)

    _STORE = store
    return _STORE
