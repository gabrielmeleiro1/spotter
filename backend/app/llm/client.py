"""Thin LLM client: local Ollama or a cloud API, chosen by LLM_BACKEND."""
import httpx

from ..config import settings


def chat(system: str, user: str, json_schema: dict | None = None) -> str:
    if settings.llm_backend == "api":
        raise NotImplementedError("TODO: cloud API fallback")

    body = {
        "model": settings.llm_model,
        "messages": [{"role": "system", "content": system}, {"role": "user", "content": user}],
        "stream": False,
        "options": {"temperature": 0},
    }
    if json_schema:
        body["format"] = json_schema  # Ollama structured output
    r = httpx.post(f"{settings.ollama_url}/api/chat", json=body, timeout=60)
    r.raise_for_status()
    return r.json()["message"]["content"]
