"""
扫描 topic_messages_decoded.jsonl，按 config.ANOMALY_RULES 中的表达式
逐条评估，命中即输出一条事件记录到 anomalies.jsonl。

规则结构：
    ANOMALY_RULES: dict[topic, dict[label, expr]]
    一帧消息会对该 topic 下的所有 (label, expr) 对求值，命中各产生一条独立事件记录。
"""

from __future__ import annotations

import json
import os
from datetime import datetime, timedelta, timezone
from typing import Any, Iterable

from extractor import io_path

_BEIJING_TZ = timezone(timedelta(hours=8))

# 表达式可用的内置函数白名单：禁止 import / open / exec / eval 等
_SAFE_BUILTINS: dict[str, Any] = {
    "len": len, "any": any, "all": all,
    "abs": abs, "min": min, "max": max, "sum": sum,
    "int": int, "float": float, "bool": bool, "str": str,
    "round": round,
    "True": True, "False": False, "None": None,
}


def to_beijing_iso_ms(unix_sec: float) -> str:
    """unix 秒 → 北京时间字符串（保留毫秒），例：2026-06-04 15:17:01.306"""
    dt = datetime.fromtimestamp(unix_sec, _BEIJING_TZ)
    return dt.strftime("%Y-%m-%d %H:%M:%S") + f".{dt.microsecond // 1000:03d}"


class _Rule:
    """已编译的单条命名规则；evaluate 返回 (hit: bool, error: str|None)"""

    __slots__ = ("topic", "label", "expr", "desc", "code")

    def __init__(
        self, topic: str, label: str, expr: str, desc: str | None = None,
    ) -> None:
        self.topic = topic
        self.label = label
        self.expr = expr
        self.desc = desc
        self.code = compile(expr, f"<ANOMALY_RULES[{topic!r}][{label!r}]>", "eval")

    def evaluate(self, record: dict) -> tuple[bool, str | None]:
        # 表达式上下文（与 jsonl 字段名严格对齐）：
        #   msg     - 反序列化后的消息字段 dict（与 jsonl `msg` 字段一致）
        #   data    - msg["data"]（单值消息便捷快捷变量）
        #   record  - 整条 record（含 topic / timestamp_sec / seq_index / msg / ...）
        msg = record.get("msg") or {}
        ctx = {
            "record": record,
            "msg": msg,
            "data": msg.get("data") if isinstance(msg, dict) else None,
        }
        try:
            return bool(eval(self.code, {"__builtins__": _SAFE_BUILTINS}, ctx)), None
        except Exception as e:
            return False, f"{type(e).__name__}: {e}"


def compile_rules(
    rules: dict[str, dict[str, Any]],
) -> dict[str, list[_Rule]]:
    """把 config.ANOMALY_RULES 编译为 {topic: [_Rule, ...]}；表达式语法错误立刻抛出。

    规则项支持两种写法（同一 topic 可混用）：
      1) 旧版：    label -> "data == 1"
      2) 新版：    label -> {"expr": "data == 1", "desc": "全局规划失败"}
    """
    out: dict[str, list[_Rule]] = {}
    for topic, sub in rules.items():
        if not sub:
            continue
        if not isinstance(sub, dict):
            raise TypeError(
                f"ANOMALY_RULES[{topic!r}] 应为 dict[label, expr|dict]，"
                f"实际为 {type(sub).__name__}"
            )
        compiled: list[_Rule] = []
        for label, item in sub.items():
            if isinstance(item, dict):
                expr = item.get("expr")
                if not isinstance(expr, str):
                    raise TypeError(
                        f"ANOMALY_RULES[{topic!r}][{label!r}] 缺少字符串 'expr' 字段"
                    )
                desc = item.get("desc")
                if desc is not None and not isinstance(desc, str):
                    raise TypeError(
                        f"ANOMALY_RULES[{topic!r}][{label!r}].desc 应为字符串，"
                        f"实际为 {type(desc).__name__}"
                    )
            elif isinstance(item, str):
                expr, desc = item, None
            else:
                raise TypeError(
                    f"ANOMALY_RULES[{topic!r}][{label!r}] 应为 str 或 dict，"
                    f"实际为 {type(item).__name__}"
                )
            compiled.append(_Rule(topic, label, expr, desc))
        out[topic] = compiled
    return out


def _build_anomaly_record(
    start_record: dict,
    rule: _Rule,
    bag_label: str | None,
    *,
    end_timestamp_sec: float | None,
    end_seq_index: int | None,
    frame_count: int,
    still_active: bool,
) -> dict:
    """事件区间记录：扫描元信息（bag/label/rule/区间元信息）置前，
    原 record（=事件起始帧的整条 jsonl 行）一字不动追加在后。
    duration_sec = end_timestamp_sec - start_timestamp_sec；单帧事件 duration_sec = 0。
    """
    start_ts = start_record.get("timestamp_sec")
    duration_sec: float | None = None
    if isinstance(start_ts, (int, float)) and isinstance(end_timestamp_sec, (int, float)):
        duration_sec = round(end_timestamp_sec - start_ts, 6)
    record: dict[str, Any] = {
        "bag": bag_label,
        "label": rule.label,
        "desc": rule.desc,
        "rule": rule.expr,
        "beijing_time": to_beijing_iso_ms(start_ts) if isinstance(start_ts, (int, float)) else None,
        "end_beijing_time": (
            to_beijing_iso_ms(end_timestamp_sec)
            if isinstance(end_timestamp_sec, (int, float)) else None
        ),
        "end_timestamp_sec": end_timestamp_sec,
        "end_seq_index": end_seq_index,
        "duration_sec": duration_sec,
        "frame_count": frame_count,
        "still_active": still_active,
    }
    record.update(start_record)
    return record


def scan_decoded_jsonl(
    decoded_jsonl_path: str,
    rules: dict[str, dict[str, str]],
    *,
    bag_label: str | None = None,
) -> tuple[list[dict], dict[str, Any]]:
    """扫描一份解码后的 jsonl，返回 (anomaly_records, stats)。

    采用 **事件区间** 语义（rising / falling 配对成一次完整事件）：
        - 每个 (topic, label) 独立维护"上一帧是否命中"
        - rising edge（False→True）：开启新事件，记录起始帧
        - 持续命中（True→True）：刷新事件最后命中的 ts/seq，累加 frame_count
        - falling edge（True→False）：关闭事件，连同 end_timestamp_sec / duration_sec 写一条记录
        - 文件末尾仍命中的事件写入并标记 still_active=True

    首帧命中视作隐式 False→True 的跳变，会开启新事件。
    求值出错那一帧不更新内部状态，避免误把状态 reset 成 False。
    bag 之间天然独立（每 bag 单独调用一次本函数）。

    输出 anomalies 按事件起始时间排序，便于阅读。

    stats 字段：
        scanned             - 总扫描行数
        matched             - 异常事件总数（一段连续命中算一次）
        matched_msgs        - 含至少一次跳变的不同消息帧数
        raw_hits            - 原始命中帧次（= sum of frame_count）
        still_active_events - 扫描结束时仍未恢复的事件数
        skipped_topic       - topic 未在 rules 配置中
        eval_errors         - 表达式求值出错次数（按 topic 分桶）
        error_samples       - 前 3 条求值错误明细
        per_topic_hit       - 各 topic 事件数
        per_label_hit       - 各 (topic, label) 事件数
    """
    compiled = compile_rules(rules)
    anomalies: list[dict] = []
    stats: dict[str, Any] = {
        "scanned": 0,
        "matched": 0,
        "matched_msgs": 0,
        "raw_hits": 0,
        "still_active_events": 0,
        "skipped_topic": {},
        "eval_errors": {},
        "error_samples": [],
        "per_topic_hit": {},
        "per_label_hit": {},
    }

    last_hit: dict[str, bool] = {}
    open_events: dict[str, dict[str, Any]] = {}

    def _close_event(key: str, *, still_active: bool) -> None:
        ev = open_events.pop(key, None)
        if ev is None:
            return
        anomalies.append(_build_anomaly_record(
            ev["start_record"], ev["rule"], bag_label,
            end_timestamp_sec=ev["last_ts"],
            end_seq_index=ev["last_seq"],
            frame_count=ev["frame_count"],
            still_active=still_active,
        ))
        if still_active:
            stats["still_active_events"] += 1

    with open(io_path(decoded_jsonl_path), "r", encoding="utf-8") as f:
        for line in f:
            line = line.strip()
            if not line:
                continue
            stats["scanned"] += 1
            try:
                record = json.loads(line)
            except Exception:
                continue
            topic = record.get("topic")
            topic_rules = compiled.get(topic)
            if not topic_rules:
                stats["skipped_topic"][topic] = stats["skipped_topic"].get(topic, 0) + 1
                continue
            edge_count = 0
            for rule in topic_rules:
                hit, err = rule.evaluate(record)
                if err is not None:
                    stats["eval_errors"][topic] = stats["eval_errors"].get(topic, 0) + 1
                    if len(stats["error_samples"]) < 3:
                        stats["error_samples"].append({
                            "bag": bag_label, "topic": topic,
                            "label": rule.label, "rule": rule.expr,
                            "seq_index": record.get("seq_index"),
                            "error": err,
                        })
                    continue

                key = f"{topic}::{rule.label}"
                prev = last_hit.get(key, False)
                last_hit[key] = hit

                if hit:
                    stats["raw_hits"] += 1
                    if not prev:
                        stats["matched"] += 1
                        edge_count += 1
                        stats["per_topic_hit"][topic] = stats["per_topic_hit"].get(topic, 0) + 1
                        stats["per_label_hit"][key] = stats["per_label_hit"].get(key, 0) + 1
                        open_events[key] = {
                            "start_record": record,
                            "rule": rule,
                            "last_ts": record.get("timestamp_sec"),
                            "last_seq": record.get("seq_index"),
                            "frame_count": 1,
                        }
                    else:
                        ev = open_events[key]
                        ev["last_ts"] = record.get("timestamp_sec")
                        ev["last_seq"] = record.get("seq_index")
                        ev["frame_count"] += 1
                else:
                    if prev:
                        _close_event(key, still_active=False)
            if edge_count:
                stats["matched_msgs"] += 1

    for key in list(open_events.keys()):
        _close_event(key, still_active=True)

    def _sort_key(rec: dict) -> tuple:
        ts = rec.get("timestamp_sec")
        return (
            ts if isinstance(ts, (int, float)) else float("inf"),
            rec.get("seq_index") or 0,
        )
    anomalies.sort(key=_sort_key)

    return anomalies, stats


def write_anomalies_jsonl(anomalies: Iterable[dict], output_dir: str) -> str:
    """写 anomalies.jsonl，返回最终文件路径（0 条也会建空文件，便于下游脚本一致处理）"""
    os.makedirs(io_path(output_dir), exist_ok=True)
    path = os.path.join(output_dir, "anomalies.jsonl")
    with open(io_path(path), "w", encoding="utf-8") as f:
        for rec in anomalies:
            f.write(json.dumps(rec, ensure_ascii=False) + "\n")
    return path


def scan_and_write(
    decoded_jsonl_path: str,
    output_dir: str,
    rules: dict[str, dict[str, str]],
    *,
    bag_label: str | None = None,
) -> tuple[str, dict[str, Any]]:
    """便捷入口：扫描 + 写文件，返回 (anomalies_path, stats)"""
    anomalies, stats = scan_decoded_jsonl(decoded_jsonl_path, rules, bag_label=bag_label)
    path = write_anomalies_jsonl(anomalies, output_dir)
    return path, stats
