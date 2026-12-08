"""可重入跨进程文件锁与原子 JSON 落盘工具。

设计要点：
1. 双层互斥：外层使用进程内 threading.RLock（按规范化路径键隔离）防多线程互踩，
   内层在最外层重入时通过 Windows msvcrt.locking 锁定 `<path>.lock` 防止多进程
   （如后台 GUI 进程 vs 外部守夜人 CLI）并发 Read-Modify-Write 丢失更新。
2. 原子替换：写入唯一 `<path>.tmp.<pid>.<tid>` 并 fsync 后调用 os.replace，异常时清理残余临时文件。
"""

import contextlib
import json
import os
import shutil
import sys
import threading
import time
from typing import Any, Dict, Iterator

_meta_lock = threading.Lock()
_path_rlocks: Dict[str, threading.RLock] = {}
_tls = threading.local()


def _get_path_rlock(norm_path: str) -> threading.RLock:
    with _meta_lock:
        lock = _path_rlocks.get(norm_path)
        if lock is None:
            lock = threading.RLock()
            _path_rlocks[norm_path] = lock
        return lock


@contextlib.contextmanager
def cross_process_lock(target_path: str, timeout_sec: float = 5.0) -> Iterator[None]:
    """针对目标文件路径的可重入线程+跨进程协作锁。"""
    norm_path = os.path.normcase(os.path.abspath(target_path))
    rlock = _get_path_rlock(norm_path)

    with rlock:
        depths: Dict[str, int] = getattr(_tls, "depths", None)
        if depths is None:
            depths = {}
            _tls.depths = depths

        cur_depth = depths.get(norm_path, 0)
        if cur_depth > 0:
            depths[norm_path] = cur_depth + 1
            try:
                yield
            finally:
                depths[norm_path] -= 1
            return

        lock_path = f"{norm_path}.lock"
        parent = os.path.dirname(lock_path)
        if parent:
            os.makedirs(parent, exist_ok=True)

        fh = open(lock_path, "a+b")
        locked = False
        try:
            if sys.platform == "win32":
                import msvcrt

                fh.seek(0, os.SEEK_END)
                if fh.tell() == 0:
                    fh.write(b"0")
                    fh.flush()
                deadline = time.monotonic() + float(timeout_sec)
                while True:
                    try:
                        fh.seek(0)
                        msvcrt.locking(fh.fileno(), msvcrt.LK_NBLCK, 1)
                        locked = True
                        break
                    except OSError:
                        if time.monotonic() >= deadline:
                            raise TimeoutError(f"等待跨进程文件锁超时: {lock_path}")
                        time.sleep(0.03)
            depths[norm_path] = 1
            yield
        finally:
            depths[norm_path] = 0
            if locked and sys.platform == "win32":
                import msvcrt

                try:
                    fh.seek(0)
                    msvcrt.locking(fh.fileno(), msvcrt.LK_UNLCK, 1)
                except OSError:
                    pass
            fh.close()


def atomic_write_json(filepath: str, data: Any, keep_backup: bool = False) -> None:
    """使用唯一 PID+TID 临时文件执行原子 JSON 写盘，失败自动清理临时文件。"""
    parent = os.path.dirname(os.path.abspath(filepath))
    if parent:
        os.makedirs(parent, exist_ok=True)

    tmp_path = f"{filepath}.tmp.{os.getpid()}.{threading.get_ident()}"
    try:
        with open(tmp_path, "w", encoding="utf-8") as fh:
            json.dump(data, fh, indent=2, ensure_ascii=False)
            fh.flush()
            os.fsync(fh.fileno())
        if keep_backup and os.path.exists(filepath):
            shutil.copy2(filepath, filepath + ".bak")
        # Windows 杀软/外部只读句柄偶发短暂占锁时做 5 次短退避重试
        last_err: Exception | None = None
        for attempt in range(5):
            try:
                os.replace(tmp_path, filepath)
                last_err = None
                break
            except PermissionError as exc:
                last_err = exc
                time.sleep(0.02 * (attempt + 1))
        if last_err is not None:
            raise last_err
    except Exception:
        if os.path.exists(tmp_path):
            try:
                os.remove(tmp_path)
            except OSError:
                pass
        raise
