"""HTML 报告生成：会话级测试概览 + 异常类型占比 + 异常事件明细。
报告内容：
  1) 测试概览：累计 bag 时长、墙钟跨度（最早起始 ~ 最晚结束）、bag 数、消息总数
  2) 异常类型占比：按 (topic, label) 聚合，列出次数、占比、累计持续、最长单次、未恢复数
  3) 异常事件明细：每条事件的起始/结束北京时间、持续时间、帧数、规则、状态
"""

from __future__ import annotations

import html
import http.server
import os
import threading
import webbrowser
from collections import defaultdict
from datetime import datetime
from typing import Any, Iterable

from anomaly import to_beijing_iso_ms
from bag_parser import BagInfo
from extractor import io_path, log_output_subdir




def _summarize_bags(bag_infos: list[BagInfo]) -> dict[str, Any]:
    """汇总 bag 时间相关信息 + 单 bag 元数据
    total_duration: 各 bag duration 累加
    bags: 每条含 bag_key、bag_name、duration、message_count、start_time
    """
    valid = [b for b in bag_infos if not b.error]
    starts = [b.start_time for b in valid if b.start_time]
    ends = [b.end_time for b in valid if b.end_time]

    bag_rows: list[dict[str, Any]] = []
    for b in bag_infos:
        bag_rows.append({
            "bag_key": log_output_subdir(b.bag_path),
            "bag_name": b.bag_name,
            "duration": b.duration,
            "message_count": b.message_count,
            "start_time": b.start_time,
            "end_time": b.end_time,
            "error": b.error,
        })
    bag_rows.sort(key=lambda r: (r["start_time"] or float("inf"), r["bag_name"]))

    return {
        "bag_count": len(bag_infos),
        "valid_count": len(valid),
        "error_count": sum(1 for b in bag_infos if b.error),
        "message_count": sum(b.message_count for b in valid),
        "total_duration": sum((b.duration or 0.0) for b in valid),
        "earliest_start": min(starts) if starts else None,
        "latest_end": max(ends) if ends else None,
        "bags": bag_rows,
    }


def _summarize_anomalies(
    anomalies: list[dict],
    all_rule_keys: list[tuple[str, str]] | None = None,
) -> dict[str, Any]:
    """按 topic, label 聚合，次数从多到少排，便于阅读。
    all_rule_keys: 规则配置里全部的 topic, label
    """
    total = len(anomalies)
    groups: dict[tuple[str | None, str | None], dict[str, Any]] = defaultdict(
        lambda: {"count": 0, "total_duration": 0.0, "max_duration": 0.0,
                 "active": 0, "frame_count": 0}
    )
    for ev in anomalies:
        g = groups[(ev.get("topic"), ev.get("label"))]
        g["count"] += 1
        d = float(ev.get("duration_sec") or 0.0)
        g["total_duration"] += d
        if d > g["max_duration"]:
            g["max_duration"] = d
        g["frame_count"] += int(ev.get("frame_count") or 0)
        if ev.get("still_active"):
            g["active"] += 1

    # 用规则配置里所有 topic, label 兜底，确保"配置了但 0 次"的种类也出现
    if all_rule_keys:
        for key in all_rule_keys:
            if key not in groups:
                groups[key]

    rows: list[dict[str, Any]] = []
    for (topic, label), g in groups.items():
        rows.append({
            "topic": topic,
            "label": label,
            "count": g["count"],
            "ratio": (g["count"] / total) if total else 0.0,
            "total_duration": g["total_duration"],
            "max_duration": g["max_duration"],
            "frame_count": g["frame_count"],
            "active": g["active"],
        })
    rows.sort(key=lambda r: (-r["count"], r["topic"] or "", r["label"] or ""))
    return {
        "total": total,
        "kinds": len(rows),
        "kinds_hit": sum(1 for r in rows if r["count"] > 0),
        "active_total": sum(1 for ev in anomalies if ev.get("still_active")),
        "rows": rows,
    }


# 颜色调色板（按聚合顺序固定，时间轴/donut/bag 表共用）

_PALETTE: tuple[str, ...] = (
    "#3b82f6", "#ef4444", "#10b981", "#f59e0b", "#8b5cf6",
    "#ec4899", "#06b6d4", "#84cc16", "#f97316", "#6366f1",
)


def _build_color_map(rows: list[dict]) -> dict[tuple[str | None, str | None], str]:
    """rows 已按次数从多到少排好，按顺序取色，最常出现的异常拿到首选颜色"""
    return {
        (r["topic"], r["label"]): _PALETTE[i % len(_PALETTE)]
        for i, r in enumerate(rows)
    }



def _esc(v: Any) -> str:
    return html.escape("" if v is None else str(v), quote=True)


def _fmt_duration(sec: float | None) -> str:
    if sec is None:
        return "—"
    sec = float(sec)
    if sec < 0.001:
        return "<1 ms"
    if sec < 1:
        return f"{sec*1000:.0f} ms"
    h, rem = divmod(sec, 3600)
    m, s = divmod(rem, 60)
    if h >= 1:
        return f"{int(h)}h {int(m)}m {s:.1f}s"
    if m >= 1:
        return f"{int(m)}m {s:.1f}s"
    return f"{s:.2f}s"


def _fmt_pct(x: float) -> str:
    return f"{x * 100:.1f}%"


def _fmt_unix_to_beijing(ts: float | None) -> str:
    if not isinstance(ts, (int, float)):
        return "—"
    return to_beijing_iso_ms(ts)



_CSS = """
:root {
  --fg:#1f2937; --muted:#6b7280; --bg:#f8fafc; --card:#ffffff;
  --border:#e5e7eb; --accent:#2563eb; --warn:#d97706; --bad:#dc2626; --ok:#16a34a;
}
* { box-sizing: border-box; }
body { margin:0; padding:24px; font: 14px/1.55 -apple-system, "Segoe UI", "PingFang SC",
       "Microsoft YaHei", sans-serif; color:var(--fg); background:var(--bg); }
h1 { font-size: 22px; margin: 0 0 4px; }
h2 { font-size: 16px; margin: 28px 0 12px; padding-bottom:6px; border-bottom:1px solid var(--border); }
.muted { color: var(--muted); }
.subtitle { color: var(--muted); font-size: 12px; margin-bottom: 24px; }
.grid { display: grid; grid-template-columns: repeat(auto-fit, minmax(180px, 1fr));
        gap: 12px; }
.card { background: var(--card); border: 1px solid var(--border); border-radius: 10px;
        padding: 14px 16px; }
.card .label { color: var(--muted); font-size: 12px; }
.card .value { font-size: 22px; font-weight: 600; margin-top: 4px; line-height: 1.2; }
.card .sub { color: var(--muted); font-size: 12px; margin-top: 4px; }
table { width: 100%; border-collapse: collapse; background: var(--card);
        border: 1px solid var(--border); border-radius: 10px; overflow: hidden; }
th, td { padding: 8px 12px; text-align: left; border-bottom: 1px solid var(--border);
         vertical-align: top; }
th { background: #f1f5f9; font-weight: 600; font-size: 12px; color: #334155;
     position: sticky; top: 0; }
tr:last-child td { border-bottom: none; }
td.num, th.num { text-align: right; font-variant-numeric: tabular-nums; }
.bar { display:inline-block; height:6px; background: var(--accent); border-radius:3px;
       vertical-align: middle; margin-left: 6px; opacity: .8; }
.badge { display: inline-block; padding: 1px 8px; border-radius: 999px;
         font-size: 11px; font-weight: 600; }
.badge.ok   { background:#dcfce7; color:#166534; }
.badge.warn { background:#fef3c7; color:#92400e; }
.badge.bad  { background:#fee2e2; color:#991b1b; }
.code { font: 12px/1.4 ui-monospace, "Cascadia Code", Consolas, monospace;
        color:#334155; background:#f1f5f9; padding:1px 6px; border-radius:4px;
        white-space: nowrap; }
/* 异常明细单元格内的"判定依据"小字 */
.rule-desc { font-size: 11px; line-height: 1.5; color: var(--muted);
             margin-top: 2px; max-width: 260px; }
.rule { font: 11px/1.4 ui-monospace, "Cascadia Code", Consolas, monospace;
        color: var(--muted); margin-top: 2px; word-break: break-all;
        max-width: 260px; }
.footer { color: var(--muted); font-size: 12px; margin-top: 32px; text-align: center; }
.empty { color: var(--muted); padding: 16px; text-align: center; background: var(--card);
         border:1px dashed var(--border); border-radius:10px; }

/* —— 两栏布局：左 donut / 右 bag 表 —— */
.two-col { display: grid; grid-template-columns: minmax(280px, 1fr) minmax(360px, 1.4fr);
           gap: 16px; align-items: stretch; }
@media (max-width: 920px) { .two-col { grid-template-columns: 1fr; } }

/* —— 通用面板（容纳 svg + 内容，与 .card 视觉一致但允许内边距更紧凑） —— */
.panel { background: var(--card); border: 1px solid var(--border); border-radius: 10px;
         padding: 14px 16px; }
.panel h3 { font-size: 13px; margin: 0 0 10px; color: #334155;
            display:flex; align-items:baseline; gap:8px; }
.panel h3 .count { color: var(--muted); font-weight: 500; font-size: 12px; }

/* —— 异常时间分布表（按 bag 分组）：主行 + 末列嵌套迷你事件表 —— */
.timeline-table { table-layout: auto; }
.timeline-table > tbody > tr > td { vertical-align: top; }
.timeline-table .ev-mini { width: 100%; border: none; border-radius: 6px;
                           background: #fafbfc; box-shadow: none; }
.timeline-table .ev-mini td { padding: 4px 10px; border-bottom: 1px dashed #e2e8f0;
                              font-size: 12px; line-height: 1.6;
                              font-variant-numeric: tabular-nums; }
.timeline-table .ev-mini tr:last-child td { border-bottom: none; }
.timeline-table .ev-mini tr:hover td { background: #f1f5f9; }

/* —— 异常类型统计（环形图 + 图例） —— */
.donut-wrap { display:flex; align-items:center; gap:18px; }
.donut-wrap svg { flex: 0 0 auto; }
.donut-center-num { font-size: 22px; font-weight: 700; fill: var(--fg); }
.donut-center-label { font-size: 11px; fill: var(--muted); }
.legend { font-size: 12px; line-height: 1.9; flex: 1 1 auto; min-width: 0; }
.legend .row { display: flex; justify-content: space-between; gap: 10px;
               border-bottom: 1px dashed var(--border); padding: 2px 0; }
.legend .row:last-child { border-bottom: none; }
.legend .name { display: flex; align-items: center; gap: 6px; min-width: 0;
                white-space: nowrap; overflow: hidden; text-overflow: ellipsis; }
.legend .dot { width: 10px; height: 10px; border-radius: 2px; flex: 0 0 auto; }
.legend .num { color: var(--muted); font-variant-numeric: tabular-nums; flex: 0 0 auto; }
.legend .row.zero .name { color: var(--muted); }
.legend .row.zero .num { color: #cbd5e1; }

/* —— 异常类型占比表里的 0 次行：底色淡一点，与命中行视觉区分 —— */
tr.zero td { background: #fafafa; color: var(--muted); }
tr.zero td .code { background: #f8fafc; color: #94a3b8; }

/* —— PCM 识别文本：长文本用 <details> 展开 —— */
details > summary { cursor: pointer; outline: none; list-style: none; color: var(--fg); }
details > summary::-webkit-details-marker { display: none; }
details > summary::before { content: "▸ "; color: var(--muted); }
details[open] > summary::before { content: "▾ "; }
.asr-full { background: #f8fafc; padding: 8px 12px; border-radius: 6px;
            white-space: pre-wrap; word-break: break-word; margin: 6px 0 0;
            color: #334155; font-size: 13px; line-height: 1.6;
            max-height: 320px; overflow: auto;
            font-family: -apple-system, "PingFang SC", "Microsoft YaHei", sans-serif; }

/* —— Bag 表里 label 徽章上色（颜色由内联 style 传入） —— */
.label-pill { display: inline-block; padding: 1px 8px; border-radius: 999px;
              font-size: 11px; font-weight: 600; color: #fff;
              margin: 1px 2px 1px 0; line-height: 1.6; vertical-align: middle; }
.bag-name { font-family: ui-monospace,Consolas,monospace; font-size: 12px; color:#334155; }

/* —— Bag 统计表：标题与内容统一左对齐，加大列间距 —— */
.bag-stats th, .bag-stats td { text-align: left; padding: 10px 16px; }
.bag-stats th:first-child, .bag-stats td:first-child { padding-left: 14px; }
.bag-stats td.lnum, .bag-stats th.lnum { font-variant-numeric: tabular-nums; }
"""


def _render_overview(bag_summary: dict, anom_summary: dict) -> str:
    cards = [
        _card(
            "累计测试时长",
            _fmt_duration(bag_summary["total_duration"]),
        ),
        _card(
            "总消息数",
            f"{bag_summary['message_count']:,}",
            sub=f"总计{bag_summary['valid_count']} 个 bag",
        ),
        _card(
            "Bag 数",
            f"{bag_summary['valid_count']}",
            sub=(f"+{bag_summary['error_count']} 解析失败"
                 if bag_summary['error_count'] else "全部解析成功"),
        ),
        _card(
            "异常事件总数",
            f"{anom_summary['total']}",
            sub=f"{anom_summary['kinds']} 种类型"
                + (f" · 未恢复 {anom_summary['active_total']}"
                   if anom_summary['active_total'] else ""),
        ),
    ]
    return f'<section><div class="grid">{"".join(cards)}</div></section>'


def _card(label: str, value: str, *, sub: str = "") -> str:
    sub_html = f'<div class="sub">{_esc(sub)}</div>' if sub else ""
    return (
        f'<div class="card">'
        f'<div class="label">{_esc(label)}</div>'
        f'<div class="value">{_esc(value)}</div>'
        f'{sub_html}</div>'
    )


def _render_timeline(
    anomalies: list[dict],
    bag_summary: dict,
    color_map: dict[tuple[str | None, str | None], str],
) -> str:
    """每个 bag 一行：bag 名 · 起始 · 结束 · 持续 · 该 bag 内的异常事件迷你表"""
    bags = bag_summary.get("bags") or []
    if not bags:
        return ('<div class="panel">'
                '<h3>异常时间分布</h3>'
                '<div class="empty">无可用 bag 数据</div></div>')

    # 按 bag_key 分桶事件并按起始时间排序
    by_bag: dict[str, list[dict]] = defaultdict(list)
    for ev in anomalies:
        bk = ev.get("bag")
        if bk:
            by_bag[bk].append(ev)
    for evs in by_bag.values():
        evs.sort(key=lambda e: e.get("timestamp_sec") or float("inf"))

    rows: list[str] = []
    for b in bags:
        bk = b["bag_key"]
        evs = by_bag.get(bk, [])
        if b.get("error"):
            ev_cell = '<span class="badge bad">解析失败</span>'
            start_cell = end_cell = dur_cell = '<span class="muted">—</span>'
        else:
            start_cell = _esc(_fmt_unix_to_beijing(b.get("start_time")))
            end_cell = _esc(_fmt_unix_to_beijing(b.get("end_time")))
            dur_cell = _esc(_fmt_duration(b.get("duration")))
            ev_cell = _render_event_minitable(evs, color_map)

        rows.append(
            "<tr>"
            f'<td><span class="bag-name">{_esc(b["bag_name"])}</span></td>'
            f'<td class="lnum">{start_cell}</td>'
            f'<td class="lnum">{end_cell}</td>'
            f'<td class="lnum">{dur_cell}</td>'
            f'<td>{ev_cell}</td>'
            "</tr>"
        )

    ev_total = sum(len(by_bag.get(b["bag_key"], [])) for b in bags)
    return (
        '<div class="panel">'
        f'<h3>异常时间分布 '
        f'<span class="count">（按 bag 分组，共 {ev_total} 条事件）</span></h3>'
        '<table class="bag-stats timeline-table"><thead><tr>'
        '<th>Bag</th><th>开始时间</th><th>结束时间</th>'
        '<th>持续</th><th>异常事件</th>'
        '</tr></thead><tbody>'
        + "".join(rows) +
        '</tbody></table></div>'
    )


def _render_event_minitable(
    evs: list[dict],
    color_map: dict[tuple[str | None, str | None], str],
) -> str:
    """单元格内嵌的异常事件迷你表（精简到 3 列：异常 / 开始 / 结束）。"""
    if not evs:
        return '<span class="muted">无异常</span>'
    lines: list[str] = []
    for ev in evs:
        color = color_map.get((ev.get("topic"), ev.get("label")), _PALETTE[0])
        active = ev.get("still_active")
        end_text = (
            '<span class="muted">仍在异常中</span>'
            if active else _esc(ev.get("end_beijing_time") or "—")
        )
        dot = (
            f'<span style="display:inline-block;width:8px;height:8px;'
            f'border-radius:2px;background:{color};margin-right:6px;'
            f'vertical-align:middle;"></span>'
        )
        lines.append(
            "<tr>"
            f'<td>{dot}<b>{_esc(ev.get("label"))}</b></td>'
            f'<td class="lnum">{_esc(ev.get("beijing_time") or "—")}</td>'
            f'<td class="lnum">{end_text}</td>'
            "</tr>"
        )
    return (
        f'<table class="ev-mini"><tbody>'
        f'{"".join(lines)}</tbody></table>'
    )


def _render_donut(
    anom_summary: dict,
    color_map: dict[tuple[str | None, str | None], str],
) -> str:
    # 仅展示命中种类，0 次的类型不进入图表
    rows = [r for r in anom_summary["rows"] if r["count"] > 0]
    total = anom_summary["total"]
    if not rows or total == 0:
        return ('<div class="panel">'
                '<h3>异常类型统计</h3>'
                '<div class="empty">暂无事件</div></div>')

    # SVG 环形：圆心 (R,R)，圆环用 stroke 实现，旋转 -90° 让起点回到 12 点方向
    R = 70.0
    SW = 22.0          # stroke-width
    r_circle = R - SW / 2
    C = 2 * 3.141592653589793 * r_circle

    segs: list[str] = []
    accum_pct = 0.0
    for r in rows:
        pct = r["ratio"]
        if pct <= 0:
            continue
        seg_len = pct * C
        offset = -accum_pct * C
        color = color_map.get((r["topic"], r["label"]), _PALETTE[0])
        segs.append(
            f'<circle cx="{R:g}" cy="{R:g}" r="{r_circle:g}" '
            f'fill="none" stroke="{color}" stroke-width="{SW:g}" '
            f'stroke-dasharray="{seg_len:g} {C - seg_len:g}" '
            f'stroke-dashoffset="{offset:g}"/>'
        )
        accum_pct += pct

    legend: list[str] = []
    for r in rows:
        color = color_map.get((r["topic"], r["label"]), _PALETTE[0])
        legend.append(
            '<div class="row">'
            f'<span class="name">'
            f'<span class="dot" style="background:{color}"></span>'
            f'{_esc(r["label"])}'
            f'</span>'
            f'<span class="num">{r["count"]} · {_fmt_pct(r["ratio"])}</span>'
            '</div>'
        )

    svg = (
        f'<svg viewBox="0 0 {2 * R:g} {2 * R:g}" width="160" height="160" '
        'xmlns="http://www.w3.org/2000/svg" '
        f'style="transform: rotate(-90deg); transform-origin: 50% 50%;">'
        f'<circle cx="{R:g}" cy="{R:g}" r="{r_circle:g}" fill="none" '
        f'stroke="#f1f5f9" stroke-width="{SW:g}"/>'
        + "".join(segs) +
        '</svg>'
    )
    # 中心数字单独一层（不旋转）
    overlay = (
        f'<svg viewBox="0 0 {2 * R:g} {2 * R:g}" width="160" height="160" '
        'xmlns="http://www.w3.org/2000/svg" '
        'style="position:absolute; left:0; top:0; pointer-events:none;">'
        f'<text class="donut-center-num" x="{R:g}" y="{R:g}" '
        'text-anchor="middle" dominant-baseline="middle">'
        f'{total}</text>'
        f'<text class="donut-center-label" x="{R:g}" y="{R + 18:g}" '
        'text-anchor="middle">异常事件</text>'
        '</svg>'
    )
    donut_html = (
        f'<div style="position:relative; width:160px; height:160px; flex:0 0 auto;">'
        f'{svg}{overlay}</div>'
    )

    return (
        '<div class="panel">'
        f'<h3>异常类型统计 <span class="count">'
        f'（{len(rows)} 种 · 共 {total} 次）</span></h3>'
        '<div class="donut-wrap">'
        + donut_html
        + f'<div class="legend">{"".join(legend)}</div>'
        '</div></div>'
    )


def _bag_anomaly_index(
    anomalies: list[dict],
) -> dict[str, dict[str, Any]]:
    """按 bag_key 把事件分桶；同时记录该 bag 命中的 (topic,label) 集合，去重保序。"""
    out: dict[str, dict[str, Any]] = {}
    for ev in anomalies:
        bk = ev.get("bag")
        if not bk:
            continue
        slot = out.setdefault(bk, {"count": 0, "labels": [], "active": 0,
                                   "_seen": set()})
        slot["count"] += 1
        if ev.get("still_active"):
            slot["active"] += 1
        key = (ev.get("topic"), ev.get("label"))
        if key not in slot["_seen"]:
            slot["_seen"].add(key)
            slot["labels"].append(key)
    return out


def _render_bag_table(
    bag_summary: dict,
    anomalies: list[dict],
    color_map: dict[tuple[str | None, str | None], str],
) -> str:
    bags = bag_summary["bags"]
    if not bags:
        return ('<div class="panel">'
                '<h3>Bag 统计</h3>'
                '<div class="empty">无 Bag 数据</div></div>')

    idx = _bag_anomaly_index(anomalies)
    rows: list[str] = []
    for i, b in enumerate(bags, 1):
        info = idx.get(b["bag_key"], {"count": 0, "labels": [], "active": 0})
        count = info["count"]
        label_keys = info["labels"]
        if label_keys:
            label_html = "".join(
                f'<span class="label-pill" '
                f'style="background:{color_map.get(k, _PALETTE[0])}">'
                f'{_esc(k[1])}</span>'
                for k in label_keys
            )
        else:
            label_html = '<span class="muted">—</span>'

        if b["error"]:
            count_cell = '<span class="badge bad">解析失败</span>'
            duration_cell = "—"
            msg_cell = "—"
        else:
            active_tail = (
                f' <span class="badge bad">未恢复 {info["active"]}</span>'
                if info["active"] else ""
            )
            count_cell = (f'<b>{count}</b>{active_tail}'
                          if count else '<span class="muted">0</span>')
            duration_cell = _esc(_fmt_duration(b["duration"]))
            msg_cell = f'{b["message_count"]:,}'

        rows.append(
            "<tr>"
            f'<td class="lnum">{i}</td>'
            f'<td><span class="bag-name">{_esc(b["bag_name"])}</span></td>'
            f'<td class="lnum">{duration_cell}</td>'
            f'<td class="lnum">{msg_cell}</td>'
            f'<td class="lnum">{count_cell}</td>'
            f'<td>{label_html}</td>'
            "</tr>"
        )

    return (
        '<div class="panel">'
        f'<h3>Bag 统计 <span class="count">（{len(bags)} 个）</span></h3>'
        '<table class="bag-stats"><thead><tr>'
        '<th>#</th><th>Bag 名称</th>'
        '<th>时长</th><th>消息数</th>'
        '<th>异常次数</th><th>异常类型</th>'
        '</tr></thead><tbody>'
        + "".join(rows) +
        '</tbody></table></div>'
    )



def _render_asr_section(asr_results: list[dict] | None) -> str:
    if not asr_results:
        return ""
    ok = sum(1 for r in asr_results if r.get("success"))
    fail = len(asr_results) - ok
    # 成功在前，失败靠后
    sorted_results = sorted(asr_results, key=lambda r: not r.get("success"))

    rows: list[str] = []
    for i, r in enumerate(sorted_results, 1):
        rel = r.get("rel") or os.path.basename(r.get("file") or "")
        if not r.get("success"):
            rows.append(
                '<tr class="zero">'
                f'<td class="lnum">{i}</td>'
                f'<td><span class="bag-name">{_esc(rel)}</span></td>'
                '<td class="lnum"><span class="muted">—</span></td>'
                f'<td><span class="muted">{_esc(r.get("error", "") or "未知错误")}</span></td>'
                '<td><span class="badge bad">失败</span></td>'
                '</tr>'
            )
            continue

        text = (r.get("text") or "").strip()
        duration = r.get("duration")
        if not text:
            text_html = '<span class="muted">（空）</span>'
        elif len(text) <= 80:
            text_html = _esc(text)
        else:
            preview = text[:80] + "…"
            text_html = (
                '<details>'
                f'<summary>{_esc(preview)}</summary>'
                f'<pre class="asr-full">{_esc(text)}</pre>'
                '</details>'
            )
        rows.append(
            '<tr>'
            f'<td class="lnum">{i}</td>'
            f'<td><span class="bag-name">{_esc(rel)}</span></td>'
            f'<td class="lnum">{_esc(_fmt_duration(duration))}</td>'
            f'<td>{text_html}</td>'
            '<td><span class="badge ok">成功</span></td>'
            '</tr>'
        )

    title_count = f"{ok} 成功" + (f" · {fail} 失败" if fail else "")
    return (
        '<div class="panel" style="margin-top:16px;">'
        f'<h3>PCM 语音识别 <span class="count">（{title_count}）</span></h3>'
        '<table class="bag-stats"><thead><tr>'
        '<th>#</th><th>文件</th>'
        '<th>时长</th><th>识别文本</th><th>状态</th>'
        '</tr></thead><tbody>'
        + "".join(rows) +
        '</tbody></table></div>'
    )


def _render_anomaly_list(
    anomalies: list[dict],
    color_map: dict[tuple[str | None, str | None], str],
) -> str:
    if not anomalies:
        return ('<h2>异常事件明细</h2>'
                '<div class="empty">暂无事件</div>')
    body: list[str] = []
    for i, ev in enumerate(anomalies, 1):
        active = ev.get("still_active")
        status_html = (
            '<span class="badge bad">未恢复</span>'
            if active else '<span class="badge ok">已恢复</span>'
        )
        end_text = (
            _esc(ev.get("end_beijing_time") or "—")
            if not active else '<span class="muted">仍在异常中</span>'
        )
        # 色点与 donut/时间轴/bag 表统一颜色映射
        color = color_map.get((ev.get("topic"), ev.get("label")), _PALETTE[0])
        dot = (
            f'<span style="display:inline-block;width:8px;height:8px;'
            f'border-radius:2px;background:{color};margin-right:6px;'
            f'vertical-align:middle;"></span>'
        )
        # 异常依据：优先取 config 里配置的中文 desc（普通字体）；缺失才回退到表达式（等宽）
        desc_text = ev.get("desc")
        rule_text = ev.get("rule")
        if desc_text:
            rule_html = f'<div class="rule-desc">{_esc(desc_text)}</div>'
        elif rule_text:
            rule_html = f'<div class="rule">{_esc(rule_text)}</div>'
        else:
            rule_html = ""
        body.append(
            "<tr>"
            f'<td class="num">{i}</td>'
            f'<td>{_esc(ev.get("beijing_time") or "—")}</td>'
            f'<td>{end_text}</td>'
            f'<td class="num">{_esc(_fmt_duration(ev.get("duration_sec")))}</td>'
            f'<td class="num">{int(ev.get("frame_count") or 0):,}</td>'
            f'<td>{dot}<b>{_esc(ev.get("label"))}</b>{rule_html}</td>'
            f'<td><span class="code">{_esc(ev.get("topic"))}</span></td>'
            f'<td class="muted">{_esc(ev.get("bag"))}</td>'
            f'<td>{status_html}</td>'
            "</tr>"
        )
    return (
        f'<h2>异常事件明细 <span class="muted">（{len(anomalies)} 条）</span></h2>'
        '<table><thead><tr>'
        '<th class="num">#</th>'
        '<th>开始时间</th><th>结束时间</th>'
        '<th class="num">持续</th><th class="num">帧数</th>'
        '<th>异常 / 依据</th><th>Topic</th><th>Bag</th><th>状态</th>'
        '</tr></thead><tbody>'
        + "".join(body) +
        '</tbody></table>'
    )


def _render_html(
    *,
    bag_summary: dict,
    anom_summary: dict,
    anomalies: list[dict],
    asr_results: list[dict] | None,
    input_path: str | None,
    process_mode: str | None,
    generated_at: str,
) -> str:
    header_lines = []
    if input_path:
        header_lines.append(f"输入：{_esc(input_path)}")
    if process_mode:
        header_lines.append(f"模式：{_esc(process_mode)}")
    subtitle = " · ".join(header_lines) if header_lines else ""

    color_map = _build_color_map(anom_summary["rows"])

    return (
        '<!doctype html><html lang="zh-CN"><head>'
        '<meta charset="utf-8">'
        '<meta name="viewport" content="width=device-width,initial-scale=1">'
        '<title>日志解析报告</title>'
        f'<style>{_CSS}</style></head><body>'
        '<h1>日志解析报告</h1>'
        f'<div class="subtitle">生成时间：{_esc(generated_at)}'
        + (f' · {subtitle}' if subtitle else '') +
        '</div>'
        + _render_overview(bag_summary, anom_summary)
        + '<div style="margin-top:16px">'
        + _render_timeline(anomalies, bag_summary, color_map)
        + '</div>'
        + '<div class="two-col" style="margin-top:16px">'
        + _render_donut(anom_summary, color_map)
        + _render_bag_table(bag_summary, anomalies, color_map)
        + '</div>'
        + _render_anomaly_list(anomalies, color_map)
        + _render_asr_section(asr_results)
        + '<div class="footer">由 data_info_tool 生成</div>'
        '</body></html>'
    )


# ---------- 对外入口 ----------

def write_html_report(
    run_dir: str,
    *,
    bag_infos: Iterable[BagInfo] | None = None,
    anomalies: list[dict] | None = None,
    all_rule_keys: list[tuple[str, str]] | None = None,
    asr_results: list[dict] | None = None,
    input_path: str | None = None,
    process_mode: str | None = None,
    filename: str = "report.html",
) -> str:
    """生成 <run_dir>/<filename>，返回最终路径
    all_rule_keys: config.ANOMALY_RULES 展开成的 [(topic, label), ...]
    asr_results: PCM 语音识别结果列表
    """
    bag_list = list(bag_infos or [])
    bag_summary = _summarize_bags(bag_list)
    anom_summary = _summarize_anomalies(anomalies or [], all_rule_keys=all_rule_keys)
    html_text = _render_html(
        bag_summary=bag_summary,
        anom_summary=anom_summary,
        anomalies=anomalies or [],
        asr_results=asr_results,
        input_path=input_path,
        process_mode=process_mode,
        generated_at=datetime.now().strftime("%Y-%m-%d %H:%M:%S"),
    )
    os.makedirs(io_path(run_dir), exist_ok=True)
    path = os.path.join(run_dir, filename)

    with open(io_path(path), "w", encoding="utf-8-sig") as f:
        f.write(html_text)
    return path
