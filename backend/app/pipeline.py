"""audio -> transcript -> SetEntry -> exercise id. Storing happens after the user confirms."""
import time

from .exercises.matcher import match, name_of
from .llm.extractor import extract_with_fallback
from .schemas import LogResult
from .stt import transcribe


def from_audio(audio_path: str) -> LogResult:
    t0 = time.perf_counter()
    transcript = transcribe(audio_path)
    result = from_text(transcript)
    result.timings["stt"] = round(time.perf_counter() - t0 - result.timings.get("extract", 0), 3)
    return result


def from_text(transcript: str) -> LogResult:
    t0 = time.perf_counter()
    entry, parser = extract_with_fallback(transcript)
    exercise_id, confidence = match(entry.exercise)
    return LogResult(transcript=transcript, entry=entry, exercise_id=exercise_id,
                     exercise_name=name_of(exercise_id), confidence=round(confidence, 2), parser=parser,
                     timings={"extract": round(time.perf_counter() - t0, 3)})
