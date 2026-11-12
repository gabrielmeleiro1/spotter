from ..config import settings


def transcribe(audio_path: str) -> str:
    if settings.stt_backend == "api":
        from .api import transcribe as _t
    else:
        from .whisper_local import transcribe as _t
    return _t(audio_path)
