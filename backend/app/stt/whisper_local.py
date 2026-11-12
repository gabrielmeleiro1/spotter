"""Speech-to-text with faster-whisper on the local GPU."""
from functools import lru_cache

from ..config import settings

# Bias Whisper toward gym vocabulary.
GYM_PROMPT = (
    "Workout log: squat, bench press, deadlift, overhead press, barbell row, "
    "pull-ups, RDL, sets, reps, kilos, RPE, AMRAP, a grind, failure."
)


@lru_cache
def _model():
    from faster_whisper import WhisperModel

    return WhisperModel(settings.whisper_model, device="cuda", compute_type=settings.whisper_compute_type)


def transcribe(audio_path: str) -> str:
    segments, _info = _model().transcribe(audio_path, language="en", initial_prompt=GYM_PROMPT)
    return " ".join(s.text.strip() for s in segments)
