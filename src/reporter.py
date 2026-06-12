import os
from datetime import datetime
from bag_parser import BagInfo
from extractor import io_path
from output import display_width


def render_kv(pairs: list[tuple[str, str]], indent: int = 4) -> list[str]:
    """将 (标签, 值) 列表渲染为冒号对齐的缩进行"""
    if not pairs:
        return []
    label_width = max(display_width(label) for label, _ in pairs)
    prefix = " " * indent
    return [
        f"{prefix}{label}{' ' * (label_width - display_width(label))} : {value}"
        for label, value in pairs
    ]


def format_duration(sec: float | None) -> str:
    """格式化时长"""
    if sec is None:
        return "—"
    h, rem = divmod(sec, 3600)
    m, s = divmod(rem, 60)
    if h >= 1:
        return f"{int(h)} 小时 {int(m)} 分 {s:.1f} 秒"
    if m >= 1:
        return f"{int(m)} 分 {s:.1f} 秒"
    return f"{s:.1f} 秒"


def write_bag_messages_decoded(
    bag_info: BagInfo,
    output_dir: str,
    typestore,
    *,
    subdir: str | None = None,
    topic_filter: list[str] | None = None,
    type_filter: list[str] | None = None,
    use_embedded_defs: bool = True,
    topic_msg_defs: dict[str, str] | None = None,
) -> str | None:

    from bag_decode import decode_bag_to_jsonl

    if not bag_info.messages:
        return None
    base_dir = output_dir
    if subdir:
        base_dir = os.path.join(output_dir, subdir)

    os.makedirs(io_path(base_dir), exist_ok=True)

    path = os.path.join(base_dir, "topic_messages_decoded.jsonl")

    decode_bag_to_jsonl(
        bag_info,
        typestore,
        path,
        topic_filter=topic_filter,
        type_filter=type_filter,
        use_embedded_defs=use_embedded_defs,
        topic_msg_defs=topic_msg_defs,
    )

    return path


def render_header(input_path: str | None, process_mode: str | None) -> list[str]:
    lines = [
        "  日志解析工具 · 运行摘要",
        f"  生成时间：{datetime.now().strftime('%Y-%m-%d %H:%M:%S')}",
        "",
    ]
    if input_path:
        lines.append(f"输入路径: {input_path}")
    if process_mode:
        lines.append(f"解析范围: {process_mode}")
    lines.append("")
    return lines


def render_bag_entry(idx: int, info: BagInfo) -> list[str]:
    pairs = [
        ("路径", info.bag_path),
        ("大小", f"{info.size_mb:.2f} MB"),
        ("消息总数", f"{info.message_count:,}"),
        ("Topic数", str(len(info.topics))),
    ]
    if info.duration:
        pairs.append(("时长", format_duration(info.duration)))
    if info.reindexed:
        pairs.append(("修复", "已重建索引"))
    if info.error:
        pairs.append(("错误", info.error))
    for i, item in enumerate(info.exports):
        pairs.append(("导出" if i == 0 else "", item))
    return [f"[{idx}] {info.bag_name}", *render_kv(pairs)]


def render_bag_section(bag_infos: list[BagInfo]) -> list[str]:
    lines: list[str] = ["Bag 解析", f"共 {len(bag_infos)} 个 *.bag", ""]
    for i, info in enumerate(bag_infos, 1):
        lines.extend(render_bag_entry(i, info))
        lines.append("")
    return lines


def render_asr_entry(idx: int, r: dict) -> list[str]:
    rel = r.get("rel") or r.get("file", "")
    if not r.get("success"):
        return [
            f"[{idx}] {rel}",
            *render_kv([
                ("状态", "失败"),
                ("原因", r.get("error", "未知错误")),
            ]),
        ]

    text = (r.get("text") or "").strip()
    preview = text[:80] + ("…" if len(text) > 80 else "")
    pairs = [("音频时长", f"{r.get('duration', '—')} 秒")]
    if r.get("output"):
        pairs.append(("识别结果", r["output"]))
    pairs.append(("识别文本", preview or "（空）"))
    return [f"[{idx}] {rel}", *render_kv(pairs)]


def render_asr_section(asr_results: list[dict]) -> list[str]:
    ok = sum(1 for r in asr_results if r.get("success"))
    lines: list[str] = ["PCM 语音识别", f"共 {len(asr_results)} 个，成功 {ok} 个", ""]
    for i, r in enumerate(asr_results, 1):
        lines.extend(render_asr_entry(i, r))
        lines.append("")
    return lines


def write_session_log(
    run_dir: str,
    *,
    bag_infos: list[BagInfo] | None = None,
    asr_results: list[dict] | None = None,
    input_path: str | None = None,
    process_mode: str | None = None,
) -> str:
    os.makedirs(io_path(run_dir), exist_ok=True)
    path = os.path.join(run_dir, "session_log.txt")

    lines = render_header(input_path, process_mode)
    if bag_infos:
        lines.extend(render_bag_section(bag_infos))
    if asr_results:
        lines.extend(render_asr_section(asr_results))

    with open(io_path(path), "w", encoding="utf-8") as f:
        f.write("\n".join(lines))
    return path
