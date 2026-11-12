"""audio -> transcript -> SetEntry -> exercise id. Storing happens after the user confirms."""
from .exercises.matcher import match
from .llm.extractor import extract
from .schemas import LogResult
from .stt import transcribe


def from_audio(audio_path: str) -> LogResult:
    return from_text(transcribe(audio_path))


def from_text(transcript: str) -> LogResult:
    entry = extract(transcript)
    exercise_id, confidence = match(entry.exercise)
    return LogResult(transcript=transcript, entry=entry, exercise_id=exercise_id, confidence=confidence)
