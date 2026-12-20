"""Resolução dos artefatos pertencentes à geração ativa."""

from __future__ import annotations

from pathlib import Path

from fastapi import HTTPException
from sqlalchemy import text
from sqlalchemy.exc import SQLAlchemyError

from routes.db import get_engine
from pipeline.artifacts import resolve_artifact_location


def active_generation() -> dict | None:
    try:
        with get_engine().connect() as connection:
            row = connection.execute(
                text(
                    """
                    SELECT r.run_id, r.staging_schema, a.activated_at
                    FROM public.pipeline_active_generation a
                    JOIN public.pipeline_runs r ON r.run_id = a.run_id
                    WHERE a.singleton = true
                    """
                )
            ).mappings().first()
    except SQLAlchemyError:
        return None
    return dict(row) if row else None


def require_active_generation() -> dict:
    generation = active_generation()
    if generation is None:
        raise HTTPException(
            status_code=503,
            detail="Nenhuma geração analítica está ativa.",
        )
    return generation


def active_artifacts(prefix: str | None = None) -> tuple[str, dict[str, Path]]:
    generation = require_active_generation()
    query = """
        SELECT artifact_name, location
        FROM public.pipeline_artifacts
        WHERE run_id = :run_id
    """
    parameters = {"run_id": generation["run_id"]}
    if prefix is not None:
        query += " AND artifact_name LIKE :prefix"
        parameters["prefix"] = prefix + "%"
    with get_engine().connect() as connection:
        rows = connection.execute(text(query), parameters).mappings().all()
    return generation["run_id"], {
        row["artifact_name"]: resolve_artifact_location(
            generation["run_id"], row["location"]
        )
        for row in rows
    }


def resolve_artifact(artifact_name: str) -> tuple[str, Path]:
    run_id, artifacts = active_artifacts()
    path = artifacts.get(artifact_name)
    if path is None:
        raise FileNotFoundError(
            f"Artefato {artifact_name} não foi registrado para a geração ativa {run_id}."
        )
    return run_id, path
