from importlib.util import find_spec


def available() -> bool:
    return find_spec("faster_whisper") is not None


def transcribe(audio_path: str) -> str:
    from .whisper_local import transcribe as _transcribe

    return _transcribe(audio_path)
