import tempfile
import unittest
from pathlib import Path

from resume_builder.certs import CERT_EXTS, cert_title, cert_year, list_certs


class TestCerts(unittest.TestCase):
    def test_cert_title_basic_and_acronyms(self):
        self.assertEqual(
            cert_title("aws_cloud_practitioner_certificate.png"),
            "AWS Cloud Practitioner Certificate",
        )
        self.assertEqual(
            cert_title("nptel_iot_and_ml_completion.jpg"),
            "NPTEL IoT And ML Completion",
        )
        self.assertEqual(
            cert_title("ai_hackathon_winner.webp"),
            "AI Hackathon Winner",
        )
        self.assertEqual(
            cert_title("html_css3_js_bootcamp.jpeg"),
            "HTML CSS3 JS Bootcamp",
        )

    def test_cert_title_page_suffix_and_overrides(self):
        self.assertEqual(
            cert_title("ccna_networking_page-0001.png"),
            "CCNA Networking",
        )
        self.assertEqual(
            cert_title("mongodb_basics-page-0002.jpg"),
            "MongoDB Basics",
        )
        overrides = {
            "custom_file.png": "Custom Override Title",
            "stem_only": "Stem Override Title",
        }
        self.assertEqual(cert_title("custom_file.png", overrides=overrides), "Custom Override Title")
        self.assertEqual(cert_title("/tmp/stem_only.jpg", overrides=overrides), "Stem Override Title")

    def test_cert_year(self):
        self.assertEqual(cert_year(Path("/certs/2025/my_cert.png")), "2025")
        self.assertEqual(cert_year(Path("/certs/misc/my_cert.png")), "0000")

    def test_list_certs_recursive_with_pdf(self):
        self.assertIn(".pdf", CERT_EXTS)
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            (root / "2024").mkdir()
            (root / "2024" / "AWS Cloud_page-0001.png").write_bytes(b"png")
            (root / "Python \u2013 Caf\u00e9.pdf").write_bytes(b"%PDF-1.4")
            (root / "notes.txt").write_text("ignore me", encoding="utf-8")

            certs = list_certs(root)
            self.assertEqual(len(certs), 2)

            # Sorted by year desc (2024 before 0000), then title
            self.assertEqual(certs[0]["file"], "2024/AWS Cloud_page-0001.png")
            self.assertEqual(certs[0]["year"], "2024")
            self.assertEqual(certs[0]["title"], "AWS Cloud")

            self.assertEqual(certs[1]["file"], "Python \u2013 Caf\u00e9.pdf")
            self.assertEqual(certs[1]["year"], "0000")
            self.assertNotIn("_page-0001", certs[0]["title"])
            self.assertNotIn(".png", certs[0]["title"])
            self.assertNotIn(".pdf", certs[1]["title"])

    def test_list_certs_missing_dir(self):
        self.assertEqual(list_certs(Path("/nonexistent/path/for/certs")), [])


if __name__ == "__main__":
    unittest.main()
