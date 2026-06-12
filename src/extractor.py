import os
import shutil
import sys
import tarfile
import zipfile
from pathlib import Path
import output as out

MAX_EXTRACT_ROUNDS = 20
TAR_EXTENSIONS = ('.tar.gz', '.tgz', '.tar.bz2', '.tar')
ARCHIVE_EXTENSIONS = ('.zip',) + TAR_EXTENSIONS
VOSK_MODEL_DIR_NAME = 'vosk-model-cn-0.22'


def clean_path(p: str | os.PathLike) -> str:
    """规范化路径"""
    p = os.path.abspath(str(p))
    if sys.platform == 'win32':
        if p.startswith('\\\\?\\UNC\\'):
            return '\\\\' + p[8:]
        if p.startswith('\\\\?\\'):
            return p[4:]
    return p


def io_path(p: str | os.PathLike) -> str:
    """IO安全路径"""
    p = clean_path(p)
    if sys.platform == 'win32' and len(p) > 240:
        return '\\\\?\\' + p.replace('/', '\\')
    return p


def log_output_subdir(file_path: str | os.PathLike) -> str:
    """统一输出目录命名规则：parent-stem"""
    file = Path(clean_path(file_path))
    return f"{file.parent.name}-{file.stem}"


def find_files_by_suffix(root_dir: str, suffix: str) -> list[str]:
    root = io_path(root_dir)
    if not os.path.isdir(root):
        return []
    suffix = suffix.lower()
    result = []
    for dp, _, fns in os.walk(root):
        dp = clean_path(dp)
        for f in fns:
            if f.lower().endswith(suffix):
                result.append(os.path.join(dp, f))
    return sorted(result)


def _has_runtime_module(src_dir: str, stem: str) -> bool:
    return any(
        os.path.isfile(os.path.join(src_dir, f"{stem}{ext}"))
        for ext in (".pyc", ".py")
    )


def is_runtime_src_dir(src_dir: str) -> bool:
    return _has_runtime_module(src_dir, "main") and _has_runtime_module(src_dir, "vosk_cn")


def find_runtime_main_script(src_dir: str | None = None) -> str | None:
    """发布目录优先使用 main.pyc，开发环境回退 main.py。"""
    src_dir = src_dir or find_runtime_src_dir()
    if not src_dir:
        return None
    for name in ("main.pyc", "main.py"):
        path = os.path.join(src_dir, name)
        if os.path.isfile(path):
            return path
    return None


def runtime_root_candidates() -> list[str]:
    roots = []
    if getattr(sys, 'frozen', False):
        roots.append(os.path.dirname(sys.executable))
    meipass = getattr(sys, '_MEIPASS', '')
    if meipass:
        roots.append(meipass)
    roots.append(os.path.dirname(os.path.abspath(__file__)))
    return roots


def find_runtime_src_dir() -> str | None:
    for root in runtime_root_candidates():
        for rel in ('src', '.', os.path.join('..', 'src')):
            cand = os.path.join(root, rel)
            if is_runtime_src_dir(cand):
                return os.path.abspath(cand)
    return None


def find_runtime_vosk_model(src_dir: str | None = None) -> str | None:
    src_dir = src_dir or find_runtime_src_dir()
    if not src_dir:
        return None
    cand = os.path.join(src_dir, VOSK_MODEL_DIR_NAME)
    return cand if os.path.isdir(cand) else None


def strip_archive_ext(path: str) -> str:
    lower = path.lower()
    if lower.endswith('.tar.gz'):
        return path[:-7]
    if lower.endswith('.tar.bz2'):
        return path[:-8]
    if lower.endswith('.tgz'):
        return path[:-4]
    return os.path.splitext(path)[0]


def detect_archive(path: str) -> tuple[str, str] | None:
    lower = path.lower()
    p = io_path(path)
    try:
        if lower.endswith('.zip') and zipfile.is_zipfile(p):
            return 'zip', strip_archive_ext(path)
        if any(lower.endswith(e) for e in TAR_EXTENSIONS) and tarfile.is_tarfile(p):
            return 'tar', strip_archive_ext(path)
    except Exception:
        return None
    return None


def extract_zip(zip_path: str, dest_dir: str) -> bool:
    try:
        with zipfile.ZipFile(io_path(zip_path)) as zf:
            zf.extractall(io_path(dest_dir))
        return True
    except Exception as e:
        print(f"[ZIP失败] {zip_path}: {e}")
        return False


def extract_tar(tar_path: str, dest_dir: str) -> bool:
    try:
        with tarfile.open(io_path(tar_path), 'r:*') as tf:
            safe_members = []
            for m in tf.getmembers():
                m.name = os.path.normpath(m.name)
                if m.name in ('.', '..'):
                    continue
                if m.name.startswith('..'):
                    continue
                safe_members.append(m)
            try:
                tf.extractall(io_path(dest_dir), members=safe_members, filter='data')
            except TypeError:
                tf.extractall(io_path(dest_dir), members=safe_members)
        return True
    except Exception as e:
        print(f"[TAR失败] {tar_path}: {e}")
        return False


def extract_archive(kind: str, src: str, dest: str) -> bool:
    os.makedirs(io_path(dest), exist_ok=True)

    if kind == 'zip':
        return extract_zip(src, dest)
    return extract_tar(src, dest)


def detect_and_extract_all(root_dir: str) -> tuple[int, int, list[str]]:
    """递归探测并解压 root_dir 下所有压缩包；返回 (成功数, 失败数, 解压目标目录绝对路径列表)。
    解压目标列表用于后续清理，避免误删用户原始文件。"""
    extracted: set[str] = set()
    extracted_dests: list[str] = []
    success = 0
    fail = 0
    scan_dirs = [root_dir]
    for _ in range(MAX_EXTRACT_ROUNDS):
        next_dirs: set[str] = set()
        for sd in scan_dirs:
            sd = io_path(sd)
            if not os.path.isdir(sd):
                continue
            for dp, _, fns in os.walk(sd):
                dp = clean_path(dp)
                for f in fns:
                    fp = clean_path(os.path.join(dp, f))
                    if fp in extracted:
                        continue
                    detected = detect_archive(fp)
                    if not detected:
                        continue
                    kind, dest = detected
                    extracted.add(fp)
                    if extract_archive(kind, fp, dest):
                        success += 1
                        dest_abs = clean_path(dest)
                        next_dirs.add(dest_abs)
                        extracted_dests.append(dest_abs)
                    else:
                        fail += 1
                        if os.path.isdir(io_path(dest)) and not os.listdir(io_path(dest)):
                            os.rmdir(io_path(dest))
        if not next_dirs:
            break
        scan_dirs = list(next_dirs)
    return success, fail, extracted_dests


def prepare_input_path(input_path: str, work_dir: str) -> tuple[str, int, int, list[str]]:
    """返回 (root_dir, 成功解压数, 失败数, 解压目标目录列表)。
    解压目标列表会传给 cleanup_extracted 用于精确清理（不会动用户的原始文件）。"""
    input_path = os.path.abspath(input_path)
    if os.path.isfile(io_path(input_path)):
        detected = detect_archive(input_path)
        if not detected:
            raise ValueError(f"不支持格式: {input_path}")
        kind, _ = detected
        stem = Path(input_path).stem
        if kind == 'tar':
            lower = input_path.lower()
            if lower.endswith('.tar.gz'):
                stem = Path(input_path[:-7]).stem
            elif lower.endswith('.tar.bz2'):
                stem = Path(input_path[:-8]).stem
            elif lower.endswith('.tgz'):
                stem = Path(input_path[:-4]).stem
        root = os.path.join(work_dir, stem)
        if not extract_archive(kind, input_path, root):
            raise RuntimeError(f"解压失败: {input_path}")
        s, f, nested = detect_and_extract_all(root)
        # 场景 A：root 本身也是工具创造的解压目录，整体可清理
        return root, s + 1, f, [clean_path(root)] + nested

    if os.path.isdir(io_path(input_path)):
        items = os.listdir(io_path(input_path))
        archives = [x for x in items if x.lower().endswith(ARCHIVE_EXTENSIONS)]
        if out.is_compact():
            if archives:
                preview = ', '.join(archives[:3])
                if len(archives) > 3:
                    preview += " ..."
                out.bullet(f"发现 {len(archives)} 个压缩包: {preview}")
        else:
            out.line(f"目录: {input_path}")
            out.line(f"文件: {len(items)} 压缩包: {len(archives)}")
            for a in archives:
                out.bullet(a)
        # 场景 B：input_path 是用户原目录，不能动；只清理工具就地解压出来的目录
        s, f, nested = detect_and_extract_all(input_path)
        return input_path, s, f, nested
    raise FileNotFoundError(input_path)


def _path_size_bytes(p: str) -> int:
    """递归累加路径占用字节数（文件直接 size，目录走 walk）"""
    p = io_path(p)
    try:
        if os.path.isfile(p):
            return os.path.getsize(p)
        if not os.path.isdir(p):
            return 0
        total = 0
        for dp, _, fns in os.walk(p):
            for fn in fns:
                fp = os.path.join(dp, fn)
                try:
                    total += os.path.getsize(fp)
                except OSError:
                    pass
        return total
    except OSError:
        return 0


def cleanup_extracted(
    extracted_dests: list[str],
    *,
    keep_dirs: list[str] | None = None,
) -> tuple[int, int]:
    """按 prepare_input_path 返回的解压目标列表精确清理。

    返回 (已删除项数, 释放字节数)。

    安全策略：
      - 只删 extracted_dests 列出的目录（工具自己解压出来的），用户原始文件绝不动。
      - keep_dirs 中的路径（报告输出目录）及其祖先永远保留；
        如果 keep_dirs 落在某个 dest 内部，对该 dest 走"逐 entry"清理，
        保留 keep 路径，删 dest 内其它内容（典型：默认报告位置 root_dir/_log_reports/<ts>/）。
    """
    keep_abs = {os.path.abspath(p) for p in (keep_dirs or [])}
    sorted_dests = sorted(
        {os.path.abspath(d) for d in extracted_dests},
        key=lambda p: -p.count(os.sep),  # 深目录优先
    )

    deleted = 0
    freed = 0
    for dest in sorted_dests:
        if not os.path.isdir(io_path(dest)):
            continue

        keep_inside_dest = any(
            k == dest or k.startswith(dest + os.sep) for k in keep_abs
        )

        if not keep_inside_dest:
            size = _path_size_bytes(dest)
            try:
                shutil.rmtree(io_path(dest), ignore_errors=True)
                if not os.path.isdir(io_path(dest)):
                    deleted += 1
                    freed += size
            except OSError:
                pass
            continue

        try:
            entries = list(os.listdir(io_path(dest)))
        except OSError:
            continue
        for entry in entries:
            ep = os.path.abspath(os.path.join(dest, entry))
            keep_inside_ep = any(
                k == ep or k.startswith(ep + os.sep) for k in keep_abs
            )
            if keep_inside_ep:
                continue
            size = _path_size_bytes(ep)
            try:
                ep_io = io_path(ep)
                if os.path.isdir(ep_io):
                    shutil.rmtree(ep_io, ignore_errors=True)
                else:
                    os.remove(ep_io)
                deleted += 1
                freed += size
            except OSError:
                pass
    return deleted, freed