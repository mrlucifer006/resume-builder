import shutil
import subprocess
import tempfile
import unittest
from pathlib import Path

from resume_builder import autostart


class TestAutostart(unittest.TestCase):
    def test_render_systemd_unit_spaces_and_escaping(self):
        app_dir = "/home/user/100% Real/resume builder"
        venv_py = '/home/user/100% Real/resume builder/.venv/bin/python'
        unit = autostart.render_systemd_unit(app_dir, venv_py, 2006)
        lines = unit.splitlines()

        self.assertIn("WorkingDirectory=/home/user/100%% Real/resume builder", lines)
        wd_line = next(line for line in lines if line.startswith("WorkingDirectory="))
        self.assertNotIn('"', wd_line)
        self.assertIn("resume builder", wd_line)

        self.assertIn(
            'ExecStart="/home/user/100%% Real/resume builder/.venv/bin/python" -m resume_builder serve',
            lines,
        )
        self.assertIn("Environment=PATH=%h/.local/bin:/usr/local/bin:/usr/bin:/bin", lines)
        self.assertIn("Environment=RB_PORT=2006", lines)

    def test_render_systemd_unit_escapes_quotes_and_backslashes_in_execstart(self):
        unit = autostart.render_systemd_unit(
            "/opt/app dir",
            r'/opt/app dir/py"bin\100%',
            3010,
        )
        self.assertIn(
            r'ExecStart="/opt/app dir/py\"bin\\100%%" -m resume_builder serve',
            unit.splitlines(),
        )
        self.assertIn("Environment=RB_PORT=3010", unit.splitlines())

    def test_render_desktop_entry(self):
        desktop = autostart.render_desktop_entry(
            "/home/user/My Apps/resume-builder",
            "/home/user/My Apps/resume-builder/.venv/bin/python",
            2010,
        )
        lines = desktop.splitlines()
        self.assertIn("Path=/home/user/My Apps/resume-builder", lines)
        self.assertIn(
            'Exec=env RB_PORT=2010 "/home/user/My Apps/resume-builder/.venv/bin/python" -m resume_builder serve',
            lines,
        )

    def test_render_startup_vbs(self):
        vbs = autostart.render_startup_vbs(r"C:\Users\Test User\My Apps\resume-builder")
        self.assertIn(
            r'WshShell.CurrentDirectory = "C:\Users\Test User\My Apps\resume-builder"',
            vbs,
        )
        self.assertIn(
            r'""C:\Users\Test User\My Apps\resume-builder\.venv\Scripts\pythonw.exe""',
            vbs,
        )

    def test_cli_writes_nested_dest_and_vbs_ignores_python_port(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            unit_dest = root / "a" / "b" / "resume-builder.service"
            rc = autostart.main(
                ["systemd", str(unit_dest), "/tmp/app dir", "/tmp/app dir/.venv/bin/python", "2006"]
            )
            self.assertEqual(rc, 0)
            self.assertTrue(unit_dest.is_file())
            self.assertIn("WorkingDirectory=/tmp/app dir", unit_dest.read_text(encoding="utf-8"))

            vbs_dest = root / "nested" / "ResumeBuilder.vbs"
            rc_vbs = autostart.main(
                ["vbs", str(vbs_dest), r"C:\My Apps\resume-builder", "ignored", "ignored"]
            )
            self.assertEqual(rc_vbs, 0)
            self.assertIn(
                r'""C:\My Apps\resume-builder\.venv\Scripts\pythonw.exe""',
                vbs_dest.read_text(encoding="utf-8"),
            )

    @unittest.skipUnless(shutil.which("systemd-analyze"), "systemd-analyze not installed")
    def test_systemd_analyze_verify_unit_with_spaces(self):
        with tempfile.TemporaryDirectory() as tmp:
            app_dir = Path(tmp) / "app dir with spaces"
            app_dir.mkdir()
            unit_file = Path(tmp) / "resume-builder.service"
            unit_text = autostart.render_systemd_unit(
                str(app_dir),
                str(app_dir / ".venv" / "bin" / "python"),
                2006,
            )
            unit_file.write_text(unit_text, encoding="utf-8")

            proc = subprocess.run(
                ["systemd-analyze", "--user", "verify", str(unit_file)],
                capture_output=True,
                text=True,
                check=False,
            )
            combined = f"{proc.stdout}\n{proc.stderr}".lower()
            self.assertNotIn("bad unit file setting", combined, msg=combined)
            self.assertNotIn("fatal", combined, msg=combined)


if __name__ == "__main__":
    unittest.main()
