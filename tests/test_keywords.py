import unittest

from resume_builder.certs import cert_priority
from resume_builder.keywords import contains, extract_keywords, find_skills


class TestKeywords(unittest.TestCase):
    def test_skills_boundary(self):
        text = "Seeking C++ and Python developer. Also Golang or Go experience."
        skills = find_skills(text)
        self.assertIn("C++", skills)
        self.assertIn("Python", skills)
        self.assertIn("Go", skills)
        self.assertNotIn("C", skills)  # C++ must not match C

    def test_c_skill(self):
        text = "Strong proficiency in C and Assembly."
        skills = find_skills(text)
        self.assertIn("C", skills)
        self.assertIn("Assembly", skills)

    def test_cpp_csharp_k8s_nodejs_and_cache_not_c(self):
        text = "C++ and C# with k8s and Node.js plus Redis cache"
        skills = find_skills(text)
        self.assertIn("C++", skills)
        self.assertIn("C#", skills)
        self.assertIn("Kubernetes", skills)
        self.assertIn("Node.js", skills)
        self.assertNotIn("C", skills)
        self.assertNotIn("C", find_skills("distributed cache invalidation"))

    def test_cpp_csharp_k8s_nodejs_and_cache(self):
        skills = find_skills("C++ and C# with k8s and Node.js")
        for expected in ("C++", "C#", "Kubernetes", "Node.js"):
            self.assertIn(expected, skills)
        self.assertNotIn("C", find_skills("distributed cache invalidation"))

    def test_r_skill(self):
        text1 = "Statistical analysis using R and Python."
        self.assertIn("R", find_skills(text1))
        text2 = "Looking for a regular developer."
        self.assertNotIn("R", find_skills(text2))

    def test_aliases(self):
        self.assertTrue(contains("Hands-on k8s deployment", "Kubernetes"))
        self.assertTrue(contains("Built backend with nodejs and express", "Node.js"))
        self.assertTrue(contains("PostgreSQL and postgres query optimization", "PostgreSQL"))

    def test_cert_priority(self):
        self.assertGreater(
            cert_priority("1st Prize - Hackathon"),
            cert_priority("Participation Certificate"),
        )
        self.assertGreater(
            cert_priority("AWS Cloud Practitioner"),
            cert_priority("Webinar Attendance"),
        )

    def test_extract_keywords(self):
        jd = "Looking for Python and FastAPI backend services with REST API design and unit testing."
        kw = extract_keywords(jd)
        self.assertIn("Python", kw["skills"])
        self.assertIn("FastAPI", kw["skills"])
        self.assertTrue(len(kw["all"]) >= 2)


if __name__ == "__main__":
    unittest.main()
