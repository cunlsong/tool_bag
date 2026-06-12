import base64
import bz2
import os
import struct
from dataclasses import dataclass, field
from typing import Iterator, Optional
import output as out
from extractor import clean_path, io_path

try:
    import lz4.frame as lz4_frame
    HAS_LZ4 = True
except ImportError:
    HAS_LZ4 = False

# ROS1 Bag V2.0 record opcodes
OP_MSG_DATA = 0x02
OP_BAG_HEADER = 0x03
OP_INDEX_DATA = 0x04
OP_CHUNK = 0x05
OP_CHUNK_INFO = 0x06
OP_CONNECTION = 0x07

_MAX_HEADER_LEN = 10 * 1024 * 1024
_MAX_RECORD_LEN = 100 * 1024 * 1024



@dataclass
class TopicInfo:
    name: str
    msg_type: str
    msg_count: int = 0
    md5sum: str = ""


@dataclass
class BagMessage:
    """单条 bag 消息原始数据"""
    topic: str
    msg_type: str
    timestamp_sec: float
    timestamp_nsec: int
    conn_id: int
    data: bytes
    seq_index: int = 0

    @property
    def data_size(self) -> int:
        return len(self.data)

    def to_dict(self) -> dict:
        return {
            "topic": self.topic,
            "msg_type": self.msg_type,
            "timestamp_sec": self.timestamp_sec,
            "timestamp_nsec": self.timestamp_nsec,
            "conn_id": self.conn_id,
            "seq_index": self.seq_index,
            "data_size": self.data_size,
            "data_b64": base64.b64encode(self.data).decode("ascii"),
        }


@dataclass
class BagInfo:
    bag_path: str
    topics: dict[str, TopicInfo] = field(default_factory=dict)
    messages: list[BagMessage] = field(default_factory=list)
    start_time: Optional[float] = None
    end_time: Optional[float] = None
    duration: Optional[float] = None
    message_count: int = 0
    error: Optional[str] = None
    reindexed: bool = False
    connection_defs: dict[str, str] = field(default_factory=dict)
    exports: list[str] = field(default_factory=list)

    @property
    def bag_name(self) -> str:
        return os.path.basename(self.bag_path)

    @property
    def size_mb(self) -> float:
        try:
            return os.path.getsize(io_path(self.bag_path)) / (1024 * 1024)
        except Exception:
            return 0.0


def read_header_fields(data: bytes) -> dict[str, bytes]:
    """解析 ROS bag header 中的 key=value 字段列表。"""
    fields_out: dict[str, bytes] = {}
    pos = 0
    while pos + 4 <= len(data):
        flen = struct.unpack_from('<I', data, pos)[0]
        pos += 4
        if pos + flen > len(data):
            break
        chunk = data[pos:pos + flen]
        pos += flen
        eq = chunk.find(b'=')
        if eq >= 0:
            fields_out[chunk[:eq].decode('utf-8', errors='replace')] = chunk[eq + 1:]
    return fields_out


def u32(data: bytes) -> int:
    return struct.unpack('<I', data[:4])[0] if len(data) >= 4 else 0


def decode_utf8(raw: bytes) -> str:
    return raw.decode('utf-8', errors='replace')


def field_op(fields_: dict[str, bytes]) -> int:
    return (fields_.get('op', b'\x00') or b'\x00')[0]


def field_conn(fields_: dict[str, bytes]) -> int:
    return u32(fields_.get('conn', b'\x00\x00\x00\x00'))


def decompress_chunk(data: bytes, compression: str) -> bytes:
    if compression == 'none':
        return data
    if compression == 'bz2':
        return bz2.decompress(data)
    if compression == 'lz4':
        if not HAS_LZ4:
            out.detail("lz4 未安装，无法解压 lz4 chunk")
            return b''
        return lz4_frame.decompress(data)
    return b''


def pack_record(fields_: list[tuple[str, bytes]], data: bytes) -> bytes:
    """构建一条 ROS bag 二进制记录。"""
    parts = []
    for key, val in fields_:
        entry = key.encode('ascii') + b'=' + val
        parts.append(struct.pack('<I', len(entry)) + entry)
    hdr = b''.join(parts)
    return struct.pack('<I', len(hdr)) + hdr + struct.pack('<I', len(data)) + data


def iter_records(buf: bytes) -> Iterator[tuple[dict[str, bytes], bytes]]:
    """逐条迭代 (header_fields, payload)；遇到截断/异常长度直接停止。"""
    pos = 0
    n = len(buf)
    while pos + 8 <= n:
        hlen = struct.unpack_from('<I', buf, pos)[0]
        pos += 4
        if hlen > _MAX_HEADER_LEN or pos + hlen > n:
            return
        hdr = buf[pos:pos + hlen]
        pos += hlen

        if pos + 4 > n:
            return
        dlen = struct.unpack_from('<I', buf, pos)[0]
        pos += 4
        if pos + dlen > n:
            return
        payload = buf[pos:pos + dlen]
        pos += dlen
        yield read_header_fields(hdr), payload


def scan_chunk_with_index(
    chunk_data: bytes,
) -> tuple[
    dict[int, tuple[bytes, bytes]],
    dict[int, list[tuple[int, int, int]]],
]:
    """扫描解压后的 CHUNK，同时收集真实索引数据
    return:
      conns:   {conn_id: (topic_bytes, raw_conn_header_data)}
      indices: {conn_id: [(sec, nsec, offset_in_chunk), ...]}
    """
    conns: dict[int, tuple[bytes, bytes]] = {}
    indices: dict[int, list[tuple[int, int, int]]] = {}
    pos = 0
    n = len(chunk_data)
    while pos + 8 <= n:
        rec_start = pos
        hlen = struct.unpack_from('<I', chunk_data, pos)[0]
        pos += 4
        if hlen > _MAX_HEADER_LEN or pos + hlen > n:
            return conns, indices
        hdr = chunk_data[pos:pos + hlen]
        pos += hlen
        if pos + 4 > n:
            return conns, indices
        dlen = struct.unpack_from('<I', chunk_data, pos)[0]
        pos += 4
        if pos + dlen > n:
            return conns, indices
        payload = chunk_data[pos:pos + dlen]
        pos += dlen

        fields_ = read_header_fields(hdr)
        op = field_op(fields_)
        cid = field_conn(fields_)
        if op == OP_CONNECTION and cid not in conns:
            conns[cid] = (fields_.get('topic', b''), payload)
        elif op == OP_MSG_DATA:
            raw = fields_.get('time', b'\x00' * 8)
            if len(raw) >= 8:
                sec, nsec = struct.unpack('<II', raw[:8])
            else:
                sec, nsec = 0, 0
            indices.setdefault(cid, []).append((sec, nsec, rec_start))
    return conns, indices


def needs_reindex(bag_path: str) -> bool:
    """检测 bag 文件是否缺少索引"""
    try:
        with open(io_path(bag_path), 'rb') as f:
            if not f.readline().startswith(b'#ROSBAG V2.0'):
                return False
            raw = f.read(4)
            if len(raw) < 4:
                return False
            hlen = struct.unpack('<I', raw)[0]
            hdr = f.read(hlen)
            if len(hdr) < hlen:
                return False
            fields_ = read_header_fields(hdr)
            if field_op(fields_) != OP_BAG_HEADER:
                return False
            idx_raw = fields_.get('index_pos', b'\x00' * 8)
            idx_pos = struct.unpack('<Q', idx_raw[:8])[0] if len(idx_raw) >= 8 else 0
            return idx_pos == 0
    except Exception:
        return False


def scan_chunks_for_reindex(bag_path: str) -> tuple[list[dict], dict[int, tuple[bytes, bytes]]]:
    """扫描原始 bag，收集所有 CHUNK 及其内嵌的 conns"""
    chunks: list[dict] = []
    all_conns: dict[int, tuple[bytes, bytes]] = {}

    with open(io_path(bag_path), 'rb') as f:
        if not f.readline().startswith(b'#ROSBAG V2.0'):
            return [], {}

        hlen = struct.unpack('<I', f.read(4))[0]
        f.seek(hlen, 1)
        dlen = struct.unpack('<I', f.read(4))[0]
        f.seek(dlen, 1)

        fsize = os.path.getsize(io_path(bag_path))
        while f.tell() < fsize:
            raw = f.read(4)
            if len(raw) < 4:
                break
            hlen = struct.unpack('<I', raw)[0]
            if hlen > _MAX_HEADER_LEN:
                break
            hdr = f.read(hlen)
            if len(hdr) < hlen:
                break
            raw = f.read(4)
            if len(raw) < 4:
                break
            dlen = struct.unpack('<I', raw)[0]

            fields_ = read_header_fields(hdr)
            op = field_op(fields_)

            if op == OP_CHUNK:
                cdata = f.read(dlen)
                if len(cdata) < dlen:
                    break
                comp = decode_utf8(fields_.get('compression', b'none'))
                raw_conns: dict[int, tuple[bytes, bytes]] = {}
                indices: dict[int, list[tuple[int, int, int]]] = {}
                try:
                    dec = decompress_chunk(cdata, comp)
                    if dec:
                        raw_conns, indices = scan_chunk_with_index(dec)
                except Exception:
                    pass
                chunks.append({
                    'hdr': hdr, 'data': cdata,
                    'raw_conns': raw_conns, 'indices': indices,
                })
                all_conns.update(raw_conns)
            else:
                if dlen > _MAX_RECORD_LEN:
                    break
                f.seek(dlen, 1)

    return chunks, all_conns


def write_reindexed_bag(out_path: str, chunks: list[dict], all_conns: dict[int, tuple[bytes, bytes]]) -> None:
    """写入带完整索引的 bag"""
    with open(io_path(out_path), 'wb') as out:
        out.write(b'#ROSBAG V2.0\n')

        # BAG_HEADER：先用 index_pos=0 占位，末尾回填
        bag_hdr_pos = out.tell()
        bag_hdr_fields = [
            ('op', struct.pack('B', OP_BAG_HEADER)),
            ('index_pos', struct.pack('<Q', 0)),
            ('conn_count', struct.pack('<I', len(all_conns))),
            ('chunk_count', struct.pack('<I', len(chunks))),
        ]
        out.write(pack_record(bag_hdr_fields, b'\x20' * 4060))

        # CHUNK + 紧随其后的 INDEX_DATA（每条索引 12 字节 = <III> sec, nsec, offset）
        chunk_poses: list[int] = []
        for chunk in chunks:
            chunk_poses.append(out.tell())
            out.write(struct.pack('<I', len(chunk['hdr'])))
            out.write(chunk['hdr'])
            out.write(struct.pack('<I', len(chunk['data'])))
            out.write(chunk['data'])

            for cid, idx_list in chunk['indices'].items():
                idx_payload = b''.join(
                    struct.pack('<III', sec, nsec, off)
                    for sec, nsec, off in idx_list
                )
                idx_rec = pack_record([
                    ('op', struct.pack('B', OP_INDEX_DATA)),
                    ('ver', struct.pack('<I', 1)),
                    ('conn', struct.pack('<I', cid)),
                    ('count', struct.pack('<I', len(idx_list))),
                ], idx_payload)
                out.write(idx_rec)

        index_pos = out.tell()

        for cid, (topic, raw_data) in all_conns.items():
            out.write(pack_record([
                ('op', struct.pack('B', OP_CONNECTION)),
                ('conn', struct.pack('<I', cid)),
                ('topic', topic),
            ], raw_data))

        for i, chunk in enumerate(chunks):
            indices = chunk['indices']
            all_times = [(s, n) for lst in indices.values() for s, n, _ in lst]
            if all_times:
                s_sec, s_nsec = min(all_times)
                e_sec, e_nsec = max(all_times)
            else:
                s_sec = s_nsec = e_sec = e_nsec = 0
            ci_data = b''.join(
                struct.pack('<II', cid, len(idx_list))
                for cid, idx_list in indices.items()
            )
            out.write(pack_record([
                ('op', struct.pack('B', OP_CHUNK_INFO)),
                ('ver', struct.pack('<I', 1)),
                ('chunk_pos', struct.pack('<Q', chunk_poses[i])),
                ('start_time', struct.pack('<II', s_sec, s_nsec)),
                ('end_time', struct.pack('<II', e_sec, e_nsec)),
                ('count', struct.pack('<I', len(indices))),
            ], ci_data))

        # 回填 BAG_HEADER 的 index_pos
        out.seek(bag_hdr_pos)
        bag_hdr_fields[1] = ('index_pos', struct.pack('<Q', index_pos))
        out.write(pack_record(bag_hdr_fields, b'\x20' * 4060))


def reindex_bag(bag_path: str) -> str | None:
    """重建受损 bag 索引，生成同名 .fixed.bag；成功返回修复路径，失败返回 None"""
    try:
        chunks, all_conns = scan_chunks_for_reindex(bag_path)
    except Exception as e:
        out.detail(f"扫描 bag 失败 {bag_path}：{e}")
        return None

    if not chunks or not all_conns:
        return None
    if not any(c['indices'] for c in chunks):
        out.detail("所有 chunk 内均未找到消息索引数据，放弃重建")
        return None

    base, ext = os.path.splitext(bag_path)
    out_path = base + '.fixed' + ext
    try:
        write_reindexed_bag(out_path, chunks, all_conns)
        out.note(f"已重建索引：{os.path.basename(out_path)}")
        return out_path
    except Exception as e:
        out.detail(f"重建索引失败 {bag_path}：{e}")
        try:
            os.remove(io_path(out_path))
        except Exception:
            pass
        return None


def update_time_range(info: BagInfo, ts_sec: float) -> None:
    if ts_sec <= 0:
        return
    if info.start_time is None or ts_sec < info.start_time:
        info.start_time = ts_sec
    if info.end_time is None or ts_sec > info.end_time:
        info.end_time = ts_sec


def extract_rosbags_msgdef(conn) -> str:
    """跨 rosbags 版本提取 connection 的 message_definition 文本"""
    msgdef = getattr(conn, 'msgdef', None)
    if msgdef is None:
        return ''
    # 新版：msgdef 是对象，含 .data 属性
    text = getattr(msgdef, 'data', None)
    if isinstance(text, str) and text:
        return text
    # 旧版：msgdef 直接是字符串
    if isinstance(msgdef, str):
        return msgdef
    return ''


def _fmt_exc(e: BaseException) -> str:
    """格式化异常"""
    text = str(e).strip()
    return f"{type(e).__name__}: {text}" if text else type(e).__name__


def parse_rosbags(bag_path: str, *, extract_messages: bool = True) -> BagInfo | None:
    """使用 rosbags 库解析"""
    from pathlib import Path
    from rosbags.rosbag1 import Reader  # pyright: ignore[reportMissingImports]

    info = BagInfo(bag_path=bag_path)
    try:
        with Reader(Path(io_path(bag_path))) as reader:
            for conn in reader.connections:
                if conn.topic not in info.topics:
                    info.topics[conn.topic] = TopicInfo(
                        name=conn.topic,
                        msg_type=conn.msgtype,
                        md5sum=getattr(conn, 'md5sum', ''),
                    )
                if conn.msgtype:
                    mdef_text = extract_rosbags_msgdef(conn)
                    if mdef_text:
                        info.connection_defs.setdefault(conn.msgtype, mdef_text)

            if reader.start_time is not None:
                info.start_time = reader.start_time / 1e9
            if reader.end_time is not None:
                info.end_time = reader.end_time / 1e9
            if info.start_time and info.end_time:
                info.duration = info.end_time - info.start_time

            if extract_messages:
                topic_counts: dict[str, int] = {}
                for conn, timestamp, rawdata in reader.messages():
                    ts_sec = timestamp / 1e9
                    nsec = int(timestamp % 1_000_000_000)
                    info.messages.append(BagMessage(
                        topic=conn.topic,
                        msg_type=conn.msgtype,
                        timestamp_sec=ts_sec,
                        timestamp_nsec=nsec,
                        conn_id=conn.id,
                        data=bytes(rawdata),
                        seq_index=len(info.messages),
                    ))
                    topic_counts[conn.topic] = topic_counts.get(conn.topic, 0) + 1
                    update_time_range(info, ts_sec)

                for name, cnt in topic_counts.items():
                    info.topics[name].msg_count = cnt
                info.message_count = len(info.messages)
                if info.start_time and info.end_time:
                    info.duration = info.end_time - info.start_time
            else:
                for conn in reader.connections:
                    mc = getattr(conn, 'msgcount', 0)
                    info.topics[conn.topic].msg_count = mc
                    info.message_count += mc

    except Exception as e:
        detail = _fmt_exc(e)
        out.detail(f"rosbags 读取 {os.path.basename(bag_path)} 失败：{detail}")
        info.error = f"rosbags 读取失败：{detail}"
        return info

    return info


def maybe_reindex(bag_path: str) -> tuple[str, bool]:
    """若 bag 缺索引则尝试重建"""
    if not needs_reindex(bag_path):
        return bag_path, False
    out.note(f"{os.path.basename(bag_path)} 索引缺失，正在重建...")
    fixed = reindex_bag(bag_path)
    if fixed:
        return fixed, True
    return bag_path, False


def prepare_bag_files(bag_files: list[str]) -> list[tuple[str, str, bool]]:
    """先检查全部 bag 索引，缺失则重建，再进入解析阶段
    返回 [(原始路径, 实际读取路径, 是否重建过索引), ...]
    """
    cleaned = [clean_path(p) for p in bag_files]
    if any(needs_reindex(p) for p in cleaned):
        out.title("[Bag 索引检查]")
    prepared: list[tuple[str, str, bool]] = []
    for bag_path in bag_files:
        bag_path = clean_path(bag_path)
        actual, reindexed = maybe_reindex(bag_path)
        prepared.append((bag_path, actual, reindexed))
    return prepared


def collect_reindexed_bag_paths(
    prepared: list[tuple[str, str, bool]],
) -> list[str]:
    """从 prepare_bag_files 结果中提取需清理的 .fixed.bag 临时文件路径"""
    paths: list[str] = []
    for bag_path, actual_path, was_reindexed in prepared:
        if not was_reindexed:
            continue
        if os.path.normcase(clean_path(actual_path)) == os.path.normcase(clean_path(bag_path)):
            continue
        paths.append(actual_path)
    return paths


def cleanup_reindexed_bags(paths: list[str]) -> None:
    """删除索引重建产生的 .fixed.bag 临时文件"""
    for path in paths:
        try:
            os.remove(io_path(path))
        except FileNotFoundError:
            pass
        except Exception as e:
            out.detail(f"删除临时 bag 失败 {path}：{e}")


def parse_bag(
    bag_path: str,
    *,
    extract_messages: bool = True,
    actual_path: str | None = None,
    was_reindexed: bool = False,
) -> BagInfo:
    """解析单个 bag；若已通过 prepare_bag_files 检查，传入 actual_path 跳过重复重建"""
    bag_path = clean_path(bag_path)
    if actual_path is None:
        actual_path, was_reindexed = maybe_reindex(bag_path)

    result = parse_rosbags(actual_path, extract_messages=extract_messages)
    if result is None:  # rosbags 模块本身不可用
        result = BagInfo(bag_path=bag_path, error="rosbags 库不可用，无法解析")
    result.bag_path = bag_path
    result.reindexed = was_reindexed
    return result


def find_bag_files(root_dir: str) -> list[str]:
    """递归搜索目录下所有 *.bag 文件"""
    from extractor import find_files_by_suffix
    return [
        p for p in find_files_by_suffix(root_dir, '.bag')
        if not os.path.basename(p).endswith('.fixed.bag')
    ]
