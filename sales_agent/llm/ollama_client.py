import requests
import json
import re
import os
from typing import Dict, Any, List, Optional
from sales_agent.config import config

class OllamaClient:
    def __init__(
        self,
        base_url: Optional[str] = None,
        model: Optional[str] = None,
        gemini_api_key: Optional[str] = None,
        nvidia_api_key: Optional[str] = None
    ):
        self.base_url = (base_url or config.ollama_base_url).rstrip("/")
        self.model = model or config.ollama_model
        self.gemini_api_key = gemini_api_key or os.getenv("GEMINI_API_KEY", "")
        self.gemini_model = os.getenv("GEMINI_MODEL", "gemini-2.0-flash")
        self.nvidia_api_key = nvidia_api_key or os.getenv("NVIDIA_API_KEY", "")
        self.nvidia_model = os.getenv("NVIDIA_MODEL", "meta/llama-3.3-70b-instruct")
        self._resolved_model: Optional[str] = None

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

    def is_connected(self) -> bool:
        """Check if NVIDIA NIM, Gemini API, or local Ollama server is reachable."""
        if self.nvidia_api_key or self.gemini_api_key:
            return True
        try:
            res = requests.get(f"{self.base_url}/api/tags", timeout=3)
            return res.status_code == 200
        except Exception:
            return False

    def list_available_models(self) -> List[str]:
        """Fetch list of installed models from local Ollama instance."""
        try:
            res = requests.get(f"{self.base_url}/api/tags", timeout=3)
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
        gemini_model: Optional[str] = None
    ):
        """Dynamically update API credentials without restarting the server."""
        if nvidia_api_key is not None:
            self.nvidia_api_key = nvidia_api_key.strip()
        if gemini_api_key is not None:
            self.gemini_api_key = gemini_api_key.strip()
        if nvidia_model:
            self.nvidia_model = nvidia_model.strip()
        if gemini_model:
            self.gemini_model = gemini_model.strip()

    def get_provider_info(self) -> Dict[str, Any]:
        """Return active LLM provider & model metadata for UI status badge."""
        if self.nvidia_api_key:
            return {"provider": "NVIDIA NIM", "model": self.nvidia_model, "connected": True}
        if self.gemini_api_key:
            return {"provider": "Google Gemini", "model": self.gemini_model, "connected": True}
        available = self.list_available_models()
        return {
            "provider": "Local Ollama",
            "model": self._resolve_model() if available else self.model,
            "connected": bool(available)
        }

    def _generate_gemini(
        self,
        prompt: str,
        system_prompt: Optional[str] = None,
        temperature: float = 0.3,
        max_tokens: int = 2048
    ) -> str:
        """Generate text using Google Gemini REST API."""
        url = f"https://generativelanguage.googleapis.com/v1beta/models/{self.gemini_model}:generateContent?key={self.gemini_api_key}"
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
        res = requests.post(url, json=payload, timeout=45)
        if res.status_code == 200:
            data = res.json()
            candidates = data.get("candidates", [])
            if candidates:
                parts = candidates[0].get("content", {}).get("parts", [])
                if parts:
                    return parts[0].get("text", "").strip()
        raise RuntimeError(f"Gemini API returned HTTP {res.status_code}: {res.text}")

    def _generate_nvidia(
        self,
        prompt: str,
        system_prompt: Optional[str] = None,
        temperature: float = 0.3,
        max_tokens: int = 2048
    ) -> str:
        """Generate text using NVIDIA NIM OpenAI-compatible API."""
        url = "https://integrate.api.nvidia.com/v1/chat/completions"
        messages = []
        if system_prompt:
            messages.append({"role": "system", "content": system_prompt})
        messages.append({"role": "user", "content": prompt})

        headers = {
            "Authorization": f"Bearer {self.nvidia_api_key}",
            "Content-Type": "application/json"
        }
        payload = {
            "model": self.nvidia_model,
            "messages": messages,
            "temperature": temperature,
            "max_tokens": max_tokens
        }
        res = requests.post(url, headers=headers, json=payload, timeout=45)
        if res.status_code == 200:
            data = res.json()
            choices = data.get("choices", [])
            if choices:
                return choices[0].get("message", {}).get("content", "").strip()
        raise RuntimeError(f"NVIDIA NIM API returned HTTP {res.status_code}: {res.text}")

    def generate(
        self,
        prompt: str,
        system_prompt: Optional[str] = None,
        temperature: float = 0.3,
        max_tokens: Optional[int] = None
    ) -> str:
        """Query LLM (NVIDIA NIM if key provided, else Gemini if key provided, else local Ollama)."""
        if self.nvidia_api_key:
            try:
                return self._generate_nvidia(
                    prompt, system_prompt=system_prompt, temperature=temperature, max_tokens=max_tokens or 2048
                )
            except Exception:
                pass

        if self.gemini_api_key:
            try:
                return self._generate_gemini(
                    prompt, system_prompt=system_prompt, temperature=temperature, max_tokens=max_tokens or 2048
                )
            except Exception:
                pass

        resolved_model = self._resolve_model()
        endpoint = f"{self.base_url}/api/generate"
        options: Dict[str, Any] = {"temperature": temperature}
        if max_tokens:
            options["num_predict"] = max_tokens

        payload = {
            "model": resolved_model,
            "prompt": prompt,
            "stream": False,
            "options": options
        }
        if system_prompt:
            payload["system"] = system_prompt

        try:
            response = requests.post(endpoint, json=payload, timeout=45)
            if response.status_code == 200:
                data = response.json()
                return data.get("response", "").strip()
            else:
                raise RuntimeError(f"Ollama returned HTTP {response.status_code}: {response.text}")
        except requests.exceptions.ConnectionError:
            raise ConnectionError(
                f"Could not connect to Ollama at {self.base_url}. Ensure Ollama is running (`ollama serve`) or add an NVIDIA/Gemini API key."
            )

    def generate_json(
        self,
        prompt: str,
        system_prompt: Optional[str] = None,
        fallback_dict: Optional[Dict[str, Any]] = None,
        max_tokens: Optional[int] = None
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
            raw_response = self.generate(
                prompt, system_prompt=system_instruction, temperature=0.1, max_tokens=max_tokens
            )
            return self._clean_and_parse_json(raw_response)
        except Exception as e:
            if fallback_dict is not None:
                return fallback_dict
            raise e

    def _clean_and_parse_json(self, text: str) -> Dict[str, Any]:
        """Extract and parse JSON from raw text."""
        # Try direct parse
        try:
            return json.loads(text.strip())
        except json.JSONDecodeError:
            pass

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
