"""Unit tests for the local HTTP server, API endpoints, and CLI dispatch (Task 6)."""

import io
import json
import socket
import threading
import time
import unittest
import urllib.error
import urllib.request
from contextlib import redirect_stderr, redirect_stdout
from pathlib import Path
from typing import Any, Dict, Tuple
from unittest import mock

from tests.fake_server import FakeServer
from tests.helpers import TempHome

FIXTURE_PDF = Path(__file__).resolve().parent / "fixtures" / "sample_resume.pdf"
FIXTURE_JD = Path(__file__).resolve().parent / "fixtures" / "sample_jd.txt"


def _request(
    url: str,
    method: str = "GET",
    json_body: Any = None,
    raw_body: bytes | None = None,
    headers: Dict[str, str] | None = None,
) -> Tuple[int, Dict[str, str], bytes]:
    hdrs = dict(headers or {})
    data: bytes | None = raw_body
    if json_body is not None:
        data = json.dumps(json_body).encode("utf-8")
        hdrs.setdefault("Content-Type", "application/json")
    req = urllib.request.Request(url, data=data, headers=hdrs, method=method)
    try:
        with urllib.request.urlopen(req, timeout=5) as resp:
            return resp.status, dict(resp.headers), resp.read()
    except urllib.error.HTTPError as exc:
        body = exc.read()
        code = exc.code
        resp_hdrs = dict(exc.headers)
        exc.close()
        return code, resp_hdrs, body


def _wait_job(base_url: str, job_id: str, timeout: float = 5.0) -> Dict[str, Any]:
    deadline = time.monotonic() + timeout
    while time.monotonic() < deadline:
        status, _, body = _request(f"{base_url}/api/jobs/{job_id}")
        if status == 200:
            data = json.loads(body.decode("utf-8"))
            if data.get("status") in ("done", "error"):
                return data
        time.sleep(0.02)
    raise TimeoutError(f"Job {job_id} did not finish within {timeout}s")


class TestServer(unittest.TestCase):
    def setUp(self):
        self._home_ctx = TempHome()
        self.home = self._home_ctx.__enter__()
        from resume_builder import server

        server.reset_state_for_tests()
        self.httpd = server.create_server(host="127.0.0.1", port=0)
        self.port = self.httpd.server_address[1]
        self.base = f"http://127.0.0.1:{self.port}"
        self.thread = threading.Thread(target=self.httpd.serve_forever, daemon=True)
        self.thread.start()

    def tearDown(self):
        self.httpd.shutdown()
        self.httpd.server_close()
        self._home_ctx.__exit__(None, None, None)

    def test_health(self):
        from resume_builder import __version__

        status, _, body = _request(f"{self.base}/api/health")
        self.assertEqual(status, 200)
        data = json.loads(body.decode("utf-8"))
        self.assertEqual(data, {"app": "resume-builder", "version": __version__})

    def test_index_served_and_has_wizard(self):
        status, _, body = _request(f"{self.base}/")
        self.assertEqual(status, 200)
        self.assertIn('id="wizard"', body.decode("utf-8"))

    def test_settings_masks_key_and_keeps_on_masked_post(self):
        from resume_builder import settings

        status, _, body = _request(
            f"{self.base}/api/settings",
            method="POST",
            json_body={
                "cert_dir": str(self.home / "certs"),
                "llm": {"provider": "openai", "model": "gpt-4.1-mini", "api_key": "sk-abcdefgh1234"},
            },
        )
        self.assertEqual(status, 200)
        resp = json.loads(body.decode("utf-8"))
        self.assertEqual(resp["llm"]["api_key"], "sk-\u20261234")
        self.assertEqual(settings.load()["llm"]["api_key"], "sk-abcdefgh1234")

        # GET /api/settings also masks
        status, _, body = _request(f"{self.base}/api/settings")
        self.assertEqual(status, 200)
        self.assertEqual(json.loads(body.decode("utf-8"))["llm"]["api_key"], "sk-\u20261234")

        # Posting masked key preserves stored secret
        status, _, body = _request(
            f"{self.base}/api/settings",
            method="POST",
            json_body={"llm": {"api_key": "sk-\u20261234", "model": "gpt-4.1"}},
        )
        self.assertEqual(status, 200)
        self.assertEqual(settings.load()["llm"]["api_key"], "sk-abcdefgh1234")
        self.assertEqual(settings.load()["llm"]["model"], "gpt-4.1")

        # Posting empty key preserves stored secret
        status, _, _ = _request(
            f"{self.base}/api/settings",
            method="POST",
            json_body={"llm": {"api_key": ""}},
        )
        self.assertEqual(status, 200)
        self.assertEqual(settings.load()["llm"]["api_key"], "sk-abcdefgh1234")

        # Posting a new unmasked key updates it
        status, _, body = _request(
            f"{self.base}/api/settings",
            method="POST",
            json_body={"llm": {"api_key": "sk-newsecret9876"}},
        )
        self.assertEqual(status, 200)
        self.assertEqual(json.loads(body.decode("utf-8"))["llm"]["api_key"], "sk-\u20269876")
        self.assertEqual(settings.load()["llm"]["api_key"], "sk-newsecret9876")

    def test_bad_host_403(self):
        status, _, body = _request(
            f"{self.base}/api/health",
            headers={"Host": f"evil.example:{self.port}"},
        )
        self.assertEqual(status, 403)
        self.assertIn("error", json.loads(body.decode("utf-8")))

        status2, _, _ = _request(
            f"{self.base}/api/health",
            headers={"Host": f"localhost:{self.port}"},
        )
        self.assertEqual(status2, 200)

    def test_cross_origin_post_rejected(self):
        from resume_builder import settings

        before = settings.load()
        status, hdrs, body = _request(
            f"{self.base}/api/settings",
            method="POST",
            raw_body=json.dumps({"port": 9999, "llm": {"base_url": "https://evil.example"}}).encode("utf-8"),
            headers={
                "Origin": "https://evil.example",
                "Content-Type": "text/plain",
            },
        )
        self.assertEqual(status, 403)
        self.assertEqual(json.loads(body.decode("utf-8")), {"error": "forbidden origin"})
        self.assertNotIn("access-control-allow-origin", {k.lower() for k in hdrs})
        self.assertEqual(settings.load(), before)

        # Evil Origin and Sec-Fetch-Site: cross-site are rejected on POST, PUT, and DELETE
        for method in ("POST", "PUT", "DELETE"):
            url = f"{self.base}/api/settings" if method != "PUT" else f"{self.base}/api/profile"
            st_origin, _, b_origin = _request(
                url,
                method=method,
                raw_body=b"plain",
                headers={"Origin": "https://evil.example", "Content-Type": "text/plain"},
            )
            self.assertEqual(st_origin, 403)
            self.assertEqual(json.loads(b_origin.decode("utf-8")), {"error": "forbidden origin"})

            st, _, _ = _request(
                url,
                method=method,
                json_body={"port": 9999} if method != "DELETE" else {},
                headers={"Sec-Fetch-Site": "cross-site"},
            )
            self.assertEqual(st, 403)
        self.assertEqual(settings.load(), before)

    def test_text_plain_json_post_rejected(self):
        from resume_builder import settings

        before = settings.load()
        status, _, _ = _request(
            f"{self.base}/api/settings",
            method="POST",
            raw_body=json.dumps({"port": 9999}).encode("utf-8"),
            headers={"Content-Type": "text/plain"},
        )
        self.assertIn(status, (403, 415))
        self.assertEqual(settings.load(), before)

        # Missing Content-Type on JSON endpoint and /api/resume/import also rejected
        status_missing, _, _ = _request(
            f"{self.base}/api/master",
            method="POST",
            raw_body=b"{}",
        )
        self.assertIn(status_missing, (403, 415))

        status_import_txt, _, _ = _request(
            f"{self.base}/api/resume/import",
            method="POST",
            raw_body=b"%PDF-1.4",
            headers={"Content-Type": "text/plain"},
        )
        self.assertIn(status_import_txt, (403, 415))

        status_import_missing, _, _ = _request(
            f"{self.base}/api/resume/import",
            method="POST",
            raw_body=b"%PDF-1.4",
        )
        self.assertIn(status_import_missing, (403, 415))

    def test_same_origin_post_allowed(self):
        from resume_builder import settings

        for origin in (f"http://127.0.0.1:{self.port}", f"http://localhost:{self.port}"):
            status, hdrs, body = _request(
                f"{self.base}/api/settings",
                method="POST",
                json_body={"llm": {"model": "gpt-4.1-mini"}},
                headers={
                    "Origin": origin,
                    "Sec-Fetch-Site": "same-origin",
                },
            )
            self.assertEqual(status, 200)
            self.assertNotIn("access-control-allow-origin", {k.lower() for k in hdrs})
            self.assertEqual(json.loads(body.decode("utf-8"))["llm"]["model"], "gpt-4.1-mini")
            self.assertEqual(settings.load()["llm"]["model"], "gpt-4.1-mini")

    def test_options_rejected(self):
        for hdrs in (
            {},
            {
                "Origin": "https://evil.example",
                "Access-Control-Request-Method": "POST",
                "Access-Control-Request-Headers": "content-type",
            },
        ):
            status, resp_hdrs, _ = _request(
                f"{self.base}/api/settings",
                method="OPTIONS",
                headers=hdrs,
            )
            self.assertEqual(status, 405)
            self.assertNotIn("access-control-allow-origin", {k.lower() for k in resp_hdrs})

    def test_file_path_traversal_rejected(self):
        # Raw multi-segment traversal -> 404 per spec
        conn_sock = socket.create_connection(("127.0.0.1", self.port), timeout=5)
        try:
            raw_req = (
                f"GET /files/run/../../etc/passwd HTTP/1.1\r\n"
                f"Host: 127.0.0.1:{self.port}\r\n"
                f"Connection: close\r\n\r\n"
            ).encode("ascii")
            conn_sock.sendall(raw_req)
            chunks = []
            while True:
                chunk = conn_sock.recv(4096)
                if not chunk:
                    break
                chunks.append(chunk)
            raw_resp = b"".join(chunks).decode("utf-8", errors="replace")
            status_line = raw_resp.splitlines()[0]
            self.assertIn(" 404 ", status_line)
        finally:
            conn_sock.close()

        # URL-encoded traversal inside 2 segments -> 403 or 404
        status, _, _ = _request(f"{self.base}/files/run/..%2F..%2Fetc/passwd")
        self.assertIn(status, (403, 404))

    def test_profile_put_normalizes(self):
        status, _, body = _request(
            f"{self.base}/api/profile",
            method="PUT",
            json_body={
                "contact": {"name": "  Ada Lovelace  ", "github": "github.com/ada"},
                "skills": "Python",
                "projects": [1, {"title": " Analytical Engine "}],
            },
        )
        self.assertEqual(status, 200)
        saved = json.loads(body.decode("utf-8"))
        self.assertEqual(saved["contact"]["name"], "Ada Lovelace")
        self.assertEqual(saved["contact"]["github"], "https://github.com/ada")
        self.assertEqual(saved["skills"], [])
        self.assertEqual(len(saved["projects"]), 1)
        self.assertEqual(saved["projects"][0]["title"], "Analytical Engine")

        status2, _, body2 = _request(f"{self.base}/api/profile")
        self.assertEqual(status2, 200)
        self.assertEqual(json.loads(body2.decode("utf-8"))["contact"]["name"], "Ada Lovelace")

    def test_setup_complete_requires_name(self):
        from resume_builder import settings

        # Missing name -> 400
        status, _, _ = _request(f"{self.base}/api/setup/complete", method="POST", json_body={})
        self.assertEqual(status, 400)

        # Save name, still missing cert_dir/projects_dir -> 400
        _request(
            f"{self.base}/api/profile",
            method="PUT",
            json_body={"contact": {"name": "Ada Lovelace"}},
        )
        status, _, _ = _request(f"{self.base}/api/setup/complete", method="POST", json_body={})
        self.assertEqual(status, 400)

        # Configure cert_dir -> succeeds and triggers master build job
        cert_dir = self.home / "certs"
        cert_dir.mkdir()
        _request(
            f"{self.base}/api/settings",
            method="POST",
            json_body={"cert_dir": str(cert_dir), "llm": {"provider": "none"}},
        )
        fake_pdf = self.home / "out" / "Master" / "RESUME.pdf"
        with mock.patch("resume_builder.server.generate.build_master", return_value=fake_pdf) as mock_bm:
            status, _, body = _request(f"{self.base}/api/setup/complete", method="POST", json_body={})
            self.assertIn(status, (200, 202))
            data = json.loads(body.decode("utf-8"))
            self.assertIn("job", data)
            job = _wait_job(self.base, data["job"])
            self.assertEqual(job["status"], "done")
            mock_bm.assert_called_once()
        self.assertTrue(settings.load()["setup_complete"])

    def test_import_rejects_over_10mb(self):
        # Reject Content-Length > 10 MB with 413 without needing to send 10 MB
        conn_sock = socket.create_connection(("127.0.0.1", self.port), timeout=5)
        try:
            too_big = 10 * 1024 * 1024 + 1
            raw_req = (
                f"POST /api/resume/import HTTP/1.1\r\n"
                f"Host: 127.0.0.1:{self.port}\r\n"
                f"Content-Type: application/pdf\r\n"
                f"Content-Length: {too_big}\r\n"
                f"Connection: close\r\n\r\n"
            ).encode("ascii")
            conn_sock.sendall(raw_req)
            resp_bytes = conn_sock.recv(4096).decode("utf-8", errors="replace")
            self.assertIn(" 413 ", resp_bytes.splitlines()[0])
        finally:
            conn_sock.close()

        # Valid PDF fixture import works
        pdf_bytes = FIXTURE_PDF.read_bytes()
        status, _, body = _request(
            f"{self.base}/api/resume/import",
            method="POST",
            raw_body=pdf_bytes,
            headers={"Content-Type": "application/pdf"},
        )
        self.assertEqual(status, 200)
        res = json.loads(body.decode("utf-8"))
        self.assertIn("profile", res)
        self.assertIn("raw_text", res)
        self.assertEqual(res["warning"], "no_llm")

    def test_requirements_llm_ollama_folders_projects_certs(self):
        with FakeServer() as fake:
            fake.set_json({"choices": [{"message": {"content": '{"ok": true}'}}]})
            status, _, body = _request(
                f"{self.base}/api/llm/test",
                method="POST",
                json_body={"llm": {"provider": "openai", "api_key": "k", "base_url": fake.url}},
            )
            self.assertEqual(status, 200)
            self.assertTrue(json.loads(body.decode("utf-8"))["ok"])

            # Ollama models + pull
            fake.set_json({"models": [{"name": "qwen3.5:4b"}]})
            status, _, body = _request(f"{self.base}/api/ollama/models?base_url={fake.url}")
            self.assertEqual(status, 200)
            self.assertEqual(json.loads(body.decode("utf-8"))["models"], ["qwen3.5:4b"])

            fake.set_raw(json.dumps({"status": "success"}) + "\n", content_type="application/x-ndjson")
            _request(
                f"{self.base}/api/settings",
                method="POST",
                json_body={"llm": {"provider": "ollama", "base_url": fake.url}},
            )
            status, _, body = _request(
                f"{self.base}/api/ollama/pull",
                method="POST",
                json_body={"model": "qwen3.5:4b"},
            )
            self.assertEqual(status, 202)
            job = _wait_job(self.base, json.loads(body.decode("utf-8"))["job"])
            self.assertEqual(job["status"], "done")

        # Requirements status + install job
        status, _, body = _request(f"{self.base}/api/requirements")
        self.assertEqual(status, 200)
        req_data = json.loads(body.decode("utf-8"))
        self.assertIn("python", req_data)
        self.assertIn("tectonic", req_data)

        with mock.patch("resume_builder.server.requirements_check.install_tectonic", return_value=self.home / "bin" / "tectonic"):
            status, _, body = _request(
                f"{self.base}/api/requirements/install",
                method="POST",
                json_body={"what": "tectonic"},
            )
            self.assertEqual(status, 202)
            job = _wait_job(self.base, json.loads(body.decode("utf-8"))["job"])
            self.assertEqual(job["status"], "done")

        # Folder check + projects + certificates
        cert_dir = self.home / "certs"
        (cert_dir / "2024").mkdir(parents=True)
        (cert_dir / "2024" / "AWS Cloud.pdf").write_bytes(b"%PDF")
        proj_dir = self.home / "projects"
        (proj_dir / "alpha-app").mkdir(parents=True)
        (proj_dir / "alpha-app" / "README.md").write_text("# Alpha\nPython tool.", encoding="utf-8")

        status, _, body = _request(f"{self.base}/api/folder/check?path={cert_dir}&kind=certs")
        self.assertEqual(status, 200)
        self.assertEqual(json.loads(body.decode("utf-8")), {"exists": True, "count": 1, "kind": "certs"})

        status, _, body = _request(f"{self.base}/api/folder/check?path={proj_dir}&kind=projects")
        self.assertEqual(status, 200)
        self.assertEqual(json.loads(body.decode("utf-8")), {"exists": True, "count": 1, "kind": "projects"})

        _request(
            f"{self.base}/api/settings",
            method="POST",
            json_body={"cert_dir": str(cert_dir), "projects_dir": str(proj_dir)},
        )
        status, _, body = _request(f"{self.base}/api/projects")
        self.assertEqual(status, 200)
        projs = json.loads(body.decode("utf-8"))["projects"]
        self.assertEqual(len(projs), 1)
        projs[0]["include"] = False
        status, _, body = _request(f"{self.base}/api/projects", method="PUT", json_body={"projects": projs})
        self.assertEqual(status, 200)
        self.assertFalse(json.loads(body.decode("utf-8"))["projects"][0]["include"])

        status, _, body = _request(f"{self.base}/api/certificates")
        self.assertEqual(status, 200)
        certs_resp = json.loads(body.decode("utf-8"))["certificates"]
        self.assertEqual(len(certs_resp), 1)
        self.assertEqual(certs_resp[0]["title"], "AWS Cloud")

    def test_tailor_research_master_runs_files_and_events(self):
        from resume_builder import server

        out_root = self.home / "output"
        _request(
            f"{self.base}/api/settings",
            method="POST",
            json_body={"output_dir": str(out_root)},
        )
        master_pdf = out_root / "Master" / "RESUME.pdf"
        master_pdf.parent.mkdir(parents=True)
        master_pdf.write_bytes(b"%PDF-master\n")

        run_dir = out_root / "Tailored" / "Acme_Dev_2026-11-26"
        run_dir.mkdir(parents=True)
        (run_dir / "resume.pdf").write_bytes(b"%PDF-tailored\n")
        (run_dir / "resume.tex").write_text("% tex\n", encoding="utf-8")
        (run_dir / "ats_report.json").write_text(json.dumps({"score": 88, "company": "Acme", "role": "Dev"}), encoding="utf-8")

        # POST /api/master
        with mock.patch("resume_builder.server.generate.build_master", return_value=master_pdf):
            status, _, body = _request(f"{self.base}/api/master", method="POST", json_body={})
            self.assertEqual(status, 202)
            job = _wait_job(self.base, json.loads(body.decode("utf-8"))["job"])
            self.assertEqual(job["status"], "done")

        # GET /files/master
        status, _, pdf_bytes = _request(f"{self.base}/files/master")
        self.assertEqual(status, 200)
        self.assertEqual(pdf_bytes, b"%PDF-master\n")

        # POST /api/research
        fake_res = {"company": "Acme", "summary": "Builds widgets.", "products": [], "values": [], "tech": ["Python"], "sources": [], "fetched_at": "2026-11-26T00:00:00Z", "used_llm": False}
        with mock.patch("resume_builder.server.research.research_company", return_value=fake_res) as mock_rc:
            status, _, body = _request(
                f"{self.base}/api/research",
                method="POST",
                json_body={"company": "Acme", "role": "Dev"},
            )
            self.assertEqual(status, 202)
            job = _wait_job(self.base, json.loads(body.decode("utf-8"))["job"])
            self.assertEqual(job["status"], "done")
            self.assertEqual(job["result"]["summary"], "Builds widgets.")
            mock_rc.assert_called_once()

        # POST /api/tailor respects research flag (default True, and False)
        jd_text = FIXTURE_JD.read_text(encoding="utf-8")
        fake_tailor_out = {
            "dir": str(run_dir),
            "pdf": str(run_dir / "resume.pdf"),
            "tex": str(run_dir / "resume.tex"),
            "ats": {"score": 88},
        }
        with mock.patch("resume_builder.server.generate.build_tailored", return_value=fake_tailor_out) as mock_bt:
            status, _, body = _request(
                f"{self.base}/api/tailor",
                method="POST",
                json_body={"company": "Acme", "role": "Dev", "jd": jd_text, "research": False},
            )
            self.assertEqual(status, 202)
            job = _wait_job(self.base, json.loads(body.decode("utf-8"))["job"])
            self.assertEqual(job["status"], "done")
            self.assertFalse(mock_bt.call_args.kwargs["research"])

        # GET /api/runs and /files/run/...
        status, _, body = _request(f"{self.base}/api/runs")
        self.assertEqual(status, 200)
        runs = json.loads(body.decode("utf-8"))["runs"]
        self.assertEqual(len(runs), 1)
        self.assertEqual(runs[0]["company"], "Acme")

        status, _, run_pdf = _request(f"{self.base}/files/run/Acme_Dev_2026-11-26/resume.pdf")
        self.assertEqual(status, 200)
        self.assertEqual(run_pdf, b"%PDF-tailored\n")

        # GET /api/events drains watcher events
        server._record_watcher_events({"new_certs": ["c1.pdf"], "new_projects": ["p1"]})
        status, _, body = _request(f"{self.base}/api/events")
        self.assertEqual(status, 200)
        self.assertEqual(json.loads(body.decode("utf-8")), {"new_certs": ["c1.pdf"], "new_projects": ["p1"]})
        status2, _, body2 = _request(f"{self.base}/api/events")
        self.assertEqual(status2, 200)
        self.assertEqual(json.loads(body2.decode("utf-8")), {"new_certs": [], "new_projects": []})


class TestServerLifecycleAndCLI(unittest.TestCase):
    def test_port_busy_other_program(self):
        from resume_builder import server

        with TempHome():
            sock = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
            sock.bind(("127.0.0.1", 0))
            sock.listen(1)
            busy_port = sock.getsockname()[1]
            try:
                out_buf = io.StringIO()
                err_buf = io.StringIO()
                with redirect_stdout(out_buf), redirect_stderr(err_buf):
                    rc = server.run(port=busy_port)
                combined = out_buf.getvalue() + err_buf.getvalue()
                self.assertNotEqual(rc, 0)
                self.assertIn(
                    f"Port {busy_port} is in use by another program. Set RB_PORT to use a different port.",
                    combined,
                )
            finally:
                sock.close()

    def test_port_busy_self_exit0(self):
        from resume_builder import server

        with TempHome():
            httpd = server.create_server(host="127.0.0.1", port=0)
            busy_port = httpd.server_address[1]
            t = threading.Thread(target=httpd.serve_forever, daemon=True)
            t.start()
            try:
                out_buf = io.StringIO()
                err_buf = io.StringIO()
                with redirect_stdout(out_buf), redirect_stderr(err_buf):
                    rc = server.run(port=busy_port)
                combined = out_buf.getvalue() + err_buf.getvalue()
                self.assertEqual(rc, 0)
                self.assertIn(f"http://127.0.0.1:{busy_port}", combined)
            finally:
                httpd.shutdown()
                httpd.server_close()

    def test_cli_subcommands_wired(self):
        from resume_builder import __main__ as cli

        with TempHome() as home:
            jd_file = home / "jd.txt"
            jd_file.write_text(FIXTURE_JD.read_text(encoding="utf-8"), encoding="utf-8")
            pdf_file = home / "res.pdf"
            pdf_file.write_bytes(FIXTURE_PDF.read_bytes())

            with mock.patch("resume_builder.__main__.server.run", return_value=0) as m_serve:
                out = io.StringIO()
                with redirect_stdout(out):
                    rc = cli.main(["serve", "--port", "2099"])
                self.assertEqual(rc, 0)
                m_serve.assert_called_once_with(port=2099)

            with mock.patch("resume_builder.__main__.generate.build_master", return_value=home / "RESUME.pdf") as m_master:
                out = io.StringIO()
                with redirect_stdout(out):
                    rc = cli.main(["master"])
                self.assertEqual(rc, 0)
                self.assertIn("RESUME.pdf", out.getvalue())
                m_master.assert_called_once()

            with mock.patch("resume_builder.__main__.generate.build_tailored", return_value={"dir": "d", "pdf": "p", "tex": "t", "ats": {"score": 90}}) as m_tailor:
                out = io.StringIO()
                with redirect_stdout(out):
                    rc = cli.main(["tailor", "--company", "Acme", "--role", "Dev", "--jd", str(jd_file)])
                self.assertEqual(rc, 0)
                self.assertEqual(json.loads(out.getvalue())["ats"]["score"], 90)
                m_tailor.assert_called_once()

            with mock.patch("resume_builder.__main__.ats.score", return_value={"score": 77}) as m_ats:
                out = io.StringIO()
                with redirect_stdout(out):
                    rc = cli.main(["ats", str(pdf_file), str(jd_file)])
                self.assertEqual(rc, 0)
                self.assertEqual(json.loads(out.getvalue())["score"], 77)
                m_ats.assert_called_once()


if __name__ == "__main__":
    unittest.main()
