from ..config import settings


def available() -> bool:
    if settings.stt_backend == "api":
        return bool(settings.api_key)
    try:
        import faster_whisper  # noqa: F401
    except ImportError:
        return False
    return True


def transcribe(audio_path: str) -> str:
    if settings.stt_backend == "api":
        from .api import transcribe as _t
    else:
        from .whisper_local import transcribe as _t
    return _t(audio_path)
