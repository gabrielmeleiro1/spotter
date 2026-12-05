"""Speech-to-text with faster-whisper on an NVIDIA GPU via CUDA, falling back to CPU (e.g. on macOS)."""
import logging
import os
import sys
from functools import lru_cache
from pathlib import Path

from ..config import WHISPER_COMPUTE_TYPE, WHISPER_MODEL

log = logging.getLogger(__name__)

# Passed as initial_prompt to bias Whisper toward gym vocabulary and slang it would otherwise mishear.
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
    """Load the model once (cached): CUDA first, CPU int8 if that fails."""
    from faster_whisper import WhisperModel

    _add_cuda_dlls()
    try:
        m = WhisperModel(WHISPER_MODEL, device="cuda", compute_type=WHISPER_COMPUTE_TYPE)
        log.info("Whisper %s on CUDA", WHISPER_MODEL)
        return m
    except Exception as e:
        log.warning("Whisper on CUDA failed (%s); using CPU", e)
        return WhisperModel(WHISPER_MODEL, device="cpu", compute_type="int8")


def warm_up() -> None:
    _model()


def transcribe(audio_path: str) -> str:
    """English transcript of one clip. VAD drops silence; beam_size=5 trades a little speed for accuracy."""
    segments, _info = _model().transcribe(audio_path, language="en", initial_prompt=GYM_PROMPT,
                                          vad_filter=True, beam_size=5)
    return " ".join(s.text.strip() for s in segments).strip()
