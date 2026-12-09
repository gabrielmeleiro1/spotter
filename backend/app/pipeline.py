"""audio -> transcript -> SetEntry -> exercise id. Storing happens after the user confirms."""
import time

from .exercises.matcher import match, name_of
from .llm.extractor import extract_with_fallback
from .schemas import LogResult
from .stt import transcribe


def from_audio(audio_path: str) -> LogResult:
    """Parse one recorded clip into a card for the user to check. Nothing is saved here.
    timings: 'stt' is Whisper; 'extract' is the LLM (or regex) parse plus exercise matching."""
    t0 = time.perf_counter()
    transcript = transcribe(audio_path)
    t1 = time.perf_counter()
    entry, parser = extract_with_fallback(transcript)
    exercise_id, confidence = match(entry.exercise)
    t2 = time.perf_counter()
    return LogResult(
        transcript=transcript,
        entry=entry,
        exercise_id=exercise_id,
        exercise_name=name_of(exercise_id),
        confidence=round(confidence, 2),
        parser=parser,
        timings={"stt": round(t1 - t0, 3), "extract": round(t2 - t1, 3)},
    )
