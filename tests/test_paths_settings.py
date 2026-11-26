import os
import stat
import unittest
from pathlib import Path

from resume_builder import paths, settings
from tests.helpers import TempHome


class TestPathsAndSettings(unittest.TestCase):
    def test_data_dir_respects_rb_home(self):
        with TempHome() as home:
            d = paths.data_dir()
            self.assertEqual(d, home)
            self.assertTrue(d.is_dir())
            self.assertEqual(paths.settings_file(), home / "settings.json")
            self.assertEqual(paths.profile_file(), home / "profile.json")
            self.assertEqual(paths.projects_file(), home / "projects.json")
            self.assertEqual(paths.watch_state_file(), home / "watch_state.json")
            self.assertEqual(paths.bin_dir(), home / "bin")
            self.assertEqual(paths.log_dir(), home / "logs")

    def test_settings_roundtrip_and_defaults(self):
        with TempHome():
            loaded = settings.load()
            self.assertEqual(loaded, settings.DEFAULTS)
            self.assertFalse(loaded["setup_complete"])
            self.assertEqual(loaded["port"], 2006)
            self.assertEqual(loaded["llm"]["provider"], "none")

            loaded["llm"]["provider"] = "ollama"
            loaded["llm"]["model"] = "qwen3.5:4b"
            settings.save(loaded)

            reloaded = settings.load()
            self.assertEqual(reloaded["llm"]["provider"], "ollama")
            self.assertEqual(reloaded["llm"]["model"], "qwen3.5:4b")
            self.assertEqual(reloaded["port"], 2006)
            self.assertIn("api_key", reloaded["llm"])

    @unittest.skipIf(os.name == "nt", "POSIX file permissions only")
    def test_settings_file_mode_600(self):
        with TempHome():
            data = settings.load()
            data["llm"]["api_key"] = "sk-secret1234"
            settings.save(data)
            mode = stat.S_IMODE(paths.settings_file().stat().st_mode)
            self.assertEqual(mode, 0o600)

    def test_masked_hides_key(self):
        with TempHome():
            data = settings.load()
            data["llm"]["api_key"] = "sk-abcdefgh1234"
            m = settings.masked(data)
            self.assertEqual(m["llm"]["api_key"], "sk-\u20261234")
            # Does not mutate input dict
            self.assertEqual(data["llm"]["api_key"], "sk-abcdefgh1234")

            data["llm"]["api_key"] = ""
            m_empty = settings.masked(data)
            self.assertEqual(m_empty["llm"]["api_key"], "")

    def test_port_env_override(self):
        with TempHome():
            prev = os.environ.get("RB_PORT")
            try:
                os.environ.pop("RB_PORT", None)
                self.assertEqual(settings.port(), 2006)

                data = settings.load()
                data["port"] = 2099
                settings.save(data)
                self.assertEqual(settings.port(), 2099)

                os.environ["RB_PORT"] = "3010"
                self.assertEqual(settings.port(), 3010)
            finally:
                if prev is None:
                    os.environ.pop("RB_PORT", None)
                else:
                    os.environ["RB_PORT"] = prev

    def test_output_dir_default_and_override(self):
        with TempHome() as home:
            self.assertEqual(settings.output_dir(), paths.default_output_dir())
            custom = home / "my_outputs"
            data = settings.load()
            data["output_dir"] = str(custom)
            settings.save(data)
            self.assertEqual(settings.output_dir(), custom)


if __name__ == "__main__":
    unittest.main()
