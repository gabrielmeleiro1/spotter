from pydantic_settings import BaseSettings, SettingsConfigDict


class Settings(BaseSettings):
    model_config = SettingsConfigDict(env_file=".env")

    stt_backend: str = "local"  # local | api
    llm_backend: str = "local"  # local | api
    whisper_model: str = "large-v3-turbo"
    whisper_compute_type: str = "int8_float16"
    ollama_url: str = "http://localhost:11434"
    llm_model: str = "qwen3.5:2b"
    api_key: str = ""
    database_url: str = "sqlite:///data/spotter.db"
    weight_unit: str = "kg"


settings = Settings()
