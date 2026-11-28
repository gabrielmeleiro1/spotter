"""Speech-to-text entry point. faster-whisper is imported lazily, so the app (manual mode,
rules parser, tests) still runs on machines where it is not installed."""
from importlib.util import find_spec


def available() -> bool:
    """True if faster-whisper is installed (does not load the model)."""
    return find_spec("faster_whisper") is not None


def transcribe(audio_path: str) -> str:
    from .whisper_local import transcribe as _transcribe

    return _transcribe(audio_path)
