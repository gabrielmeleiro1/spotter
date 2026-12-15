"""Thin client for the local Ollama model."""
import time

import httpx

from ..config import LLM_MODEL, LLM_TIMEOUT, OLLAMA_URL

# Last health check: ok is None until the first check; checked is its time.time().
_status = {"ok": None, "checked": 0.0}


def available(max_age: float = 30) -> bool:
    """Is Ollama reachable with the model pulled? Cached briefly so /api/health stays fast."""
    if _status["ok"] is not None and time.time() - _status["checked"] < max_age:
        return _status["ok"]
    try:
        r = httpx.get(f"{OLLAMA_URL}/api/tags", timeout=0.5)
        r.raise_for_status()
        models = [m["name"] for m in r.json().get("models", [])]
        # Ollama lists models with a tag ("qwen3.5:2b"); also accept "name:<any tag>" when LLM_MODEL has none.
        ok = any(m == LLM_MODEL or m.startswith(LLM_MODEL + ":") for m in models)
    except httpx.HTTPError:
        ok = False
    _status.update(ok=ok, checked=time.time())
    return ok


def chat(system: str, user: str, json_schema: dict | None = None, temperature: float = 0) -> str:
    """One non-streaming chat turn, at temperature 0 unless asked otherwise (plan options use a little
    more, so the alternatives vary). With json_schema, the reply is JSON that matches it.
    Raises httpx.HTTPError if Ollama is down or times out."""
    body = {
        "model": LLM_MODEL,
        "messages": [{"role": "system", "content": system}, {"role": "user", "content": user}],
        "stream": False,
        "think": False,  # Qwen3.5 can "think" first; we want a fast, direct answer
        "options": {"temperature": temperature},
    }
    if json_schema:
        body["format"] = json_schema  # Ollama structured output
    r = httpx.post(f"{OLLAMA_URL}/api/chat", json=body, timeout=LLM_TIMEOUT)
    r.raise_for_status()
    return r.json()["message"]["content"]
