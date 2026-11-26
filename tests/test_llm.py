import json
import unittest

from resume_builder import llm
from resume_builder.llm import base as llm_base
from resume_builder.llm import ollama
from tests.fake_server import FakeServer


class TestLLMProviders(unittest.TestCase):
    def test_get_client_none_and_providers(self):
        self.assertIsNone(llm.get_client({"provider": "none"}))
        self.assertIsNone(llm.get_client({}))

        expected = {
            "ollama": ("http://localhost:11434", "qwen3.5:4b"),
            "openai": ("https://api.openai.com/v1", "gpt-4.1-mini"),
            "groq": ("https://api.groq.com/openai/v1", "llama-3.3-70b-versatile"),
            "openrouter": ("https://openrouter.ai/api/v1", "openai/gpt-4.1-mini"),
            "custom": ("", ""),
            "anthropic": ("https://api.anthropic.com", "claude-haiku-4-5"),
            "gemini": ("https://generativelanguage.googleapis.com", "gemini-2.5-flash"),
        }
        for pid, (base_url, model) in expected.items():
            self.assertIn(pid, llm.PROVIDERS)
            meta = llm.PROVIDERS[pid]
            self.assertTrue(meta["label"])
            self.assertEqual(meta["base_url"], base_url)
            self.assertEqual(meta["model"], model)

            client = llm.get_client({"provider": pid, "api_key": "k", "base_url": "http://127.0.0.1:1"})
            self.assertIsInstance(client, llm_base.LLMClient)
            self.assertEqual(client.name, pid)

    def test_ollama_generate_json_and_cleaning(self):
        with FakeServer() as srv:
            srv.set_json({"response": '{"score": 95}'})
            client = llm.get_client({"provider": "ollama", "base_url": srv.url})
            self.assertIsNotNone(client)
            out = client.generate_json("hello", "be json")
            self.assertEqual(out, {"score": 95})

            req = srv.requests[-1]
            self.assertEqual(req.method, "POST")
            self.assertEqual(req.path, "/api/generate")
            self.assertEqual(req.json_body["model"], "qwen3.5:4b")
            self.assertEqual(req.json_body["format"], "json")
            self.assertIs(req.json_body["stream"], False)
            self.assertIs(req.json_body["think"], False)
            self.assertEqual(req.json_body["prompt"], "hello")
            self.assertEqual(req.json_body["system"], "be json")

            # <think> + fenced JSON
            srv.set_json({"response": "<think>step 1</think>\n```json\n{\"ok\": true, \"n\": 2}\n```"})
            out2 = client.generate_json("hello", "be json")
            self.assertEqual(out2, {"ok": True, "n": 2})

    def test_ollama_list_models_and_pull(self):
        with FakeServer() as srv:
            srv.set_json({"models": [{"name": "qwen3.5:4b"}, {"model": "llama3.2:3b"}]})
            models = ollama.list_models(srv.url)
            self.assertEqual(models, ["qwen3.5:4b", "llama3.2:3b"])
            self.assertEqual(srv.requests[-1].path, "/api/tags")

            srv.set_raw("err", status=500)
            self.assertEqual(ollama.list_models(srv.url), [])

            ndjson = "\n".join(
                [
                    json.dumps({"status": "pulling manifest"}),
                    json.dumps({"status": "downloading", "completed": 50, "total": 100}),
                    json.dumps({"status": "success"}),
                ]
            ) + "\n"
            srv.set_raw(ndjson, status=200, content_type="application/x-ndjson")
            events = []
            ok = ollama.pull(srv.url, "qwen3.5:4b", on_progress=events.append)
            self.assertTrue(ok)
            self.assertEqual(len(events), 3)
            self.assertEqual(events[-1]["status"], "success")
            self.assertEqual(srv.requests[-1].path, "/api/pull")

            srv.set_raw(json.dumps({"error": "pull failed"}) + "\n", status=200)
            self.assertFalse(ollama.pull(srv.url, "bad-model", on_progress=lambda _: None))

    def test_openai_compat_providers(self):
        with FakeServer() as srv:
            for provider in ("openai", "groq", "openrouter", "custom"):
                srv.clear_requests()
                srv.set_json(
                    {
                        "choices": [
                            {"message": {"content": "```json\n{\"provider\": \"" + provider + "\"}\n```"}}
                        ]
                    }
                )
                client = llm.get_client(
                    {
                        "provider": provider,
                        "api_key": "sk-test-123",
                        "model": "test-model",
                        "base_url": srv.url,
                    }
                )
                self.assertIsNotNone(client)
                out = client.generate_json("user prompt", "sys prompt")
                self.assertEqual(out, {"provider": provider})

                req = srv.requests[-1]
                self.assertEqual(req.method, "POST")
                self.assertEqual(req.path, "/chat/completions")
                self.assertEqual(req.headers.get("authorization"), "Bearer sk-test-123")
                self.assertEqual(req.json_body["model"], "test-model")
                self.assertEqual(req.json_body["response_format"], {"type": "json_object"})
                self.assertEqual(
                    req.json_body["messages"],
                    [
                        {"role": "system", "content": "sys prompt"},
                        {"role": "user", "content": "user prompt"},
                    ],
                )

    def test_anthropic_generate_json(self):
        with FakeServer() as srv:
            srv.set_json(
                {
                    "content": [
                        {"type": "text", "text": "<think>ok</think>\n```json\n{\"plan\": \"ok\"}\n```"}
                    ]
                }
            )
            client = llm.get_client(
                {
                    "provider": "anthropic",
                    "api_key": "ant-secret",
                    "base_url": srv.url,
                }
            )
            self.assertIsNotNone(client)
            out = client.generate_json("user msg", "sys msg")
            self.assertEqual(out, {"plan": "ok"})

            req = srv.requests[-1]
            self.assertEqual(req.method, "POST")
            self.assertEqual(req.path, "/v1/messages")
            self.assertEqual(req.headers.get("x-api-key"), "ant-secret")
            self.assertEqual(req.headers.get("anthropic-version"), "2023-06-01")
            self.assertEqual(req.json_body["max_tokens"], 4096)
            self.assertEqual(req.json_body["system"], "sys msg")
            self.assertEqual(req.json_body["model"], "claude-haiku-4-5")

    def test_gemini_generate_json(self):
        with FakeServer() as srv:
            srv.set_json(
                {
                    "candidates": [
                        {"content": {"parts": [{"text": "```json\n{\"gem\": 1}\n```"}]}}
                    ]
                }
            )
            client = llm.get_client(
                {
                    "provider": "gemini",
                    "api_key": "gem-secret",
                    "base_url": srv.url,
                }
            )
            self.assertIsNotNone(client)
            out = client.generate_json("user msg", "sys msg")
            self.assertEqual(out, {"gem": 1})

            req = srv.requests[-1]
            self.assertEqual(req.method, "POST")
            self.assertEqual(req.path, "/v1beta/models/gemini-2.5-flash:generateContent")
            self.assertEqual(req.query.get("key"), ["gem-secret"])
            self.assertEqual(req.json_body["generationConfig"]["responseMimeType"], "application/json")

    def test_http_500_and_bad_json_return_none(self):
        with FakeServer() as srv:
            for provider in ("ollama", "openai", "anthropic", "gemini"):
                client = llm.get_client(
                    {"provider": provider, "api_key": "k", "model": "m", "base_url": srv.url}
                )
                srv.set_raw("internal error", status=500)
                self.assertIsNone(client.generate_json("p", "s"))

            # Non-JSON / non-dict JSON returns None
            client = llm.get_client({"provider": "ollama", "base_url": srv.url})
            srv.set_json({"response": "not json"})
            self.assertIsNone(client.generate_json("p", "s"))
            srv.set_json({"response": "[1, 2, 3]"})
            self.assertIsNone(client.generate_json("p", "s"))

    def test_check_ok_and_401(self):
        with FakeServer() as srv:
            canned_ok = {
                "ollama": {"response": '{"ok": true}'},
                "openai": {"choices": [{"message": {"content": '{"ok": true}'}}]},
                "anthropic": {"content": [{"type": "text", "text": '{"ok": true}'}]},
                "gemini": {"candidates": [{"content": {"parts": [{"text": '{"ok": true}'}]}}]},
            }
            for provider, payload in canned_ok.items():
                client = llm.get_client(
                    {"provider": provider, "api_key": "k", "model": "m", "base_url": srv.url}
                )
                srv.set_json(payload, status=200)
                ok, msg = client.check()
                self.assertTrue(ok, f"{provider} check failed: {msg}")

                srv.set_raw('{"error": "unauthorized"}', status=401)
                ok, msg = client.check()
                self.assertFalse(ok)
                self.assertIn("401", msg)


if __name__ == "__main__":
    unittest.main()
