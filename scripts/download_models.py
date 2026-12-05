"""Pre-download models so the demo does not wait on the network.

    python scripts/download_models.py
"""
import shutil
import subprocess
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from backend.app.config import LLM_MODEL, WHISPER_MODEL  # noqa: E402
from backend.app.stt.whisper_local import _model  # noqa: E402

print(f"Whisper {WHISPER_MODEL} ...")
_model()  # downloads to the Hugging Face cache and loads it once (CUDA GPU if available, else CPU)

if shutil.which("ollama"):
    print(f"Ollama {LLM_MODEL} ...")
    subprocess.run(["ollama", "pull", LLM_MODEL], check=True)
else:
    print("Ollama not installed: skipping the LLM (Spotter will use the rules parser).")
print("Models ready.")
