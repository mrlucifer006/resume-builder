"""Cross-platform advisory/exclusive file lock with stale-PID and age detection."""

from contextlib import contextmanager
import ctypes
import errno
import json
import os
from pathlib import Path
import sys
import time
from typing import Iterator, Optional, Tuple, Union
import uuid

DEFAULT_STALE_SECONDS = 1800.0  # 30 minutes


def _is_pid_alive(pid: int) -> bool:
    """Return True if a process with the given PID appears to be running."""
    if pid <= 0:
        return False

    if sys.platform == "win32":
        try:
            process_query_limited = 0x1000
            still_active = 259
            kernel32 = ctypes.windll.kernel32
            handle = kernel32.OpenProcess(process_query_limited, False, int(pid))
            if not handle:
                err = kernel32.GetLastError()
                # Access denied means the process exists.
                return err == 5
            try:
                exit_code = ctypes.c_ulong()
                if kernel32.GetExitCodeProcess(handle, ctypes.byref(exit_code)):
                    return exit_code.value == still_active
                return True
            finally:
                kernel32.CloseHandle(handle)
        except Exception:
            pass

    try:
        os.kill(pid, 0)
    except ProcessLookupError:
        return False
    except PermissionError:
        return True
    except OSError as exc:
        if exc.errno == errno.ESRCH:
            return False
        if exc.errno == errno.EPERM:
            return True
        return False
    return True


def _read_lock_info(lock_path: Path) -> Tuple[Optional[int], Optional[float], Optional[str]]:
    """Parse (pid, ts, token) from a lock file if readable."""
    try:
        raw = lock_path.read_text(encoding="utf-8").strip()
    except OSError:
        return None, None, None
    if not raw:
        return None, None, None
    try:
        data = json.loads(raw)
        if isinstance(data, dict):
            raw_pid = data.get("pid")
            pid = int(raw_pid) if raw_pid is not None else None
            raw_ts = data.get("ts")
            ts = float(raw_ts) if raw_ts is not None else None
            tok = str(data.get("token")) if data.get("token") is not None else None
            return pid, ts, tok
    except (ValueError, TypeError, json.JSONDecodeError):
        pass

    first_line = raw.splitlines()[0].strip()
    if first_line.isdigit():
        return int(first_line), None, None
    return None, None, None


def _is_stale(lock_path: Path, stale_seconds: float) -> bool:
    """Return True if the lock is older than stale_seconds or owned by a dead PID."""
    try:
        mtime = lock_path.stat().st_mtime
    except FileNotFoundError:
        return False
    except OSError:
        return False

    now = time.time()
    age = now - mtime
    if age > stale_seconds:
        return True

    pid, ts, _ = _read_lock_info(lock_path)
    if ts is not None and (now - ts) > stale_seconds:
        return True
    if pid is not None and not _is_pid_alive(pid):
        return True
    return False


@contextmanager
def file_lock(
    path: Union[str, Path],
    timeout: float = 600.0,
    poll_interval: float = 0.05,
    stale_seconds: float = DEFAULT_STALE_SECONDS,
) -> Iterator[None]:
    """
    Acquire an exclusive lock file using O_CREAT | O_EXCL.
    Breaks stale locks whose PID is dead or age exceeds stale_seconds (default 30 min).
    """
    lock_path = Path(path)
    lock_path.parent.mkdir(parents=True, exist_ok=True)
    token = uuid.uuid4().hex
    deadline = time.monotonic() + max(0.0, timeout)
    acquired = False

    try:
        while True:
            try:
                fd = os.open(str(lock_path), os.O_CREAT | os.O_EXCL | os.O_WRONLY, 0o600)
                try:
                    payload = json.dumps({"pid": os.getpid(), "ts": time.time(), "token": token})
                    os.write(fd, payload.encode("utf-8"))
                finally:
                    os.close(fd)
                acquired = True
                break
            except FileExistsError:
                if _is_stale(lock_path, stale_seconds):
                    try:
                        lock_path.unlink()
                    except FileNotFoundError:
                        pass
                    except OSError:
                        pass
                    continue

                remaining = deadline - time.monotonic()
                if remaining <= 0:
                    raise TimeoutError(
                        f"Could not acquire lock {lock_path} within {timeout:.1f}s"
                    )
                time.sleep(min(poll_interval, remaining))
        yield
    finally:
        if acquired:
            _, _, current_token = _read_lock_info(lock_path)
            if current_token in (None, token):
                try:
                    lock_path.unlink()
                except FileNotFoundError:
                    pass
                except OSError:
                    pass
