from __future__ import annotations
from dataclasses import MISSING, fields, is_dataclass
from typing import Any
from bag_parser import BagMessage


def _is_ros_constant_field(field) -> bool:
    """rosbags 按 ROS msg 规范生成 dataclass：
    - 真实字段（运行时数据）       → default 为 MISSING
    - ROS 常量（编译期 `T NAME = value`）→ default 为具体值
    """
    return field.default is not MISSING


def normalize_bag_msgtype(msg_type: str) -> str:
    """转换 msg_type 为 Typestore 内部名"""
    if not msg_type or "/" not in msg_type:
        return msg_type
    if "/msg/" in msg_type or "/action/" in msg_type:
        return msg_type
    pkg, name = msg_type.split("/", 1)
    return f"{pkg}/msg/{name}"


def msg_to_dict(
    obj: Any,
    *,
    max_bytes_preview: int = 32,
    _depth: int = 0,
) -> Any:
    """将 rosbags 反序列化得到的 dataclass 转为可 JSON 序列化的结构"""
    if _depth > 64:
        return repr(obj)

    if is_dataclass(obj):
        result: dict[str, Any] = {}
        for f in fields(obj):
            if f.name.startswith("_") or f.name == "__msgtype__":
                continue
            if _is_ros_constant_field(f):
                continue
            value = getattr(obj, f.name)
            result[f.name] = msg_to_dict(
                value,
                max_bytes_preview=max_bytes_preview,
                _depth=_depth + 1,
            )
        return result

    if isinstance(obj, (list, tuple)):
        return [
            msg_to_dict(x, max_bytes_preview=max_bytes_preview, _depth=_depth + 1)
            for x in obj
        ]

    if isinstance(obj, (bytes, bytearray, memoryview)):
        raw = bytes(obj)
        info: dict[str, Any] = {"_type": "bytes", "len": len(raw)}
        if len(raw) <= max_bytes_preview:
            info["hex"] = raw.hex()
        else:
            info["preview_hex"] = raw[:max_bytes_preview].hex()
        return info

    if hasattr(obj, "tolist"):
        try:
            return obj.tolist()
        except Exception:
            pass

    if isinstance(obj, (bool, int, float, str)) or obj is None:
        return obj

    return str(obj)


def decode_bag_message(typestore, msg: BagMessage) -> tuple[Any | None, str | None]:
    """反序列化单条 BagMessage"""
    typename = normalize_bag_msgtype(msg.msg_type)
    if not typename:
        return None, "缺少 msg_type"
    try:
        return typestore.deserialize_ros1(msg.data, typename), None
    except Exception as e:
        return None, f"反序列化失败: {e}"
