import logging
import requests
import json
import re
import os
import time
import urllib.parse
from typing import Dict, Any, List, Optional, Tuple
from sales_agent.config import config

logger = logging.getLogger(__name__)

_SECRET_PATTERN = re.compile(
    r"(nvapi-[A-Za-z0-9_\-]+|freellmapi-[A-Za-z0-9_\-]+|AIza[0-9A-Za-z\-_]{10,}|Bearer\s+[A-Za-z0-9\-\._~\+\/]+=*|[?&](?:key|api_?key|token|secret)=[^&\s]+)",
    re.IGNORECASE,
)

SUPPORTED_PROVIDERS = ("auto", "nvidia", "freellmapi", "gemini", "ollama")
DEFAULT_GEMINI_MODEL = "gemini-3.8-flash"
_DEPRECATED_GEMINI_MODELS = {
    "gemini-2.0-flash",
    "gemini-2.0-flash-exp",
    "models/gemini-2.0-flash",
    "models/gemini-2.0-flash-exp",
}


def _normalize_gemini_model(model: Optional[str]) -> str:
    """Normalize and migrate stale deprecated Gemini defaults to gemini-3.8-flash."""
    clean = (model or "").strip()
    if not clean or clean.lower() in _DEPRECATED_GEMINI_MODELS:
        return DEFAULT_GEMINI_MODEL
    return clean


def _redact_secrets(text: Any) -> str:
    """Redact API keys, Bearer headers, and credential query parameters from text."""
    if text is None:
        return ""
    return _SECRET_PATTERN.sub("[REDACTED]", str(text))


def _is_loopback_url(url: str) -> bool:
    try:
        host = (urllib.parse.urlparse(url).hostname or "").strip().lower()
        return host in {"127.0.0.1", "localhost", "::1"}
    except Exception:
        return False


def _has_proxy_env() -> bool:
    return any(
        os.environ.get(var)
        for var in ("HTTP_PROXY", "http_proxy", "HTTPS_PROXY", "https_proxy", "ALL_PROXY", "all_proxy")
    )


def _normalize_openai_base_url(base_url: str) -> str:
    clean = (base_url or "").strip().rstrip("/")
    if not clean:
        return "http://127.0.0.1:31415/v1"
    parsed = urllib.parse.urlparse(clean)
    if parsed.path in ("", "/"):
        return f"{clean}/v1"
    return clean


class OllamaClient:
    _cooldown_by_url: Dict[str, float] = {}
    _freellmapi_cooldown_by_url: Dict[str, float] = {}

    def __init__(
        self,
        base_url: Optional[str] = None,
        model: Optional[str] = None,
        gemini_api_key: Optional[str] = None,
        nvidia_api_key: Optional[str] = None,
        gemini_model: Optional[str] = None,
        nvidia_model: Optional[str] = None,
        freellmapi_api_key: Optional[str] = None,
        freellmapi_base_url: Optional[str] = None,
        freellmapi_model: Optional[str] = None,
        provider: Optional[str] = None,
        request_timeout: Optional[float] = None,
        cooldown_seconds: Optional[float] = None,
    ):
        self.base_url = (base_url or config.ollama_base_url).rstrip("/")
        self.model = model or config.ollama_model
        self.gemini_api_key = (
            gemini_api_key if gemini_api_key is not None else os.getenv("GEMINI_API_KEY", "")
        ).strip()
        self.gemini_model = _normalize_gemini_model(
            gemini_model if gemini_model is not None else os.getenv("GEMINI_MODEL", DEFAULT_GEMINI_MODEL)
        )
        self.nvidia_api_key = (
            nvidia_api_key if nvidia_api_key is not None else os.getenv("NVIDIA_API_KEY", "")
        ).strip()
        self.nvidia_model = (
            nvidia_model if nvidia_model is not None else os.getenv("NVIDIA_MODEL", "nvidia/nemotron-3.5-lightning-30b-a3b")
        ).strip()
        self.freellmapi_api_key = (
            freellmapi_api_key if freellmapi_api_key is not None else os.getenv("FREELLMAPI_API_KEY", "")
        ).strip()
        self.freellmapi_base_url = _normalize_openai_base_url(
            freellmapi_base_url
            if freellmapi_base_url is not None
            else os.getenv("FREELLMAPI_BASE_URL", getattr(config, "freellmapi_base_url", "http://127.0.0.1:31415/v1"))
        )
        self.freellmapi_model = (
            freellmapi_model
            if freellmapi_model is not None
            else os.getenv("FREELLMAPI_MODEL", getattr(config, "freellmapi_model", "nvidia/nemotron-3-ultra-550b-a55b:free"))
        ).strip() or "nvidia/nemotron-3-ultra-550b-a55b:free"
        raw_provider = provider if provider is not None else os.getenv("LLM_PROVIDER", getattr(config, "llm_provider", "auto"))
        self.provider = self._normalize_provider(raw_provider)
        self.request_timeout = request_timeout
        self.cooldown_seconds = cooldown_seconds
        self._resolved_model: Optional[str] = None
        self._resolved_nvidia_model: Optional[str] = None
        self._ollama_cooldown_until: float = 0.0
        self._freellmapi_cooldown_until: float = 0.0
        self._nvidia_cooldown_until: float = 0.0
        self._gemini_cooldown_until: float = 0.0
        self.last_provider_used: Optional[str] = None
        self.last_model_used: Optional[str] = None
        self.last_fallback_reason: Optional[str] = None
        self.used_fallback: bool = False

    @staticmethod
    def _normalize_provider(provider: Optional[str]) -> str:
        val = (provider or "auto").strip().lower().replace("-", "_").replace(" ", "_")
        aliases = {
            "": "auto",
            "auto": "auto",
            "default": "auto",
            "nvidia": "nvidia",
            "nvidia_nim": "nvidia",
            "nim": "nvidia",
            "freellmapi": "freellmapi",
            "free_llm_api": "freellmapi",
            "gemini": "gemini",
            "google_gemini": "gemini",
            "ollama": "ollama",
            "local_ollama": "ollama",
        }
        if val not in aliases:
            raise ValueError(f"Unsupported LLM provider '{provider}'. Expected one of: {', '.join(SUPPORTED_PROVIDERS)}.")
        return aliases[val]

    @staticmethod
    def _request_post(url: str, headers: Optional[Dict[str, str]] = None, json: Any = None, timeout: Any = None):
        if _is_loopback_url(url) and _has_proxy_env():
            try:
                return requests.post(
                    url,
                    headers=headers,
                    json=json,
                    timeout=timeout,
                    proxies={"http": None, "https": None},
                )
            except TypeError as te:
                if "proxies" not in str(te):
                    raise
        return requests.post(url, headers=headers, json=json, timeout=timeout)

    @staticmethod
    def _request_get(url: str, headers: Optional[Dict[str, str]] = None, timeout: Any = None):
        if _is_loopback_url(url) and _has_proxy_env():
            try:
                return requests.get(
                    url,
                    headers=headers,
                    timeout=timeout,
                    proxies={"http": None, "https": None},
                )
            except TypeError as te:
                if "proxies" not in str(te):
                    raise
        return requests.get(url, headers=headers, timeout=timeout)

    def _resolve_model(self) -> str:
        """Resolve model name, auto-detecting installed models if configured model is missing."""
        if self._resolved_model:
            return self._resolved_model

        available = self.list_available_models()
        if not available:
            self._resolved_model = self.model
            return self.model

        if self.model in available:
            self._resolved_model = self.model
            return self.model

        # Substring / family match (e.g. "llama3" matches "llama3.2:3b")
        base_name = self.model.split(":")[0].lower()
        for m in available:
            if base_name in m.lower():
                self._resolved_model = m
                return m

        # Priority fallback: llama > qwen > mistral > first available
        for pref in ["llama", "qwen", "mistral"]:
            for m in available:
                if pref in m.lower():
                    self._resolved_model = m
                    return m

        self._resolved_model = available[0]
        return self._resolved_model

    def _cooldown_deadline(self) -> float:
        return max(self._ollama_cooldown_until, self._cooldown_by_url.get(self.base_url, 0.0))

    def _set_cooldown(self, seconds: float) -> None:
        deadline = time.time() + max(0.0, float(seconds))
        self._ollama_cooldown_until = deadline
        self._cooldown_by_url[self.base_url] = deadline

    def _freellmapi_cooldown_deadline(self) -> float:
        return max(self._freellmapi_cooldown_until, self._freellmapi_cooldown_by_url.get(self.freellmapi_base_url, 0.0))

    def _set_freellmapi_cooldown(self, seconds: float) -> None:
        deadline = time.time() + max(0.0, float(seconds))
        self._freellmapi_cooldown_until = deadline
        self._freellmapi_cooldown_by_url[self.freellmapi_base_url] = deadline

    def is_freellmapi_available(self) -> bool:
        """Return True if FreeLLMAPI has an API key and is not currently in outage/connection cooldown."""
        return bool(self.freellmapi_api_key and time.time() >= self._freellmapi_cooldown_deadline())

    def is_nvidia_available(self) -> bool:
        """Return True if NVIDIA NIM has an API key and is not in timeout/outage cooldown."""
        return bool(self.nvidia_api_key and time.time() >= self._nvidia_cooldown_until)

    def is_gemini_available(self) -> bool:
        """Return True if Google Gemini has an API key and is not in error/timeout cooldown."""
        return bool(self.gemini_api_key and time.time() >= self._gemini_cooldown_until)

    def is_connected(self) -> bool:
        """Check if configured LLM provider (NVIDIA NIM, Gemini, FreeLLMAPI, or local Ollama) is available."""
        effective_provider = self._effective_provider()
        if effective_provider == "ollama":
            if time.time() < self._cooldown_deadline():
                return False
            try:
                res = self._request_get(f"{self.base_url}/api/tags", timeout=(2, 2.5))
                return res.status_code == 200
            except Exception:
                return False
        if effective_provider == "freellmapi" and self.is_freellmapi_available():
            return True
        if self.is_nvidia_available() or self.is_gemini_available():
            return True
        if time.time() >= self._cooldown_deadline():
            try:
                res = self._request_get(f"{self.base_url}/api/tags", timeout=(2, 2.5))
                if res.status_code == 200:
                    return True
            except Exception:
                pass
        if self.is_freellmapi_available():
            return True
        return False

    @classmethod
    def reset_cooldown(cls, base_url: Optional[str] = None) -> None:
        """Clear transient provider timeout cooldowns."""
        if base_url:
            clean = base_url.rstrip("/")
            cls._cooldown_by_url.pop(clean, None)
            cls._freellmapi_cooldown_by_url.pop(clean, None)
        else:
            cls._cooldown_by_url.clear()
            cls._freellmapi_cooldown_by_url.clear()

    def list_available_models(self) -> List[str]:
        """Fetch list of installed models from local Ollama instance."""
        try:
            res = self._request_get(f"{self.base_url}/api/tags", timeout=3)
            if res.status_code == 200:
                data = res.json()
                return [m.get("name", "") for m in data.get("models", [])]
        except Exception:
            pass
        return []

    def configure_keys(
        self,
        nvidia_api_key: Optional[str] = None,
        gemini_api_key: Optional[str] = None,
        nvidia_model: Optional[str] = None,
        gemini_model: Optional[str] = None,
        freellmapi_api_key: Optional[str] = None,
        freellmapi_base_url: Optional[str] = None,
        freellmapi_model: Optional[str] = None,
        provider: Optional[str] = None,
    ):
        """Dynamically update provider API credentials and selection without restarting the server."""
        if nvidia_api_key is not None:
            self.nvidia_api_key = nvidia_api_key.strip()
        if gemini_api_key is not None:
            self.gemini_api_key = gemini_api_key.strip()
        if nvidia_model:
            self.nvidia_model = nvidia_model.strip()
            self._resolved_nvidia_model = None
        if gemini_model:
            self.gemini_model = _normalize_gemini_model(gemini_model)
        if freellmapi_api_key is not None:
            self.freellmapi_api_key = freellmapi_api_key.strip()
        if freellmapi_base_url:
            self.freellmapi_base_url = _normalize_openai_base_url(freellmapi_base_url)
        if freellmapi_model:
            self.freellmapi_model = freellmapi_model.strip()
        if provider is not None:
            self.provider = self._normalize_provider(provider)
        self._ollama_cooldown_until = 0.0
        self._freellmapi_cooldown_until = 0.0
        self._nvidia_cooldown_until = 0.0
        self._gemini_cooldown_until = 0.0
        self._cooldown_by_url.pop(self.base_url, None)
        self._freellmapi_cooldown_by_url.pop(self.freellmapi_base_url, None)
        self.last_fallback_reason = None

    def _effective_provider(self, provider: Optional[str] = None) -> str:
        if provider is not None:
            return self._normalize_provider(provider)
        override = getattr(self, "api_provider", None)
        if override and self.provider == "auto":
            try:
                return self._normalize_provider(override)
            except ValueError:
                pass
        return self.provider

    def get_provider_info(self) -> Dict[str, Any]:
        """Return active LLM provider & model metadata for UI status badge."""
        effective_provider = self._effective_provider()
        if effective_provider == "freellmapi":
            return {
                "provider": "FreeLLMAPI",
                "model": self.last_model_used or self.freellmapi_model,
                "connected": bool(self.freellmapi_api_key),
                "base_url": self.freellmapi_base_url,
            }
        if effective_provider in ("auto", "nvidia") and self.nvidia_api_key:
            return {"provider": "NVIDIA NIM", "model": self._resolved_nvidia_model or self.nvidia_model, "connected": True}
        if effective_provider in ("auto", "gemini") and self.gemini_api_key:
            return {"provider": "Google Gemini", "model": self.gemini_model, "connected": True}
        available = self.list_available_models()
        if available or effective_provider == "ollama" or not self.freellmapi_api_key:
            return {
                "provider": "Local Ollama",
                "model": self._resolve_model() if available else self.model,
                "connected": bool(available),
            }
        return {
            "provider": "FreeLLMAPI",
            "model": self.last_model_used or self.freellmapi_model,
            "connected": bool(self.freellmapi_api_key),
            "base_url": self.freellmapi_base_url,
        }

    def check_freellmapi_health(self) -> Dict[str, Any]:
        """Check FreeLLMAPI /models endpoint reachability and auth without exposing secrets."""
        models_url = f"{self.freellmapi_base_url}/models"
        headers: Dict[str, str] = {}
        if self.freellmapi_api_key:
            headers["Authorization"] = f"Bearer {self.freellmapi_api_key}"
        try:
            res = self._request_get(models_url, headers=headers or None, timeout=(3, 6))
            if res.status_code == 200:
                data = res.json()
                model_rows = data.get("data") or []
                model_ids = {m.get("id") for m in model_rows if isinstance(m, dict) and m.get("id")}
                return {
                    "ok": True,
                    "status_code": 200,
                    "base_url": self.freellmapi_base_url,
                    "model": self.freellmapi_model,
                    "model_count": len(model_rows),
                    "model_listed": self.freellmapi_model in model_ids,
                    "error": None,
                }
            return {
                "ok": False,
                "status_code": res.status_code,
                "base_url": self.freellmapi_base_url,
                "model": self.freellmapi_model,
                "model_count": 0,
                "model_listed": False,
                "error": _redact_secrets(res.text[:250]),
            }
        except Exception as e:
            return {
                "ok": False,
                "status_code": None,
                "base_url": self.freellmapi_base_url,
                "model": self.freellmapi_model,
                "model_count": 0,
                "model_listed": False,
                "error": _redact_secrets(f"{type(e).__name__}: {e}"),
            }

    def _generate_gemini(
        self,
        prompt: str,
        system_prompt: Optional[str] = None,
        temperature: float = 0.3,
        max_tokens: int = 2048,
        timeout_override: Optional[float] = None,
    ) -> str:
        """Generate text using Google Gemini REST API (key passed via header, never query URL)."""
        self.gemini_model = _normalize_gemini_model(self.gemini_model)
        url = f"https://generativelanguage.googleapis.com/v1beta/models/{self.gemini_model}:generateContent"
        headers = {
            "Content-Type": "application/json",
            "x-goog-api-key": self.gemini_api_key,
        }
        contents = []
        if system_prompt:
            contents.append({"role": "user", "parts": [{"text": f"System Instructions: {system_prompt}"}]})
            contents.append({"role": "model", "parts": [{"text": "Understood. I will follow all system instructions strictly."}]})
        contents.append({"role": "user", "parts": [{"text": prompt}]})

        payload = {
            "contents": contents,
            "generationConfig": {
                "temperature": temperature,
                "maxOutputTokens": max_tokens
            }
        }
        eff_to = min(40.0, max(1.0, float(timeout_override))) if timeout_override is not None else 40.0
        conn_to = min(3.5, eff_to)
        cooldown_s = float(self.cooldown_seconds if self.cooldown_seconds is not None else 60.0)
        try:
            res = self._request_post(url, headers=headers, json=payload, timeout=(conn_to, eff_to))
        except requests.exceptions.Timeout as te:
            self._gemini_cooldown_until = time.time() + cooldown_s
            raise TimeoutError(f"Gemini API timed out after {eff_to:g}s.") from te
        except requests.exceptions.ConnectionError as ce:
            self._gemini_cooldown_until = time.time() + cooldown_s
            raise ConnectionError("Could not connect to Gemini API.") from ce
        if res.status_code == 200:
            data = res.json()
            candidates = data.get("candidates", [])
            if candidates:
                parts = candidates[0].get("content", {}).get("parts", [])
                if parts:
                    return parts[0].get("text", "").strip()
        if res.status_code in (401, 403, 404, 410, 429) or res.status_code >= 500:
            self._gemini_cooldown_until = time.time() + cooldown_s
        raise RuntimeError(f"Gemini API returned HTTP {res.status_code}: {_redact_secrets(res.text[:300])}")

    def _resolve_active_nvidia_model(self, failed_model: str) -> Optional[str]:
        """Query NVIDIA NIM catalog if the configured model returns 404/410 (e.g. retired model)."""
        try:
            res = requests.get(
                "https://integrate.api.nvidia.com/v1/models",
                headers={"Authorization": f"Bearer {self.nvidia_api_key}"},
                timeout=(4, 8),
            )
            if res.status_code != 200:
                return None
            ids = [
                m.get("id", "")
                for m in (res.json().get("data") or [])
                if m.get("id") and m.get("id") != failed_model
            ]
            # Exclude non-chat utility models (embeddings, guards, rerankers, OCR, clip, video)
            chat_ids = [
                mid for mid in ids
                if not any(bad in mid.lower() for bad in ("embed", "guard", "rerank", "ocr", "parse", "clip", "detector", "translate", "pii"))
            ]
            if not chat_ids:
                return None
            preferred_prefixes = (
                "nvidia/nemotron-3.5-lightning",
                "google/gemma-3-12b-it",
                "nvidia/nemotron-3.5-bolt",
                "nvidia/nemotron",
                "google/gemma",
                "mistralai/",
                "meta/llama",
            )
            for pref in preferred_prefixes:
                for mid in chat_ids:
                    if mid.lower().startswith(pref):
                        return mid
            return chat_ids[0]
        except Exception:
            return None

    def _post_openai_chat_completions(
        self,
        url: str,
        api_key: str,
        model: str,
        prompt: str,
        system_prompt: Optional[str] = None,
        temperature: float = 0.3,
        max_tokens: int = 2048,
        timeout: Tuple[float, float] = (5, 40),
        provider_label: str = "OpenAI-Compatible API",
        extra_payload: Optional[Dict[str, Any]] = None,
    ) -> Tuple[Optional[str], str, Optional[int], str]:
        """Execute an OpenAI-compatible chat completions request without logging credentials."""
        messages = []
        if system_prompt:
            messages.append({"role": "system", "content": system_prompt})
        messages.append({"role": "user", "content": prompt})

        headers = {
            "Authorization": f"Bearer {api_key}",
            "Content-Type": "application/json",
        }
        payload = {
            "model": model,
            "messages": messages,
            "temperature": temperature,
            "max_tokens": max_tokens,
        }
        if extra_payload:
            payload.update(extra_payload)
        res = self._request_post(url, headers=headers, json=payload, timeout=timeout)
        if res.status_code == 200:
            data = res.json()
            choices = data.get("choices", [])
            actual_model = (data.get("model") or model or "").strip() or model
            if choices:
                msg = choices[0].get("message", {}) or {}
                content = msg.get("content")
                if content is not None and str(content).strip():
                    return str(content).strip(), actual_model, 200, ""
                reasoning = msg.get("reasoning_content") or msg.get("reasoning")
                if reasoning is not None and str(reasoning).strip():
                    return str(reasoning).strip(), actual_model, 200, ""
            return None, actual_model, 200, f"{provider_label} returned HTTP 200 with empty completion choices."
        return None, model, res.status_code, _redact_secrets(getattr(res, "text", "")[:300])

    def _generate_nvidia(
        self,
        prompt: str,
        system_prompt: Optional[str] = None,
        temperature: float = 0.3,
        max_tokens: int = 2048,
        model_override: Optional[str] = None,
        timeout_override: Optional[float] = None,
    ) -> str:
        """Generate text using NVIDIA NIM OpenAI-compatible API."""
        url = "https://integrate.api.nvidia.com/v1/chat/completions"
        model_to_use = (model_override or self._resolved_nvidia_model or self.nvidia_model).strip()
        extra = {"chat_template_kwargs": {"enable_thinking": False}} if temperature <= 0.25 else None
        eff_to = min(5.0, max(1.0, float(timeout_override))) if timeout_override is not None else 5.0
        conn_to = min(3.5, eff_to)
        cooldown_s = float(self.cooldown_seconds if self.cooldown_seconds is not None else 60.0)
        call_start = time.monotonic()
        try:
            text, actual_model, status_code, err_text = self._post_openai_chat_completions(
                url=url,
                api_key=self.nvidia_api_key,
                model=model_to_use,
                prompt=prompt,
                system_prompt=system_prompt,
                temperature=temperature,
                max_tokens=max_tokens,
                timeout=(conn_to, eff_to),
                provider_label="NVIDIA NIM API",
                extra_payload=extra,
            )
            if status_code in (400, 422) and extra and (timeout_override is None or (time.monotonic() - call_start) + 1.5 < eff_to):
                # Retry once without chat_template_kwargs if the target model does not support that parameter
                rem_to = max(1.0, eff_to - (time.monotonic() - call_start)) if timeout_override is not None else eff_to
                text, actual_model, status_code, err_text = self._post_openai_chat_completions(
                    url=url,
                    api_key=self.nvidia_api_key,
                    model=model_to_use,
                    prompt=prompt,
                    system_prompt=system_prompt,
                    temperature=temperature,
                    max_tokens=max_tokens,
                    timeout=(min(3.5, rem_to), rem_to),
                    provider_label="NVIDIA NIM API",
                )
            if status_code in (404, 410) and not model_override and (timeout_override is None or (time.monotonic() - call_start) + 3.0 < eff_to):
                alt_model = self._resolve_active_nvidia_model(model_to_use)
                if alt_model:
                    logger.info("NVIDIA NIM model '%s' returned HTTP %s; switching to active model '%s'.", model_to_use, status_code, alt_model)
                    self._resolved_nvidia_model = alt_model
                    rem_to = max(1.0, eff_to - (time.monotonic() - call_start)) if timeout_override is not None else eff_to
                    text, actual_model, status_code, err_text = self._post_openai_chat_completions(
                        url=url,
                        api_key=self.nvidia_api_key,
                        model=alt_model,
                        prompt=prompt,
                        system_prompt=system_prompt,
                        temperature=temperature,
                        max_tokens=max_tokens,
                        timeout=(min(3.5, rem_to), rem_to),
                        provider_label="NVIDIA NIM API",
                        extra_payload=extra,
                    )
        except requests.exceptions.Timeout as te:
            self._nvidia_cooldown_until = time.time() + cooldown_s
            raise TimeoutError(f"NVIDIA NIM API timed out after {eff_to:g}s.") from te
        except requests.exceptions.ConnectionError as ce:
            self._nvidia_cooldown_until = time.time() + cooldown_s
            raise ConnectionError("Could not connect to NVIDIA NIM API.") from ce
        if status_code == 200 and text is not None:
            self.last_model_used = actual_model
            return text
        if status_code in (401, 403):
            self._nvidia_cooldown_until = time.time() + cooldown_s
            raise PermissionError(f"NVIDIA NIM API authentication failed (HTTP {status_code}): {err_text}")
        if status_code in (404, 410, 429) or (status_code and status_code >= 500):
            self._nvidia_cooldown_until = time.time() + cooldown_s
        raise RuntimeError(f"NVIDIA NIM API returned HTTP {status_code}: {err_text}")

    def _generate_freellmapi(
        self,
        prompt: str,
        system_prompt: Optional[str] = None,
        temperature: float = 0.3,
        max_tokens: int = 2048,
        model_override: Optional[str] = None,
        timeout_override: Optional[float] = None,
    ) -> str:
        """Generate text using FreeLLMAPI OpenAI-compatible Chat Completions endpoint."""
        if not self.freellmapi_api_key:
            raise ValueError("FreeLLMAPI API key is missing (set FREELLMAPI_API_KEY).")
        if time.time() < self._freellmapi_cooldown_deadline():
            raise TimeoutError("FreeLLMAPI is in brief cooldown after recent rate limit or outage.")

        url = f"{self.freellmapi_base_url}/chat/completions"
        model_to_use = (model_override or self.freellmapi_model).strip()
        base_timeout_s = float(
            self.request_timeout
            if self.request_timeout is not None
            else getattr(config, "freellmapi_timeout", 45.0)
        )
        timeout_s = min(base_timeout_s, max(1.0, float(timeout_override))) if timeout_override is not None else base_timeout_s
        connect_timeout_s = min(1.5 if _is_loopback_url(url) else 4.0, timeout_s)
        cooldown_s = float(
            self.cooldown_seconds
            if self.cooldown_seconds is not None
            else getattr(config, "freellmapi_cooldown_seconds", 60)
        )
        try:
            text, actual_model, status_code, err_text = self._post_openai_chat_completions(
                url=url,
                api_key=self.freellmapi_api_key,
                model=model_to_use,
                prompt=prompt,
                system_prompt=system_prompt,
                temperature=temperature,
                max_tokens=max_tokens,
                timeout=(connect_timeout_s, timeout_s),
                provider_label="FreeLLMAPI",
            )
        except requests.exceptions.Timeout as te:
            self._set_freellmapi_cooldown(cooldown_s)
            raise TimeoutError(f"FreeLLMAPI timed out after {timeout_s:g}s.") from te
        except requests.exceptions.ConnectionError as ce:
            self._set_freellmapi_cooldown(cooldown_s)
            raise ConnectionError(
                f"Could not connect to FreeLLMAPI at {self.freellmapi_base_url}."
            ) from ce

        if status_code == 200 and text is not None:
            self.last_model_used = actual_model
            return text
        if status_code in (401, 403):
            raise PermissionError(f"FreeLLMAPI authentication failed (HTTP {status_code}): {err_text}")
        if status_code == 429:
            self._set_freellmapi_cooldown(min(cooldown_s, 30.0))
            raise RuntimeError(f"FreeLLMAPI rate limit exceeded (HTTP 429): {err_text}")
        if status_code in (404, 410):
            raise RuntimeError(f"FreeLLMAPI model '{model_to_use}' is unavailable (HTTP {status_code}): {err_text}")
        if status_code and status_code >= 500:
            self._set_freellmapi_cooldown(min(cooldown_s, 30.0))
            raise RuntimeError(f"FreeLLMAPI service outage (HTTP {status_code}): {err_text}")
        raise RuntimeError(f"FreeLLMAPI returned HTTP {status_code}: {err_text}")

    def _generate_ollama(
        self,
        prompt: str,
        system_prompt: Optional[str] = None,
        temperature: float = 0.3,
        max_tokens: Optional[int] = None,
        model_override: Optional[str] = None,
        timeout_override: Optional[float] = None,
    ) -> str:
        """Generate text using local Ollama /api/generate endpoint."""
        if time.time() < self._cooldown_deadline():
            self.used_fallback = True
            self.last_provider_used = "Fallback (Ollama Cooldown)"
            raise TimeoutError(
                f"Local Ollama is in cooldown after recent timeout ({self.last_fallback_reason or 'timed out'})."
            )

        resolved_model = (model_override or self._resolve_model()).strip()
        endpoint = f"{self.base_url}/api/generate"
        options: Dict[str, Any] = {"temperature": temperature}
        if max_tokens:
            options["num_predict"] = max_tokens

        payload = {
            "model": resolved_model,
            "prompt": prompt,
            "stream": False,
            "options": options,
        }
        if system_prompt:
            payload["system"] = system_prompt

        base_timeout_s = float(self.request_timeout if self.request_timeout is not None else getattr(config, "ollama_request_timeout", 18.0))
        timeout_s = min(base_timeout_s, max(1.0, float(timeout_override))) if timeout_override is not None else base_timeout_s
        cooldown_s = float(self.cooldown_seconds if self.cooldown_seconds is not None else getattr(config, "ollama_cooldown_seconds", 120))
        try:
            response = self._request_post(endpoint, json=payload, timeout=(min(3.5, timeout_s), timeout_s))
            if response.status_code == 200:
                data = response.json()
                self.last_model_used = resolved_model
                return data.get("response", "").strip()
            raise RuntimeError(f"Ollama returned HTTP {response.status_code}: {_redact_secrets(response.text[:300])}")
        except requests.exceptions.Timeout as te:
            self._set_cooldown(cooldown_s)
            self.used_fallback = True
            self.last_provider_used = "Deterministic Fallback"
            self.last_fallback_reason = (
                f"Local Ollama timed out after {timeout_s:g}s; bypassed further Ollama calls for {int(cooldown_s)}s."
            )
            logger.warning(self.last_fallback_reason)
            raise TimeoutError(self.last_fallback_reason) from te
        except requests.exceptions.ConnectionError as ce:
            self._set_cooldown(min(30.0, cooldown_s))
            self.used_fallback = True
            self.last_provider_used = "Deterministic Fallback"
            self.last_fallback_reason = f"Local Ollama unreachable at {self.base_url}."
            raise ConnectionError(
                f"Could not connect to Ollama at {self.base_url}. Ensure Ollama is running (`ollama serve`) or add an NVIDIA/Gemini/FreeLLMAPI key."
            ) from ce

    def _build_provider_order(self, effective_provider: str) -> List[str]:
        """Build ordered non-repeating provider list respecting cooldowns, priority, and selection."""
        if getattr(self, "api_provider", None) == "ollama":
            return ["ollama"]
        nv_ready = self.is_nvidia_available()
        gm_ready = self.is_gemini_available()
        ol_ready = time.time() >= self._cooldown_deadline()
        fl_in_cooldown = time.time() < self._freellmapi_cooldown_deadline()
        fl_ready = bool(self.freellmapi_api_key and not fl_in_cooldown)
        has_other_providers = bool(nv_ready or gm_ready or ol_ready)
        candidates: List[str] = []
        if effective_provider == "freellmapi":
            if not fl_in_cooldown or not has_other_providers:
                candidates.append("freellmapi")
            if nv_ready:
                candidates.append("nvidia")
            if gm_ready:
                candidates.append("gemini")
            if ol_ready:
                candidates.append("ollama")
        elif effective_provider == "nvidia":
            if nv_ready or not (gm_ready or ol_ready or fl_ready):
                candidates.append("nvidia")
            if fl_ready:
                candidates.append("freellmapi")
            if gm_ready:
                candidates.append("gemini")
            if ol_ready:
                candidates.append("ollama")
        elif effective_provider == "gemini":
            if gm_ready or not (nv_ready or ol_ready or fl_ready):
                candidates.append("gemini")
            if nv_ready:
                candidates.append("nvidia")
            if fl_ready:
                candidates.append("freellmapi")
            if ol_ready:
                candidates.append("ollama")
        elif effective_provider == "ollama":
            if ol_ready or not (nv_ready or gm_ready or fl_ready):
                candidates.append("ollama")
            if fl_ready:
                candidates.append("freellmapi")
            if nv_ready:
                candidates.append("nvidia")
            if gm_ready:
                candidates.append("gemini")
        else:
            # Default 'auto' preserves order NVIDIA NIM -> Gemini -> Local Ollama -> FreeLLMAPI,
            # skipping any provider already known to be in outage/timeout cooldown.
            if nv_ready:
                candidates.append("nvidia")
            if gm_ready:
                candidates.append("gemini")
            if ol_ready:
                candidates.append("ollama")
            if fl_ready:
                candidates.append("freellmapi")
        return candidates

    def generate(
        self,
        prompt: str,
        system_prompt: Optional[str] = None,
        temperature: float = 0.3,
        max_tokens: Optional[int] = None,
        provider: Optional[str] = None,
        model: Optional[str] = None,
        timeout_seconds: Optional[float] = None,
    ) -> str:
        """Query LLM using configurable provider selection and graceful budget-clamped fallback."""
        self.last_fallback_reason = None
        self.last_model_used = None
        self.used_fallback = False

        effective_provider = self._effective_provider(provider)
        order = self._build_provider_order(effective_provider)
        labels = {
            "nvidia": "NVIDIA NIM",
            "freellmapi": "FreeLLMAPI",
            "gemini": "Google Gemini",
            "ollama": "Local Ollama",
        }
        prior_failures: List[str] = []
        last_exc: Optional[Exception] = None
        call_deadline = (time.monotonic() + max(1.0, float(timeout_seconds))) if timeout_seconds is not None else None

        for idx, prov_key in enumerate(order):
            label = labels[prov_key]
            # Honor optional caller model override ONLY on the requested/primary provider attempt
            call_model = model if idx == 0 else None
            per_prov_to: Optional[float] = None
            if call_deadline is not None:
                rem = call_deadline - time.monotonic()
                if rem < 1.0:
                    if not prior_failures:
                        raise TimeoutError("Skipped LLM call: remaining discovery budget too low.")
                    break
                remaining_provs = max(1, len(order) - idx)
                if remaining_provs > 1:
                    per_prov_to = min(rem, max(1.5, min(5.0, rem / min(2.0, float(remaining_provs)))))
                else:
                    per_prov_to = rem
            try:
                if prov_key == "nvidia":
                    out = self._generate_nvidia(
                        prompt,
                        system_prompt=system_prompt,
                        temperature=temperature,
                        max_tokens=max_tokens or 2048,
                        model_override=call_model,
                        timeout_override=per_prov_to,
                    )
                elif prov_key == "freellmapi":
                    out = self._generate_freellmapi(
                        prompt,
                        system_prompt=system_prompt,
                        temperature=temperature,
                        max_tokens=max_tokens or 2048,
                        model_override=call_model,
                        timeout_override=per_prov_to,
                    )
                elif prov_key == "gemini":
                    out = self._generate_gemini(
                        prompt,
                        system_prompt=system_prompt,
                        temperature=temperature,
                        max_tokens=max_tokens or 2048,
                        timeout_override=per_prov_to,
                    )
                    self.last_model_used = self.gemini_model
                else:
                    out = self._generate_ollama(
                        prompt,
                        system_prompt=system_prompt,
                        temperature=temperature,
                        max_tokens=max_tokens,
                        model_override=call_model,
                        timeout_override=per_prov_to,
                    )

                self.last_provider_used = label
                if prior_failures:
                    self.used_fallback = True
                    self.last_fallback_reason = prior_failures[0]
                return out
            except Exception as e:
                last_exc = e
                safe_err = _redact_secrets(e)
                reason = f"{label} fallback: {safe_err}"
                prior_failures.append(reason)
                # Preserve earlier primary failure details instead of overwriting with trailing fallback outage
                self.last_fallback_reason = (
                    " | ".join(prior_failures[:3]) if len(prior_failures) > 1 else reason
                )
                if idx < len(order) - 1:
                    logger.warning("%s call failed, falling back to next provider: %s", label, safe_err)

        if last_exc is not None:
            raise last_exc
        raise TimeoutError("All configured LLM providers are currently in cooldown or unavailable.")

    def generate_json(
        self,
        prompt: str,
        system_prompt: Optional[str] = None,
        fallback_dict: Optional[Dict[str, Any]] = None,
        max_tokens: Optional[int] = None,
        provider: Optional[str] = None,
        model: Optional[str] = None,
        timeout_seconds: Optional[float] = None,
    ) -> Dict[str, Any]:
        """
        Request JSON output from the model and robustly parse it.
        Includes markdown code block stripping and regex extraction.
        """
        system_instruction = (
            (system_prompt or "") +
            "\n\nCRITICAL: You must return ONLY a valid JSON object matching the requested schema. "
            "Do not include explanation, thinking text, or commentary outside the JSON."
        ).strip()

        try:
            gen_kwargs: Dict[str, Any] = {
                "system_prompt": system_instruction,
                "temperature": 0.1,
                "max_tokens": max_tokens,
            }
            if provider is not None:
                gen_kwargs["provider"] = provider
            if model is not None:
                gen_kwargs["model"] = model
            if timeout_seconds is not None:
                gen_kwargs["timeout_seconds"] = timeout_seconds
            raw_response = self.generate(prompt, **gen_kwargs)
            return self._clean_and_parse_json(raw_response)
        except Exception as e:
            if fallback_dict is not None:
                self.used_fallback = True
                if not self.last_fallback_reason:
                    self.last_fallback_reason = f"LLM JSON unavailable ({_redact_secrets(e)[:140]}); used deterministic fallback."
                if not self.last_provider_used or self.last_provider_used in ("Local Ollama", "FreeLLMAPI", "NVIDIA NIM", "Google Gemini"):
                    self.last_provider_used = "Deterministic Fallback"
                return fallback_dict
            raise e

    def _clean_and_parse_json(self, text: str) -> Dict[str, Any]:
        """Extract and parse JSON from raw text."""
        cleaned = re.sub(r"<think>[\s\S]*?</think>", "", (text or ""), flags=re.IGNORECASE).strip()
        # Try direct parse
        try:
            return json.loads(cleaned)
        except json.JSONDecodeError:
            pass
        text = cleaned

        # Strip markdown fences ```json ... ```
        fence_match = re.search(r"```(?:json)?\s*([\s\S]*?)\s*```", text)
        if fence_match:
            try:
                return json.loads(fence_match.group(1).strip())
            except json.JSONDecodeError:
                pass

        # Try to find the first { and last }
        brace_match = re.search(r"(\{[\s\S]*\})", text)
        if brace_match:
            try:
                return json.loads(brace_match.group(1).strip())
            except json.JSONDecodeError:
                pass

        # Try to find the first [ and last ] if text is a list
        bracket_match = re.search(r"(\[[\s\S]*\])", text)
        if bracket_match:
            try:
                parsed_list = json.loads(bracket_match.group(1).strip())
                if isinstance(parsed_list, list):
                    return {"items": parsed_list}
            except json.JSONDecodeError:
                pass

        raise ValueError(f"Failed to parse valid JSON from LLM output: {text[:250]}...")
