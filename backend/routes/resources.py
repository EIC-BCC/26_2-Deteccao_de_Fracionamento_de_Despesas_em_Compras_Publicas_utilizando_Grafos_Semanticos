"""Ciclo de vida dos recursos compartilhados pelo backend."""

from contextlib import asynccontextmanager

from routes.db import dispose_engine, initialize_engine
from routes.model_utils import load_model_tokenizer, validate_active_embedding_identity
from routes.security_config import get_security_settings


@asynccontextmanager
async def application_lifespan(app):
    get_security_settings()
    engine = initialize_engine()
    try:
        model, tokenizer = load_model_tokenizer()
        validate_active_embedding_identity(engine)
    except Exception:
        dispose_engine()
        raise

    app.state.engine = engine
    app.state.model = model
    app.state.tokenizer = tokenizer

    try:
        yield
    finally:
        dispose_engine()
        app.state.engine = None
        app.state.model = None
        app.state.tokenizer = None
