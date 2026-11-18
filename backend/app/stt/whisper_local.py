"""Speech-to-text with faster-whisper on the local GPU (falls back to CPU)."""
import logging
import os
import sys
from functools import lru_cache
from pathlib import Path

from ..config import settings

log = logging.getLogger(__name__)

# Bias Whisper toward gym vocabulary.
GYM_PROMPT = (
    "Workout log: squat, bench press, deadlift, overhead press, OHP, barbell row, RDL, "
    "pull-ups, dips, lat pulldown, hip thrust, sets, reps, kilos, pounds, RPE, AMRAP, a grind, failure."
)


def _add_cuda_dlls() -> None:
    """On Windows, CUDA libs installed via pip (nvidia-cublas-cu12, nvidia-cudnn-cu12) need adding to the DLL path."""
    if sys.platform != "win32":
        return
    for base in map(Path, sys.path):
        nvidia = base / "nvidia"
        if nvidia.is_dir():
            for bin_dir in nvidia.glob("*/bin"):
                os.add_dll_directory(str(bin_dir))
                os.environ["PATH"] = f"{bin_dir}{os.pathsep}{os.environ['PATH']}"


@lru_cache
def _model():
    from faster_whisper import WhisperModel

    _add_cuda_dlls()
    device = settings.whisper_device
    if device in ("auto", "cuda"):
        try:
            m = WhisperModel(settings.whisper_model, device="cuda", compute_type=settings.whisper_compute_type)
            log.info("Whisper %s on CUDA", settings.whisper_model)
            return m
        except Exception as e:  # no GPU / missing CUDA libs
            if device == "cuda":
                raise
            log.warning("Whisper on CUDA failed (%s); using CPU", e)
    return WhisperModel(settings.whisper_model, device="cpu", compute_type="int8")


def warm_up() -> None:
    _model()


def transcribe(audio_path: str) -> str:
    segments, _info = _model().transcribe(audio_path, language="en", initial_prompt=GYM_PROMPT,
                                          vad_filter=True, beam_size=5)
    return " ".join(s.text.strip() for s in segments).strip()
