"""Thin LLM client: local Ollama or a cloud API, chosen by LLM_BACKEND."""
import time

import httpx

from ..config import settings


class LLMUnavailable(RuntimeError):
    pass


_status = {"ok": None, "checked": 0.0}


def available(max_age: float = 30) -> bool:
    """Is the local model reachable? Cached for a few seconds so the UI can poll /api/health."""
    if settings.llm_backend == "off":
        return False
    if settings.llm_backend == "api":
        return bool(settings.api_key)
    if _status["ok"] is not None and time.time() - _status["checked"] < max_age:
        return _status["ok"]
    try:
        r = httpx.get(f"{settings.ollama_url}/api/tags", timeout=0.5)
        models = [m["name"] for m in r.json().get("models", [])]
        ok = any(m == settings.llm_model or m.startswith(settings.llm_model + ":") for m in models)
    except Exception:
        ok = False
    _status.update(ok=ok, checked=time.time())
    return ok


def chat(system: str, user: str, json_schema: dict | None = None) -> str:
    if settings.llm_backend == "api":
        raise LLMUnavailable("TODO: cloud API fallback (demo-day backup only)")
    if settings.llm_backend == "off":
        raise LLMUnavailable("LLM disabled (LLM_BACKEND=off)")

    body = {
        "model": settings.llm_model,
        "messages": [{"role": "system", "content": system}, {"role": "user", "content": user}],
        "stream": False,
        "think": False,  # Qwen3.5 can "think" first; we want a fast, direct answer
        "options": {"temperature": 0},
    }
    if json_schema:
        body["format"] = json_schema  # Ollama structured output
    try:
        r = httpx.post(f"{settings.ollama_url}/api/chat", json=body, timeout=settings.llm_timeout)
        if r.status_code == 400 and "think" in r.text:  # model without a thinking switch
            body.pop("think")
            r = httpx.post(f"{settings.ollama_url}/api/chat", json=body, timeout=settings.llm_timeout)
        r.raise_for_status()
    except httpx.HTTPError as e:
        _status.update(ok=False, checked=time.time())
        raise LLMUnavailable(str(e)) from e
    return r.json()["message"]["content"]
