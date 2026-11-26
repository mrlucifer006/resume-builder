"""Unit tests for Task 4 cross-platform file lock."""

import json
import os
import threading
import time
import unittest

from tests.helpers import TempHome


class TestLock(unittest.TestCase):
    def test_lock_blocks_second_holder(self):
        from resume_builder import lock

        with TempHome() as home:
            lock_path = home / "pipeline.lock"
            entered = threading.Event()
            release = threading.Event()
            holder_error: list[BaseException] = []

            def holder() -> None:
                try:
                    with lock.file_lock(lock_path, timeout=5.0):
                        entered.set()
                        release.wait(timeout=5.0)
                except BaseException as exc:
                    holder_error.append(exc)

            t = threading.Thread(target=holder, daemon=True)
            t.start()
            self.assertTrue(entered.wait(timeout=2.0))

            try:
                with self.assertRaises(TimeoutError):
                    with lock.file_lock(lock_path, timeout=0.2):
                        pass
            finally:
                release.set()
                t.join(timeout=2.0)

            self.assertEqual(holder_error, [])
            self.assertFalse(lock_path.exists())

            with lock.file_lock(lock_path, timeout=1.0):
                self.assertTrue(lock_path.exists())
            self.assertFalse(lock_path.exists())

    def test_lock_breaks_stale(self):
        from resume_builder import lock

        with TempHome() as home:
            # 1. Dead PID lock is broken immediately
            dead_lock = home / "dead_pid.lock"
            dead_lock.write_text(json.dumps({"pid": 99999999, "ts": time.time()}), encoding="utf-8")
            with lock.file_lock(dead_lock, timeout=1.0):
                data = json.loads(dead_lock.read_text(encoding="utf-8"))
                self.assertEqual(data["pid"], os.getpid())
            self.assertFalse(dead_lock.exists())

            # 2. Alive PID but older than 30 minutes is broken
            old_lock = home / "old_age.lock"
            old_ts = time.time() - 1900.0
            old_lock.write_text(json.dumps({"pid": os.getpid(), "ts": old_ts}), encoding="utf-8")
            os.utime(old_lock, (old_ts, old_ts))
            with lock.file_lock(old_lock, timeout=1.0):
                data = json.loads(old_lock.read_text(encoding="utf-8"))
                self.assertGreater(data["ts"], old_ts + 1000.0)
            self.assertFalse(old_lock.exists())


if __name__ == "__main__":
    unittest.main()
