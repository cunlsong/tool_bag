#!/usr/bin/env python3
import argparse
import os
import sys
from dataclasses import dataclass
from datetime import datetime

SCRIPT_DIR = os.path.dirname(os.path.abspath(__file__))
if SCRIPT_DIR not in sys.path:
    sys.path.insert(0, SCRIPT_DIR)

import output as out
from bag_parser import (
    BagInfo,
    cleanup_reindexed_bags,
    collect_reindexed_bag_paths,
    find_bag_files,
    parse_bag,
    prepare_bag_files,
)
from extractor import (
    cleanup_extracted,
    # bag_output_subdir_unique,
    log_output_subdir,
    clean_path,
    find_runtime_main_script,
    find_runtime_src_dir,
    find_runtime_vosk_model,
    prepare_input_path,
)
from reporter import (
    write_bag_messages_decoded,
    write_session_log,
)
from merge_bag import merge_prepared_bags
from report_html import write_html_report
from vosk_cn import find_pcm_files, vosk_cn_main

try:
    from tqdm import tqdm
    HAS_TQDM = True
except ImportError:
    HAS_TQDM = False

EMBEDDED_FLAG = 'LOG_TOOL_EMBEDDED'
MODE_LABELS = {"bag": "仅解析 Bag", "pcm": "仅识别 PCM", "both": "Bag + PCM"}


@dataclass
class OutputDirs:
    run_dir: str
    bag_dir: str | None
    asr_dir: str | None



def resolve_mode(args) -> str:
    return getattr(args, "process_mode", None) or "both"


def resolve_work_dir(args) -> str:
    work_dir = getattr(args, "work_dir", None)
    if work_dir:
        return os.path.abspath(work_dir)
    base = args.input if os.path.isdir(args.input) else os.path.dirname(args.input)
    return os.path.abspath(base)


def resolve_report_base(args, root_dir: str) -> str:
    """报告根目录；其下按时间戳生成批次子目录"""
    if args.output:
        return os.path.abspath(args.output)
    return os.path.join(root_dir, "_log_reports")


def resolve_process_plan(args, bag_files: list, pcm_files: list) -> tuple[bool, bool, str]:
    """按 --mode 决定是否执行 Bag 解析与 PCM 识别"""
    mode = resolve_mode(args)
    do_bag = bool(bag_files) and mode in ("bag", "both")
    do_asr = bool(pcm_files) and mode in ("pcm", "both")
    return do_bag, do_asr, mode


def prepare_output_dirs(report_base: str, run_ts: str, *, need_bag: bool, need_asr: bool) -> OutputDirs:
    run_dir = os.path.join(report_base, run_ts)
    bag_dir = os.path.join(run_dir, "bag") if need_bag else None
    asr_dir = os.path.join(run_dir, "asr") if need_asr else None
    for d in (run_dir, bag_dir, asr_dir):
        if d:
            os.makedirs(d, exist_ok=True)
    return OutputDirs(run_dir=run_dir, bag_dir=bag_dir, asr_dir=asr_dir)


def parse_topic_filter(args) -> list[str] | None:
    """按 topic 过滤；空时回落到 config.INTERESTED_TOPICS"""
    raw = getattr(args, "decode_topics", None)
    items = [t.strip() for t in (raw or "").split(",") if t.strip()]
    if items:
        return items
    try:
        from config import INTERESTED_TOPICS
    except Exception:
        return None
    return list(INTERESTED_TOPICS) if INTERESTED_TOPICS else None


def parse_type_filter(args) -> list[str] | None:
    """按消息类型过滤"""
    raw = getattr(args, "decode_types", None)
    items = [t.strip() for t in (raw or "").split(",") if t.strip()]
    return items or None




def print_intro(args, mode: str) -> None:
    out.title("日志解析工具")
    out.line(f"输入路径：{args.input}")
    out.line(f"解析范围：{MODE_LABELS.get(mode, mode)}")
    out.line(f"终端输出：{'完整' if getattr(args, 'verbose', False) else '概要'}")
    if getattr(args, "merge_bags", False) and mode in ("bag", "both"):
        out.line("Bag 合并：启用")


def print_extract_result(ok: int, fail: int) -> None:
    out.title("[解压归档]")
    if fail and not ok:
        out.fail(f"解压失败：{fail} 个压缩包均未能解压")
        sys.exit(1)
    if ok and not fail:
        out.ok(f"已解压 {ok} 个压缩包")
    elif ok:
        out.warn(f"解压完成：成功 {ok} 个，失败 {fail} 个")
    else:
        out.line("未发现压缩包，直接扫描目录")


def print_matched_files(root_dir: str, bag_files: list[str], pcm_files: list) -> None:
    out.title("[文件匹配]")
    out.line(f"扫描根目录：{root_dir}")
    print_match_list("Bag 文件", bag_files, root_dir, missing="未匹配到 *.bag", suffix="（*.bag）")
    print_match_list("PCM 文件", pcm_files, root_dir, missing="0 个")


def print_match_list(name: str, files: list, root_dir: str, *, missing: str, suffix: str = "") -> None:
    if not files:
        (out.warn if "未匹配" in missing else out.line)(f"{name}：{missing}")
        return
    out.line(f"{name}：{len(files)} 个{suffix}")
    for i, f in enumerate(files, 1):
        rel = os.path.relpath(clean_path(f), clean_path(root_dir))
        out.bullet(f"[{i}] {rel}")


def print_output_dirs(dirs: OutputDirs) -> None:
    out.title("[输出目录]")
    out.line(f"批次目录：{dirs.run_dir}")
    if dirs.bag_dir:
        out.bullet(f"Bag 输出：{dirs.bag_dir}")
    if dirs.asr_dir:
        out.bullet(f"语音输出：{dirs.asr_dir}")


def print_summary(
    start: datetime,
    dirs: OutputDirs,
    session_path: str,
    *,
    html_report_path: str | None = None,
    merged_bag_path: str | None = None,
) -> None:
    elapsed = (datetime.now() - start).total_seconds()
    out.title("[处理完成]")
    out.ok(f"总耗时：{elapsed:.1f} 秒")
    out.bullet(f"批次目录：{dirs.run_dir}")
    out.bullet(f"运行摘要：{session_path}")
    if dirs.bag_dir:
        out.bullet(f"Bag 输出：{dirs.bag_dir}")
    if dirs.asr_dir:
        out.bullet(f"语音输出：{dirs.asr_dir}")
    if merged_bag_path:
        out.bullet(f"合并 Bag：{merged_bag_path}")
    if html_report_path:
        out.bullet(f"HTML 报告：{html_report_path}")


def format_bag_summary(info: BagInfo, name: str) -> str:
    if info.error:
        return f"{name}  解析失败：{info.error}"
    tail = "已重建索引" if info.reindexed else ""
    return f"{name}  {len(info.topics)} 个 Topic，{info.message_count:,} 条消息{tail}"


def print_bag_result(info: BagInfo, name: str, idx: int, total: int, use_tqdm: bool) -> None:
    summary = format_bag_summary(info, name)
    if info.error:
        out.warn(summary, indent=0 if use_tqdm else 1)
    else:
        out.bullet(f"[{idx}/{total}] {summary}")


def load_typestore(args):
    """加载 typestore；失败时打印提示并把解码开关关回 False，返回 None"""
    try:
        from msg_types import get_common_typestore
        return get_common_typestore(msg_root=getattr(args, "msg_root", None))
    except Exception as e:
        is_missing = isinstance(e, ImportError)
        out.warn("消息解码不可用：" + ("缺少依赖 rosbags" if is_missing else f"typestore 构建失败 {e}"))
        if is_missing:
            out.bullet(f"详情：{e}")
            out.bullet("安装命令：pip install rosbags")
        return None


def run_full_decode(
    args, info, typestore, bag_dir, subdir, idx, total,
    session_anomalies: list[dict],
    session_anomaly_stats: dict,
) -> None:
    decode_topics = parse_topic_filter(args)
    type_filter = parse_type_filter(args)
    try:
        from config import TOPIC_MSG_DEFS
    except Exception:
        TOPIC_MSG_DEFS = {}
    path = write_bag_messages_decoded(
        info, bag_dir, typestore,
        subdir=subdir,
        topic_filter=decode_topics,
        type_filter=type_filter,
        use_embedded_defs=getattr(args, "embedded_defs", True),
        topic_msg_defs=TOPIC_MSG_DEFS,
    )
    if not path:
        return
    info.exports.append("topic_messages_decoded.jsonl")
    run_anomaly_scan(info, path, idx, total, session_anomalies, session_anomaly_stats)


def run_anomaly_scan(
    info,
    decoded_jsonl_path: str,
    idx: int,
    total: int,
    session_anomalies: list[dict],
    session_anomaly_stats: dict,
) -> None:
    """解码完后基于 config.ANOMALY_RULES 扫描 jsonl；
    命中记录追加到 session 级 list，最终在 process_bags 统一写出。
    """
    try:
        from config import ANOMALY_RULES
    except Exception:
        ANOMALY_RULES = {}
    if not ANOMALY_RULES:
        return
    try:
        from anomaly import scan_decoded_jsonl
    except Exception as e:
        out.bullet(f"[{idx}/{total}] 异常扫描跳过：导入失败 {e}")
        return

    bag_label = os.path.basename(os.path.dirname(decoded_jsonl_path))
    try:
        records, stats = scan_decoded_jsonl(
            decoded_jsonl_path, ANOMALY_RULES, bag_label=bag_label,
        )
    except SyntaxError as e:
        out.bullet(f"[{idx}/{total}] 异常扫描失败：ANOMALY_RULES 表达式语法错误 → {e}")
        return

    session_anomalies.extend(records)
    _accumulate_anomaly_stats(session_anomaly_stats, stats)

    matched = stats["matched"]
    matched_msgs = stats.get("matched_msgs", 0)
    raw_hits = stats.get("raw_hits", matched)
    still_active = stats.get("still_active_events", 0)
    info.exports.append(f"anomalies ({matched:,} 事件)")
    msg_active = f"，未恢复 {still_active}" if still_active else ""
    out.bullet(
        f"[{idx}/{total}] 异常扫描 {matched} 个事件{msg_active}"
        f"（原始命中 {raw_hits} 帧次 / 涉及 {matched_msgs} 帧 / 共扫 {stats['scanned']} 帧）"
    )
    per_label = stats.get("per_label_hit") or {}
    if per_label:
        for key, n in sorted(per_label.items(), key=lambda kv: -kv[1]):
            out.detail(f"  {key}: {n}")
    err_samples = stats.get("error_samples") or []
    if err_samples:
        out.detail(f"  规则求值出错 {sum(stats['eval_errors'].values())} 次，样本：")
        for s in err_samples:
            out.detail(
                f"    {s['topic']} [{s.get('label','?')}={s['rule']}]"
                f" seq={s['seq_index']} → {s['error']}"
            )


def _accumulate_anomaly_stats(agg: dict, one: dict) -> None:
    """把单 bag 的统计合并到 session 级 agg 字典中"""
    for k in ("scanned", "matched", "matched_msgs", "raw_hits", "still_active_events"):
        agg[k] = agg.get(k, 0) + one.get(k, 0)
    for topic, n in (one.get("per_topic_hit") or {}).items():
        agg.setdefault("per_topic_hit", {})[topic] = (
            agg.setdefault("per_topic_hit", {}).get(topic, 0) + n
        )
    for key, n in (one.get("per_label_hit") or {}).items():
        agg.setdefault("per_label_hit", {})[key] = (
            agg.setdefault("per_label_hit", {}).get(key, 0) + n
        )
    for topic, n in (one.get("eval_errors") or {}).items():
        agg.setdefault("eval_errors", {})[topic] = (
            agg.setdefault("eval_errors", {}).get(topic, 0) + n
        )


def process_bags(
    args,
    prepared: list[tuple[str, str, bool]],
    bag_dir: str | None,
    root_dir: str,
) -> tuple[list[BagInfo], list[dict], dict]:
    """解析 / 解码 / 异常扫描并写 anomalies.jsonl（prepared 已由索引检查/合并阶段准备好）。"""
    total = len(prepared)
    out.title(f"[Bag 解析]共 {total} 个")

    use_tqdm = HAS_TQDM and out.use_progress_bar()

    decode_topics = parse_topic_filter(args)
    type_filter = parse_type_filter(args)
    do_decode = bool(decode_topics) or bool(type_filter)
    typestore = load_typestore(args) if do_decode else None

    if typestore is None:
        do_decode = False

    infos: list[BagInfo] = []
    session_anomalies: list[dict] = []
    session_anomaly_stats: dict = {}

    for i, (bag_path, actual_path, was_reindexed) in enumerate(prepared, 1):
        name = os.path.basename(bag_path)
        subdir = log_output_subdir(bag_path)
        info = parse_bag(
            bag_path,
            extract_messages=do_decode,
            actual_path=actual_path,
            was_reindexed=was_reindexed,
        )
        infos.append(info)
        print_bag_result(info, name, i, total, use_tqdm)
        if do_decode and typestore and info.messages and bag_dir:
            run_full_decode(
                args, info, typestore, bag_dir, subdir, i, total,
                session_anomalies, session_anomaly_stats,
            )

    if bag_dir and session_anomaly_stats.get("scanned"):
        write_session_anomalies(bag_dir, session_anomalies, session_anomaly_stats)

    return infos, session_anomalies, session_anomaly_stats


def prepare_bags_for_processing(
    bag_files: list[str],
    run_dir: str,
    *,
    merge_bags: bool,
) -> tuple[list[tuple[str, str, bool]], list[str], str | None]:
    """索引重建 →（可选）合并 → 返回待解析列表、临时 .fixed.bag 路径、合并产物路径。

    合并产物仅作为批次目录下的附加输出；后续解析/反序列化仍使用合并前
    已完成索引修复的 bag 文件，避免改变原有逐包分析粒度。
    """
    prepared = prepare_bag_files(bag_files)
    reindexed_paths = collect_reindexed_bag_paths(prepared)
    merged_bag_path: str | None = None

    if merge_bags:
        if len(prepared) < 2:
            out.warn("Bag 合并跳过：仅找到 1 个 bag，将按原文件解析")
        else:
            merged_bag_path = os.path.join(run_dir, "merged.bag")
            if merge_prepared_bags(prepared, merged_bag_path) <= 0:
                out.warn("Bag 合并失败，将按原 bag 文件分别解析")
                merged_bag_path = None

    return prepared, reindexed_paths, merged_bag_path


def write_session_anomalies(
    bag_dir: str,
    session_anomalies: list[dict],
    session_anomaly_stats: dict,
) -> None:
    """把 session 期内全部 bag 命中的异常事件写到 <run_dir>/anomalies.jsonl"""
    try:
        from anomaly import write_anomalies_jsonl
    except Exception as e:
        out.bullet(f"异常聚合跳过：导入失败 {e}")
        return
    run_dir = os.path.dirname(bag_dir)
    path = write_anomalies_jsonl(session_anomalies, run_dir)
    matched = session_anomaly_stats.get("matched", 0)
    scanned = session_anomaly_stats.get("scanned", 0)
    raw_hits = session_anomaly_stats.get("raw_hits", matched)
    still_active = session_anomaly_stats.get("still_active_events", 0)
    out.title("[异常事件汇总]")
    msg_active = f"，未恢复 {still_active}" if still_active else ""
    out.bullet(
        f"共 {matched} 个事件{msg_active}"
        f"（原始命中 {raw_hits} 帧次"
        f" / 涉及 {session_anomaly_stats.get('matched_msgs', 0)} 帧 / 共扫 {scanned} 帧）"
        f" → {os.path.relpath(path, run_dir)}"
    )
    per_label = session_anomaly_stats.get("per_label_hit") or {}
    if per_label:
        for key, n in sorted(per_label.items(), key=lambda kv: -kv[1]):
            out.detail(f"  {key}: {n}")



def _configure_streaming_stdout() -> None:
    """GUI 子进程经管道回传日志时，避免块缓冲导致整段滞后输出。"""
    if hasattr(sys.stdout, "reconfigure"):
        try:
            sys.stdout.reconfigure(line_buffering=True)
        except Exception:
            pass


def run(args) -> None:
    out.configure(verbose=getattr(args, "verbose", False))
    _configure_streaming_stdout()
    start = datetime.now()

    mode = resolve_mode(args)
    print_intro(args, mode)

    work_dir = resolve_work_dir(args)
    os.makedirs(work_dir, exist_ok=True)

    try:
        root_dir, ok, fail, extracted_dests = prepare_input_path(args.input, work_dir)
    except Exception as e:
        out.fail(f"输入处理失败：{e}")
        sys.exit(1)
    print_extract_result(ok, fail)

    bag_files = find_bag_files(root_dir)
    pcm_files = find_pcm_files(root_dir)
    print_matched_files(root_dir, bag_files, pcm_files)

    do_bag, do_asr, mode = resolve_process_plan(args, bag_files, pcm_files)
    if mode == "bag" and not bag_files:
        out.warn("当前为「仅解析 Bag」，未找到 *.bag")
        sys.exit(0)
    if mode == "pcm" and not pcm_files:
        out.warn("当前为「仅识别 PCM」，未找到 .pcm 文件")
        sys.exit(0)
    if not do_bag and not do_asr:
        out.warn("没有可处理的文件")
        sys.exit(0)

    run_ts = datetime.now().strftime("%Y%m%d_%H%M%S")
    dirs = prepare_output_dirs(
        resolve_report_base(args, root_dir), run_ts,
        need_bag=do_bag, need_asr=do_asr,
    )
    print_output_dirs(dirs)

    all_infos: list[BagInfo] = []
    session_anomalies: list[dict] = []
    reindexed_bag_paths: list[str] = []
    merged_bag_path: str | None = None
    asr_results: list[dict] | None = None

    if do_bag:
        prepared, reindexed_bag_paths, merged_bag_path = prepare_bags_for_processing(
            bag_files,
            dirs.run_dir,
            merge_bags=getattr(args, "merge_bags", False),
        )
        all_infos, session_anomalies, _ = process_bags(
            args, prepared, dirs.bag_dir, root_dir,
        )

    if do_asr:
        out.title(f"PCM 语音识别 共 {len(pcm_files)} 个")
        asr_results = vosk_cn_main(
            folder=root_dir,
            model_path=getattr(args, "vosk_model", None),
            output_dir=dirs.asr_dir,
            pcm_files=pcm_files,
        )
        if asr_results is None:
            out.warn("语音识别未执行")

    session_path = write_session_log(
        dirs.run_dir,
        bag_infos=all_infos if do_bag else None,
        asr_results=asr_results if do_asr else None,
        input_path=args.input,
        process_mode=MODE_LABELS.get(mode, mode),
    )
    html_report_path = None
    if do_bag or do_asr:
        html_report_path = run_html_report(
            args, dirs.run_dir,
            all_infos if do_bag else [],
            session_anomalies if do_bag else [],
            asr_results if do_asr else None,
            mode,
        )
    print_summary(
        start, dirs, session_path,
        html_report_path=html_report_path,
        merged_bag_path=merged_bag_path,
    )
    run_cleanup(args, extracted_dests, dirs.run_dir, reindexed_bag_paths=reindexed_bag_paths)


def run_html_report(
    args, run_dir: str, bag_infos: list[BagInfo],
    anomalies: list[dict], asr_results: list[dict] | None, mode: str,
) -> str | None:
    """生成 HTML 总报告（覆盖测试时长、异常类型占比、事件明细、PCM 识别文本）。
    生成失败仅打印警告，不影响主流程。成功时返回报告绝对路径。"""
    try:
        from config import ANOMALY_RULES
        all_rule_keys = [(t, l) for t, sub in (ANOMALY_RULES or {}).items()
                         for l in (sub or {}).keys()]
    except Exception:
        all_rule_keys = []
    try:
        path = write_html_report(
            run_dir,
            bag_infos=bag_infos,
            anomalies=anomalies,
            all_rule_keys=all_rule_keys or None,
            asr_results=asr_results,
            input_path=args.input,
            process_mode=MODE_LABELS.get(mode, mode),
        )
    except Exception as e:
        out.warn(f"HTML 报告生成失败：{type(e).__name__}: {e}")
        return None
    out.title("[报告生成]")
    asr_count = len(asr_results) if asr_results else 0
    extra = f"，PCM {asr_count} 条" if asr_count else ""
    out.bullet(
        f"HTML 报告: {os.path.relpath(path, run_dir)}"
        f"[{len(anomalies)} 条事件{extra}]"
    )
    return path


def run_cleanup(
    args,
    extracted_dests: list[str],
    run_dir: str,
    *,
    reindexed_bag_paths: list[str] | None = None,
) -> None:
    """清理解压目录与索引重建临时 bag；保留报告目录。"""
    cleanup_enabled = getattr(args, "cleanup", True)
    cleaned_bags = False
    cleaned_extracted = False

    if reindexed_bag_paths:
        if cleanup_enabled:
            cleanup_reindexed_bags(reindexed_bag_paths)
            cleaned_bags = True
        else:
            out.bullet("已保留重建索引临时 bag（--no-cleanup）")

    if extracted_dests:
        if cleanup_enabled:
            cleanup_extracted(extracted_dests, keep_dirs=[run_dir])
            cleaned_extracted = True
        else:
            out.bullet("已保留解压临时目录（--no-cleanup）")

    if cleaned_bags or cleaned_extracted:
        out.title("[清理临时文件]")
        if cleaned_bags:
            out.bullet("已删除重建索引临时 bag")
        if cleaned_extracted:
            out.bullet("已删除解压临时目录")



def reexec_via_embedded_python(cli_argv: list[str]) -> None:
    """打包 EXE 不内嵌 vosk DLL，命令行模式转交同级 python/ 执行"""
    import subprocess

    python = os.path.join(os.path.dirname(sys.executable), 'python', 'python.exe')
    if not os.path.isfile(python):
        print('错误：未找到内嵌 Python，请确认发布目录包含 python\\ 文件夹', file=sys.stderr)
        sys.exit(1)

    src_dir = find_runtime_src_dir()
    main_script = find_runtime_main_script(src_dir)
    if not src_dir or not main_script:
        print('错误：未找到程序入口，请确认发布目录包含 src\\ 文件夹', file=sys.stderr)
        sys.exit(1)

    env = os.environ.copy()
    env[EMBEDDED_FLAG] = '1'
    env['PYTHONIOENCODING'] = 'utf-8'
    env['PYTHONUNBUFFERED'] = '1'
    model_dir = find_runtime_vosk_model(src_dir)
    if model_dir:
        env['VOSK_MODEL_PATH'] = model_dir

    rc = subprocess.call([python, '-u', main_script, *cli_argv], env=env)
    sys.exit(rc)


def wants_gui(argv: list[str]) -> bool:
    return len(argv) <= 1 or '--gui' in argv


def launch_gui() -> None:
    if '--gui' in sys.argv:
        sys.argv.remove('--gui')
    from gui import launch_gui as _launch
    _launch()


def build_arg_parser() -> argparse.ArgumentParser:
    p = argparse.ArgumentParser(
        prog='log_tool',
        description='批量解压车辆日志，解析 ROS Bag Topic，识别 PCM 语音。',
        formatter_class=argparse.RawDescriptionHelpFormatter,
        epilog=("示例：\n"
                "  log_tool -i D:\\logs\\archive.zip -o D:\\reports\n"
                "  log_tool -i D:\\logs\\extracted --mode bag -v"),
    )
    p.add_argument('-i', '--input', required=True, help='input log path')
    p.add_argument('-o', '--output', help='output report path')
    p.add_argument('-w', '--work-dir', help='unzip temporary directory (only valid for archive input)')
    p.add_argument('-v', '--verbose', action='store_true', help='full terminal output mode')
    p.add_argument('--mode', choices=['bag', 'pcm', 'both'], default='both',
                   help='processing range: bag=only Bag; pcm=only PCM; both=both')
    p.add_argument('--anomaly-rules', metavar='RULE1,RULE2',
                   help='filter by anomaly rule (comma separated), override config.ANOMALY_RULES; '
                   'rules are defined in config.ANOMALY_RULES, see config.py for details; '
                   'if not specified, use config.ANOMALY_RULES by default')
    p.add_argument('--decode-topics', metavar='T1,T2',help='filter by topic (comma separated), override config.INTERESTED_TOPICS; '
                   'topics are defined in config.INTERESTED_TOPICS, see config.py for details; '
                   'if not specified, use config.INTERESTED_TOPICS by default')
    p.add_argument('--decode-types', metavar='common_pkg/A,common_pkg/B',help='advanced usage: filter by message type (add to --decode-topics); '
                   'types are defined in config.TOPIC_MSG_DEFS, see config.py for details; '
                   'if not specified, use config.TOPIC_MSG_DEFS by default')
    p.add_argument('--no-embedded-defs', dest='embedded_defs', action='store_false',help='do not use embedded message_definition; only decode common_pkg registered types; '
                   'if not specified, use embedded message_definition by default')
    p.set_defaults(embedded_defs=True)
    p.add_argument('--merge-bags', action='store_true',
                   help='merge all bags by timestamp into merged.bag under run dir, '
                        'then decode the merged bag (reindex damaged bags first)')
    p.add_argument('--no-cleanup', dest='cleanup', action='store_false',
                   help='do not delete extracted files after processing; '
                        'only effective when input is an archive (zip/tar). '
                        'by default extracted files are removed to save disk space, '
                        'reports under the timestamped run dir are always kept')
    p.set_defaults(cleanup=True, merge_bags=False)
    p.add_argument('--msg-root', metavar='DIR', help='common_pkg msg directory')
    p.add_argument('--vosk-model', help='Vosk Chinese model directory (default src/vosk-model-cn-0.22)')
    return p


def main() -> None:
    # 打包 EXE 直接双击 → GUI；带参数 → 走 CLI 并转交内嵌 Python
    is_frozen_first_run = getattr(sys, 'frozen', False) and os.environ.get(EMBEDDED_FLAG) != '1'
    if is_frozen_first_run and not wants_gui(sys.argv):
        reexec_via_embedded_python(sys.argv[1:])
        return
    if wants_gui(sys.argv):
        launch_gui()
        return

    args = build_arg_parser().parse_args()
    args.process_mode = args.mode
    run(args)


if __name__ == '__main__':
    main()
