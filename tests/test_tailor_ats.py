"""Unit tests for Task 4 resume tailoring and ATS scoring."""

import tempfile
import unittest
from pathlib import Path
from typing import Any, Dict, List, Optional
from unittest import mock

from tests.helpers import TempHome

FIXTURES = Path(__file__).resolve().parent / "fixtures"
FIXTURE_JD = FIXTURES / "sample_jd.txt"
FIXTURE_PDF = FIXTURES / "sample_resume.pdf"


class _SequenceFakeLLM:
    name = "fake"

    def __init__(self, responses: List[Optional[Dict[str, Any]]]) -> None:
        self.responses = list(responses)
        self.calls: List[tuple[str, str]] = []

    def generate_json(self, prompt: str, system: str, timeout: int = 180) -> Optional[Dict[str, Any]]:
        self.calls.append((prompt, system))
        if not self.responses:
            return None
        return self.responses.pop(0)

    def check(self) -> tuple[bool, str]:
        return True, "fake OK"


def _sample_profile() -> Dict[str, Any]:
    return {
        "contact": {
            "name": "Alex Rivera",
            "headline": "Backend Developer",
            "email": "alex@example.com",
            "phone": "+1 555-0100",
            "location": "Austin, TX",
            "linkedin": "https://linkedin.com/in/alex",
            "github": "https://github.com/alex",
            "website": "",
        },
        "summary": (
            "Versatile software engineer focused on AI integration and backend development. "
            "Experienced in building practical web applications and automated pipelines."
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
            {"name": "MySQL / SQLite3", "group": "Backend"},
            {"name": "Docker & GitHub Actions", "group": "DevOps"},
        ],
        "experience": [
            {
                "company": "Acme Labs",
                "role": "Backend Intern",
                "period": "Summer 2024",
                "bullets": [
                    "Built 3 REST endpoints in Flask serving 500 daily requests.",
                    "Automated MySQL backups with GitHub Actions.",
                ],
                "tech": ["Python", "Flask", "MySQL"],
            }
        ],
        "projects": [
            {
                "title": "Quiet Scan",
                "featured": True,
                "include": True,
                "description": "Audio detection containerized via Docker with ALSA/V4L2 passthrough.",
                "bullets": ["Containerized audio pipeline via Docker with ALSA/V4L2 passthrough."],
                "tech_stack": ["Python", "Flask", "Docker"],
                "url": "https://github.com/alex/quiet-scan",
            }
        ],
        "leadership": [
            {
                "title": "Coding Club",
                "role": "Lead",
                "period": "2023 - 2024",
                "bullets": ["Organized weekly backend workshops."],
            }
        ],
        "achievements": ["1st Place Regional Hackathon"],
        "certificates": [
            {"file": "2024/aws.pdf", "title": "AWS Cloud Practitioner", "year": "2024"}
        ],
    }


class TestTailor(unittest.TestCase):
    def test_tailor_without_llm_never_adds_unknown_skills(self):
        from resume_builder import tailor

        jd = FIXTURE_JD.read_text(encoding="utf-8")
        res = tailor.tailor(
            profile=_sample_profile(),
            jd=jd,
            company="Nimbus Analytics",
            role="Backend Developer Intern",
            client=None,
            about="Nimbus uses Kubernetes and PostgreSQL extensively.",
        )

        combined = " ".join(
            [
                res["summary"],
                res["keywords_line"] or "",
                " ".join(g["items"] for g in res["skills_groups"]),
                " ".join(" ".join(p["bullets"]) + " " + p["tech"] for p in res["projects"]),
                " ".join(" ".join(e["bullets"]) + " " + e["tech"] for e in res["experience"]),
            ]
        ).lower()
        self.assertNotIn("kubernetes", combined)
        self.assertNotIn("postgresql", combined)

    def test_deterministic_summary_and_supported_skills(self):
        from resume_builder import tailor

        jd = FIXTURE_JD.read_text(encoding="utf-8")
        res = tailor.tailor(
            profile=_sample_profile(),
            jd=jd,
            company="Nimbus Analytics",
            role="Backend Developer Intern",
            client=None,
        )
        summary = res["summary"]
        self.assertIn("Backend Developer Intern", summary)
        self.assertTrue(summary.endswith("Seeking the Backend Developer Intern role at Nimbus Analytics."))
        body_without_final = summary.rsplit("Seeking the ", 1)[0]
        self.assertNotIn("Nimbus Analytics", body_without_final)
        self.assertFalse(tailor.has_first_person(summary))

        kw_line = res["keywords_line"] or ""
        for expected in ("SQL", "CI/CD", "REST API", "Linux", "Python", "Flask", "Docker"):
            self.assertIn(expected, kw_line)

        all_group_text = " ".join(g["items"] for g in res["skills_groups"])
        for expected in ("SQL", "CI/CD", "REST API", "Linux"):
            self.assertIn(expected, all_group_text)

    def test_llm_summary_retry_on_unverified_skills(self):
        from resume_builder import tailor

        jd = FIXTURE_JD.read_text(encoding="utf-8")
        client = _SequenceFakeLLM(
            [
                {
                    "summary": "Backend Developer Intern-focused engineer skilled in Python, Flask, and PostgreSQL for Nimbus Analytics.",
                    "projects": [],
                    "experience": [],
                },
                {
                    "summary": "Backend Developer Intern-focused engineer skilled in Python, Flask, SQL, and Docker seeking the role at Nimbus Analytics.",
                },
            ]
        )
        res = tailor.tailor(
            profile=_sample_profile(),
            jd=jd,
            company="Nimbus Analytics",
            role="Backend Developer Intern",
            client=client,
        )
        self.assertEqual(len(client.calls), 2)
        self.assertTrue(res["llm_used"])
        self.assertIn("SQL", res["summary"])
        self.assertNotIn("PostgreSQL", res["summary"])
        self.assertTrue(any("Rejected LLM summary" in n for n in res["notes"]))

        bad_client = _SequenceFakeLLM(
            [
                {"summary": "Skilled in Kubernetes and PostgreSQL.", "projects": [], "experience": []},
                {"summary": "Still mentions Kubernetes."},
            ]
        )
        res2 = tailor.tailor(
            profile=_sample_profile(),
            jd=jd,
            company="Nimbus Analytics",
            role="Backend Developer Intern",
            client=bad_client,
        )
        self.assertNotIn("Kubernetes", res2["summary"])
        self.assertTrue(res2["summary"].endswith("Seeking the Backend Developer Intern role at Nimbus Analytics."))
        self.assertTrue(any("Rejected LLM summary" in n for n in res2["notes"]))

    def test_llm_summary_rejects_first_person_pronouns(self):
        from resume_builder import tailor

        jd = FIXTURE_JD.read_text(encoding="utf-8")
        self.assertTrue(tailor.has_first_person("I am a software engineer."))
        self.assertTrue(tailor.has_first_person("My experience includes Python and Flask."))
        self.assertTrue(tailor.has_first_person("Built by me."))
        self.assertFalse(tailor.has_first_person("Backend engineer specializing in Python and I/O."))

        client = _SequenceFakeLLM(
            [
                {
                    "summary": "I am a Backend Developer Intern-focused engineer skilled in Python and Flask for Nimbus Analytics.",
                    "projects": [],
                    "experience": [],
                },
                {
                    "summary": "Backend engineer specializing in Python, Flask, and Docker, seeking the Backend Developer Intern role at Nimbus Analytics.",
                },
            ]
        )
        res = tailor.tailor(
            profile=_sample_profile(),
            jd=jd,
            company="Nimbus Analytics",
            role="Backend Developer Intern",
            client=client,
        )
        self.assertEqual(len(client.calls), 2)
        self.assertFalse(tailor.has_first_person(res["summary"]))
        self.assertTrue(any("first-person" in n for n in res["notes"]))

        still_fp = _SequenceFakeLLM(
            [
                {"summary": "My focus is Python and Docker.", "projects": [], "experience": []},
                {"summary": "I build backend systems with Python."},
            ]
        )
        res2 = tailor.tailor(
            profile=_sample_profile(),
            jd=jd,
            company="Nimbus Analytics",
            role="Backend Developer Intern",
            client=still_fp,
        )
        self.assertFalse(tailor.has_first_person(res2["summary"]))

    def test_llm_bullet_fact_guard_rejects_invented_digits_and_skills(self):
        from resume_builder import tailor

        jd = FIXTURE_JD.read_text(encoding="utf-8")
        client = _SequenceFakeLLM(
            [
                {
                    "summary": "Backend engineer skilled in Python, Flask, and Docker seeking Backend Developer Intern at Nimbus Analytics.",
                    "projects": [
                        {
                            "title": "Quiet Scan",
                            "bullets": ["Reduced latency by 99% using Docker."],
                        }
                    ],
                    "experience": [
                        {
                            "title": "Acme Labs",
                            "bullets": ["Deployed Flask services on Kubernetes clusters."],
                        }
                    ],
                }
            ]
        )
        res = tailor.tailor(
            profile=_sample_profile(),
            jd=jd,
            company="Nimbus Analytics",
            role="Backend Developer Intern",
            client=client,
        )
        self.assertEqual(
            res["projects"][0]["bullets"],
            ["Containerized audio pipeline via Docker with ALSA/V4L2 passthrough."],
        )
        self.assertEqual(
            res["experience"][0]["bullets"],
            [
                "Built 3 REST endpoints in Flask serving 500 daily requests.",
                "Automated MySQL backups with GitHub Actions.",
            ],
        )
        self.assertTrue(any("invented digits" in n for n in res["notes"]))
        self.assertTrue(any("unverified skills" in n for n in res["notes"]))


class TestAtsScoring(unittest.TestCase):
    def test_ats_score_fixture_pdf_and_breakdown(self):
        from resume_builder import ats

        jd_text = FIXTURE_JD.read_text(encoding="utf-8")
        report = ats.score(FIXTURE_PDF, jd_text, _sample_profile())

        self.assertIsInstance(report["score"], int)
        self.assertGreaterEqual(report["score"], 0)
        self.assertLessEqual(report["score"], 100)

        expected_max = {
            "keyword_coverage": 40,
            "hard_skills": 25,
            "sections_and_contact": 15,
            "parseability": 10,
            "format": 10,
        }
        self.assertEqual(set(report["breakdown"].keys()), set(expected_max.keys()))
        for key, max_pts in expected_max.items():
            entry = report["breakdown"][key]
            self.assertEqual(entry["max"], max_pts)
            self.assertIn("points", entry)
            self.assertIn("detail", entry)
            self.assertLessEqual(entry["points"], max_pts)

    def test_ats_missing_unsupported_and_role_in_resume(self):
        from resume_builder import ats

        jd = FIXTURE_JD.read_text(encoding="utf-8")
        fake_resume_text = (
            "Alex Rivera\n"
            "test@example.com | +1 555-0100\n"
            "SUMMARY\n"
            "Backend Developer Intern-focused engineer skilled in Python, Flask, Docker, REST API, SQL, CI/CD, Linux.\n"
            "EDUCATION\nB.S. Computer Science\n"
            "SKILLS\nPython, Flask, MySQL, Docker, GitHub Actions, SQL, CI/CD, REST API, Linux\n"
            "EXPERIENCE\n- Built web services.\n"
            "PROJECTS\n- Engineered Quiet Scan with Python and Docker.\n"
            + (" word" * 350)
        )
        profile = {
            "contact": {},
            "summary": "Python Flask MySQL Docker GitHub Actions ALSA/V4L2",
            "skills": [],
            "projects": [],
            "experience": [],
            "leadership": [],
            "achievements": [],
            "certificates": [],
        }
        with TempHome():
            with tempfile.NamedTemporaryFile(suffix=".pdf") as tmp_pdf, mock.patch(
                "resume_builder.ats.extract_text", return_value=fake_resume_text
            ), mock.patch("resume_builder.ats.page_count", return_value=1):
                rep = ats.score(
                    tmp_pdf.name,
                    jd,
                    profile=profile,
                    company="Nimbus Analytics",
                    role="Backend Developer Intern",
                )
        self.assertTrue(rep["role_in_resume"])
        self.assertIn("PostgreSQL", rep["missing_unsupported"])
        self.assertNotIn("SQL", rep["missing_unsupported"])
        self.assertTrue(
            any(s.startswith("Consider learning / only add if you have real experience:") for s in rep["suggestions"])
        )


if __name__ == "__main__":
    unittest.main()
