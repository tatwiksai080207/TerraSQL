from __future__ import annotations
from contextlib import closing
from pathlib import Path
from alembic import command
from alembic.config import Config
from sqlalchemy import create_engine, text
from sqlalchemy.engine import Engine
from src.config import settings


_admin_engine: Engine | None = None
_readonly_engine: Engine | None = None


def get_admin_engine() -> Engine:
    global _admin_engine
    if _admin_engine is None:
        _admin_engine = create_engine(
            settings.DATABASE_URL,
            connect_args={"connect_timeout": 5},
            pool_pre_ping=True,
            pool_size=10,
            max_overflow=20,
        )
    return _admin_engine


def get_readonly_engine() -> Engine:
    global _readonly_engine
    if _readonly_engine is None:
        _readonly_engine = create_engine(
            settings.READONLY_DATABASE_URL,
            connect_args={"connect_timeout": 5},
            pool_pre_ping=True,
            pool_size=10,
            max_overflow=20,
        )
    return _readonly_engine


def run_migrations(target_revision: str = "head") -> None:
    """Apply Alembic database migrations programmatically without losing existing data."""
    alembic_ini = Path(__file__).resolve().parent.parent / "alembic.ini"
    cfg = Config(str(alembic_ini))
    command.upgrade(cfg, target_revision)


def init_db(schema_path: Path | str = "db/schema.sql", apply_migrations: bool = True) -> None:
    """Ensure base schema exists and optionally apply Alembic migrations cleanly."""
    path = Path(schema_path)
    if not path.exists():
        raise FileNotFoundError(f"Schema file not found at {path.resolve()}")

    sql_script = path.read_text(encoding="utf-8")
    engine = get_admin_engine()

    with closing(engine.raw_connection()) as raw_conn:
        with raw_conn.cursor() as cur:
            cur.execute(sql_script)
        raw_conn.commit()

    if apply_migrations:
        run_migrations("head")


def test_connection() -> dict[str, str | bool]:
    """Test connectivity for both admin and read-only users."""
    admin_ok = False
    postgis_version = "Unknown"
    try:
        engine = get_admin_engine()
        with engine.connect() as conn:
            row = conn.execute(text("SELECT PostGIS_Full_Version();")).fetchone()
            if row:
                postgis_version = str(row[0])
                admin_ok = True
    except Exception as e:
        postgis_version = f"Error: {e}"

    readonly_ok = False
    try:
        ro_engine = get_readonly_engine()
        with ro_engine.connect() as conn:
            row = conn.execute(text("SELECT 1;")).fetchone()
            if row and row[0] == 1:
                readonly_ok = True
    except Exception:
        readonly_ok = False

    return {
        "admin_connected": admin_ok,
        "readonly_connected": readonly_ok,
        "postgis_version": postgis_version,
    }
