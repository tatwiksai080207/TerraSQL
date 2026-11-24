from __future__ import annotations
from pathlib import Path
from pydantic_settings import BaseSettings, SettingsConfigDict


class Settings(BaseSettings):
    model_config = SettingsConfigDict(env_file=".env", env_file_encoding="utf-8", extra="ignore")

    # Database
    POSTGRES_USER: str = "terrasql_admin"
    POSTGRES_PASSWORD: str = "terrasql_pass"
    POSTGRES_DB: str = "terrasql"
    POSTGRES_HOST: str = "localhost"
    POSTGRES_PORT: int = 5432
    DATABASE_URL: str = "postgresql+psycopg://terrasql_admin:terrasql_pass@localhost:5432/terrasql"
    READONLY_DATABASE_URL: str = "postgresql+psycopg://terrasql_reader:terrasql_readonly_pass@localhost:5432/terrasql"

    # LLM Settings
    LLM_PROVIDER: str = "groq"
    LLM_API_KEY: str = ""
    LLM_BASE_URL: str = "https://api.groq.com/openai/v1"
    LLM_MODEL: str = "openai/gpt-oss-120b"
    GEMINI_API_KEY: str = ""

    # Flagship Vision Models
    GDINO_MODEL_ID: str = "IDEA-Research/grounding-dino-base"
    SAM_MODEL_ID: str = "facebook/sam-vit-base"
    REMOTECLIP_VARIANT: str = "ViT-L-14"
    DEVICE: str = "auto"
    USE_FP16: bool = True
    SEQUENTIAL_VRAM_OFFLOAD: bool = True
    SAM_BOX_CHUNK_SIZE: int = 8
    REMOTECLIP_BATCH_SIZE: int = 8

    # Topology Backend
    TOPOLOGY_BACKEND: str = "grass"
    GRASS_BIN: str = r"C:\Users\ASUS\AppData\Local\Programs\OSGeo4W\bin\grass85.bat"

    # Paths
    DATA_DIR: Path = Path("./data")
    KAGGLE_OUTPUT_DIR: Path = Path("./data/kaggle_outputs")
    CHECKPOINT_DIR: Path = Path("./checkpoints")
    OUTPUT_DIR: Path = Path("./outputs")


settings = Settings()
