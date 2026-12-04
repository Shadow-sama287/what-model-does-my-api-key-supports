import asyncio
import time
from typing import Dict, List, Optional, Tuple, Any
from dataclasses import dataclass
from urllib.parse import quote
import httpx

@dataclass
class ModelCheckResult:
    model_name: str
    status: str  # "Active", "Quota Exhausted", "Restricted (Free Tier)", "Unsupported/Inactive", "Error"
    status_code: Optional[int]
    error_message: str = ""
    latency_ms: float = 0.0

# Curated lists of popular/current models for fallback testing
PROVIDER_MODELS = {
    "Gemini": [
        "gemini-4-carbon",
        "gemini-4-neon",
        "gemini-4-hydrogen",
        "gemini-4-argon",
        "gemini-3.8-flash",
        "gemini-3.6-flash",
        "gemini-3.5-flash",
        "gemini-3.5-flash-lite",
        "gemini-3.1-pro-preview",
        "gemini-3.1-flash-lite",
        "gemini-3-flash-preview",
        "gemini-omni-1.2-flash",
        "gemini-omni-1.1-flash",
        "gemma-4-31b-it",
        "gemma-4-26b-a4b-it",
        "gemini-pro-latest",
        "gemini-flash-latest",
        "gemini-flash-lite-latest",
        "gemini-2.5-flash-lite",
        "gemini-robotics-er-2-preview",
    ],
    "OpenAI": [
        "gpt-4o-mini",
        "gpt-4o",
        "o1-mini",
        "o1",
        "o3-mini",
        "gpt-4-turbo",
        "gpt-3.5-turbo"
    ],
    "Anthropic": [
        "claude-3-5-sonnet-latest",
        "claude-3-5-haiku-latest",
        "claude-3-opus-latest",
        "claude-3-haiku-20240307"
    ],
    "OpenRouter": [
        "google/gemma-4-31b-it:free",
        "google/gemma-4-26b-a4b-it:free",
        "meta-llama/llama-3.3-70b-instruct:free",
        "meta-llama/llama-3.2-3b-instruct:free",
        "qwen/qwen3-coder:free",
        "qwen/qwen3-next-80b-a3b-instruct:free",
        "openai/gpt-oss-120b:free",
        "openai/gpt-oss-20b:free",
        "nousresearch/hermes-3-llama-3.1-405b:free",
        "nvidia/nemotron-3-super-120b-a12b:free",
        "nvidia/nemotron-3-ultra-550b-a55b:free",
        "nvidia/nemotron-3-nano-omni-30b-a3b-reasoning:free",
        "nvidia/nemotron-3-nano-30b-a3b:free",
        "nvidia/nemotron-3.5-content-safety:free",
        "nvidia/nemotron-nano-12b-v2-vl:free",
        "nvidia/nemotron-nano-9b-v2:free",
        "poolside/laguna-xs-2.1:free",
        "poolside/laguna-xs.2:free",
        "poolside/laguna-m.1:free",
        "cohere/north-mini-code:free",
        "liquid/lfm-2.5-1.2b-thinking:free",
        "liquid/lfm-2.5-1.2b-instruct:free",
        "cognitivecomputations/dolphin-mistral-24b-venice-edition:free",
        "openrouter/free",
        "google/gemini-4-carbon",
        "google/gemini-4-neon",
        "google/gemini-4-hydrogen",
        "google/gemini-4-argon",
        "google/gemini-3.1-flash-lite",
        "google/gemini-3-flash-preview",
        "google/gemini-3-pro-preview",
        "google/gemini-2.5-flash",
        "openai/gpt-4o-mini",
        "anthropic/claude-3.5-haiku",
        "deepseek/deepseek-chat",
        "deepseek/deepseek-r1"
    ],
    "Groq": [
        "llama-3.3-70b-versatile",
        "llama-3.1-8b-instant",
        "mixtral-8x7b-32768",
        "gemma2-9b-it",
        "deepseek-r1-distill-llama-70b"
    ],
    "DeepSeek": [
        "deepseek-chat",
        "deepseek-reasoner"
    ]
}

def detect_provider(api_key: str) -> Tuple[str, str]:
    """
    Detect the provider based on key structure.
    Returns (provider_name, status_message).
    If unknown, returns ("Unknown", "No matching pattern").
    """
    key = api_key.strip()
    if not key:
        return "Unknown", "Empty API Key"

    if key.startswith("mock-"):
        # For mock testing
        for provider in PROVIDER_MODELS.keys():
            if provider.lower() in key.lower():
                return provider, f"Mock {provider} Key Detected"
        return "Gemini", "Mock Gemini Key Detected (Fallback)"

    if key.startswith("AIzaSy"):
        return "Gemini", "Google Gemini Key (Legacy Format)"
    if key.startswith("AQ."):
        return "Gemini", "Google Gemini Key (New Format)"
    
    if key.startswith("sk-ant-"):
        return "Anthropic", "Anthropic Claude Key"
    
    if key.startswith("gsk_"):
        return "Groq", "Groq Key"
        
    if key.startswith("sk-or-"):
        return "OpenRouter", "OpenRouter Key"

    if key.startswith("tvly-"):
        return "Unsupported", "Tavily Web Search Key (Not an LLM Key)"

    if key.startswith("sk-proj-"):
        return "OpenAI", "OpenAI Project Key"
    
    # Check sk- keys based on length
    if key.startswith("sk-"):
        if len(key) == 35:  # sk- + 32 characters
            return "DeepSeek", "DeepSeek Key (Length 35)"
        if len(key) == 51:  # sk- + 48 characters
            return "OpenAI", "OpenAI User Key (Legacy Length)"
        return "OpenAI-Compatible", "Generic OpenAI-Compatible Key"

    return "Unknown", "Unrecognized pattern. Please select the provider manually."

class APIKeyChecker:
    def __init__(self, provider: str, api_key: str, is_mock: bool = False):
        self.provider = provider
        self.api_key = api_key.strip()
        self.is_mock = is_mock or self.api_key.startswith("mock-")
        self.models_to_test = PROVIDER_MODELS.get(provider, [])
        if provider == "OpenAI-Compatible":
            # Default to OpenAI models if generic
            self.models_to_test = PROVIDER_MODELS["OpenAI"]

    def _redact_secret(self, text: str) -> str:
        """Remove the raw API key from any diagnostic or exception text."""
        if not text or not self.api_key:
            return text
        return text.replace(self.api_key, "[REDACTED]")

    def _extract_error(self, resp: httpx.Response) -> Tuple[Dict[str, Any], str]:
        """Safely parse provider error JSON and redact any echoed secret key."""
        error_data: Dict[str, Any] = {}
        try:
            parsed = resp.json()
            if isinstance(parsed, dict) and isinstance(parsed.get("error"), dict):
                error_data = parsed["error"]
        except Exception:
            pass
        raw_msg = error_data.get("message") or resp.text
        return error_data, self._redact_secret(str(raw_msg))

    async def get_available_models(self) -> List[str]:
        """
        Query the provider API to fetch the list of models registered for the key.
        Returns a list of model names. Falls back to curated list on error/no support.
        """
        if self.is_mock:
            return self.models_to_test

        models = list(self.models_to_test)
        
        async with httpx.AsyncClient(timeout=10.0) as client:
            try:
                if self.provider == "Gemini":
                    # Google Gemini models.list endpoint (paginated; max pageSize=1000)
                    fetched = []
                    page_token = None
                    headers = {"x-goog-api-key": self.api_key}
                    for _ in range(5):
                        params: Dict[str, Any] = {"pageSize": 1000}
                        if page_token:
                            params["pageToken"] = page_token
                        resp = await client.get(
                            "https://generativelanguage.googleapis.com/v1beta/models",
                            params=params,
                            headers=headers,
                        )
                        if resp.status_code != 200:
                            break
                        data = resp.json()
                        fetched.extend(
                            m["name"].split("/")[-1]
                            for m in data.get("models", [])
                            if "generateContent" in m.get("supportedGenerationMethods", [])
                        )
                        page_token = data.get("nextPageToken")
                        if not page_token:
                            break

                    if fetched:
                        # Keep curated flagship models in priority order first, then any additional live models
                        fetched_set = set(fetched)
                        curated_present = [m for m in models if m in fetched_set]
                        return list(dict.fromkeys(curated_present + fetched + models))
                elif self.provider in ["OpenAI", "OpenAI-Compatible"]:
                    url = "https://api.openai.com/v1/models"
                    resp = await client.get(url, headers={"Authorization": f"Bearer {self.api_key}"})
                    if resp.status_code == 200:
                        data = resp.json()
                        fetched = [m["id"] for m in data.get("data", []) if m.get("id")]
                        excluded_terms = ("audio", "realtime", "transcribe", "tts", "diarize", "search", "image", "instruct")
                        chat_fetched = [
                            m for m in fetched
                            if (
                                m.startswith(("gpt-", "chatgpt-"))
                                or m in ("o1", "o3")
                                or m.startswith(("o1-", "o3-", "o4-"))
                            )
                            and not any(ex in m for ex in excluded_terms)
                        ]
                        if chat_fetched:
                            ordered = sorted(
                                dict.fromkeys(chat_fetched),
                                key=lambda x: ("gpt-4" in x or "gpt-5" in x or x.startswith(("o1", "o3", "o4"))),
                                reverse=True,
                            )
                            return ordered
                elif self.provider == "Groq":
                    url = "https://api.groq.com/openai/v1/models"
                    resp = await client.get(url, headers={"Authorization": f"Bearer {self.api_key}"})
                    if resp.status_code == 200:
                        data = resp.json()
                        fetched = list(dict.fromkeys(m["id"] for m in data.get("data", []) if m.get("id")))
                        if fetched:
                            return fetched
                elif self.provider == "DeepSeek":
                    url = "https://api.deepseek.com/models"
                    resp = await client.get(url, headers={"Authorization": f"Bearer {self.api_key}"})
                    if resp.status_code == 200:
                        data = resp.json()
                        fetched = list(dict.fromkeys(m["id"] for m in data.get("data", []) if m.get("id")))
                        if fetched:
                            return fetched
                elif self.provider == "OpenRouter":
                    url = "https://openrouter.ai/api/v1/models"
                    resp = await client.get(url, headers={"Authorization": f"Bearer {self.api_key}"})
                    if resp.status_code == 200:
                        data = resp.json()
                        fetched = data.get("data", [])
                        free_ids = []
                        popular_ids = []
                        target_popular = [
                            "google/gemini-4-carbon", "google/gemini-4-neon",
                            "google/gemini-4-hydrogen", "google/gemini-4-argon",
                            "google/gemini-3.1-flash-lite", "google/gemini-3-flash-preview",
                            "google/gemini-3-pro-preview", "google/gemini-2.5-flash",
                            "openai/gpt-4o-mini", "openai/gpt-4o",
                            "anthropic/claude-3.5-haiku", "anthropic/claude-3.5-sonnet",
                            "deepseek/deepseek-chat", "deepseek/deepseek-r1",
                            "meta-llama/llama-3.3-70b-instruct"
                        ]
                        for m in fetched:
                            m_id = m.get("id", "")
                            if not m_id:
                                continue
                            pricing = m.get("pricing") or {}
                            try:
                                p_cost = float(pricing.get("prompt", "0") or 0)
                                c_cost = float(pricing.get("completion", "0") or 0)
                            except (TypeError, ValueError):
                                p_cost, c_cost = 1.0, 1.0
                            if m_id.endswith(":free") or (p_cost == 0 and c_cost == 0):
                                free_ids.append(m_id)
                            elif m_id in target_popular:
                                popular_ids.append(m_id)
                        combined = list(dict.fromkeys(free_ids + popular_ids + models))
                        if combined:
                            return combined
            except Exception:
                pass # Fall back to default curated models list

        return models

    async def check_single_model(self, model: str, client: httpx.AsyncClient) -> ModelCheckResult:
        """
        Asynchronously checks support for a single model.
        """
        if self.is_mock:
            return await self._check_mock_model(model)

        start_time = time.time()
        try:
            if self.provider == "Gemini":
                # Pass API key in x-goog-api-key header instead of URL query string to prevent log/error leaks
                encoded_model = quote(model, safe="")
                url = f"https://generativelanguage.googleapis.com/v1beta/models/{encoded_model}:generateContent"
                payload = {
                    "contents": [{"parts": [{"text": "say ."}]}],
                    # Thinking-capable Gemini models share maxOutputTokens across thought and output tokens
                    "generationConfig": {"maxOutputTokens": 16}
                }
                headers = {
                    "Content-Type": "application/json",
                    "x-goog-api-key": self.api_key,
                }
                resp = await client.post(url, json=payload, headers=headers)
                latency = (time.time() - start_time) * 1000.0
                return self._parse_gemini_response(model, resp, latency)

            elif self.provider in ["OpenAI", "OpenAI-Compatible"]:
                url = "https://api.openai.com/v1/chat/completions"
                payload = {
                    "model": model,
                    "messages": [{"role": "user", "content": "."}],
                    "max_tokens": 1
                }
                headers = {
                    "Authorization": f"Bearer {self.api_key}",
                    "Content-Type": "application/json"
                }
                resp = await client.post(url, json=payload, headers=headers)
                latency = (time.time() - start_time) * 1000.0
                return self._parse_openai_response(model, resp, latency)

            elif self.provider == "Anthropic":
                url = "https://api.anthropic.com/v1/messages"
                payload = {
                    "model": model,
                    "messages": [{"role": "user", "content": "."}],
                    "max_tokens": 1
                }
                headers = {
                    "x-api-key": self.api_key,
                    "anthropic-version": "2023-06-01",
                    "content-type": "application/json"
                }
                resp = await client.post(url, json=payload, headers=headers)
                latency = (time.time() - start_time) * 1000.0
                return self._parse_anthropic_response(model, resp, latency)

            elif self.provider == "OpenRouter":
                # First check is auth/key. If we have done it, we run chat completions.
                url = "https://openrouter.ai/api/v1/chat/completions"
                payload = {
                    "model": model,
                    "messages": [{"role": "user", "content": "."}],
                    "max_tokens": 1
                }
                headers = {
                    "Authorization": f"Bearer {self.api_key}",
                    "Content-Type": "application/json"
                }
                resp = await client.post(url, json=payload, headers=headers)
                latency = (time.time() - start_time) * 1000.0
                return self._parse_openrouter_response(model, resp, latency)

            elif self.provider == "Groq":
                url = "https://api.groq.com/openai/v1/chat/completions"
                payload = {
                    "model": model,
                    "messages": [{"role": "user", "content": "."}],
                    "max_tokens": 1
                }
                headers = {
                    "Authorization": f"Bearer {self.api_key}",
                    "Content-Type": "application/json"
                }
                resp = await client.post(url, json=payload, headers=headers)
                latency = (time.time() - start_time) * 1000.0
                return self._parse_openai_response(model, resp, latency)

            elif self.provider == "DeepSeek":
                url = "https://api.deepseek.com/chat/completions"
                payload = {
                    "model": model,
                    "messages": [{"role": "user", "content": "."}],
                    "max_tokens": 1
                }
                headers = {
                    "Authorization": f"Bearer {self.api_key}",
                    "Content-Type": "application/json"
                }
                resp = await client.post(url, json=payload, headers=headers)
                latency = (time.time() - start_time) * 1000.0
                return self._parse_openai_response(model, resp, latency)

        except httpx.RequestError as exc:
            latency = (time.time() - start_time) * 1000.0
            return ModelCheckResult(
                model_name=model,
                status="Error",
                status_code=None,
                error_message=self._redact_secret(f"Network Connection Failed: {str(exc)}"),
                latency_ms=latency
            )

        return ModelCheckResult(model, "Unsupported/Inactive", 400, "Unknown state")

    async def check_key_validity_early(self) -> Tuple[bool, str]:
        """
        Quick check of key validity by doing a metadata query or a fast test check.
        Returns (is_valid, message).
        """
        if self.is_mock:
            if "invalid" in self.api_key.lower():
                return False, "API Key is invalid (Mock Mode)"
            return True, "Mock Key is valid"

        async with httpx.AsyncClient(timeout=10.0) as client:
            try:
                if self.provider == "Gemini":
                    # Fetch models list via header auth as a lightweight validation check
                    resp = await client.get(
                        "https://generativelanguage.googleapis.com/v1beta/models",
                        params={"pageSize": 1},
                        headers={"x-goog-api-key": self.api_key},
                    )
                    if resp.status_code == 200:
                        return True, "API Key is valid."
                    elif resp.status_code in [400, 401, 403]:
                        error_data, err_msg = self._extract_error(resp)
                        err_status = str(error_data.get("status", ""))
                        if (
                            resp.status_code == 401
                            or "API key not valid" in err_msg
                            or "API_KEY_INVALID" in err_msg
                            or "INVALID_ARGUMENT" in err_status
                            or "invalid" in err_msg.lower()
                        ):
                            return False, f"Invalid API Key: {err_msg}"
                        return True, f"Key validated but list failed (Code {resp.status_code}). Proceeding to test individual models."

                elif self.provider in ["OpenAI", "OpenAI-Compatible", "DeepSeek", "Groq"]:
                    url = "https://api.openai.com/v1/models"
                    if self.provider == "DeepSeek":
                        url = "https://api.deepseek.com/models"
                    elif self.provider == "Groq":
                        url = "https://api.groq.com/openai/v1/models"
                        
                    resp = await client.get(url, headers={"Authorization": f"Bearer {self.api_key}"})
                    if resp.status_code == 200:
                        return True, "API Key is valid."
                    elif resp.status_code == 401:
                        return False, "Invalid API Key (Unauthorized)."
                    elif resp.status_code == 429:
                        return True, "Key is valid but rate-limited/exhausted. Proceeding to double-check models."

                elif self.provider == "Anthropic":
                    # Anthropic doesn't have a simple list models API, test the most basic model
                    model = "claude-3-5-haiku-latest"
                    res = await self.check_single_model(model, client)
                    if res.status_code == 401 or (
                        res.status == "Error"
                        and any(tok in res.error_message.lower() for tok in ("authentication", "invalid", "x-api-key"))
                    ):
                        return False, "Invalid API Key (Authentication Error)."
                    return True, "Proceeding to test models..."

                elif self.provider == "OpenRouter":
                    # OpenRouter key status endpoint
                    url = "https://openrouter.ai/api/v1/auth/key"
                    resp = await client.get(url, headers={"Authorization": f"Bearer {self.api_key}"})
                    if resp.status_code == 200:
                        data = resp.json()
                        limit = data.get("data", {}).get("limit", "No Limit")
                        usage = data.get("data", {}).get("usage", 0)
                        return True, f"Valid OpenRouter Key. Limit: {limit}, Usage: {usage}"
                    elif resp.status_code == 401:
                        return False, "Invalid OpenRouter API Key."

            except Exception as e:
                return True, self._redact_secret(f"Pre-validation skipped due to error: {str(e)}. Testing models...")

        return True, "Proceeding with model checks..."

    # --- Response Parsers ---
    def _parse_gemini_response(self, model: str, resp: httpx.Response, latency: float) -> ModelCheckResult:
        if resp.status_code == 200:
            return ModelCheckResult(model, "Active", 200, "Successfully responded", latency)

        error_data, msg = self._extract_error(resp)
        status = error_data.get("status", "")

        # Categorize
        if resp.status_code == 429 or status == "RESOURCE_EXHAUSTED" or "quota" in msg.lower():
            return ModelCheckResult(model, "Quota Exhausted", resp.status_code, "Rate limit reached or quota exhausted", latency)
        
        if resp.status_code == 403:
            # Check for location/billing/permission
            if "billing" in msg.lower() or "pay-as-you-go" in msg.lower():
                return ModelCheckResult(model, "Restricted (Free Tier)", resp.status_code, "Requires Billing Enabled (Paid Tier model)", latency)
            if "location" in msg.lower() or "not supported" in msg.lower():
                return ModelCheckResult(model, "Restricted (Free Tier)", resp.status_code, "Region not supported for this model", latency)
            return ModelCheckResult(model, "Restricted (Free Tier)", resp.status_code, f"Permission Denied: {msg}", latency)

        if resp.status_code == 404 or "not found" in msg.lower() or "method not found" in msg.lower():
            return ModelCheckResult(model, "Unsupported/Inactive", resp.status_code, "Model not found or deprecated for this key", latency)

        return ModelCheckResult(model, "Error", resp.status_code, msg, latency)

    def _parse_openai_response(self, model: str, resp: httpx.Response, latency: float) -> ModelCheckResult:
        if resp.status_code == 200:
            return ModelCheckResult(model, "Active", 200, "Successfully responded", latency)

        error_data, msg = self._extract_error(resp)
        code = str(error_data.get("code", ""))

        if resp.status_code == 429 or code == "insufficient_quota" or "quota" in msg.lower():
            return ModelCheckResult(model, "Quota Exhausted", resp.status_code, "Insufficient credits / quota exhausted", latency)
        
        if resp.status_code == 404 or "model_not_found" in code or "does not exist" in msg:
            return ModelCheckResult(model, "Unsupported/Inactive", resp.status_code, "Model not supported or access restricted", latency)

        if resp.status_code == 403:
            return ModelCheckResult(model, "Restricted (Free Tier)", resp.status_code, f"Restricted: {msg}", latency)

        return ModelCheckResult(model, "Error", resp.status_code, msg, latency)

    def _parse_anthropic_response(self, model: str, resp: httpx.Response, latency: float) -> ModelCheckResult:
        if resp.status_code in [200, 201]:
            return ModelCheckResult(model, "Active", resp.status_code, "Successfully responded", latency)

        error_data, msg = self._extract_error(resp)
        err_type = error_data.get("type", "")

        if resp.status_code == 429 or err_type == "rate_limit_error" or "quota" in msg.lower() or "credit" in msg.lower():
            return ModelCheckResult(model, "Quota Exhausted", resp.status_code, "Rate limit exceeded or balance empty", latency)

        if resp.status_code == 403 or err_type == "permission_error":
            return ModelCheckResult(model, "Restricted (Free Tier)", resp.status_code, "Requires upgraded tier or billing", latency)

        if resp.status_code == 404 or err_type == "not_found_error" or (resp.status_code == 400 and "not found" in msg.lower()):
            return ModelCheckResult(model, "Unsupported/Inactive", resp.status_code, "Model not found or unsupported", latency)

        return ModelCheckResult(model, "Error", resp.status_code, msg, latency)

    def _parse_openrouter_response(self, model: str, resp: httpx.Response, latency: float) -> ModelCheckResult:
        if resp.status_code == 200:
            # OpenRouter can return error payload inside 200 OK
            try:
                data = resp.json()
                if "error" in data:
                    err = data["error"]
                    msg = self._redact_secret(str(err.get("message", "")))
                    code = err.get("code", 0)
                    if code == 429 or "credit" in msg.lower() or "balance" in msg.lower():
                        return ModelCheckResult(model, "Quota Exhausted", code, f"OpenRouter: {msg}", latency)
                    if code == 403:
                        return ModelCheckResult(model, "Restricted (Free Tier)", code, f"Restricted: {msg}", latency)
                    return ModelCheckResult(model, "Error", code, msg, latency)
            except Exception:
                pass
            return ModelCheckResult(model, "Active", 200, "Successfully responded", latency)

        _, msg = self._extract_error(resp)

        if resp.status_code == 429 or "quota" in msg.lower() or "credit" in msg.lower() or "balance" in msg.lower():
            return ModelCheckResult(model, "Quota Exhausted", resp.status_code, "OpenRouter credit exhausted", latency)

        if resp.status_code == 403:
            return ModelCheckResult(model, "Restricted (Free Tier)", resp.status_code, f"Restricted: {msg}", latency)

        return ModelCheckResult(model, "Error", resp.status_code, msg, latency)

    # --- Mock Mode Tester ---
    async def _check_mock_model(self, model: str) -> ModelCheckResult:
        """
        Simulate check for models using fake delays and status codes.
        """
        await asyncio.sleep(0.3 + (time.time() % 0.4))  # simulated delay 300-700ms
        latency = (0.3 + (time.time() % 0.4)) * 1000.0

        key_lower = self.api_key.lower()

        # Mock Quota Exhausted Scenario
        if "quota" in key_lower:
            return ModelCheckResult(
                model_name=model,
                status="Quota Exhausted",
                status_code=429,
                error_message="RESOURCE_EXHAUSTED: Quota exceeded for model",
                latency_ms=latency
            )

        # Mock Restricted/Free Key Scenario
        if "free" in key_lower:
            if "1.0-pro" in model or "2.0-pro-exp" in model:
                return ModelCheckResult(
                    model_name=model,
                    status="Unsupported/Inactive",
                    status_code=404,
                    error_message="Model deprecated or no access.",
                    latency_ms=latency
                )
            elif (
                "pro" in model
                or "opus" in model
                or model == "gpt-4o"
                or "claude-3-5-sonnet" in model
                or any(tier in model for tier in ("carbon", "neon", "argon", "robotics"))
            ):
                return ModelCheckResult(
                    model_name=model,
                    status="Restricted (Free Tier)",
                    status_code=403,
                    error_message="PERMISSION_DENIED: Billing has not been enabled on this project.",
                    latency_ms=latency
                )
            else:
                return ModelCheckResult(
                    model_name=model,
                    status="Active",
                    status_code=200,
                    error_message="Successfully responded",
                    latency_ms=latency
                )

        # General Mock Success
        return ModelCheckResult(
            model_name=model,
            status="Active",
            status_code=200,
            error_message="Successfully responded",
            latency_ms=latency
        )
