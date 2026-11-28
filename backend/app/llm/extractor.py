"""Transcript -> SetEntry using the LLM with a JSON schema, falling back to the regex parser."""
import logging

import httpx
from pydantic import ValidationError

from ..config import WEIGHT_UNIT
from ..schemas import SetEntry
from . import rules_parser
from .client import available, chat
from .effort import resolve_rpe
from .prompts import EXTRACT_SYSTEM

log = logging.getLogger(__name__)


def llm_schema() -> dict:
    """SetEntry's JSON schema with every field required and no defaults. Given a default, the small
    model tends to copy it (sets=1 for "three sets of eight")."""
    schema = SetEntry.model_json_schema()
    schema["required"] = list(schema["properties"])
    for prop in schema["properties"].values():
        prop.pop("default", None)
    return schema


def extract(transcript: str) -> SetEntry:
    """LLM only, no fallback. Raises on HTTP errors or JSON that does not validate."""
    raw = chat(EXTRACT_SYSTEM, transcript, json_schema=llm_schema())
    entry = SetEntry.model_validate_json(raw)
    entry.rpe = resolve_rpe(transcript, entry.rpe)  # the model reads the set; rules map effort words to RPE
    return entry


def extract_with_fallback(transcript: str) -> tuple[SetEntry, str]:
    """Returns (entry, parser) where parser is 'llm' or 'rules'."""
    if available():
        try:
            return extract(transcript), "llm"
        except (httpx.HTTPError, ValidationError, ValueError) as e:
            log.warning("LLM extraction failed, using rules parser: %s", e)
    return rules_parser.parse(transcript, default_unit=WEIGHT_UNIT), "rules"
