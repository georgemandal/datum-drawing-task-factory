"""Talks to the model services. Gemini is the primary, supported provider.
xAI / OpenAI / Anthropic are wired but UNTESTED until someone holds a key for them.
Only the standard library is used, so nothing extra has to be installed.
"""
import base64
import json
import os
import re
import time
import urllib.error
import urllib.parse
import urllib.request

PLACEHOLDER = "PASTE_YOUR_API_KEY_HERE"
SLEEP = time.sleep  # replaced in tests so they do not really wait

PROVIDER_STATUS = {"gemini": "supported", "xai": "untested", "openai": "untested", "anthropic": "untested"}
PROVIDER_NAME = {"gemini": "Google Gemini", "xai": "xAI Grok", "openai": "OpenAI", "anthropic": "Anthropic Claude"}

# Approximate prices in USD per million tokens (input, output), taken from the Google AI Studio model list
# the user shared on 6 Dec 2026. Prices change - always check the provider's current price page.
PRICES = {
    "gemini-3.8-flash": (0.75, 3.75), "gemini-flash-latest": (0.75, 3.75), "gemini-3.6-flash": (0.75, 3.75),
    "gemini-3.5-flash-lite": (0.30, 2.50), "gemini-flash-lite-latest": (0.30, 2.50),
    "gemini-3.1-flash-lite": (0.25, 1.50), "gemini-3-flash-preview": (0.50, 3.00),
    "gemini-3.1-pro-preview": (2.00, 12.00), "gemini-pro-latest": (2.00, 12.00),
    "gemini-4-hydrogen": (1.50, 7.50), "gemini-4-neon": (3.00, 15.00),
    "gemini-4-carbon": (4.00, 20.00), "gemini-4-argon": (4.00, 20.00),
}

# Suggested models by tier: (regex, tier label). The first match in each tier wins.
SUGGESTIONS = {
    "gemini": [(r"^gemini-3\.5-flash-lite$", "cheap and fast"), (r"^gemini-3\.8-flash$", "balanced"),
               (r"^gemini-4-hydrogen$", "stronger"), (r"^gemini-3\.1-pro-preview$", "stronger")],
    "xai": [(r"grok.*mini|grok.*fast", "cheap and fast"), (r"^grok-4", "stronger")],
    "openai": [(r"mini", "cheap and fast"), (r"^gpt-5(\.\d)?$|^gpt-4o$", "stronger")],
    "anthropic": [(r"haiku", "cheap and fast"), (r"sonnet", "balanced"), (r"opus", "stronger")],
}

GEMINI_EXCLUDE = ("tts", "live", "image", "embedding", "transcribe", "robotics", "lyria", "genie", "omni",
                  "veo", "imagen", "aqa", "learnlm", "deep-research", "antigravity", "native-audio",
                  "computer-use", "gemma", "decision", "nano-banana")


class ModelError(Exception):
    """A problem in plain language. fatal=True means stop the whole run (bad key, model not allowed, daily limit)."""

    def __init__(self, message, fatal=False):
        super().__init__(message)
        self.fatal = fatal


def read_key(folder):
    env = os.environ.get("FACTORY_API_KEY", "").strip().strip('"').strip("'")
    if env:
        return env
    path = os.path.join(folder, "API_KEY.txt")
    if not os.path.exists(path):
        raise ModelError("API_KEY.txt was not found in the tool folder. Create a text file with exactly that name "
                         "and paste your key into it (the key only, on one line).", fatal=True)
    with open(path, encoding="utf-8-sig") as fh:
        lines = [ln.strip().strip('"').strip("'") for ln in fh if ln.strip() and not ln.strip().startswith("#")]
    if not lines or lines[0] == PLACEHOLDER:
        raise ModelError("API_KEY.txt does not contain a key yet. Open it in Notepad, replace the placeholder text "
                         "with your key, save the file and try again.", fatal=True)
    key = lines[0]
    if " " in key:
        raise ModelError("API_KEY.txt should contain only the key on a single line (no words or spaces).", fatal=True)
    return key


def detect_provider(key):
    k = key.strip()
    if k.startswith("sk-ant-"):
        return "anthropic"
    if k.startswith("AIza"):
        return "gemini"
    if k.startswith("xai-"):
        return "xai"
    if k.startswith("sk-"):
        return "openai"
    if k.startswith("AQ.") or len(k) >= 30:
        return "gemini"   # Google's newer keys start with "AQ."; an unknown long key is tried as Gemini first
    raise ModelError("The key is too short to be an API key. Check that the whole key was copied "
                     "(it starts with '" + k[:3] + "') and that nothing else is in the file.", fatal=True)


def estimate_cost(model, tokens_in, tokens_out):
    p = PRICES.get(model)
    if not p:
        return None
    return (tokens_in * p[0] + tokens_out * p[1]) / 1_000_000.0


# ------------------------------------------------------------------------------------------
def _http(method, url, headers, body=None, timeout=240):
    data = json.dumps(body).encode("utf-8") if body is not None else None
    hdrs = dict(headers)
    if body is not None:
        hdrs["Content-Type"] = "application/json"
    req = urllib.request.Request(url, data=data, headers=hdrs, method=method)
    host = urllib.parse.urlparse(url).hostname
    opener = urllib.request.build_opener(urllib.request.ProxyHandler({})) if host in ("127.0.0.1", "localhost") \
        else urllib.request.build_opener()
    try:
        with opener.open(req, timeout=timeout) as resp:
            return resp.status, json.loads(resp.read().decode("utf-8"))
    except urllib.error.HTTPError as exc:
        raw = exc.read().decode("utf-8", "replace")
        try:
            return exc.code, json.loads(raw)
        except Exception:
            return exc.code, {"error": {"message": raw[:300]}}
    except (urllib.error.URLError, TimeoutError, ConnectionError, OSError) as exc:
        return 0, {"error": {"message": f"network problem: {getattr(exc, 'reason', exc)}"}}


def _err_message(obj):
    try:
        e = obj.get("error", obj)
        return (e.get("message") if isinstance(e, dict) else str(e)) or str(obj)[:200]
    except Exception:
        return str(obj)[:200]


def _retry_delay(obj, default):
    text = json.dumps(obj)
    m = re.search(r'retryDelay"\s*:\s*"(\d+(?:\.\d+)?)s', text) or re.search(r"retry in (\d+(?:\.\d+)?)s", text, re.I)
    return min(float(m.group(1)) + 1, 90) if m else default


def request_with_retry(fn, what="request"):
    """Call fn() -> (status, obj). Retries rate limits and server hiccups; raises ModelError otherwise."""
    last = ""
    for attempt in range(6):
        status, obj = fn()
        if status == 200:
            return obj
        msg = _err_message(obj)
        last = msg
        low = msg.lower()
        if status == 429:
            if "perday" in low.replace(" ", "") or "per day" in low or "daily" in low:
                raise ModelError("The daily free limit for this model has been reached. Progress is saved: run again "
                                 "tomorrow, choose another model, or use a key with credits.", fatal=True)
            SLEEP(_retry_delay(obj, min(5 * 2 ** attempt, 60)))
            continue
        if status in (0, 500, 502, 503, 504):
            SLEEP(min(4 * 2 ** attempt, 40))
            continue
        if status in (400, 401, 403, 404):
            if "api key" in low or "api_key" in low or status == 401:
                raise ModelError("The service rejected the API key. Check that API_KEY.txt holds the complete key "
                                 f"and that it is still active. (Service said: {msg[:160]})", fatal=True)
            if status == 404 or "not found" in low or "not supported" in low:
                raise ModelError(f"This key cannot use that model, or the model name is wrong. (Service said: {msg[:160]})", fatal=True)
            if status == 403:
                raise ModelError(f"Access was refused for this key or model. (Service said: {msg[:160]})", fatal=True)
            raise ModelError(f"The service refused the {what}: {msg[:200]}")
        raise ModelError(f"Unexpected reply ({status}) to the {what}: {msg[:200]}")
    raise ModelError(f"The service kept failing on the {what} after several tries ({last[:160]}).")


class _Base:
    provider = ""

    def __init__(self, key, base_url=None, min_interval=4.0):
        self.key = key
        self.base_url = (base_url or self.default_base).rstrip("/")
        self.min_interval = min_interval
        self._last = 0.0

    def _throttle(self):
        wait = self.min_interval - (time.time() - self._last)
        if wait > 0:
            SLEEP(wait)
        self._last = time.time()


class GeminiClient(_Base):
    provider = "gemini"
    default_base = "https://generativelanguage.googleapis.com/v1beta"

    def _h(self):
        return {"x-goog-api-key": self.key}

    def list_models(self):
        out, token = [], None
        for _ in range(10):
            url = f"{self.base_url}/models?pageSize=200" + (f"&pageToken={token}" if token else "")
            obj = request_with_retry(lambda: _http("GET", url, self._h()), "model list")
            for m in obj.get("models", []):
                name = m.get("name", "").replace("models/", "")
                if "generateContent" not in m.get("supportedGenerationMethods", []):
                    continue
                if not name.startswith("gemini") or any(x in name for x in GEMINI_EXCLUDE):
                    continue
                out.append({"id": name, "label": m.get("displayName", name)})
            token = obj.get("nextPageToken")
            if not token:
                break
        return out

    def ask(self, model, prompt, png_bytes):
        self._throttle()
        body = {"contents": [{"role": "user", "parts": [
            {"text": prompt}, {"inline_data": {"mime_type": "image/png", "data": base64.b64encode(png_bytes).decode()}}]}],
            "generationConfig": {"responseMimeType": "application/json", "maxOutputTokens": 8192}}
        if model.startswith("gemini-2"):
            body["generationConfig"]["temperature"] = 0
        url = f"{self.base_url}/models/{model}:generateContent"
        t0 = time.time()
        obj = request_with_retry(lambda: _http("POST", url, self._h(), body), "question")
        cands = obj.get("candidates") or []
        text, finish = "", ""
        if cands:
            finish = cands[0].get("finishReason", "")
            parts = (cands[0].get("content") or {}).get("parts") or []
            text = "".join(p.get("text", "") for p in parts if not p.get("thought"))
        u = obj.get("usageMetadata", {})
        return {"text": text, "tokens_in": u.get("promptTokenCount", 0),
                "tokens_out": (u.get("candidatesTokenCount", 0) or 0) + (u.get("thoughtsTokenCount", 0) or 0),
                "finish": finish, "seconds": round(time.time() - t0, 2)}


class OpenAICompatClient(_Base):
    """OpenAI and xAI (same message format). UNTESTED against the real services."""

    def __init__(self, key, provider="openai", base_url=None, min_interval=2.0):
        self.provider = provider
        self.default_base = "https://api.x.ai/v1" if provider == "xai" else "https://api.openai.com/v1"
        super().__init__(key, base_url, min_interval)

    def _h(self):
        return {"Authorization": f"Bearer {self.key}"}

    def list_models(self):
        obj = request_with_retry(lambda: _http("GET", f"{self.base_url}/models", self._h()), "model list")
        ids = sorted(m["id"] for m in obj.get("data", []))
        bad = ("embedding", "tts", "whisper", "dall", "image", "audio", "realtime", "moderation", "transcribe", "video")
        return [{"id": i, "label": i} for i in ids if not any(b in i for b in bad)]

    def ask(self, model, prompt, png_bytes):
        self._throttle()
        data_url = "data:image/png;base64," + base64.b64encode(png_bytes).decode()
        body = {"model": model, "messages": [{"role": "user", "content": [
            {"type": "text", "text": prompt}, {"type": "image_url", "image_url": {"url": data_url}}]}]}
        t0 = time.time()
        obj = request_with_retry(lambda: _http("POST", f"{self.base_url}/chat/completions", self._h(), body), "question")
        ch = (obj.get("choices") or [{}])[0]
        u = obj.get("usage", {})
        return {"text": (ch.get("message") or {}).get("content") or "", "tokens_in": u.get("prompt_tokens", 0),
                "tokens_out": u.get("completion_tokens", 0), "finish": ch.get("finish_reason", ""),
                "seconds": round(time.time() - t0, 2)}


class AnthropicClient(_Base):
    """UNTESTED against the real service."""
    provider = "anthropic"
    default_base = "https://api.anthropic.com/v1"

    def _h(self):
        return {"x-api-key": self.key, "anthropic-version": "2023-06-01"}

    def list_models(self):
        obj = request_with_retry(lambda: _http("GET", f"{self.base_url}/models?limit=100", self._h()), "model list")
        return [{"id": m["id"], "label": m.get("display_name", m["id"])} for m in obj.get("data", [])]

    def ask(self, model, prompt, png_bytes):
        self._throttle()
        body = {"model": model, "max_tokens": 4096, "messages": [{"role": "user", "content": [
            {"type": "image", "source": {"type": "base64", "media_type": "image/png", "data": base64.b64encode(png_bytes).decode()}},
            {"type": "text", "text": prompt}]}]}
        t0 = time.time()
        obj = request_with_retry(lambda: _http("POST", f"{self.base_url}/messages", self._h(), body), "question")
        text = "".join(b.get("text", "") for b in obj.get("content", []) if b.get("type") == "text")
        u = obj.get("usage", {})
        return {"text": text, "tokens_in": u.get("input_tokens", 0), "tokens_out": u.get("output_tokens", 0),
                "finish": obj.get("stop_reason", ""), "seconds": round(time.time() - t0, 2)}


def make_client(key, provider=None, base_url=None, min_interval=None):
    provider = provider or detect_provider(key)
    if provider == "gemini":
        return GeminiClient(key, base_url, min_interval if min_interval is not None else 4.0)
    if provider in ("xai", "openai"):
        return OpenAICompatClient(key, provider, base_url, min_interval if min_interval is not None else 2.0)
    if provider == "anthropic":
        return AnthropicClient(key, base_url, min_interval if min_interval is not None else 2.0)
    raise ModelError(f"Unknown provider '{provider}'.", fatal=True)


def suggest(provider, models):
    """Pick one model per tier (cheap / balanced / stronger) from the list the key can use. Returns [(id, tier)]."""
    ids = [m["id"] for m in models]
    picks, tiers = [], set()
    for rx, tier in SUGGESTIONS.get(provider, []):
        if tier in tiers:
            continue
        for i in ids:
            if re.search(rx, i):
                picks.append((i, tier))
                tiers.add(tier)
                break
    return picks
