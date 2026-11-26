import unittest

from resume_builder.latex import build_context, latex_escape, latex_url_escape, render_tex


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


if __name__ == "__main__":
    unittest.main()
