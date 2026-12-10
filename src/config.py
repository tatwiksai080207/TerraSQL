from __future__ import annotations
import os
import platform
import secrets
import shutil
from pathlib import Path
from typing import List
from pydantic import Field, field_validator
from pydantic_settings import BaseSettings, SettingsConfigDict


def resolve_grass_bin(configured: str | None = None) -> str | None:
    """Portably locate a usable GRASS GIS 8 executable without hardcoded user paths."""
    cand = (configured or "").strip()
    if cand and cand.lower() != "auto":
        if Path(cand).exists():
            return cand
        on_path = shutil.which(cand)
        if on_path:
            return on_path

    for exe in ("grass", "grass85", "grass84", "grass83", "grass8"):
        found = shutil.which(exe)
        if found:
            return found

    if platform.system() == "Windows":
        win_candidates = [
            os.path.expandvars(r"%LOCALAPPDATA%\Programs\OSGeo4W\bin\grass85.bat"),
            os.path.expandvars(r"%LOCALAPPDATA%\Programs\OSGeo4W\bin\grass84.bat"),
            os.path.expandvars(r"%LOCALAPPDATA%\Programs\OSGeo4W\bin\grass83.bat"),
            r"C:\OSGeo4W\bin\grass85.bat",
            r"C:\OSGeo4W\bin\grass84.bat",
            r"C:\OSGeo4W\bin\grass83.bat",
            r"C:\Program Files\GRASS GIS 8.5\grass85.bat",
            r"C:\Program Files\GRASS GIS 8.4\grass84.bat",
            r"C:\Program Files\GRASS GIS 8.3\grass83.bat",
        ]
        for path in win_candidates:
            if path and Path(path).exists():
                return path
    else:
        for path in ("/usr/bin/grass", "/usr/local/bin/grass", "/usr/bin/grass8"):
            if Path(path).exists():
                return path

    return None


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

    # Redis & Background Workers
    REDIS_URL: str = "redis://localhost:6379/0"
    CELERY_BROKER_URL: str = "redis://localhost:6379/1"
    CELERY_RESULT_BACKEND: str = "redis://localhost:6379/2"
    WORKER_MODE: str = "embedded"  # "embedded" (single-server local threads + Redis) | "celery"

    # LLM Settings
    LLM_PROVIDER: str = "groq"
    LLM_API_KEY: str = ""
    LLM_BASE_URL: str = "https://api.groq.com/openai/v1"
    LLM_MODEL: str = "openai/gpt-oss-120b"
    GEMINI_API_KEY: str = ""

    # Security & Authentication
    JWT_SECRET_KEY: str = Field(default_factory=lambda: secrets.token_urlsafe(48))
    JWT_ALGORITHM: str = "HS256"
    JWT_EXPIRE_MINUTES: int = 1440
    CORS_ORIGINS: str = "http://localhost:5173,http://127.0.0.1:5173,http://localhost:4173,http://127.0.0.1:4173,http://localhost:8501,http://127.0.0.1:8501"
    ALLOW_PUBLIC_DEMO_READS: bool = True

    # Flagship Vision Models (Sequential FP16 keeps peak VRAM < 2.8 GB on RTX 3050 4 GB)
    GDINO_MODEL_ID: str = "IDEA-Research/grounding-dino-base"
    SAM_MODEL_ID: str = "facebook/sam-vit-base"
    REMOTECLIP_VARIANT: str = "ViT-L-14"
    DEVICE: str = "auto"
    USE_FP16: bool = True
    SEQUENTIAL_VRAM_OFFLOAD: bool = True
    SAM_BOX_CHUNK_SIZE: int = 8
    REMOTECLIP_BATCH_SIZE: int = 8

    # Topology Backend
    TOPOLOGY_BACKEND: str = "auto"
    GRASS_BIN: str = "auto"

    # Geographical & Upload Quotas
    MAX_UPLOAD_MB: int = 100
    MAX_AOI_AREA_SQKM: float = 100.0
    MAX_QUERY_ROWS: int = 1000
    QUERY_TIMEOUT_MS: int = 10000

    # Providers
    GEOCODER_URL: str = "https://nominatim.openstreetmap.org"
    GEOCODER_USER_AGENT: str = "TerraSQL/2.0 (Geospatial Platform)"
    CESIUM_ION_TOKEN: str = ""
    VITE_CESIUM_ION_TOKEN: str = ""

    # Paths
    DATA_DIR: Path = Path("./data")
    KAGGLE_OUTPUT_DIR: Path = Path("./data/kaggle_outputs")
    CHECKPOINT_DIR: Path = Path("./checkpoints")
    OUTPUT_DIR: Path = Path("./outputs")
    UPLOAD_DIR: Path = Path("./data/uploads")
    CROPS_DIR: Path = Path("./outputs/crops")
    REPORTS_DIR: Path = Path("./outputs/reports")

    @field_validator("JWT_SECRET_KEY", mode="before")
    @classmethod
    def replace_placeholder_jwt_secret(cls, value: str) -> str:
        secret = value.strip()
        if (
            len(secret.encode("utf-8")) < 32
            or secret.startswith("REPLACE_WITH")
            or secret == "terrasql2-local-dev-jwt-secret-change-for-prod-32bytes"
        ):
            key_file = Path("./data/.runtime_jwt_secret")
            if key_file.exists():
                persisted = key_file.read_text(encoding="utf-8").strip()
                if len(persisted.encode("utf-8")) >= 32:
                    return persisted
            generated = secrets.token_urlsafe(48)
            try:
                key_file.parent.mkdir(parents=True, exist_ok=True)
                key_file.write_text(generated, encoding="utf-8")
            except OSError:
                pass
            return generated
        return secret

    @property
    def cors_origin_list(self) -> List[str]:
        return [o.strip() for o in self.CORS_ORIGINS.split(",") if o.strip()]

    @property
    def resolved_grass_bin(self) -> str | None:
        return resolve_grass_bin(self.GRASS_BIN)

    @property
    def resolved_cesium_ion_token(self) -> str:
        """Return configured Cesium Ion token from backend or frontend env var."""
        return (self.CESIUM_ION_TOKEN or self.VITE_CESIUM_ION_TOKEN).strip()


settings = Settings()
