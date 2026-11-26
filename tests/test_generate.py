"""Unit tests for Task 4 resume generation (master + tailored outputs)."""

import json
import re
import unittest
from pathlib import Path
from unittest import mock

from tests.helpers import TempHome

FIXTURE_JD = Path(__file__).resolve().parent / "fixtures" / "sample_jd.txt"


def _minimal_profile() -> dict:
    return {
        "contact": {
            "name": "Alex Rivera",
            "headline": "Backend Developer",
            "email": "alex@example.com",
            "phone": "+1 555-0100",
            "location": "Austin, TX",
            "linkedin": "https://linkedin.com/in/alex",
            "github": "https://github.com/alex",
            "website": "https://alex.dev",
        },
        "summary": (
            "Software engineer focused on backend APIs and containerized pipelines. "
            "Experienced with Python, Flask, MySQL, and Docker."
        ),
        "education": [
            {
                "institution": "State University",
                "location": "Austin, TX",
                "degree": "B.S. Computer Science",
                "period": "2020 - 2024",
                "score": "3.9 GPA",
            }
        ],
        "skills": [
            {"name": "Python (Flask)", "group": "Core Languages"},
            {"name": "MySQL", "group": "Backend"},
            {"name": "Docker & GitHub Actions", "group": "DevOps"},
        ],
        "experience": [
            {
                "company": "Acme Corp",
                "role": "Backend Intern",
                "period": "Summer 2023",
                "bullets": ["Built REST APIs in Flask with automated CI/CD checks."],
                "tech": ["Python", "Flask", "Docker"],
            }
        ],
        "projects": [
            {
                "title": "Telemetry Collector",
                "description": "High-throughput metric ingestor built with Python and Docker.",
                "bullets": ["Processed streaming telemetry via Python and Docker containers."],
                "tech_stack": ["Python", "Docker"],
                "url": "https://github.com/alex/telemetry",
                "featured": True,
                "include": True,
                "source": "resume",
                "folder": "",
            }
        ],
        "leadership": [
            {
                "title": "Systems Club",
                "role": "Coordinator",
                "period": "2023",
                "bullets": ["Led Linux workshops."],
            }
        ],
        "achievements": ["1st Place Regional Hackathon & 100% Uptime"],
        "certificates": [],
        "certificate_titles": {},
        "hidden_certificates": [],
    }


class TestGenerate(unittest.TestCase):
    def test_safe_name(self):
        from resume_builder import generate

        self.assertRegex(generate.safe_name("R&D / AI"), r"^[A-Za-z0-9_-]+$")
        self.assertRegex(generate.safe_name("Café Dev"), r"^[A-Za-z0-9_-]+$")
        self.assertEqual(generate.safe_name("   ---   "), "")

    def test_output_dir_sanitized(self):
        from resume_builder import generate, profile

        jd = FIXTURE_JD.read_text(encoding="utf-8")
        with TempHome() as home:
            out_root = home / "output"
            profile.save(_minimal_profile())
            cfg = {
                "output_dir": str(out_root),
                "cert_dir": "",
                "projects_dir": "",
                "llm": {"provider": "none"},
            }

            def fake_build_resume(profile, tailored=None, out_dir=None, name="resume"):
                d = Path(out_dir)
                d.mkdir(parents=True, exist_ok=True)
                pdf_p = d / f"{name}.pdf"
                tex_p = d / f"{name}.tex"
                pdf_p.write_bytes(b"%PDF-1.4\n")
                tex_p.write_text("% tex\n", encoding="utf-8")
                return pdf_p, tex_p

            fake_ats = {
                "score": 85,
                "breakdown": {},
                "matched": ["Python"],
                "missing": [],
                "missing_supported": [],
                "missing_unsupported": [],
                "role_in_resume": True,
                "suggestions": [],
                "pages": 1,
                "disclaimer": "approx",
            }

            with mock.patch("resume_builder.generate.latex.build_resume", side_effect=fake_build_resume), mock.patch(
                "resume_builder.generate.ats.score", return_value=fake_ats
            ), mock.patch(
                "resume_builder.generate.research_mod.research_company",
                return_value={
                    "company": "R&D / AI",
                    "summary": "",
                    "products": [],
                    "values": [],
                    "tech": [],
                    "sources": [],
                    "fetched_at": "",
                    "used_llm": False,
                },
            ):
                res = generate.build_tailored(cfg, "R&D / AI", "Café Dev", jd)
                res2 = generate.build_tailored(cfg, "R&D / AI", "Café Dev", jd)

            run_dir = Path(res["dir"])
            self.assertRegex(run_dir.name, r"^[A-Za-z0-9_-]+_\d{4}-\d{2}-\d{2}$")
            self.assertTrue((run_dir / "resume.pdf").is_file())
            self.assertTrue((run_dir / "resume.tex").is_file())
            self.assertTrue((run_dir / "jd.txt").is_file())
            self.assertTrue((run_dir / "ats_report.json").is_file())
            self.assertEqual(res["ats"]["score"], 85)

            run_dir2 = Path(res2["dir"])
            self.assertNotEqual(run_dir2, run_dir)
            self.assertTrue(run_dir2.name.endswith("_2"))

    def test_build_tailored_optimization_retry_and_list_runs(self):
        from resume_builder import generate, profile

        jd = FIXTURE_JD.read_text(encoding="utf-8")
        with TempHome() as home:
            out_root = home / "output"
            profile.save(_minimal_profile())
            cfg = {
                "output_dir": str(out_root),
                "cert_dir": "",
                "projects_dir": "",
                "llm": {"provider": "none"},
            }

            def fake_build_resume(profile, tailored=None, out_dir=None, name="resume"):
                d = Path(out_dir)
                d.mkdir(parents=True, exist_ok=True)
                pdf_p = d / f"{name}.pdf"
                tex_p = d / f"{name}.tex"
                marker = "retry" if "_retry_tmp" in str(d) else "first"
                pdf_p.write_bytes(f"%PDF-{marker}\n".encode("utf-8"))
                tex_p.write_text(f"% {marker}\n", encoding="utf-8")
                return pdf_p, tex_p

            reports = [
                {
                    "score": 68,
                    "breakdown": {},
                    "matched": ["Python"],
                    "missing": ["SQL"],
                    "missing_supported": ["SQL"],
                    "missing_unsupported": [],
                    "role_in_resume": True,
                    "suggestions": [],
                    "pages": 1,
                    "disclaimer": "approx",
                },
                {
                    "score": 82,
                    "breakdown": {},
                    "matched": ["Python", "SQL"],
                    "missing": [],
                    "missing_supported": [],
                    "missing_unsupported": [],
                    "role_in_resume": True,
                    "suggestions": [],
                    "pages": 1,
                    "disclaimer": "approx",
                },
            ]

            with mock.patch("resume_builder.generate.latex.build_resume", side_effect=fake_build_resume), mock.patch(
                "resume_builder.generate.ats.score", side_effect=reports
            ), mock.patch("resume_builder.generate.tailor.tailor", wraps=__import__("resume_builder.tailor", fromlist=["tailor"]).tailor) as spy_tailor:
                res = generate.build_tailored(cfg, "Nimbus Analytics", "Backend Intern", jd, about="Data platform.")

            self.assertEqual(spy_tailor.call_count, 2)
            self.assertEqual(res["ats"]["score"], 82)
            self.assertEqual(Path(res["tex"]).read_text(encoding="utf-8"), "% retry\n")
            self.assertTrue((Path(res["dir"]) / "about_company.txt").is_file())
            saved_rep = json.loads((Path(res["dir"]) / "ats_report.json").read_text(encoding="utf-8"))
            self.assertEqual(saved_rep["score"], 82)

            runs = generate.list_runs(cfg, limit=20)
            self.assertEqual(len(runs), 1)
            self.assertEqual(runs[0]["company"], "Nimbus Analytics")
            self.assertEqual(runs[0]["role"], "Backend Intern")
            self.assertEqual(runs[0]["score"], 82)

    def test_build_master_end_to_end(self):
        from resume_builder import generate, latex, profile

        if latex.tectonic_bin() is None:
            self.skipTest("tectonic binary not installed")

        with TempHome() as home:
            cert_dir = home / "certs"
            (cert_dir / "2024").mkdir(parents=True)
            (cert_dir / "2024" / "Python \u2013 Caf\u00e9.pdf").write_bytes(b"%PDF-1.4\n")

            out_root = home / "Resume Output"
            profile.save(_minimal_profile())
            cfg = {
                "output_dir": str(out_root),
                "cert_dir": str(cert_dir),
                "projects_dir": "",
                "llm": {"provider": "none"},
            }

            pdf_path = generate.build_master(cfg)
            self.assertEqual(pdf_path, out_root / "Master" / "RESUME.pdf")
            self.assertTrue(pdf_path.is_file())
            self.assertEqual(latex.page_count(pdf_path), 1)


if __name__ == "__main__":
    unittest.main()
