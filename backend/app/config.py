from pathlib import Path

from pydantic_settings import BaseSettings, SettingsConfigDict

ROOT = Path(__file__).resolve().parents[2]  # the spotter/ folder


class Settings(BaseSettings):
    model_config = SettingsConfigDict(env_file=ROOT / ".env", extra="ignore")

    stt_backend: str = "local"  # local | api
    llm_backend: str = "local"  # local | api | off (off = rules-only parser, no LLM)
    whisper_model: str = "large-v3-turbo"
    whisper_compute_type: str = "int8_float16"
    whisper_device: str = "auto"  # auto | cuda | cpu
    ollama_url: str = "http://127.0.0.1:11434"
    llm_model: str = "qwen3.5:2b"
    llm_timeout: float = 60
    api_key: str = ""
    database_url: str = f"sqlite:///{(ROOT / 'data' / 'spotter.db').as_posix()}"
    weight_unit: str = "kg"


settings = Settings()
