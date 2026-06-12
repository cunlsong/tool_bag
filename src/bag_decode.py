"""Bag 消息解码：全量按 .msg 反序列化为 JSONL"""
import json
from pathlib import Path
import output as out
from bag_parser import BagInfo
from extractor import io_path
from msg_codec import decode_bag_message, msg_to_dict, normalize_bag_msgtype
from pointcloud_decode import maybe_attach_decoded_points


def register_embedded_defs(typestore, info: BagInfo) -> set[str]:
    """用 bag 内嵌的 message_definition 兜底注册尚未在 typestore 的类型"""
    try:
        from rosbags.typesys import get_types_from_msg  # pyright: ignore[reportMissingImports]
    except Exception:
        return set()

    registered: set[str] = set()
    for raw_type, text in info.connection_defs.items():
        typename = normalize_bag_msgtype(raw_type)
        if not typename or not text:
            continue
        try:
            typestore.get_msgdef(typename)
            continue  # 已注册，保持 common_pkg 优先
        except Exception:
            pass
        try:
            types = get_types_from_msg(text, typename)
        except Exception as e:
            out.detail(f"解析内嵌定义失败 {typename}: {e}")
            continue
        # 只补充尚未注册的（子）类型，避免覆盖 common_pkg / 内置定义
        to_add: dict = {}
        for name, tdef in types.items():
            try:
                typestore.get_msgdef(name)
            except Exception:
                to_add[name] = tdef
        if not to_add:
            continue
        try:
            typestore.register(to_add)
            registered.update(to_add.keys())
        except Exception as e:
            out.detail(f"注册内嵌定义失败 {typename}: {e}")
    return registered


def register_topic_msg_defs(
    typestore, info: BagInfo, topic_msg_defs: dict[str, str] | None,
) -> tuple[set[str], dict[str, str]]:
    """按 config.TOPIC_MSG_DEFS 处理 topic schema 配置，return: overridden_types, topic_typename"""
    if not topic_msg_defs:
        return set(), {}
    try:
        from rosbags.typesys import get_types_from_msg  # pyright: ignore[reportMissingImports]
    except Exception:
        return set(), {}

    overridden: set[str] = set()
    topic_typename: dict[str, str] = {}

    for topic, raw in topic_msg_defs.items():
        if not isinstance(raw, str) or not raw.strip():
            continue
        value = raw.strip()
        topic_info = info.topics.get(topic)
        if not topic_info:
            out.detail(f"bag 中无 {topic} topic")
            continue

        if value.endswith(".msg"):
            text = _read_msg_file(value)
            if text is None:
                out.detail(
                    f"config.TOPIC_MSG_DEFS: 找不到 .msg 文件 {value}（topic={topic}）"
                )
                continue
            typename = normalize_bag_msgtype(topic_info.msg_type)
            if not typename:
                out.detail(f"config.TOPIC_MSG_DEFS: {topic} 缺 msg_type，跳过")
                continue
            try:
                types = get_types_from_msg(text, typename)
                typestore.register(types)
                overridden.update(types.keys())
                topic_typename[topic] = typename
            except Exception as e:
                out.detail(
                    f"config.TOPIC_MSG_DEFS 注册失败 {topic} ({typename}): {e}"
                )
        elif "/" in value:
            typename = normalize_bag_msgtype(value)
            try:
                typestore.get_msgdef(typename)
                topic_typename[topic] = typename
            except Exception:
                out.detail(
                    f"config.TOPIC_MSG_DEFS: typestore 中未注册 {typename}"
                    f"（topic={topic}）"
                )
        else:
            out.detail(
                f"config.TOPIC_MSG_DEFS: msg_type 必须带包名（topic={topic}, value={value!r})"
            )

    return overridden, topic_typename


def _read_msg_file(path: str) -> str | None:
    """读 .msg 文件"""
    p = Path(path)
    if not p.is_absolute():
        p = Path(__file__).parent / p
    try:
        return p.read_text("utf-8") if p.is_file() else None
    except OSError:
        return None


def _decodable_topics(
    typestore,
    info: BagInfo,
    topics: set[str] | None,
    topic_typename_override: dict[str, str],
) -> set[str]:
    """在指定 topic 中筛出 typestore 可反序列化的项"""
    candidates = topics if topics is not None else set(info.topics.keys())
    decodable: set[str] = set()
    for topic in candidates:
        t = info.topics.get(topic)
        if not t:
            continue
        typename = topic_typename_override.get(topic) or normalize_bag_msgtype(t.msg_type)
        if not typename:
            continue
        try:
            typestore.get_msgdef(typename)
            decodable.add(topic)
        except Exception:
            pass
    return decodable


def _type_match(msg_type: str, wanted_canonical: set[str]) -> bool:
    """msg_type 是否命中类型过滤集合"""
    return normalize_bag_msgtype(msg_type) in wanted_canonical


def decode_bag_to_jsonl(
    info: BagInfo,
    typestore,
    out_path: str,
    *,
    topic_filter: list[str] | None = None,
    type_filter: list[str] | None = None,
    use_embedded_defs: bool = True,
    topic_msg_defs: dict[str, str] | None = None,
) -> None:
    """bag 消息解码并写入 jsonl"""
    if not info.messages:
        return

    topic_typename_override: dict[str, str] = {}
    if topic_msg_defs:
        _, topic_typename_override = register_topic_msg_defs(
            typestore, info, topic_msg_defs,
        )

    if use_embedded_defs:
        register_embedded_defs(typestore, info)

    wanted = set(topic_filter) if topic_filter else None
    decodable = _decodable_topics(typestore, info, wanted, topic_typename_override)
    wanted_types: set[str] | None = (
        {normalize_bag_msgtype(t) for t in type_filter} if type_filter else None
    )
    json_dumps = json.dumps

    write_buffer_size = 1000
    buffer: list[str] = []
    with open(io_path(out_path), mode="w", encoding="utf-8") as f:
        for msg in info.messages:
            topic = msg.topic
            if topic not in decodable:
                continue
            effective_typename = (
                topic_typename_override.get(topic) or msg.msg_type
            )
            if wanted_types is not None and not _type_match(effective_typename, wanted_types):
                continue

            override_type = topic_typename_override.get(topic)
            if override_type:
                try:
                    obj = typestore.deserialize_ros1(msg.data, override_type)
                    err = None
                except Exception as e:
                    obj, err = None, f"反序列化失败: {e}"
            else:
                obj, err = decode_bag_message(typestore, msg)
            if err:
                continue

            msg_dict = msg_to_dict(obj)
            maybe_attach_decoded_points(topic, msg_dict)
            record = {
                "topic": topic,
                "msg_type": override_type or msg.msg_type,
                "timestamp_sec": msg.timestamp_sec,
                "timestamp_nsec": msg.timestamp_nsec,
                "seq_index": msg.seq_index,
                "data_size": msg.data_size,
                "msg": msg_dict,
            }
            buffer.append(json_dumps(record, ensure_ascii=False) + "\n")
            if len(buffer) >= write_buffer_size:
                f.writelines(buffer)
                buffer.clear()
        if buffer:
            f.writelines(buffer)
