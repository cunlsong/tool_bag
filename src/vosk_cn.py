import json
import os
from pathlib import Path
import output as out
#from extractor import clean_path,find_files_by_suffix,output_leaf_dir,find_runtime_vosk_model
from extractor import clean_path,find_files_by_suffix,log_output_subdir,find_runtime_vosk_model

_SCRIPT_DIR = Path(__file__).resolve().parent
MODEL_DIR_NAME = "vosk-model-cn-0.22"
DEFAULT_MODEL_PATH = _SCRIPT_DIR / MODEL_DIR_NAME
SAMPLE_RATE = 16000
READ_SIZE = 4000

_vosk_model = None


def resolve_model_path(model_path: str | os.PathLike | None = None) -> Path:
    """优先级：显式参数 > VOSK_MODEL_PATH > 运行时 vosk-model-cn-0.22"""
    if model_path:
        return Path(model_path)
    env = os.environ.get("VOSK_MODEL_PATH")
    if env and Path(env).is_dir():
        return Path(env)
    found = find_runtime_vosk_model()
    return Path(found) if found else DEFAULT_MODEL_PATH


def load_vosk_model(model_path: str | os.PathLike | None = None):
    """加载 Vosk Model"""
    global _vosk_model
    from vosk import Model, SetLogLevel

    SetLogLevel(-1)
    path = resolve_model_path(model_path)
    if not path.is_dir():
        raise FileNotFoundError(f"VOSK 模型目录不存在：{path}")
    if _vosk_model is None:
        _vosk_model = Model(str(path))
    return _vosk_model



def find_pcm_files(root_dir: str | Path) -> list[str]:
    return find_files_by_suffix(root_dir, ".pcm")


def ensure_pcm_output_dir(output_dir: Path, pcm: Path, root: Path) -> Path:
    base = Path(clean_path(output_dir))
    #leaf = output_leaf_dir(pcm, root)
    #dest = base / leaf if leaf else base
    #dest.mkdir(parents=True, exist_ok=True)
    subdir = log_output_subdir(str(pcm))
    dest = base / subdir
    dest.mkdir(parents=True, exist_ok=True)
    return dest



def write_transcript_json(
    dest_dir: Path,
    stem: str,
    *,
    pcm: Path,
    duration: float,
    sample_rate: int,
    segments: list[dict],
    full_text: str,
) -> str:
    """每个 PCM 生成 {stem}.json"""
    json_path = dest_dir / f"{stem}.json"

    payload = {
        "pcm_file": pcm.name,
        "source_path": str(pcm),
        "duration_sec": duration,
        "sample_rate_hz": sample_rate,
        "full_text": full_text,
        "segment_count": len(segments),
        "segments": segments,
    }
    with json_path.open("w", encoding="utf-8") as f:
        json.dump(payload, f, ensure_ascii=False, indent=2)

    return str(json_path)


def segment_from_vosk_result(result: dict) -> dict | None:
    text = (result.get("text") or "").strip()
    if not text:
        return None
    words = result.get("result") or []
    start = words[0].get("start") if words else None
    end = words[-1].get("end") if words else None
    return {
        "start_sec": round(start, 3) if start is not None else None,
        "end_sec": round(end, 3) if end is not None else None,
        "text": text,
    }


def recognize_pcm(
    pcm: Path,
    model,
    sample_rate: int,
) -> tuple[float, list[dict], str]:
    """对单个 PCM 做流式识别"""
    from vosk import KaldiRecognizer

    duration = round(pcm.stat().st_size / (sample_rate * 2), 2)
    recognizer = KaldiRecognizer(model, sample_rate)
    recognizer.SetWords(True)

    segments: list[dict] = []
    text_parts: list[str] = []

    with pcm.open("rb") as audio:
        while True:
            data = audio.read(READ_SIZE)
            if not data:
                break
            if recognizer.AcceptWaveform(data):
                seg = segment_from_vosk_result(json.loads(recognizer.Result()))
                if seg:
                    segments.append(seg)
                    text_parts.append(seg["text"])
        final_seg = segment_from_vosk_result(json.loads(recognizer.FinalResult()))
        if final_seg:
            segments.append(final_seg)
            text_parts.append(final_seg["text"])

    return duration, segments, " ".join(text_parts).strip()


def process_pcm_file(
    pcm: Path,
    folder: str,
    out_dir: Path,
    root: Path,
    model,
    sample_rate: int,
    *,
    idx: int,
    total: int,
) -> dict:
    rel = os.path.relpath(clean_path(pcm), clean_path(folder))
    dest_dir = ensure_pcm_output_dir(out_dir, pcm, root)
    try:
        duration, segments, full_text = recognize_pcm(pcm, model, sample_rate)
        json_path = write_transcript_json(
            dest_dir, pcm.stem,
            pcm=pcm, duration=duration, sample_rate=sample_rate,
            segments=segments, full_text=full_text,
        )
        preview = full_text[:60] + ("…" if len(full_text) > 60 else "")
        out.bullet(f"[{idx}/{total}] {rel}  {duration}s  {preview or '（无识别文本）'}")
        return {
            "success": True,
            "rel": rel,
            "file": str(pcm),
            "output": json_path,
            "duration": duration,
            "text": full_text,
            "words": len(full_text.replace(" ", "")),
        }
    except Exception as e:
        out.warn(f"[{idx}/{total}] {rel}  失败：{e}")
        return {"success": False, "rel": rel, "file": str(pcm), "error": str(e)}




def vosk_cn_main(
    folder: str,
    model_path=None,
    output_dir: str | Path | None = None,
    sample_rate: int = SAMPLE_RATE,
    pcm_files: list[str] | None = None,
) -> list[dict] | None:
    """批量识别 PCM，写入 asr/<目录名>/{stem}.json。"""
    folder = os.path.abspath(folder)
    if not os.path.isdir(folder) or output_dir is None:
        return None

    out_dir = Path(output_dir)
    out_dir.mkdir(parents=True, exist_ok=True)
    root = Path(folder)
    paths = [Path(p) for p in (pcm_files or find_pcm_files(folder))]
    if not paths:
        return None

    model_resolved = resolve_model_path(model_path)
    if not model_resolved.is_dir():
        out.warn(f"语音识别跳过：模型目录不存在 → {model_resolved}")
        return None
    out.note(f"正在加载语音模型：{model_resolved}")
    try:
        model = load_vosk_model(model_path)
    except Exception as e:
        out.warn(f"语音识别跳过：模型加载失败：{e}")
        return None
    total = len(paths)
    results = [
        process_pcm_file(pcm, folder, out_dir, root, model, sample_rate, idx=i, total=total)
        for i, pcm in enumerate(paths, 1)
    ]
    ok = sum(1 for r in results if r.get("success"))
    out.note(f"语音识别完成：成功 {ok}/{total} 个")
    return results
