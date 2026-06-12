"""
PointCloud2：自定义 layout 解码。
elevator_points 
- use_compact=true ：22 byte + custom fields (x/y/z/height/...)
- use_compact=false：32 byte + standard PointXYZI (x/y/z/intensity, PCL padding)
"""
import struct
from typing import Any, Callable, Optional


FieldSpec = tuple[str, int, str, Optional[Callable[[Any], Any]]]

# use_compact=true：bag_recorder_ros1.cpp 紧凑格式
#   offset 0   x             FLOAT32
#   offset 4   y             FLOAT32
#   offset 8   z             FLOAT32
#   offset 12  height        FLOAT32
#   offset 16  sensor_type   UINT8
#   offset 17  velocity_x    UINT16  =  clamp(v*100, [-1000, 1000]) + 1000
#   offset 19  velocity_y    UINT16  =  同上
#   offset 21  dynamic_index UINT8
#   point_step = 22
ELEVATOR_POINTS_COMPACT_LAYOUT: dict[str, Any] = {
    "point_step": 22,
    "fields": [
        ("x", 0, "<f", None),
        ("y", 4, "<f", None),
        ("z", 8, "<f", None),
        ("height", 12, "<f", None),
        ("sensor_type", 16, "<B", None),
        ("velocity_x", 17, "<H", lambda u: round((u - 1000) / 100.0, 4)),
        ("velocity_y", 19, "<H", lambda u: round((u - 1000) / 100.0, 4)),
        ("dynamic_index", 21, "<B", None),
    ],
}


# use_compact=false：原生 PointXYZI (PCL padding to 32 byte)
#   offset 0   x         FLOAT32
#   offset 4   y         FLOAT32
#   offset 8   z         FLOAT32
#   offset 12..15        padding（与 PCL 对齐保持一致）
#   offset 16  intensity FLOAT32
#   offset 20..31        padding
#   point_step = 32
STANDARD_POINTXYZI_LAYOUT: dict[str, Any] = {
    "point_step": 32,
    "fields": [
        ("x", 0, "<f", None),
        ("y", 4, "<f", None),
        ("z", 8, "<f", None),
        ("intensity", 16, "<f", None),
    ],
}


POINT_LAYOUTS: dict[str, dict[int, dict[str, Any]]] = {
    "/local_map_node/local_map/elevator/elevator_points": {
        22: ELEVATOR_POINTS_COMPACT_LAYOUT,
        32: STANDARD_POINTXYZI_LAYOUT,
    },
}


def _coerce_to_bytes(data: Any) -> Optional[bytes]:
    # msg_codec 把 PointCloud2.data 转换成 bytes。
    if isinstance(data, (bytes, bytearray)):
        return bytes(data)
    if isinstance(data, list):
        try:
            return bytes(data)
        except (TypeError, ValueError):
            return None
    if isinstance(data, dict) and "hex" in data:  
        try:
            return bytes.fromhex(data.get("hex", ""))
        except ValueError:
            return None
    return None


def _decode_one_point(buf: bytes, layout: dict[str, Any], base: int) -> dict[str, Any]:
    point: dict[str, Any] = {}
    for name, offset, fmt, transform in layout["fields"]:
        (raw,) = struct.unpack_from(fmt, buf, base + offset)
        point[name] = transform(raw) if transform else raw
    return point


def decode_pointcloud2_data(data_bytes: bytes, layout: dict[str, Any]) -> list[dict[str, Any]]:
    point_step = int(layout["point_step"])
    if point_step <= 0:
        return []
    n = len(data_bytes) // point_step
    return [_decode_one_point(data_bytes, layout, i * point_step) for i in range(n)]


def maybe_attach_decoded_points(topic: str, msg_dict: Any) -> None:
    """根据topic选择layout，并解码points"""
    layouts_by_step = POINT_LAYOUTS.get(topic)
    if not layouts_by_step or not isinstance(msg_dict, dict):
        return

    msg_step = msg_dict.get("point_step")
    if not isinstance(msg_step, int):
        msg_dict["layout_warn"] = (
            f"msg.point_step is missing or not an integer (type={type(msg_step).__name__}), skip layout decoding"
        )
        return

    layout = layouts_by_step.get(msg_step)
    if layout is None:
        msg_dict["layout_warn"] = (
            f"msg.point_step={msg_step} no corresponding layout configuration, "
            f"known point_step: {sorted(layouts_by_step.keys())}"
        )
        return

    data = msg_dict.get("data")
    buf = _coerce_to_bytes(data)
    if buf is None:
        msg_dict["layout_warn"] = (
            f" data is type of {type(data).__name__}, skip layout decoding"
        )
        return

    layout_step = int(layout["point_step"])
    if len(buf) % layout_step != 0:
        msg_dict["layout_warn"] = (
            f"data length {len(buf)} is not a multiple of point_step={layout_step}, skip layout decoding"
        )
        return

    msg_dict["num_points"] = len(buf) // layout_step
    msg_dict["point_layout"] = [name for (name, _o, _f, _t) in layout["fields"]]
    msg_dict["points"] = decode_pointcloud2_data(buf, layout)
