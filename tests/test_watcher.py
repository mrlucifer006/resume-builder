"""Unit tests for certificate & project folder watcher (Task 5)."""

import json
import shutil
import unittest
from pathlib import Path
from unittest import mock

from tests.helpers import TempHome


class TestWatcher(unittest.TestCase):
    def test_watcher_seeds_then_detects(self):
        from resume_builder import paths, watcher

        with TempHome() as home:
            cert_dir = home / "certs"
            projects_dir = home / "projects"
            (cert_dir / "2024").mkdir(parents=True)
            (cert_dir / "2024" / "initial_cert.pdf").write_bytes(b"%PDF-1.4\n")
            (projects_dir / "existing_proj").mkdir(parents=True)

            cfg = {
                "cert_dir": str(cert_dir),
                "projects_dir": str(projects_dir),
                "output_dir": str(home / "out"),
                "llm": {"provider": "none"},
            }
            events = []
            w = watcher.Watcher(lambda: cfg, on_change=events.append, interval=60, settle=0)

            # First poll only seeds state and returns None
            first = w.poll_once()
            self.assertIsNone(first)
            self.assertEqual(events, [])
            state_file = paths.watch_state_file()
            self.assertTrue(state_file.is_file())

            # Add a certificate and a project folder
            (cert_dir / "2025").mkdir()
            (cert_dir / "2025" / "AWS Cloud.pdf").write_bytes(b"%PDF-1.4\nnew")
            new_proj = projects_dir / "cool-ai-app"
            new_proj.mkdir()
            (new_proj / "README.md").write_text("# Cool AI App\nBuilds pipelines in Python.", encoding="utf-8")

            second = w.poll_once()
            self.assertIsNotNone(second)
            self.assertEqual(second["new_certs"], ["2025/AWS Cloud.pdf"])
            self.assertEqual(second["new_projects"], ["cool-ai-app"])
            self.assertEqual(len(events), 1)
            self.assertEqual(events[0], second)

            # Subsequent poll with no changes returns None
            third = w.poll_once()
            self.assertIsNone(third)
            self.assertEqual(len(events), 1)

    def test_watcher_missing_folder_keeps_state(self):
        from resume_builder import paths, watcher

        with TempHome() as home:
            cert_dir = home / "certs"
            projects_dir = home / "projects"
            cert_dir.mkdir()
            (cert_dir / "aws.png").write_bytes(b"img")
            projects_dir.mkdir()
            (projects_dir / "proj1").mkdir()

            cfg = {
                "cert_dir": str(cert_dir),
                "projects_dir": str(projects_dir),
                "output_dir": str(home / "out"),
                "llm": {"provider": "none"},
            }
            events = []
            w = watcher.Watcher(lambda: cfg, on_change=events.append, interval=60, settle=0)

            self.assertIsNone(w.poll_once())
            state_file = paths.watch_state_file()
            before_text = state_file.read_text(encoding="utf-8")

            # Delete the cert_dir (simulates missing/unmounted drive)
            shutil.rmtree(cert_dir)

            self.assertIsNone(w.poll_once())
            self.assertIsNone(w.poll_once())
            self.assertEqual(events, [])
            after_text = state_file.read_text(encoding="utf-8")
            self.assertEqual(before_text, after_text)

    def test_watcher_default_on_change_ingests_and_builds_master_under_lock(self):
        from resume_builder import projects, watcher

        with TempHome() as home:
            cert_dir = home / "certs"
            projects_dir = home / "projects"
            cert_dir.mkdir()
            projects_dir.mkdir()
            (cert_dir / "c1.pdf").write_bytes(b"%PDF")
            (projects_dir / "proj-one").mkdir()

            cfg = {
                "cert_dir": str(cert_dir),
                "projects_dir": str(projects_dir),
                "output_dir": str(home / "out"),
                "llm": {"provider": "none"},
            }
            w = watcher.Watcher(lambda: cfg, interval=60, settle=0)
            self.assertIsNone(w.poll_once())

            # Add new cert and new project
            (cert_dir / "c2.pdf").write_bytes(b"%PDF2")
            p2 = projects_dir / "telemetry-bot"
            p2.mkdir()
            (p2 / "README.md").write_text("# Telemetry Bot\nCollects metrics in Python.", encoding="utf-8")
            (p2 / "app.py").write_text("print('ok')\n", encoding="utf-8")

            lock_used = []
            orig_lock = __import__("resume_builder.lock", fromlist=["file_lock"]).file_lock

            def spy_lock(*args, **kwargs):
                lock_used.append(Path(args[0]))
                return orig_lock(*args, **kwargs)

            with mock.patch("resume_builder.watcher.lock.file_lock", side_effect=spy_lock), \
                 mock.patch("resume_builder.watcher.generate.build_master", return_value=home / "out" / "Master" / "RESUME.pdf") as mock_master:
                res = w.poll_once()

            self.assertIsNotNone(res)
            self.assertEqual(res["new_certs"], ["c2.pdf"])
            self.assertEqual(res["new_projects"], ["telemetry-bot"])
            mock_master.assert_called_once_with(cfg)
            self.assertEqual(len(lock_used), 1)
            stored_projects = projects.load()
            self.assertEqual(len(stored_projects), 1)
            self.assertEqual(stored_projects[0]["folder"], "telemetry-bot")
            self.assertTrue(stored_projects[0]["include"])

    def test_watcher_on_change_error_logged_never_raised(self):
        from resume_builder import watcher

        with TempHome() as home:
            cert_dir = home / "certs"
            cert_dir.mkdir()
            cfg = {"cert_dir": str(cert_dir), "projects_dir": "", "llm": {"provider": "none"}}

            def failing_cb(_changes):
                raise RuntimeError("boom")

            w = watcher.Watcher(lambda: cfg, on_change=failing_cb, interval=60, settle=0)
            self.assertIsNone(w.poll_once())

            (cert_dir / "added.png").write_bytes(b"png")
            res = w.poll_once()
            self.assertEqual(res, {"new_certs": ["added.png"], "new_projects": []})

    def test_watcher_start_and_stop(self):
        from resume_builder import watcher

        with TempHome() as home:
            cert_dir = home / "certs"
            cert_dir.mkdir()
            cfg = {"cert_dir": str(cert_dir), "projects_dir": "", "llm": {"provider": "none"}}
            w = watcher.Watcher(lambda: cfg, on_change=lambda _c: None, interval=0.05, settle=0)
            w.start()
            w.start()  # idempotent
            w.stop(timeout=2.0)


if __name__ == "__main__":
    unittest.main()
