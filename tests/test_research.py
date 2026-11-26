"""Unit tests for Task 4b company web research."""

import datetime
import io
import json
import socket
import unittest
from contextlib import redirect_stdout
from pathlib import Path
from typing import Any, Dict, List, Optional
from unittest import mock
from urllib.parse import quote

from tests.fake_server import FakeServer, RecordedRequest
from tests.helpers import TempHome

FIXTURE_JD = Path(__file__).resolve().parent / "fixtures" / "sample_jd.txt"


def _closed_port_url(path: str = "/") -> str:
    with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as s:
        s.bind(("127.0.0.1", 0))
        port = s.getsockname()[1]
    return f"http://127.0.0.1:{port}{path}"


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
        "summary": "Backend engineer experienced with Python, Flask, and Docker.",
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
            {"name": "Docker", "group": "DevOps"},
        ],
        "experience": [
            {
                "company": "Acme Labs",
                "role": "Backend Intern",
                "period": "Summer 2024",
                "bullets": ["Built REST APIs in Flask with Docker."],
                "tech": ["Python", "Flask", "Docker"],
            }
        ],
        "projects": [
            {
                "title": "Telemetry Service",
                "description": "Metric service built with Python and Docker.",
                "bullets": ["Processed metric events in Python and Docker."],
                "tech_stack": ["Python", "Docker"],
                "url": "https://github.com/alex/telemetry",
                "featured": True,
                "include": True,
                "source": "resume",
                "folder": "",
            }
        ],
        "leadership": [],
        "achievements": [],
        "certificates": [],
        "certificate_titles": {},
        "hidden_certificates": [],
    }


class _FakeLLM:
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


class TestResearch(unittest.TestCase):
    def test_search_parses_results_and_unwraps_redirect(self):
        from resume_builder import research

        html = """
        <html><body>
          <div class="result">
            <a class="result__a" href="//duckduckgo.com/l/?uddg=https%3A%2F%2Fexample.com%2Fabout&amp;rut=abc">Example About</a>
            <a class="result__snippet">Builds developer tools and cloud APIs.</a>
          </div>
          <div class="result">
            <a class="result__a" href="/l/?uddg=https%3A%2F%2Fexample.com%2Fengineering">Engineering Blog</a>
            <div class="result__snippet">Uses Python and PostgreSQL.</div>
          </div>
          <div class="result">
            <a class="result__a" href="https://example.com/direct">Direct Link</a>
            <span class="result__snippet">Direct URL without redirect wrapper.</span>
          </div>
        </body></html>
        """
        with FakeServer() as srv:
            srv.set_raw(html, content_type="text/html; charset=utf-8")
            with mock.patch.object(research, "SEARCH_URL", f"{srv.url}/html/"):
                results = research.search("Example Corp", max_results=2)

            self.assertEqual(len(srv.requests), 1)
            req = srv.requests[0]
            self.assertEqual(req.method, "POST")
            self.assertIn("q=Example+Corp", req.body.decode("utf-8"))
            self.assertEqual(req.headers.get("user-agent"), "Mozilla/5.0 (compatible; ResumeBuilder/0.1)")

            self.assertEqual(len(results), 2)
            self.assertEqual(results[0]["title"], "Example About")
            self.assertEqual(results[0]["url"], "https://example.com/about")
            self.assertEqual(results[0]["snippet"], "Builds developer tools and cloud APIs.")
            self.assertEqual(results[1]["title"], "Engineering Blog")
            self.assertEqual(results[1]["url"], "https://example.com/engineering")
            self.assertEqual(results[1]["snippet"], "Uses Python and PostgreSQL.")

    def test_search_network_error_returns_empty(self):
        from resume_builder import research

        with mock.patch.object(research, "SEARCH_URL", _closed_port_url("/html/")):
            self.assertEqual(research.search("Nimbus Analytics"), [])

        with FakeServer() as srv:
            srv.set_raw("server error", status=500, content_type="text/plain")
            with mock.patch.object(research, "SEARCH_URL", f"{srv.url}/html/"):
                self.assertEqual(research.search("Nimbus Analytics"), [])

    def test_fetch_text_strips_scripts_and_caps_length(self):
        from resume_builder import research

        html = """
        <html>
          <head><style>body { color: red; }</style></head>
          <body>
            <nav>Home Pricing Login</nav>
            <script>var secret = "ignore_me";</script>
            <main>
              <h1>Nimbus Analytics</h1>
              <p>Real-time    telemetry   platform   for   data   teams.</p>
            </main>
            <footer>Copyright 2026</footer>
          </body>
        </html>
        """
        with FakeServer() as srv:
            srv.set_raw(html, content_type="text/html; charset=utf-8")
            text = research.fetch_text(f"{srv.url}/company", limit=35)
            full_text = research.fetch_text(f"{srv.url}/company", limit=8000)

        self.assertLessEqual(len(text), 35)
        self.assertIn("Nimbus Analytics", full_text)
        self.assertIn("Real-time telemetry platform for data teams.", full_text)
        self.assertNotIn("ignore_me", full_text)
        self.assertNotIn("color: red", full_text)
        self.assertNotIn("Home Pricing Login", full_text)
        self.assertNotIn("Copyright 2026", full_text)

    def test_fetch_text_rejects_file_scheme(self):
        from resume_builder import research

        self.assertEqual(research.fetch_text("file:///etc/passwd"), "")
        self.assertEqual(research.fetch_text("ftp://example.com/file"), "")
        self.assertEqual(research.fetch_text("javascript:alert(1)"), "")
        self.assertEqual(research.fetch_text(""), "")

    def test_research_without_llm_uses_wiki_and_skills(self):
        from resume_builder import research

        with FakeServer() as srv:
            page_url = f"{srv.url}/page/nimbus"

            def handler(req: RecordedRequest):
                if req.path == "/html/":
                    body = (
                        f'<a class="result__a" href="/l/?uddg={quote(page_url, safe="")}">Nimbus Site</a>'
                        f'<span class="result__snippet">Telemetry and cloud analytics.</span>'
                    ).encode("utf-8")
                    return (200, {"Content-Type": "text/html; charset=utf-8"}, body)
                if req.path.startswith("/wiki/"):
                    payload = json.dumps(
                        {"extract": "Nimbus Analytics is a software company building cloud data pipelines."}
                    ).encode("utf-8")
                    return (200, {"Content-Type": "application/json"}, payload)
                if req.path == "/page/nimbus":
                    body = b"<html><body><p>Our engineering stack uses Python, PostgreSQL, and Kubernetes.</p></body></html>"
                    return (200, {"Content-Type": "text/html; charset=utf-8"}, body)
                return (404, {"Content-Type": "text/plain"}, b"not found")

            srv.set_handler(handler)
            with TempHome(), mock.patch.object(research, "SEARCH_URL", f"{srv.url}/html/"), mock.patch.object(
                research, "WIKI_URL", f"{srv.url}/wiki/"
            ):
                res = research.research_company("Nimbus Analytics", "Backend Intern", client=None)

        self.assertEqual(res["company"], "Nimbus Analytics")
        self.assertFalse(res["used_llm"])
        self.assertIn("cloud data pipelines", res["summary"])
        self.assertIn("Python", res["tech"])
        self.assertIn("PostgreSQL", res["tech"])
        self.assertIn("Kubernetes", res["tech"])
        self.assertEqual(res["sources"], [page_url])
        self.assertTrue(res["fetched_at"])

    def test_research_with_fake_llm_parses_json(self):
        from resume_builder import research

        with FakeServer() as srv:
            page_url = f"{srv.url}/page/acme"

            def handler(req: RecordedRequest):
                if req.path == "/html/":
                    body = (
                        f'<a class="result__a" href="{page_url}">Acme Home</a>'
                        f'<span class="result__snippet">Acme developer platform.</span>'
                    ).encode("utf-8")
                    return (200, {"Content-Type": "text/html; charset=utf-8"}, body)
                if req.path.startswith("/wiki/"):
                    return (200, {"Content-Type": "application/json"}, json.dumps({"extract": "Acme overview."}).encode("utf-8"))
                if req.path == "/page/acme":
                    return (200, {"Content-Type": "text/html"}, b"<html><body><p>Acme builds FlowDB on Go and Kubernetes.</p></body></html>")
                return (404, {"Content-Type": "text/plain"}, b"")

            srv.set_handler(handler)
            fake_llm = _FakeLLM(
                [
                    {
                        "summary": "Acme builds distributed database software for enterprise engineering teams.",
                        "products": ["FlowDB"],
                        "values": ["Reliability", "Openness"],
                        "tech": ["Go", "Kubernetes"],
                    }
                ]
            )
            with TempHome(), mock.patch.object(research, "SEARCH_URL", f"{srv.url}/html/"), mock.patch.object(
                research, "WIKI_URL", f"{srv.url}/wiki/"
            ):
                res = research.research_company("Acme Corp", "Systems Engineer", client=fake_llm)

        self.assertTrue(res["used_llm"])
        self.assertEqual(len(fake_llm.calls), 1)
        self.assertEqual(res["products"], ["FlowDB"])
        self.assertEqual(res["values"], ["Reliability", "Openness"])
        self.assertEqual(res["tech"], ["Go", "Kubernetes"])
        about = research.about_text(res)
        self.assertIn("distributed database software", about)
        self.assertIn("FlowDB", about)
        self.assertIn("Reliability", about)
        self.assertIn("Tech mentioned: Go, Kubernetes", about)

    def test_research_cache_hit_skips_network(self):
        from resume_builder import paths, research

        with FakeServer() as srv:
            page_url = f"{srv.url}/page/cached"

            def handler(req: RecordedRequest):
                if req.path == "/html/":
                    body = f'<a class="result__a" href="{page_url}">Cached</a><span class="result__snippet">Snippet.</span>'.encode("utf-8")
                    return (200, {"Content-Type": "text/html"}, body)
                if req.path.startswith("/wiki/"):
                    return (200, {"Content-Type": "application/json"}, json.dumps({"extract": "Cached company summary."}).encode("utf-8"))
                if req.path == "/page/cached":
                    return (200, {"Content-Type": "text/html"}, b"<html><body><p>Uses Python.</p></body></html>")
                return (404, {"Content-Type": "text/plain"}, b"")

            srv.set_handler(handler)
            with TempHome(), mock.patch.object(research, "SEARCH_URL", f"{srv.url}/html/"), mock.patch.object(
                research, "WIKI_URL", f"{srv.url}/wiki/"
            ):
                first = research.research_company("Cached Corp", "Backend Dev", client=None, use_cache=True)
                self.assertTrue((paths.data_dir() / "research" / "Cached_Corp.json").is_file())
                srv.clear_requests()

                with mock.patch.object(research, "SEARCH_URL", _closed_port_url("/html/")), mock.patch.object(
                    research, "WIKI_URL", _closed_port_url("/wiki/")
                ):
                    second = research.research_company("Cached Corp", "Backend Dev", client=None, use_cache=True)

                self.assertEqual(srv.requests, [])
                self.assertEqual(second["summary"], first["summary"])
                self.assertEqual(second["sources"], first["sources"])

    def test_research_skips_linkedin_glassdoor(self):
        from resume_builder import research

        with FakeServer() as srv:
            good_url = f"{srv.url}/company/good"

            def handler(req: RecordedRequest):
                if req.path == "/html/":
                    body = (
                        '<a class="result__a" href="https://www.linkedin.com/company/nimbus">LinkedIn</a>'
                        '<span class="result__snippet">LinkedIn profile</span>'
                        '<a class="result__a" href="https://www.glassdoor.co.uk/Overview/nimbus">Glassdoor</a>'
                        '<span class="result__snippet">Glassdoor reviews</span>'
                        '<a class="result__a" href="https://in.indeed.com/cmp/Nimbus">Indeed</a>'
                        '<span class="result__snippet">Indeed jobs</span>'
                        f'<a class="result__a" href="{good_url}">Official Site</a>'
                        '<span class="result__snippet">Official company page.</span>'
                    ).encode("utf-8")
                    return (200, {"Content-Type": "text/html"}, body)
                if req.path.startswith("/wiki/"):
                    return (404, {"Content-Type": "application/json"}, b"{}")
                if req.path == "/company/good":
                    return (200, {"Content-Type": "text/html"}, b"<html><body><p>Official engineering info with Python.</p></body></html>")
                return (404, {"Content-Type": "text/plain"}, b"")

            srv.set_handler(handler)
            with TempHome(), mock.patch.object(research, "SEARCH_URL", f"{srv.url}/html/"), mock.patch.object(
                research, "WIKI_URL", f"{srv.url}/wiki/"
            ):
                res = research.research_company("Nimbus", "Engineer", client=None)

        self.assertEqual(res["sources"], [good_url])
        for src in res["sources"]:
            self.assertNotIn("linkedin.com", src)
            self.assertNotIn("glassdoor.", src)
            self.assertNotIn("indeed.", src)

    def test_tailor_does_not_add_company_tech_as_skill(self):
        from resume_builder import research, tailor

        jd = FIXTURE_JD.read_text(encoding="utf-8")
        company_research = {
            "company": "Nimbus Analytics",
            "summary": "Nimbus runs microservices on Kubernetes and Terraform.",
            "products": ["Nimbus Cloud"],
            "values": ["Ownership"],
            "tech": ["Kubernetes", "Terraform"],
            "sources": ["https://nimbus.example.com"],
            "fetched_at": datetime.datetime.now(datetime.timezone.utc).isoformat(),
            "used_llm": False,
        }
        about = research.about_text(company_research)

        det_res = tailor.tailor(
            profile=_sample_profile(),
            jd=jd,
            company="Nimbus Analytics",
            role="Backend Developer Intern",
            client=None,
            about=about,
        )
        det_skills = " ".join(g["items"] for g in det_res["skills_groups"]).lower()
        self.assertNotIn("kubernetes", det_skills)
        self.assertNotIn("terraform", det_skills)
        self.assertNotIn("kubernetes", (det_res["keywords_line"] or "").lower())

        sneaky_llm = _FakeLLM(
            [
                {
                    "summary": "Backend engineer skilled in Python, Flask, and Kubernetes for Nimbus Analytics.",
                    "projects": [{"title": "Telemetry Service", "bullets": ["Deployed via Kubernetes and Terraform."]}],
                    "experience": [{"title": "Acme Labs", "bullets": ["Built Flask APIs on Kubernetes."]}],
                },
                {
                    "summary": "Backend engineer skilled in Python, Flask, and Docker for Nimbus Analytics.",
                },
            ]
        )
        llm_res = tailor.tailor(
            profile=_sample_profile(),
            jd=jd,
            company="Nimbus Analytics",
            role="Backend Developer Intern",
            client=sneaky_llm,
            about=about,
        )
        combined = " ".join(
            [
                llm_res["summary"],
                llm_res["keywords_line"] or "",
                " ".join(g["items"] for g in llm_res["skills_groups"]),
                " ".join(" ".join(p["bullets"]) + " " + p["tech"] for p in llm_res["projects"]),
                " ".join(" ".join(e["bullets"]) + " " + e["tech"] for e in llm_res["experience"]),
            ]
        ).lower()
        self.assertNotIn("kubernetes", combined)
        self.assertNotIn("terraform", combined)

    def test_user_about_overrides_research_and_research_saved_when_enabled(self):
        from resume_builder import generate, profile

        jd = FIXTURE_JD.read_text(encoding="utf-8")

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

        with TempHome() as home:
            profile.save(_sample_profile())
            cfg = {"output_dir": str(home / "out"), "cert_dir": "", "projects_dir": "", "llm": {"provider": "none"}}

            with mock.patch("resume_builder.generate.latex.build_resume", side_effect=fake_build_resume), mock.patch(
                "resume_builder.generate.ats.score", return_value=fake_ats
            ), mock.patch("resume_builder.research.research_company") as mock_rc:
                res = generate.build_tailored(
                    cfg,
                    "Nimbus Analytics",
                    "Backend Intern",
                    jd,
                    about="User typed company notes.",
                    research=True,
                )
            mock_rc.assert_not_called()
            run_dir = Path(res["dir"])
            self.assertEqual((run_dir / "about_company.txt").read_text(encoding="utf-8"), "User typed company notes.")
            self.assertFalse((run_dir / "research.json").exists())

            canned = {
                "company": "Nimbus Analytics",
                "summary": "Researched Nimbus summary.",
                "products": ["NimbusStream"],
                "values": [],
                "tech": ["Kubernetes"],
                "sources": ["https://nimbus.example.com"],
                "fetched_at": "2026-11-26T00:00:00+00:00",
                "used_llm": False,
            }
            with mock.patch("resume_builder.generate.latex.build_resume", side_effect=fake_build_resume), mock.patch(
                "resume_builder.generate.ats.score", return_value=fake_ats
            ), mock.patch("resume_builder.research.research_company", return_value=canned) as mock_rc2:
                res2 = generate.build_tailored(
                    cfg,
                    "Nimbus Analytics",
                    "Backend Intern",
                    jd,
                    about="",
                    research=True,
                )
            mock_rc2.assert_called_once()
            run_dir2 = Path(res2["dir"])
            self.assertTrue((run_dir2 / "research.json").is_file())
            saved_rc = json.loads((run_dir2 / "research.json").read_text(encoding="utf-8"))
            self.assertEqual(saved_rc["summary"], "Researched Nimbus summary.")
            self.assertIn("Researched Nimbus summary.", (run_dir2 / "about_company.txt").read_text(encoding="utf-8"))

    def test_cli_research_subcommand_prints_json(self):
        from resume_builder import __main__ as cli
        from resume_builder import research

        with FakeServer() as srv:
            def handler(req: RecordedRequest):
                if req.path == "/html/":
                    return (200, {"Content-Type": "text/html"}, b"")
                if req.path.startswith("/wiki/"):
                    return (200, {"Content-Type": "application/json"}, json.dumps({"extract": "CLI test company."}).encode("utf-8"))
                return (404, {"Content-Type": "text/plain"}, b"")

            srv.set_handler(handler)
            buf = io.StringIO()
            with TempHome(), mock.patch.object(research, "SEARCH_URL", f"{srv.url}/html/"), mock.patch.object(
                research, "WIKI_URL", f"{srv.url}/wiki/"
            ), redirect_stdout(buf):
                rc = cli.main(["research", "--company", "CLI Corp", "--role", "Engineer"])

        self.assertEqual(rc, 0)
        parsed = json.loads(buf.getvalue())
        self.assertEqual(parsed["company"], "CLI Corp")
        self.assertIn("CLI test company.", parsed["summary"])


if __name__ == "__main__":
    unittest.main()
