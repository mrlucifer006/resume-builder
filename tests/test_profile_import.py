import json
import tempfile
import unittest
from pathlib import Path
from typing import Any, Dict, Optional
from unittest import mock

from tests.helpers import TempHome


class _FakeLLMClient:
    name = "fake"

    def __init__(self, response: Optional[Dict[str, Any]] = None) -> None:
        self.response = response
        self.calls: list[tuple[str, str]] = []

    def generate_json(self, prompt: str, system: str, timeout: int = 180) -> Optional[Dict[str, Any]]:
        self.calls.append((prompt, system))
        return self.response

    def check(self) -> tuple[bool, str]:
        return True, "fake OK"


FIXTURES = Path(__file__).resolve().parent / "fixtures"


class TestProfileStore(unittest.TestCase):
    def test_normalize_profile_junk(self):
        from resume_builder import profile

        raw = {
            "skills": "Python",
            "projects": [1, {"title": " X ", "featured": "false", "tech_stack": "Go"}],
            "contact": None,
            "education": ["bad", {"institution": " Uni ", "score": 3.9}],
            "experience": {"company": "not-a-list"},
            "leadership": [42, {"title": " Club ", "role": " Lead ", "bullets": [" Ran events ", 99]}],
            "achievements": "Won",
            "certificate_titles": "not-a-dict",
            "hidden_certificates": 123,
        }
        norm = profile.normalize(raw)

        self.assertEqual(norm["skills"], [])
        self.assertEqual(len(norm["projects"]), 1)
        self.assertEqual(norm["projects"][0]["title"], "X")
        self.assertIs(norm["projects"][0]["featured"], False)
        self.assertIs(norm["projects"][0]["include"], True)
        self.assertEqual(norm["projects"][0]["source"], "resume")
        self.assertEqual(norm["projects"][0]["tech_stack"], [])

        expected_contact_keys = {
            "name", "headline", "email", "phone", "location", "linkedin", "github", "website"
        }
        self.assertEqual(set(norm["contact"].keys()), expected_contact_keys)
        self.assertTrue(all(v == "" for v in norm["contact"].values()))

        self.assertEqual(len(norm["education"]), 1)
        self.assertEqual(norm["education"][0]["institution"], "Uni")
        self.assertEqual(norm["education"][0]["score"], "3.9")
        self.assertEqual(norm["experience"], [])
        self.assertEqual(len(norm["leadership"]), 1)
        self.assertEqual(norm["leadership"][0]["bullets"], ["Ran events", "99"])
        self.assertEqual(norm["achievements"], [])
        self.assertEqual(norm["certificate_titles"], {})
        self.assertEqual(norm["hidden_certificates"], [])
        self.assertEqual(norm["certificates"], [])

        self.assertEqual(profile.normalize("completely invalid"), profile.empty_profile())

    def test_normalize_adds_https_to_contact_urls(self):
        from resume_builder import profile

        norm = profile.normalize(
            {
                "contact": {
                    "linkedin": "linkedin.com/in/x",
                    "github": "github.com/octocat",
                    "website": "example.dev/portfolio",
                }
            }
        )
        self.assertEqual(norm["contact"]["linkedin"], "https://linkedin.com/in/x")
        self.assertEqual(norm["contact"]["github"], "https://github.com/octocat")
        self.assertEqual(norm["contact"]["website"], "https://example.dev/portfolio")

        already = profile.normalize(
            {
                "contact": {
                    "linkedin": "https://linkedin.com/in/x",
                    "github": "http://github.com/octocat",
                    "website": "",
                }
            }
        )
        self.assertEqual(already["contact"]["linkedin"], "https://linkedin.com/in/x")
        self.assertEqual(already["contact"]["github"], "http://github.com/octocat")
        self.assertEqual(already["contact"]["website"], "")

    def test_save_and_load_stored_roundtrip(self):
        from resume_builder import paths, profile

        with TempHome():
            self.assertEqual(profile.load_stored(), profile.empty_profile())

            p = profile.empty_profile()
            p["contact"]["name"] = "Alex Rivera"
            p["summary"] = "Systems engineer"
            p["achievements"] = ["Dean's List"]
            p["certificates"] = [{"file": "stale.pdf", "title": "Stale", "year": "2024"}]
            profile.save(p)

            raw_saved = json.loads(paths.profile_file().read_text(encoding="utf-8"))
            self.assertNotIn("certificates", raw_saved)

            loaded = profile.load_stored()
            self.assertEqual(loaded["contact"]["name"], "Alex Rivera")
            self.assertEqual(loaded["summary"], "Systems engineer")
            self.assertEqual(loaded["achievements"], ["Dean's List"])
            self.assertEqual(loaded["certificates"], [])

    def test_load_full_merges_folder_projects_and_certs(self):
        from resume_builder import profile, projects

        with TempHome() as home:
            cert_dir = home / "certs"
            (cert_dir / "2024").mkdir(parents=True)
            (cert_dir / "2025").mkdir(parents=True)
            (cert_dir / "2024" / "cert_a.png").write_bytes(b"img")
            (cert_dir / "2024" / "hidden.pdf").write_bytes(b"%PDF-1.4")
            (cert_dir / "2025" / "aws_cloud.pdf").write_bytes(b"%PDF-1.4")

            stored = profile.empty_profile()
            stored["contact"]["name"] = "Alex"
            stored["projects"] = [
                {
                    "title": "Alpha App",
                    "description": "From resume",
                    "bullets": ["Built API"],
                    "tech_stack": ["Python"],
                    "url": "",
                    "featured": True,
                    "include": True,
                    "source": "resume",
                    "folder": "",
                }
            ]
            stored["certificate_titles"] = {"2024/cert_a.png": "Custom Cert A"}
            stored["hidden_certificates"] = ["2024/hidden.pdf"]
            profile.save(stored)

            projects.save(
                [
                    {
                        "title": "Beta Tool",
                        "description": "Folder project",
                        "bullets": [],
                        "tech_stack": ["Go"],
                        "url": "",
                        "featured": False,
                        "include": True,
                        "source": "folder",
                        "folder": "beta-tool",
                    },
                    {
                        "title": "alpha app",
                        "description": "Duplicate title",
                        "bullets": [],
                        "tech_stack": ["Python"],
                        "url": "",
                        "featured": False,
                        "include": True,
                        "source": "folder",
                        "folder": "alpha-app",
                    },
                    {
                        "title": "Gamma Excluded",
                        "description": "Should be omitted",
                        "bullets": [],
                        "tech_stack": ["Rust"],
                        "url": "",
                        "featured": False,
                        "include": False,
                        "source": "folder",
                        "folder": "gamma",
                    },
                ]
            )

            full = profile.load_full({"cert_dir": str(cert_dir)})
            titles = [p["title"] for p in full["projects"]]
            self.assertEqual(titles, ["Alpha App", "Beta Tool"])

            cert_files = [c["file"] for c in full["certificates"]]
            self.assertEqual(cert_files, ["2025/aws_cloud.pdf", "2024/cert_a.png"])
            cert_map = {c["file"]: c["title"] for c in full["certificates"]}
            self.assertEqual(cert_map["2024/cert_a.png"], "Custom Cert A")

            # Unset or missing cert_dir -> empty certificates list
            self.assertEqual(profile.load_full({"cert_dir": ""})["certificates"], [])
            self.assertEqual(profile.load_full({"cert_dir": str(home / "missing")})["certificates"], [])


class TestResumeImport(unittest.TestCase):
    def test_import_no_text_pdf(self):
        from resume_builder import profile, resume_import

        fake = _FakeLLMClient(response={"contact": {"name": "Should Not Run"}})
        res = resume_import.import_resume(FIXTURES / "blank.pdf", fake)
        self.assertEqual(res["warning"], "no_text")
        self.assertEqual(res["raw_text"], "")
        self.assertEqual(res["profile"], profile.empty_profile())
        self.assertEqual(fake.calls, [])

    def test_import_no_llm_regex_contact(self):
        from resume_builder import resume_import

        res = resume_import.import_resume(FIXTURES / "sample_resume.pdf", None)
        self.assertEqual(res["warning"], "no_llm")
        self.assertIn("Test User", res["raw_text"])
        self.assertEqual(res["profile"]["contact"]["email"], "t@x.com")
        self.assertEqual(res["profile"]["contact"]["phone"], "")

    def test_import_failed_llm_regex_contact_fallback(self):
        from resume_builder import resume_import

        sample_text = (
            "Jane Doe\n"
            "jane.doe@example.org | +1 (555) 234-5678 | "
            "linkedin.com/in/janedoe | https://github.com/janedoe\n"
            "Experienced backend software engineer building distributed systems.\n"
        )
        fake_fail = _FakeLLMClient(response=None)
        with mock.patch.object(resume_import, "extract_text", return_value=sample_text):
            res = resume_import.import_resume(Path("dummy.pdf"), fake_fail)

        self.assertEqual(res["warning"], "no_llm")
        self.assertEqual(len(fake_fail.calls), 1)
        contact = res["profile"]["contact"]
        self.assertEqual(contact["email"], "jane.doe@example.org")
        self.assertEqual(contact["phone"], "+1 (555) 234-5678")
        self.assertEqual(contact["linkedin"], "https://linkedin.com/in/janedoe")
        self.assertEqual(contact["github"], "https://github.com/janedoe")

    def test_import_with_fake_llm(self):
        from resume_builder import profile, resume_import

        canned = {
            "contact": {"name": " Test User ", "email": "t@x.com", "website": "https://a.dev"},
            "summary": " Dev & builder ",
            "education": [{"institution": "Uni", "degree": "BE", "period": "2024-2028"}],
            "skills": [{"name": "Python", "group": "Lang"}],
            "experience": [{"company": "Co", "role": "Intern", "period": "2025", "bullets": ["Did #1 thing"]}],
            "projects": [{"title": "Proj", "tech_stack": ["Python"], "bullets": ["Built it."]}],
            "achievements": ["Won hackathon"],
        }
        fake = _FakeLLMClient(response=canned)
        res = resume_import.import_resume(FIXTURES / "sample_resume.pdf", fake)
        self.assertIsNone(res["warning"])
        self.assertEqual(res["profile"], profile.normalize(canned))
        self.assertEqual(len(fake.calls), 1)
        prompt, system = fake.calls[0]
        self.assertIn("Test User", prompt)
        self.assertIn("never invent", system.lower())


class TestProjects(unittest.TestCase):
    def test_scan_skips_hidden_and_venv(self):
        from resume_builder import projects

        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            for name in ("proj-one", "app_two", ".git", ".hidden", ".venv", "venv", "node_modules"):
                (root / name).mkdir()
            (root / "notes.txt").write_text("not a dir", encoding="utf-8")

            self.assertEqual(projects.scan(root), ["app_two", "proj-one"])
            self.assertEqual(projects.scan(root / "missing"), [])

    def test_describe_without_llm_uses_readme_first_paragraph(self):
        from resume_builder import projects

        with tempfile.TemporaryDirectory() as tmp:
            folder = Path(tmp) / "smart-sensor-ai"
            folder.mkdir()
            (folder / "README.md").write_text(
                "# Smart Sensor AI\n"
                "![build](https://img.shields.io/badge/build-passing-green)\n\n"
                "Monitors **environmental telemetry** using [Flask](https://flask.palletsprojects.com) and Python sensors.\n\n"
                "## Installation\nRun pip install.\n",
                encoding="utf-8",
            )
            (folder / "main.py").write_text("print('ok')\n", encoding="utf-8")
            (folder / "requirements.txt").write_text("flask==3.0.0\n", encoding="utf-8")
            (folder / ".git").mkdir()
            (folder / ".git" / "config").write_text(
                '[remote "origin"]\n\turl = git@github.com:example/smart-sensor.git\n',
                encoding="utf-8",
            )

            entry = projects.describe(folder, None)
            self.assertEqual(entry["source"], "folder")
            self.assertIs(entry["include"], True)
            self.assertEqual(entry["folder"], "smart-sensor-ai")
            self.assertEqual(entry["title"], "Smart Sensor AI")
            self.assertEqual(
                entry["description"],
                "Monitors environmental telemetry using Flask and Python sensors.",
            )
            self.assertIn("Python", entry["tech_stack"])
            self.assertIn("Flask", entry["tech_stack"])
            self.assertEqual(entry["url"], "https://github.com/example/smart-sensor")

    def test_describe_with_fake_llm_fact_guard(self):
        from resume_builder import projects

        with tempfile.TemporaryDirectory() as tmp:
            folder = Path(tmp) / "cli-helper"
            folder.mkdir()
            (folder / "README.md").write_text(
                "# CLI Helper\nA fast command-line utility written in Python.\n",
                encoding="utf-8",
            )
            (folder / "cli.py").write_text("import sys\n", encoding="utf-8")

            fake = _FakeLLMClient(
                response={
                    "title": "CLI Helper",
                    "description": "A fast command-line utility written in Python for daily workflows.",
                    "tech_stack": ["Python", "Kubernetes", "Rust"],
                    "bullets": ["Built a command-line utility in Python."],
                }
            )
            entry = projects.describe(folder, fake)
            self.assertEqual(entry["tech_stack"], ["Python"])
            self.assertEqual(entry["bullets"], ["Built a command-line utility in Python."])
            self.assertEqual(entry["url"], "")

    def test_projects_save_and_load_roundtrip(self):
        from resume_builder import projects

        with TempHome():
            self.assertEqual(projects.load(), [])
            items = [
                {
                    "title": "Demo",
                    "description": "Desc",
                    "bullets": [],
                    "tech_stack": ["Python"],
                    "url": "",
                    "featured": False,
                    "include": True,
                    "source": "folder",
                    "folder": "demo",
                }
            ]
            projects.save(items)
            loaded = projects.load()
            self.assertEqual(loaded, items)


if __name__ == "__main__":
    unittest.main()
