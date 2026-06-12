"""Bag 合并：将多个 ROS1 bag 按消息时间戳顺序合并为单个大 bag。

要点：
  - 基于项目统一的 rosbags 库（纯 Python），不依赖 ROS 原生 rosbag。
  - 损坏（缺索引）的 bag 需先经 bag_parser 重建索引，再参与合并。
  - 采用流式 heapq 归并，逐条按时间戳写出，避免把全部消息读入内存。
"""
from __future__ import annotations

import heapq
import os
from contextlib import ExitStack
from pathlib import Path

import output as out
from bag_parser import (
    cleanup_reindexed_bags,
    collect_reindexed_bag_paths,
    prepare_bag_files,
)
from extractor import clean_path, io_path

PreparedBag = tuple[str, str, bool]  # (原始路径, 实际读取路径, 是否重建过索引)


def _connection_key(conn) -> tuple:
    """输出连接去重 key。

    合并多个分段 bag 时，同一 topic 可能来自不同 recorder 连接，
    callerid/latching 可能不一致。若把这些元数据也作为 key，合并包会为
    同一 topic 生成多个连接；部分播放/可视化工具（如 Foxglove）对此兼容性较差。

    因此以实际消息 schema 为准：topic + msgtype + md5 相同就复用同一输出连接。
    """
    return (
        conn.topic,
        conn.msgtype,
        conn.digest,
    )


def _mapped_messages(reader, src_to_writer: dict[int, object]):
    """把 reader 的原始连接 id 映射到输出 bag 的 connection。

    这里必须用函数参数绑定 src_to_writer，避免生成器延迟执行时捕获到循环中
    最后一个 bag 的映射。
    """
    for conn, ts, data in reader.messages():
        yield ts, src_to_writer[conn.id], data


def merge_prepared_bags(
    prepared: list[PreparedBag],
    output_bag: str,
) -> int:
    """合并已重建索引的 bag 列表（不再重复 prepare）。

    prepared 每项为 (原始路径, 实际读取路径, 是否重建过索引)。
    """
    from rosbags.rosbag1 import Reader, Writer  # pyright: ignore[reportMissingImports]

    if len(prepared) < 2:
        out.warn("Bag 合并跳过：至少需要 2 个 bag")
        return 0

    out_path = clean_path(output_bag)
    if os.path.exists(io_path(out_path)):
        out.warn(f"Bag 合并跳过：输出文件已存在 {out_path}")
        return 0

    out_parent = os.path.dirname(io_path(out_path))
    if out_parent:
        os.makedirs(out_parent, exist_ok=True)

    out.title(f"[Bag 合并] 共 {len(prepared)} 个")

    total = 0
    success = False
    try:
        with ExitStack() as stack:
            writer = stack.enter_context(Writer(Path(io_path(out_path))))
            conn_map: dict[tuple, object] = {}
            topic_schema: dict[str, tuple[str, str]] = {}
            streams = []

            for orig, actual, _reindexed in prepared:
                try:
                    reader = stack.enter_context(Reader(Path(io_path(actual))))
                except Exception as e:
                    out.warn(f"  跳过无法读取的 bag {os.path.basename(orig)}：{e}")
                    continue

                src_to_writer: dict[int, object] = {}
                for conn in reader.connections:
                    schema = (conn.msgtype, conn.digest)
                    prev_schema = topic_schema.setdefault(conn.topic, schema)
                    if prev_schema != schema:
                        out.warn(
                            f"  topic schema 不一致，Foxglove 可能无法加载："
                            f"{conn.topic} ({prev_schema[0]} / {conn.msgtype})"
                        )
                    key = _connection_key(conn)
                    wconn = conn_map.get(key)
                    if wconn is None:
                        ext = conn.ext
                        wconn = writer.add_connection(
                            conn.topic,
                            conn.msgtype,
                            msgdef=conn.msgdef.data,
                            md5sum=conn.digest,
                            callerid=getattr(ext, "callerid", None),
                            latching=getattr(ext, "latching", None),
                        )
                        conn_map[key] = wconn
                    src_to_writer[conn.id] = wconn

                stream = _mapped_messages(reader, src_to_writer)
                streams.append(stream)
                out.bullet(os.path.basename(orig))

            if not streams:
                out.warn("Bag 合并失败：没有任何可读取的 bag")
            else:
                for ts, wconn, data in heapq.merge(*streams, key=lambda item: item[0]):
                    writer.write(wconn, ts, data)
                    total += 1
                success = True
    except Exception as e:
        out.warn(f"Bag 合并失败：{type(e).__name__}: {e}")
        success = False

    if success and total > 0:
        out.line(f"合并完成：{total:,} 条消息 → {out_path}")
        return total

    try:
        if os.path.exists(io_path(out_path)):
            os.remove(io_path(out_path))
    except Exception:
        pass
    return 0


def merge_bags(
    input_bags: list[str],
    output_bag: str,
    *,
    cleanup: bool = True,
) -> int:
    """按消息时间戳顺序合并多个 bag 到 output_bag（含索引重建）。"""
    bag_files = [
        p for p in (clean_path(b) for b in input_bags if b)
        if os.path.isfile(io_path(p))
    ]
    if not bag_files:
        out.warn("Bag 合并跳过：未找到可用的 bag 文件")
        return 0

    prepared = prepare_bag_files(bag_files)
    temp_fixed = collect_reindexed_bag_paths(prepared)
    try:
        return merge_prepared_bags(prepared, output_bag)
    finally:
        if cleanup and temp_fixed:
            cleanup_reindexed_bags(temp_fixed)


def merge_bags_in_dir(
    root_dir: str,
    output_bag: str,
    *,
    cleanup: bool = True,
) -> int:
    """递归收集目录下所有 *.bag（排除 .fixed.bag）并合并。"""
    from bag_parser import find_bag_files

    bag_files = find_bag_files(root_dir)
    if not bag_files:
        out.warn(f"Bag 合并跳过：{root_dir} 下未找到 *.bag")
        return 0
    return merge_bags(bag_files, output_bag, cleanup=cleanup)


def _main(argv: list[str]) -> int:
    import argparse

    parser = argparse.ArgumentParser(
        prog="merge_bag",
        description="按时间戳顺序合并多个 ROS1 bag（自动重建损坏索引）",
    )
    parser.add_argument("inputs", nargs="+", help="待合并的 bag 文件，或单个目录")
    parser.add_argument("-o", "--output", required=True, help="输出 bag 路径")
    parser.add_argument(
        "--no-cleanup",
        dest="cleanup",
        action="store_false",
        help="保留为损坏 bag 重建的 .fixed.bag 临时文件",
    )
    parser.set_defaults(cleanup=True)
    args = parser.parse_args(argv)

    if len(args.inputs) == 1 and os.path.isdir(args.inputs[0]):
        written = merge_bags_in_dir(args.inputs[0], args.output, cleanup=args.cleanup)
    else:
        written = merge_bags(args.inputs, args.output, cleanup=args.cleanup)
    return 0 if written > 0 else 1


if __name__ == "__main__":
    import sys

    raise SystemExit(_main(sys.argv[1:]))
