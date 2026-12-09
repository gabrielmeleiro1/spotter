"""Effort (RPE) from a transcript, decided by rules rather than by the LLM.

Why: on the dev split the small model applied the effort scale inconsistently (e.g. "pretty tough" -> 9.5
instead of 8.5) or left RPE out, while turning an effort word into a number only needs a lookup table.
Order of precedence: a spoken RPE number, then the word list below, and only then the LLM's own guess.
"""
import re

from .rules_parser import words_to_numbers

# "RPE 8", "rpe 7 and a half", "R.P.E. 9", and Whisper's "RP, 7" (it often drops the E).
_RPE_NUMBER = re.compile(r"\br\.?\s?p\.?\s?e?\.?[\s,:-]*(\d+(?:\.\d+)?)(\s+and\s+a\s+half)?\b")

# Effort words -> RPE, checked top to bottom (the first match wins). "okay"/"ok" are left out on purpose:
# people usually say them as filler ("okay so, bench..."), not to describe the set.
_WORDS = [
    (r"\b(grind|grinder|ground out|barely|failed|failure|to failure|all i had|max effort|nearly died)\b", 9.5),
    (r"\b(hard|tough|heavy|difficult|struggl\w*)\b", 8.5),
    (r"\b(solid|moderate)\b", 7.5),
    (r"\b(easy|light|smooth|comfortable|flew)\b", 6.5),
]


def rpe_from_text(transcript: str) -> float | None:
    """A stated RPE number, else the effort word list; None if the speaker did not say how it felt."""
    low = transcript.lower()
    m = _RPE_NUMBER.search(words_to_numbers(low))
    if m:
        value = float(m.group(1)) + (0.5 if m.group(2) else 0)
        if 1 <= value <= 10:
            return value
    for pattern, value in _WORDS:
        if re.search(pattern, low):
            return value
    return None


def resolve_rpe(transcript: str, llm_rpe: float | None) -> float | None:
    """Rules first; the LLM's value only when the rules find nothing."""
    rule = rpe_from_text(transcript)
    return rule if rule is not None else llm_rpe
