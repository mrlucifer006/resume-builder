"""Unit tests for requirements checking and installers (Task 5)."""

import io
import os
import sys
import tarfile
import unittest
import zipfile
from pathlib import Path
from unittest import mock

from tests.fake_server import FakeServer
from tests.helpers import TempHome


class TestRequirementsCheck(unittest.TestCase):
    def test_tectonic_asset_url_linux_x86(self):
        from resume_builder import requirements_check

        url = requirements_check.tectonic_asset_url("Linux", "x86_64")
        self.assertEqual(
            url,
            "https://github.com/tectonic-typesetting/tectonic/releases/download/"
            "tectonic%400.15.0/tectonic-0.15.0-x86_64-unknown-linux-musl.tar.gz",
        )

    def test_tectonic_asset_url_windows(self):
        from resume_builder import requirements_check

        url = requirements_check.tectonic_asset_url("Windows", "AMD64")
        self.assertEqual(
            url,
            "https://github.com/tectonic-typesetting/tectonic/releases/download/"
            "tectonic%400.15.0/tectonic-0.15.0-x86_64-pc-windows-msvc.zip",
        )

    def test_tectonic_asset_url_macos_and_arm(self):
        from resume_builder import requirements_check

        self.assertIn(
            "tectonic-0.15.0-aarch64-unknown-linux-musl.tar.gz",
            requirements_check.tectonic_asset_url("Linux", "aarch64"),
        )
        self.assertIn(
            "tectonic-0.15.0-x86_64-apple-darwin.tar.gz",
            requirements_check.tectonic_asset_url("Darwin", "x86_64"),
        )
        self.assertIn(
            "tectonic-0.15.0-aarch64-apple-darwin.tar.gz",
            requirements_check.tectonic_asset_url("Darwin", "arm64"),
        )
        with self.assertRaises(ValueError):
            requirements_check.tectonic_asset_url("Plan9", "sparc")

    def test_status_reports_missing_tectonic(self):
        from resume_builder import requirements_check

        with TempHome():
            with mock.patch.dict(os.environ, {"PATH": ""}):
                st = requirements_check.status({"llm": {"provider": "none"}})

        self.assertTrue(st["python"]["ok"])
        self.assertTrue(st["packages"]["jinja2"])
        self.assertTrue(st["packages"]["pypdf"])
        self.assertEqual(st["tectonic"], {"ok": False, "path": None})
        self.assertFalse(st["ollama"]["needed"])
        self.assertIn(st["os"], ("linux", "windows", "mac"))

    def test_status_ollama_running_and_models(self):
        from resume_builder import requirements_check

        with TempHome(), FakeServer() as srv:
            srv.set_json({"models": [{"name": "qwen3.5:4b"}, {"name": "llama3:8b"}]})
            with mock.patch("shutil.which", return_value="/usr/bin/ollama"):
                st = requirements_check.status(
                    {"llm": {"provider": "ollama", "base_url": srv.url}}
                )

        self.assertTrue(st["ollama"]["needed"])
        self.assertTrue(st["ollama"]["installed"])
        self.assertTrue(st["ollama"]["running"])
        self.assertEqual(st["ollama"]["models"], ["qwen3.5:4b", "llama3:8b"])

    def test_install_tectonic_tar_gz_and_zip(self):
        from resume_builder import paths, requirements_check

        # 1. .tar.gz archive
        tgz_buf = io.BytesIO()
        with tarfile.open(fileobj=tgz_buf, mode="w:gz") as tf:
            data = b"#!/bin/sh\necho tectonic\n"
            info = tarfile.TarInfo("tectonic")
            info.size = len(data)
            info.mode = 0o644
            tf.addfile(info, io.BytesIO(data))

        events = []
        with TempHome(), FakeServer() as srv:
            srv.set_raw(tgz_buf.getvalue(), content_type="application/octet-stream")
            url = f"{srv.url}/tectonic-0.15.0-x86_64-unknown-linux-musl.tar.gz"
            with mock.patch.object(requirements_check, "tectonic_asset_url", return_value=url):
                installed = requirements_check.install_tectonic(on_progress=events.append)

            self.assertEqual(installed.parent, paths.bin_dir())
            self.assertTrue(installed.is_file())
            self.assertEqual(installed.read_bytes(), b"#!/bin/sh\necho tectonic\n")
            if os.name == "posix":
                self.assertTrue(os.access(installed, os.X_OK))
            self.assertTrue(len(events) >= 1)

        # 2. .zip archive
        zip_buf = io.BytesIO()
        with zipfile.ZipFile(zip_buf, mode="w") as zf:
            zf.writestr("tectonic.exe", b"MZ-fake-exe")

        with TempHome(), FakeServer() as srv:
            srv.set_raw(zip_buf.getvalue(), content_type="application/octet-stream")
            url = f"{srv.url}/tectonic-0.15.0-x86_64-pc-windows-msvc.zip"
            with mock.patch.object(requirements_check, "tectonic_asset_url", return_value=url), \
                 mock.patch.object(sys, "platform", "win32"):
                installed_win = requirements_check.install_tectonic()

            self.assertEqual(installed_win.name, "tectonic.exe")
            self.assertTrue(installed_win.is_file())
            self.assertEqual(installed_win.read_bytes(), b"MZ-fake-exe")

    def test_install_ollama_linux_returns_manual_command(self):
        from resume_builder import requirements_check

        with mock.patch.object(sys, "platform", "linux"), \
             mock.patch("subprocess.run") as mock_run, \
             mock.patch("subprocess.Popen") as mock_popen:
            res = requirements_check.install_ollama()

        mock_run.assert_not_called()
        mock_popen.assert_not_called()
        self.assertFalse(res["started"])
        self.assertEqual(res["manual_command"], "curl -fsSL https://ollama.com/install.sh | sh")
        self.assertTrue(res["url"].startswith("https://"))

    def test_install_ollama_windows_winget(self):
        from resume_builder import requirements_check

        fake_proc = mock.Mock(returncode=0)
        with mock.patch.object(sys, "platform", "win32"), \
             mock.patch("shutil.which", return_value="C:\\Windows\\System32\\winget.exe"), \
             mock.patch("subprocess.run", return_value=fake_proc) as mock_run:
            res = requirements_check.install_ollama()

        self.assertTrue(res["started"])
        self.assertIsNone(res["manual_command"])
        mock_run.assert_called_once()
        cmd = mock_run.call_args[0][0]
        self.assertEqual(
            cmd,
            [
                "winget",
                "install",
                "-e",
                "--id",
                "Ollama.Ollama",
                "--accept-source-agreements",
                "--accept-package-agreements",
            ],
        )


if __name__ == "__main__":
    unittest.main()
