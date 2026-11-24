from __future__ import annotations
from pathlib import Path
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
            pool_pre_ping=True,
            pool_size=5,
            max_overflow=10,
        )
    return _admin_engine


def get_readonly_engine() -> Engine:
    global _readonly_engine
    if _readonly_engine is None:
        _readonly_engine = create_engine(
            settings.READONLY_DATABASE_URL,
            pool_pre_ping=True,
            pool_size=5,
            max_overflow=10,
        )
    return _readonly_engine


def init_db(schema_path: Path | str = "db/schema.sql") -> None:
    """Execute schema.sql against PostGIS using native psycopg multi-statement execution."""
    path = Path(schema_path)
    if not path.exists():
        raise FileNotFoundError(f"Schema file not found at {path.resolve()}")

    sql_script = path.read_text(encoding="utf-8")
    engine = get_admin_engine()
    
    with engine.raw_connection() as raw_conn:
        with raw_conn.cursor() as cur:
            cur.execute(sql_script)
        raw_conn.commit()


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
