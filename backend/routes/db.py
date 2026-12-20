# db.py
import os
import re
from dotenv import load_dotenv
from sqlalchemy import create_engine, event
from sqlalchemy.engine import Engine, URL

load_dotenv()

_engine: Engine | None = None
ACTIVE_SCHEMA_PATTERN = re.compile(r"^pipeline_[a-z0-9_]+$")


def configure_active_search_path(dbapi_connection, *_args) -> None:
    """Seleciona o schema ativo a cada retirada de conexão do pool."""
    schema = None
    cursor = dbapi_connection.cursor()
    try:
        cursor.execute(
            """
            SELECT r.staging_schema
            FROM public.pipeline_active_generation a
            JOIN public.pipeline_runs r ON r.run_id = a.run_id
            WHERE a.singleton = true
            """
        )
        row = cursor.fetchone()
        schema = row[0] if row else None
        dbapi_connection.commit()
    except Exception:
        dbapi_connection.rollback()
        schema = None
    finally:
        cursor.close()

    if schema is not None and not ACTIVE_SCHEMA_PATTERN.fullmatch(schema):
        raise RuntimeError(f"Schema ativo inválido: {schema}")
    cursor = dbapi_connection.cursor()
    try:
        if schema:
            cursor.execute(f'SET search_path TO "{schema}", public')
        else:
            cursor.execute("SET search_path TO public")
        dbapi_connection.commit()
    except Exception:
        dbapi_connection.rollback()
        raise
    finally:
        cursor.close()


def initialize_engine() -> Engine:
    """Cria o pool uma única vez, durante o lifespan da aplicação."""
    global _engine
    if _engine is None:
        configured_port = os.getenv("POSTGRES_PORT")
        url = URL.create(
            "postgresql+psycopg2",
            username=os.getenv("POSTGRES_USER"),
            password=os.getenv("POSTGRES_PASSWORD"),
            host=os.getenv("POSTGRES_HOST"),
            port=int(configured_port) if configured_port else 5432,
            database=os.getenv("POSTGRES_DB"),
        )
        _engine = create_engine(
            url,
            pool_pre_ping=True,
            pool_size=10,
            max_overflow=20,
        )
        event.listen(_engine, "checkout", configure_active_search_path)
    return _engine


def get_engine() -> Engine:
    """Retorna o pool inicializado pelo lifespan do FastAPI."""
    if _engine is None:
        raise RuntimeError("Engine do banco ainda não foi inicializado.")
    return _engine


def dispose_engine() -> None:
    """Encerra o pool e permite uma inicialização posterior limpa."""
    global _engine
    if _engine is not None:
        _engine.dispose()
        _engine = None
