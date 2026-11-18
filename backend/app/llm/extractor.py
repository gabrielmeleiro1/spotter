"""Transcript -> SetEntry using the LLM with a JSON schema, falling back to the regex parser."""
import logging

from pydantic import ValidationError

from ..config import settings
from ..schemas import SetEntry
from . import rules_parser
from .client import LLMUnavailable, available, chat
from .prompts import EXTRACT_SYSTEM

log = logging.getLogger(__name__)


def extract_llm(transcript: str) -> SetEntry:
    raw = chat(EXTRACT_SYSTEM, transcript, json_schema=SetEntry.model_json_schema())
    return SetEntry.model_validate_json(raw)


def extract(transcript: str) -> SetEntry:
    """Kept for the eval scripts and tests: LLM only."""
    return extract_llm(transcript)


def extract_with_fallback(transcript: str) -> tuple[SetEntry, str]:
    """Returns (entry, parser) where parser is 'llm' or 'rules'."""
    if available():
        try:
            return extract_llm(transcript), "llm"
        except (LLMUnavailable, ValidationError, ValueError) as e:
            log.warning("LLM extraction failed, using rules parser: %s", e)
    return rules_parser.parse(transcript, default_unit=settings.weight_unit), "rules"
