"""Pre-download models so the demo does not wait on the network."""
import subprocess

from faster_whisper import WhisperModel

WhisperModel("large-v3-turbo", device="cuda", compute_type="int8_float16")
subprocess.run(["ollama", "pull", "qwen3.5:2b"], check=True)  # TODO: confirm exact Ollama tag
print("Models ready.")
