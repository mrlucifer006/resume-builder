import os
import unittest
from pathlib import Path
from unittest import mock

from resume_builder import latex
from resume_builder.latex import build_context, latex_escape, latex_url_escape, render_tex
from tests.helpers import TempHome


class TestLatex(unittest.TestCase):
    def test_latex_escape_specials(self):
        raw = r"&%$#_{}~^\\"
        escaped = latex_escape(raw)
        self.assertEqual(
            escaped,
            r"\&\%\$\#\_\{\}\textasciitilde{}\textasciicircum{}\textbackslash{}\textbackslash{}",
        )

    def test_latex_escape_special_chars(self):
        self.assertEqual(latex_escape(None), "")
        self.assertEqual(latex_escape(""), "")
        self.assertEqual(
            latex_escape(r"100% & $50 #1 _a {b} ~ ^ \ "),
            r"100\% \& \$50 \#1 \_a \{b\} \textasciitilde{} \textasciicircum{} \textbackslash{} ",
        )

    def test_latex_escape_dashes_dot_and_control(self):
        self.assertEqual(latex_escape("A \u2014 B \u2013 C \u00b7 D"), "A --- B -- C | D")
        self.assertEqual(latex_escape("Hello\x00World\x07!"), "HelloWorld!")

    def test_latex_url_escape(self):
        self.assertEqual(
            latex_url_escape("https://example.com/a_b?x=1&y=2#top%20~u"),
            r"https://example.com/a\_b?x=1\&y=2\#top\%20\~{}u",
        )

    def test_build_context_no_default_name(self):
        ctx = build_context({})
        self.assertEqual(ctx["contact"]["name"], "")
        self.assertEqual(ctx["contact"]["website"], "")
        self.assertEqual(ctx["achievements"], [])

    def test_render_tex_with_achievements_and_website(self):
        profile = {
            "contact": {
                "name": "Alex Rivera",
                "headline": "Backend Engineer",
                "email": "alex@example.com",
                "phone": "+1 555-0100",
                "location": "Austin, TX",
                "linkedin": "https://linkedin.com/in/alex",
                "github": "https://github.com/alex",
                "website": "https://alex.dev",
            },
            "summary": "Built reliable services.",
            "education": [
                {
                    "institution": "State University",
                    "location": "Austin, TX",
                    "degree": "B.S. Computer Science",
                    "period": "2020 - 2024",
                    "score": "3.9 GPA",
                }
            ],
            "skills": [{"name": "Python", "group": "Languages"}],
            "experience": [
                {
                    "company": "Acme Corp",
                    "role": "Intern",
                    "period": "Summer 2023",
                    "bullets": ["Reduced latency by 25%."],
                    "tech": ["Python", "PostgreSQL"],
                }
            ],
            "projects": [
                {
                    "title": "TaskRunner",
                    "description": "Distributed task queue.",
                    "bullets": ["Handled 10k jobs/min."],
                    "tech_stack": ["Python", "Redis"],
                    "url": "https://github.com/alex/taskrunner",
                    "featured": True,
                    "include": True,
                }
            ],
            "leadership": [
                {
                    "title": "CS Club",
                    "role": "President",
                    "period": "2023 - 2024",
                    "bullets": ["Organized weekly workshops."],
                }
            ],
            "achievements": ["1st Place Regional Hackathon & 100% Uptime Award"],
            "certificates": [{"file": "aws.pdf", "title": "AWS Cloud", "year": "2024"}],
        }
        ctx = build_context(profile)
        tex = render_tex(ctx)
        self.assertIn("Alex Rivera", tex)
        self.assertIn("alex.dev", tex)
        self.assertIn(r"\section{ACHIEVEMENTS}", tex)
        self.assertIn(r"1st Place Regional Hackathon \& 100\% Uptime Award", tex)
        self.assertNotIn(r"\section{PATENT}", tex)

    def test_build_resume_retry_progression_caps_sections(self):
        profile = {
            "contact": {"name": "Alex Rivera"},
            "summary": "Backend engineer.",
            "experience": [
                {
                    "company": f"Company {i}",
                    "role": "Engineer",
                    "period": "2023",
                    "bullets": [f"Exp {i} bullet {b}." for b in range(1, 5)],
                    "tech": ["Python"],
                }
                for i in range(1, 4)
            ],
            "projects": [
                {
                    "title": f"Project {i}",
                    "bullets": [f"Proj {i} bullet {b}." for b in range(1, 4)],
                    "tech_stack": ["Python"],
                    "include": True,
                }
                for i in range(1, 5)
            ],
            "leadership": [
                {"title": f"Org {i}", "role": "Lead", "period": "2023", "bullets": [f"Led team {i}."]}
                for i in range(1, 4)
            ],
            "achievements": [f"Achievement {i}" for i in range(1, 9)],
            "certificates": [
                {"file": f"c{i}.pdf", "title": f"Cert {i:02d}", "year": "2024"}
                for i in range(1, 31)
            ],
        }

        seen_contexts = []

        def fake_render(ctx):
            seen_contexts.append(ctx)
            return "% tex"

        def fake_compile(tex_str, out_dir, name="resume"):
            p = Path(out_dir) / f"{name}.pdf"
            p.write_bytes(b"%PDF-1.4\n")
            return p

        # Return 2 pages for the first 5 attempts, then 1 page on attempt 6
        page_counts = [2, 2, 2, 2, 2, 1]

        with TempHome() as home, \
             mock.patch("resume_builder.latex.render_tex", side_effect=fake_render), \
             mock.patch("resume_builder.latex.compile_pdf", side_effect=fake_compile), \
             mock.patch("resume_builder.latex.page_count", side_effect=page_counts):
            latex.build_resume(profile, out_dir=home / "out")

        self.assertEqual(len(seen_contexts), 6)
        # Attempt 5 caps achievements=5, leadership=2, certs=6, exp bullets=2
        ctx5 = seen_contexts[4]
        self.assertEqual(len(ctx5["achievements"]), 5)
        self.assertEqual(len(ctx5["leadership"]), 2)
        self.assertEqual(len(ctx5["certifications"]), 6)
        self.assertTrue(all(len(e["bullets"]) <= 2 for e in ctx5["experience"]))

        # Attempt 6 caps achievements=3, leadership=2, certs=4, exp bullets=2
        ctx6 = seen_contexts[5]
        self.assertEqual(len(ctx6["achievements"]), 3)
        self.assertEqual(len(ctx6["leadership"]), 2)
        self.assertEqual(len(ctx6["certifications"]), 4)
        self.assertTrue(all(len(e["bullets"]) <= 2 for e in ctx6["experience"]))

    def test_build_resume_fits_one_page_for_large_profile(self):
        local_bin = str(Path.home() / ".local" / "bin")
        prev_path = os.environ.get("PATH", "")
        new_path = f"{local_bin}{os.pathsep}{prev_path}" if local_bin not in prev_path.split(os.pathsep) else prev_path

        with mock.patch.dict(os.environ, {"PATH": new_path}):
            if latex.tectonic_bin() is None:
                self.skipTest("tectonic binary not installed")

            large_profile = {
                "contact": {
                    "name": "Alex Rivera",
                    "headline": "Senior Software & ML Systems Engineer",
                    "email": "alex.rivera@example.com",
                    "phone": "+1 555-0199",
                    "location": "Austin, TX",
                    "linkedin": "https://linkedin.com/in/alexrivera",
                    "github": "https://github.com/alexrivera",
                    "website": "https://alexrivera.dev",
                },
                "summary": (
                    "Full-stack and machine learning systems engineer with experience designing "
                    "distributed APIs, real-time computer vision pipelines, and automated cloud "
                    "deployments across high-throughput production environments."
                ),
                "education": [
                    {
                        "institution": "State Institute of Technology",
                        "location": "Austin, TX",
                        "degree": "B.S. in Computer Science and Engineering",
                        "period": "2020 - 2024",
                        "score": "3.92 / 4.0 GPA",
                    }
                ],
                "skills": [
                    {"name": "Python", "group": "Core Languages"},
                    {"name": "TypeScript", "group": "Core Languages"},
                    {"name": "C++", "group": "Core Languages"},
                    {"name": "FastAPI", "group": "Backend"},
                    {"name": "PostgreSQL", "group": "Backend"},
                    {"name": "Redis", "group": "Backend"},
                    {"name": "PyTorch", "group": "AI & Vision"},
                    {"name": "OpenCV", "group": "AI & Vision"},
                    {"name": "Docker", "group": "DevOps"},
                    {"name": "Kubernetes", "group": "DevOps"},
                    {"name": "GitHub Actions", "group": "DevOps"},
                    {"name": "AWS", "group": "Cloud Platforms"},
                ],
                "experience": [
                    {
                        "company": "Nimbus Cloud Systems",
                        "role": "Software Engineer Intern",
                        "period": "May 2024 - Aug 2024",
                        "bullets": [
                            "Architected asynchronous Python microservices processing 25,000 telemetry events per minute with sub-50ms p95 latency across multi-region worker pools.",
                            "Optimized PostgreSQL indexing and Redis caching layers, cutting database read load by 42% under peak production traffic and eliminating query timeouts.",
                            "Implemented automated CI/CD pipelines using Docker and GitHub Actions for zero-downtime staging deployments and reproducible container builds.",
                            "Authored comprehensive integration test suites and structured observability dashboards raising service branch coverage from 61% to 92%.",
                        ],
                        "tech": ["Python", "FastAPI", "PostgreSQL", "Redis", "Docker"],
                    },
                    {
                        "company": "VisionEdge Labs",
                        "role": "ML Engineering Intern",
                        "period": "Dec 2023 - Apr 2024",
                        "bullets": [
                            "Built real-time object detection inference pipelines in PyTorch and OpenCV running at 30 FPS on embedded edge GPUs with quantized weights.",
                            "Automated dataset labeling validation and augmentation scripts, reducing model training preparation time by 55% across 18,000 annotated images.",
                            "Deployed containerized telemetry collectors to monitor GPU utilization, memory pressure, and frame drop anomalies in field deployments.",
                            "Collaborated with hardware engineers to benchmark ONNX Runtime acceleration and cut cold-start latency by 35%.",
                        ],
                        "tech": ["PyTorch", "OpenCV", "Docker", "Python"],
                    },
                    {
                        "company": "Campus Innovation Center",
                        "role": "Backend Research Assistant",
                        "period": "Jun 2023 - Nov 2023",
                        "bullets": [
                            "Developed RESTful data ingestion endpoints handling continuous sensor streams from 40+ distributed IoT laboratory nodes.",
                            "Refactored legacy data export jobs into parallel worker queues, improving batch throughput by 3x and eliminating memory spikes.",
                            "Documented API schemas, database migrations, and deployment runbooks adopted by 12 student researchers across three cohorts.",
                        ],
                        "tech": ["Python", "PostgreSQL", "Linux"],
                    },
                ],
                "projects": [
                    {
                        "title": "TelemetryFlow — Distributed Metric Ingestor",
                        "bullets": [
                            "Engineered a high-throughput stream collector in Python and Redis supporting 10k events/sec.",
                            "Built Prometheus-compatible health endpoints and automated Docker Compose deployment.",
                        ],
                        "tech_stack": ["Python", "Redis", "Docker"],
                        "url": "https://github.com/alexrivera/telemetryflow",
                        "featured": True,
                        "include": True,
                    },
                    {
                        "title": "VisionGuard — Edge Defect Inspector",
                        "bullets": [
                            "Trained custom PyTorch vision models achieving 96.4% precision on industrial surface defects.",
                            "Wrapped inference engine in a FastAPI service with live WebSocket frame streaming.",
                        ],
                        "tech_stack": ["PyTorch", "OpenCV", "FastAPI"],
                        "url": "https://github.com/alexrivera/visionguard",
                        "featured": True,
                        "include": True,
                    },
                    {
                        "title": "QueryCraft — SQL Plan Visualizer",
                        "bullets": [
                            "Parsed PostgreSQL EXPLAIN JSON trees into interactive bottleneck summaries in TypeScript.",
                            "Reduced slow-query triage time for student database projects by highlighting sequential scans.",
                        ],
                        "tech_stack": ["TypeScript", "PostgreSQL"],
                        "url": "https://github.com/alexrivera/querycraft",
                        "featured": False,
                        "include": True,
                    },
                    {
                        "title": "ContainerPilot — Lightweight Rollout CLI",
                        "bullets": [
                            "Created a zero-dependency deployment CLI automating health-checked blue/green container swaps.",
                            "Integrated Slack webhook notifications and automatic rollback on failed readiness probes.",
                        ],
                        "tech_stack": ["Python", "Docker", "Linux"],
                        "url": "https://github.com/alexrivera/containerpilot",
                        "featured": False,
                        "include": True,
                    },
                ],
                "leadership": [
                    {
                        "title": "Association for Computing Machinery Chapter",
                        "role": "Technical Lead",
                        "period": "2023 - 2024",
                        "bullets": ["Organized 14 hands-on systems and backend workshops for 200+ students."],
                    },
                    {
                        "title": "Open Source Guild",
                        "role": "Maintainer",
                        "period": "2022 - 2024",
                        "bullets": ["Reviewed 80+ student pull requests and mentored first-time contributors."],
                    },
                    {
                        "title": "Annual University Hackathon",
                        "role": "Infrastructure Coordinator",
                        "period": "2023",
                        "bullets": ["Managed cloud credits and judging portals for 350 participants."],
                    },
                ],
                "achievements": [
                    "1st Place Winner, National Cloud & Distributed Systems Hackathon (out of 140 teams)",
                    "Best Technical Implementation Award, Regional AI Innovation Challenge 2024",
                    "2nd Place Winner, University Competitive Programming Finals 2023",
                    "Dean's Merit Scholarship Recipient for 4 consecutive academic years",
                    "Published open-source Python telemetry library with 450+ GitHub stars",
                    "Finalist, Smart Campus IoT Engineering Expo 2023",
                    "Top 2% Scorer, National Algorithms & Data Structures Olympiad",
                    "Outstanding Undergraduate Teaching Assistant Award in Operating Systems",
                ],
                "certificates": [
                    {"file": f"2024/cert_{i:02d}.pdf", "title": title, "year": "2024"}
                    for i, title in enumerate(
                        [
                            "AWS Certified Cloud Practitioner",
                            "NPTEL Cloud Computing Elite Certification",
                            "MongoDB Developer Certification",
                            "CCNA Enterprise Networking Certification",
                            "Docker & Kubernetes Fundamentals Completion",
                            "PyTorch Deep Learning Specialization",
                            "FastAPI Production Engineering Certificate",
                            "PostgreSQL Performance Tuning Certificate",
                            "GitHub Actions CI/CD Automation Certificate",
                            "Linux System Administration Certificate",
                            "TypeScript Advanced Patterns Certificate",
                            "Computer Vision with OpenCV Certificate",
                            "Distributed Systems Architecture Certificate",
                            "Redis Streams & Caching Certificate",
                            "REST API Security Best Practices Certificate",
                            "C++ Modern Concurrency Certificate",
                            "Microservices Observability Certificate",
                            "Agile Software Delivery Certificate",
                            "Data Structures & Algorithms Certificate",
                            "Machine Learning Foundations Certificate",
                            "Python Testing & Pytest Certificate",
                            "Cloud Networking Fundamentals Certificate",
                            "Container Security Essentials Certificate",
                            "GraphQL API Design Certificate",
                            "SQL Query Optimization Certificate",
                            "Shell Scripting Automation Certificate",
                            "Technical Writing for Engineers Certificate",
                            "Hackathon Participation Webinar 2024",
                            "Cloud Trends Webinar Series",
                            "AI Ethics Seminar Participation",
                        ],
                        start=1,
                    )
                ],
            }

            with TempHome() as home:
                # Confirm old attempt 4 (compact, 4 projects, 1 bullet, 6 certs, uncapped rest) overflows 1 page
                old_ctx = latex.build_context(
                    large_profile, compact=True, max_projects=4, bullets_per_project=1, max_certs=6
                )
                old_pdf = latex.compile_pdf(latex.render_tex(old_ctx), home / "old", name="old")
                self.assertGreater(latex.page_count(old_pdf), 1)

                pdf_path, tex_path = latex.build_resume(large_profile, out_dir=home / "out")
                self.assertTrue(pdf_path.is_file())
                self.assertTrue(tex_path.is_file())
                self.assertEqual(latex.page_count(pdf_path), 1)


if __name__ == "__main__":
    unittest.main()
