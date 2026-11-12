"""Transcript -> SetEntry using the LLM with a JSON schema."""
from ..schemas import SetEntry
from .client import chat
from .prompts import EXTRACT_SYSTEM


def extract(transcript: str) -> SetEntry:
    raw = chat(EXTRACT_SYSTEM, transcript, json_schema=SetEntry.model_json_schema())
    return SetEntry.model_validate_json(raw)
