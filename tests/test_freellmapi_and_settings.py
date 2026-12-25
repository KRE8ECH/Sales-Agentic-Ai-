"""
Deterministic mocked tests for FreeLLMAPI integration, provider fallback,
environment/config loading, and Web UI /api/settings persistence & security.

Does NOT make live network calls or use real API keys.
"""

import http.server
import json
import logging
import os
import socketserver
import tempfile
import threading
import unittest
from pathlib import Path
from unittest.mock import MagicMock, patch

import requests

from sales_agent.agents.drafting_agent import DraftingAgent
from sales_agent.config import _load_local_env
from sales_agent.db import Database
from sales_agent.llm.ollama_client import OllamaClient, _redact_secrets
from sales_agent.web_ui import AgentWebHandler


def _mock_http_response(status_code: int, payload_or_text):
    resp = MagicMock()
    resp.status_code = status_code
    if isinstance(payload_or_text, dict):
        resp.json.return_value = payload_or_text
        resp.text = json.dumps(payload_or_text)
    else:
        resp.json.side_effect = ValueError("non-json")
        resp.text = str(payload_or_text)
    return resp


class TestFreeLLMAPIAndSettingsPersistence(unittest.TestCase):
    def setUp(self):
        OllamaClient.reset_cooldown()

    def tearDown(self):
        OllamaClient.reset_cooldown()

    def test_env_example_gitignore_and_safe_env_loading(self):
        root = Path(__file__).resolve().parent.parent
        env_example = (root / ".env.example").read_text(encoding="utf-8")
        gitignore = (root / ".gitignore").read_text(encoding="utf-8")

        self.assertIn("FREELLMAPI_BASE_URL=http://127.0.0.1:31415/v1", env_example)
        self.assertIn("FREELLMAPI_API_KEY=", env_example)
        self.assertIn("FREELLMAPI_MODEL=nvidia/nemotron-3-ultra-550b-a55b:free", env_example)
        self.assertNotRegex(env_example, r"FREELLMAPI_API_KEY=\S+")
        self.assertIn(".env", gitignore)
        self.assertIn("!.env.example", gitignore)

        # Verify _load_local_env never overwrites existing OS environment variables
        with tempfile.TemporaryDirectory() as tmpdir:
            fake_config_dir = Path(tmpdir) / "sales_agent"
            fake_config_dir.mkdir()
            env_file = Path(tmpdir) / ".env"
            env_file.write_text(
                "FREELLMAPI_BASE_URL=http://127.0.0.1:31415/v1\n"
                "FREELLMAPI_MODEL=custom/env-model\n",
                encoding="utf-8",
            )
            with patch("sales_agent.config.__file__", str(fake_config_dir / "config.py")), patch.dict(
                os.environ,
                {"FREELLMAPI_MODEL": "existing-env-wins"},
                clear=False,
            ):
                os.environ.pop("FREELLMAPI_BASE_URL", None)
                _load_local_env(force=True)
                self.assertEqual(os.environ.get("FREELLMAPI_BASE_URL"), "http://127.0.0.1:31415/v1")
                self.assertEqual(os.environ.get("FREELLMAPI_MODEL"), "existing-env-wins")

    def test_freellmapi_init_base_url_and_default_model(self):
        with patch.dict(
            os.environ,
            {
                "FREELLMAPI_BASE_URL": "http://127.0.0.1:31415/v1/",
                "FREELLMAPI_API_KEY": "freellmapi-DUMMY_TEST_TOKEN_INIT",
                "FREELLMAPI_MODEL": "nvidia/nemotron-3-ultra-550b-a55b:free",
                "LLM_PROVIDER": "freellmapi",
            },
            clear=False,
        ):
            client = OllamaClient(nvidia_api_key="", gemini_api_key="")
            self.assertEqual(client.freellmapi_base_url, "http://127.0.0.1:31415/v1")
            self.assertEqual(client.freellmapi_model, "nvidia/nemotron-3-ultra-550b-a55b:free")
            self.assertEqual(client.provider, "freellmapi")
            self.assertTrue(client.is_connected())
            info = client.get_provider_info()
            self.assertEqual(info["provider"], "FreeLLMAPI")
            self.assertEqual(info["model"], "nvidia/nemotron-3-ultra-550b-a55b:free")

            # Normalize base URL missing /v1 path
            bare = OllamaClient(
                freellmapi_base_url="http://127.0.0.1:31415",
                freellmapi_api_key="freellmapi-DUMMY_TEST_TOKEN_INIT",
                nvidia_api_key="",
                gemini_api_key="",
            )
            self.assertEqual(bare.freellmapi_base_url, "http://127.0.0.1:31415/v1")

    def test_freellmapi_chat_completion_and_task_provider_routing(self):
        fake_key = "freellmapi-DUMMY_TEST_TOKEN_CHAT"
        client = OllamaClient(
            base_url="http://127.0.0.1:59999",
            nvidia_api_key="",
            gemini_api_key="",
            freellmapi_api_key=fake_key,
            freellmapi_base_url="http://127.0.0.1:31415/v1",
            freellmapi_model="nvidia/nemotron-3-ultra-550b-a55b:free",
            provider="auto",
        )
        seen_calls = []

        def fake_post(url, headers=None, json=None, timeout=None, proxies=None):
            seen_calls.append({"url": url, "headers": dict(headers or {}), "json": dict(json or {})})
            if url == "http://127.0.0.1:31415/v1/chat/completions":
                return _mock_http_response(
                    200,
                    {
                        "id": "gen-1",
                        "model": "nvidia/nemotron-3-ultra-550b-a55b:free",
                        "choices": [
                            {
                                "message": {
                                    "role": "assistant",
                                    "content": '{"subject": "Inventory Alert", "body": "Verified hello"}',
                                }
                            }
                        ],
                    },
                )
            raise AssertionError(f"Unexpected URL: {url}")

        with patch("sales_agent.llm.ollama_client.requests.post", side_effect=fake_post):
            parsed = client.generate_json(
                "Draft outreach",
                system_prompt="Return JSON",
                provider="freellmapi",
            )

        self.assertEqual(parsed["subject"], "Inventory Alert")
        self.assertEqual(client.last_provider_used, "FreeLLMAPI")
        self.assertEqual(client.last_model_used, "nvidia/nemotron-3-ultra-550b-a55b:free")
        self.assertFalse(client.used_fallback)
        self.assertEqual(seen_calls[0]["headers"].get("Authorization"), f"Bearer {fake_key}")
        self.assertEqual(seen_calls[0]["json"]["model"], "nvidia/nemotron-3-ultra-550b-a55b:free")

    def test_freellmapi_missing_key_auth_error_rate_limit_and_timeout_fallback(self):
        # 1. Missing API key raises clean ValueError when no fallback provider works
        missing_client = OllamaClient(
            base_url="http://127.0.0.1:59999",
            nvidia_api_key="",
            gemini_api_key="",
            freellmapi_api_key="",
            provider="freellmapi",
        )
        with patch("sales_agent.llm.ollama_client.requests.post", side_effect=requests.exceptions.ConnectionError("refused")):
            with self.assertRaises(ConnectionError):
                missing_client.generate("hello")
        self.assertTrue(missing_client.last_fallback_reason)

        # 2. Invalid key (401) + secret redaction + fallback to Local Ollama without leaking secrets
        secret_key = "freellmapi-SECRET_TOKEN_SHOULD_REDACT"
        auth_client = OllamaClient(
            base_url="http://127.0.0.1:11434",
            model="llama3.2",
            nvidia_api_key="",
            gemini_api_key="",
            freellmapi_api_key=secret_key,
            provider="freellmapi",
        )

        def post_auth_fail_then_ollama(url, headers=None, json=None, timeout=None, proxies=None):
            if url.endswith("/v1/chat/completions"):
                return _mock_http_response(401, {"error": {"message": f"Invalid API key {secret_key}"}})
            if url.endswith("/api/generate"):
                return _mock_http_response(200, {"response": "ollama-recovered"})
            raise AssertionError(f"Unexpected URL: {url}")

        with patch.object(auth_client, "_resolve_model", return_value="llama3.2"), \
             patch("sales_agent.llm.ollama_client.requests.post", side_effect=post_auth_fail_then_ollama), \
             self.assertLogs("sales_agent.llm.ollama_client", level=logging.WARNING) as cm:
            out = auth_client.generate("hello")

        self.assertEqual(out, "ollama-recovered")
        self.assertEqual(auth_client.last_provider_used, "Local Ollama")
        self.assertTrue(auth_client.used_fallback)
        self.assertNotIn(secret_key, auth_client.last_fallback_reason or "")
        self.assertNotIn(secret_key, "\n".join(cm.output))
        self.assertNotIn(secret_key, _redact_secrets(f"Bearer {secret_key}"))

        # 3. Rate limit (429) triggers single-pass fallback without infinite retry
        rate_client = OllamaClient(
            base_url="http://127.0.0.1:11434",
            model="llama3.2",
            nvidia_api_key="",
            gemini_api_key="",
            freellmapi_api_key=secret_key,
            provider="freellmapi",
            cooldown_seconds=30.0,
        )
        calls = []

        def post_429_then_ollama(url, headers=None, json=None, timeout=None, proxies=None):
            calls.append(url)
            if url.endswith("/v1/chat/completions"):
                return _mock_http_response(429, "Rate limit exceeded")
            return _mock_http_response(200, {"response": "ollama-after-429"})

        with patch.object(rate_client, "_resolve_model", return_value="llama3.2"), \
             patch("sales_agent.llm.ollama_client.requests.post", side_effect=post_429_then_ollama):
            out_429 = rate_client.generate("hello")
        self.assertEqual(out_429, "ollama-after-429")
        self.assertEqual(calls.count("http://127.0.0.1:31415/v1/chat/completions"), 1)
        self.assertEqual(rate_client.last_provider_used, "Local Ollama")

        # 4. Timeout falls back cleanly without hanging or repeating
        OllamaClient.reset_cooldown()
        to_client = OllamaClient(
            base_url="http://127.0.0.1:11434",
            model="llama3.2",
            nvidia_api_key="nvapi-DUMMY_NV_FALLBACK",
            gemini_api_key="",
            freellmapi_api_key=secret_key,
            provider="freellmapi",
            request_timeout=2.0,
            cooldown_seconds=30.0,
        )

        def post_timeout_then_nv(url, headers=None, json=None, timeout=None, proxies=None):
            if "31415" in url:
                raise requests.exceptions.Timeout("Read timed out")
            if "nvidia.com" in url:
                return _mock_http_response(
                    200,
                    {"model": "nvidia/nemotron-3.5-lightning-30b-a3b", "choices": [{"message": {"content": "nvidia-fallback-ok"}}]},
                )
            raise AssertionError(f"Unexpected URL {url}")

        with patch("sales_agent.llm.ollama_client.requests.post", side_effect=post_timeout_then_nv):
            out_to = to_client.generate("hello")
        self.assertEqual(out_to, "nvidia-fallback-ok")
        self.assertEqual(to_client.last_provider_used, "NVIDIA NIM")
        self.assertTrue(to_client.used_fallback)

    def test_auto_provider_preserves_nvidia_and_ollama_defaults_and_agent_execution(self):
        # Default 'auto' preserves NVIDIA NIM first even if FreeLLMAPI key is also configured
        client = OllamaClient(
            base_url="http://127.0.0.1:11434",
            nvidia_api_key="nvapi-DUMMY_PRIMARY",
            gemini_api_key="",
            freellmapi_api_key="freellmapi-DUMMY_SECONDARY",
            provider="auto",
        )
        seen_urls = []

        def fake_post(url, headers=None, json=None, timeout=None, proxies=None):
            seen_urls.append(url)
            return _mock_http_response(
                200,
                {"model": "nvidia/nemotron-3.5-lightning-30b-a3b", "choices": [{"message": {"content": "nv-primary-ok"}}]},
            )

        with patch("sales_agent.llm.ollama_client.requests.post", side_effect=fake_post):
            res = client.generate("hello")
        self.assertEqual(res, "nv-primary-ok")
        self.assertEqual(client.last_provider_used, "NVIDIA NIM")
        self.assertEqual(len(seen_urls), 1)
        self.assertIn("integrate.api.nvidia.com", seen_urls[0])

        # Verify DraftingAgent works cleanly when OllamaClient uses FreeLLMAPI
        with tempfile.NamedTemporaryFile(suffix=".db", delete=False) as tmp:
            db_path = tmp.name
        try:
            db = Database(db_path)
            lead_id = db.create_lead("Priya Shah", "RetailGrid", role="COO", industry="Retail")
            fl_client = OllamaClient(
                base_url="http://127.0.0.1:59999",
                nvidia_api_key="",
                gemini_api_key="",
                freellmapi_api_key="freellmapi-DUMMY_AGENT",
                provider="freellmapi",
            )
            drafter = DraftingAgent(fl_client, db)
            with patch("sales_agent.llm.ollama_client.requests.post") as mock_post:
                mock_post.return_value = _mock_http_response(
                    200,
                    {
                        "model": "nvidia/nemotron-3-ultra-550b-a55b:free",
                        "choices": [
                            {
                                "message": {
                                    "content": '{"subject": "Quick inventory note", "content": "Hi Priya, reaching out regarding warehouse visibility for RetailGrid. Best regards, Alex Rivera | NextGen Solutions"}'
                                }
                            }
                        ],
                    },
                )
                touch = drafter.draft_touch(lead_id, 1)
            self.assertTrue(touch["subject"])
            self.assertTrue(touch["content"])
            self.assertEqual(fl_client.last_provider_used, "FreeLLMAPI")
        finally:
            if os.path.exists(db_path):
                os.unlink(db_path)

    def test_web_ui_live_http_settings_save_persistence_and_secret_protection(self):
        """Exercise real HTTP POST /api/settings + GET /api/settings + reload persistence without exposing API key."""
        fake_nv_key = "nvapi-TESTPERSIST99887766"
        with tempfile.NamedTemporaryFile(suffix=".db", delete=False) as tmp:
            db_path = tmp.name

        try:
            db = Database(db_path)
            llm = OllamaClient(base_url="http://127.0.0.1:59999", nvidia_api_key="", gemini_api_key="", freellmapi_api_key="")

            with patch("sales_agent.web_ui.db", db), patch("sales_agent.web_ui.ollama", llm):
                socketserver.ThreadingTCPServer.allow_reuse_address = True
                server = socketserver.ThreadingTCPServer(("127.0.0.1", 0), AgentWebHandler)
                port = server.server_address[1]
                t = threading.Thread(target=server.serve_forever, daemon=True)
                t.start()
                try:
                    base = f"http://127.0.0.1:{port}"
                    proxies = {"http": None, "https": None}

                    # 1. POST /api/settings saves NVIDIA key & returns masked flags (never raw key)
                    post_res = requests.post(
                        f"{base}/api/settings",
                        json={
                            "product_name": "StockPilot AI",
                            "what_it_does": "Inventory replenishment AI",
                            "nvidia_api_key": fake_nv_key,
                        },
                        proxies=proxies,
                        timeout=5,
                    )
                    self.assertEqual(post_res.status_code, 200)
                    post_data = post_res.json()
                    self.assertEqual(post_data["status"], "ok")
                    self.assertTrue(post_data["has_nvidia_key"])
                    self.assertNotIn(fake_nv_key, post_res.text)
                    self.assertEqual(llm.nvidia_api_key, fake_nv_key)

                    # 2. GET /api/settings confirms persistence without leaking raw key
                    get_res = requests.get(f"{base}/api/settings", proxies=proxies, timeout=5)
                    self.assertEqual(get_res.status_code, 200)
                    get_data = get_res.json()
                    self.assertTrue(get_data["has_nvidia_key"])
                    self.assertEqual(get_data["product_name"], "StockPilot AI")
                    self.assertNotIn("nvidia_api_key", get_data)
                    self.assertNotIn(fake_nv_key, get_res.text)

                    # 3. OPTIONS preflight & invalid payload handled cleanly without socket drop
                    opt_res = requests.options(f"{base}/api/settings", proxies=proxies, timeout=5)
                    self.assertEqual(opt_res.status_code, 204)
                    bad_res = requests.post(f"{base}/api/settings", json=["not-a-dict"], proxies=proxies, timeout=5)
                    self.assertEqual(bad_res.status_code, 400)

                    # 4. Web UI JS includes clean diagnostic handling for /api/settings network errors & timeouts
                    html_res = requests.get(f"{base}/", proxies=proxies, timeout=5)
                    self.assertEqual(html_res.status_code, 200)
                    self.assertIn("Cannot reach backend /api/settings", html_res.text)
                finally:
                    server.shutdown()
                    server.server_close()

            # 5. Simulate server restart reload: fresh Database + OllamaClient recover saved NVIDIA key
            reloaded_db = Database(db_path)
            reloaded_settings = reloaded_db.get_product_settings()
            reloaded_llm = OllamaClient(
                base_url="http://127.0.0.1:59999",
                nvidia_api_key=reloaded_settings.get("nvidia_api_key") or None,
                gemini_api_key=reloaded_settings.get("gemini_api_key") or None,
            )
            self.assertEqual(reloaded_llm.nvidia_api_key, fake_nv_key)
            self.assertEqual(reloaded_llm.get_provider_info()["provider"], "NVIDIA NIM")
        finally:
            for suffix in ("", "-wal", "-shm"):
                p = db_path + suffix
                if os.path.exists(p):
                    os.unlink(p)

    def test_freellmapi_unreachable_skips_fast_in_discovery_and_preserves_fallback_llm(self):
        from datetime import datetime, timezone
        from sales_agent.search.discovery import CompanyDiscoveryEngine
        from sales_agent.search.web_fetcher import SafeWebFetcher

        OllamaClient.reset_cooldown()
        # 1. FreeLLMAPI unavailable at loopback -> fast connect timeout, immediate cooldown, clean fallback to NVIDIA NIM
        seen_urls = []
        seen_timeouts = []

        def fake_post(url, headers=None, json=None, timeout=None, proxies=None):
            seen_urls.append(url)
            seen_timeouts.append(timeout)
            if "127.0.0.1:31415" in url:
                raise requests.exceptions.ConnectionError("Connection refused")
            if "integrate.api.nvidia.com" in url:
                return _mock_http_response(
                    200,
                    {
                        "model": "nvidia/nemotron-3.5-lightning-30b-a3b",
                        "choices": [{
                            "message": {
                                "role": "assistant",
                                "content": (
                                    '{"company_overview": "MetroMart India operates 40 retail stores and regional warehouses in India.", '
                                    '"industry": "Retail", '
                                    '"business_activities": ["Multi-location retail inventory management"], '
                                    '"recent_announcements": [], '
                                    '"potential_business_needs": ["Demand forecasting and stock replenishment"], '
                                    '"why_potential_buyer": "Expanding retail warehouses across India.", '
                                    '"prospects": []}'
                                ),
                            }
                        }],
                    },
                )
            raise AssertionError(f"Unexpected URL: {url}")

        fl_with_nv = OllamaClient(
            base_url="http://127.0.0.1:59999",
            nvidia_api_key="nvapi-DUMMY_FALLBACK",
            gemini_api_key="",
            freellmapi_api_key="freellmapi-DUMMY_UNREACHABLE",
            freellmapi_base_url="http://127.0.0.1:31415/v1",
            provider="freellmapi",
            cooldown_seconds=60.0,
        )

        with patch("sales_agent.llm.ollama_client.requests.post", side_effect=fake_post):
            today = datetime.now(timezone.utc).strftime("%Y-%m-%d")
            engine = CompanyDiscoveryEngine(ollama=fl_with_nv)
            stockpilot_settings = {
                "product_name": "StockPilot AI",
                "what_it_does": "AI inventory management for retailers and distributors.",
                "target_industries": "Retail, Wholesale",
                "target_geography": "India",
                "product_features": "[]",
            }
            with patch.object(
                engine.search_tool,
                "search_with_status",
                return_value={
                    "status": "SUCCESS",
                    "results": [{
                        "title": "MetroMart India Retail expands warehouses",
                        "url": "https://www.metromartindia.com/about",
                        "snippet": f"Published {today}. MetroMart India Retail operates warehouses and retail stores in India.",
                    }],
                    "error": None,
                    "backend": "mock",
                    "provider_diagnostics": [],
                },
            ), patch.object(
                SafeWebFetcher,
                "fetch_page",
                return_value={
                    "fetch_status": "SUCCESS",
                    "url": "https://www.metromartindia.com/about",
                    "text": f"Published {today}. MetroMart India operates retail stores and warehouse replenishment in India.",
                    "org_name": "MetroMart India",
                    "legal_name": "MetroMart India",
                    "schema_types": ["Organization"],
                },
            ):
                disc = engine.discover(
                    "MetroMart India",
                    my_product_settings=stockpilot_settings,
                    mode="live",
                    allow_reference_fallback=False,
                    use_llm=True,
                    time_budget_seconds=12.0,
                )
                # Second call during cooldown must skip FreeLLMAPI immediately (0 extra 31415 attempts)
                second = fl_with_nv.generate("follow up", timeout_seconds=5.0)

        self.assertIn(disc["status"], ("OK", "PARTIAL"))
        self.assertTrue(disc["source_provenance"]["llm_analysis_used"])
        self.assertEqual(fl_with_nv.last_provider_used, "NVIDIA NIM")
        self.assertFalse(fl_with_nv.is_freellmapi_available())
        self.assertIn("MetroMart India", second)
        self.assertEqual(sum(1 for u in seen_urls if "31415" in u), 1)
        # Verify loopback connect timeout was fast (<= 1.5s) and clamped to budget
        self.assertIsInstance(seen_timeouts[0], tuple)
        self.assertLessEqual(seen_timeouts[0][0], 1.5)

        # 2. If ALL optional LLM providers fail (including dead FreeLLMAPI), discovery degrades gracefully without crashing
        OllamaClient.reset_cooldown()
        dead_client = OllamaClient(
            base_url="http://127.0.0.1:59999",
            nvidia_api_key="nvapi-DUMMY_429",
            gemini_api_key="",
            freellmapi_api_key="freellmapi-DUMMY_DEAD",
            freellmapi_base_url="http://127.0.0.1:31415/v1",
            provider="auto",
            cooldown_seconds=60.0,
        )

        def fail_all_post(url, headers=None, json=None, timeout=None, proxies=None):
            if "nvidia.com" in url:
                return _mock_http_response(429, "NVIDIA rate limit exceeded")
            raise requests.exceptions.ConnectionError("Connection refused")

        with patch("sales_agent.llm.ollama_client.requests.post", side_effect=fail_all_post):
            eng2 = CompanyDiscoveryEngine(ollama=dead_client)
            with patch.object(
                eng2.search_tool,
                "search_with_status",
                return_value={
                    "status": "SUCCESS",
                    "results": [{
                        "title": "MetroMart India Retail expands warehouses",
                        "url": "https://www.metromartindia.com/about",
                        "snippet": "MetroMart India Retail operates warehouses and retail stores in India.",
                    }],
                    "error": None,
                    "backend": "mock",
                    "provider_diagnostics": [],
                },
            ), patch.object(
                SafeWebFetcher,
                "fetch_page",
                return_value={
                    "fetch_status": "SUCCESS",
                    "url": "https://www.metromartindia.com/about",
                    "text": "MetroMart India operates retail stores and warehouse replenishment in India.",
                    "org_name": "MetroMart India",
                    "legal_name": "MetroMart India",
                    "schema_types": ["Organization"],
                },
            ):
                disc_det = eng2.discover(
                    "MetroMart India",
                    my_product_settings=stockpilot_settings,
                    mode="live",
                    allow_reference_fallback=False,
                    use_llm=True,
                    time_budget_seconds=10.0,
                )

        self.assertIn(disc_det["status"], ("OK", "PARTIAL"))
        self.assertFalse(disc_det["source_provenance"]["llm_analysis_used"])
        self.assertIn("NVIDIA NIM", dead_client.last_fallback_reason or "")
        self.assertFalse(dead_client.is_freellmapi_available())


if __name__ == "__main__":
    unittest.main(verbosity=2)
