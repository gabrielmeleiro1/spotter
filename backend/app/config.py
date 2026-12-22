"""Hardcoded project paths and model settings."""
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
SCRIPT_PATH = ROOT / "data" / "labelled" / "script.jsonl"
RECORDINGS_DIR = ROOT / "data" / "recordings"
EXERCISES_PATH = ROOT / "data" / "exercises" / "exercises.json"
DB_PATH = ROOT / "data" / "spotter.db"
FRONTEND_DIR = ROOT / "frontend"
EVAL_OUTPUTS_DIR = ROOT / "eval" / "outputs"

WHISPER_MODEL = "large-v3-turbo"
WHISPER_COMPUTE_TYPE = "int8_float16"  # GPU only: int8 weights, float16 maths. The CPU fallback uses plain int8.
OLLAMA_URL = "http://127.0.0.1:11434"
LLM_MODEL = "qwen3.5:2b"
LLM_TIMEOUT = 60.0  # seconds; the first call after start-up can take ~40 s while Ollama loads the model
WEIGHT_UNIT = "kg"  # unit the regex fallback parser assumes when none is said
USE_LLM_EXPLANATIONS = False  # offline eval: 15/20 Qwen explanations gave wrong reasoning (19/20 passed text checks), so default to templates
