"""Localização portável e validada dos artefatos versionados."""

from __future__ import annotations

import os
from pathlib import Path, PurePosixPath


BACKEND_DIR = Path(__file__).resolve().parents[1]
DEFAULT_PIPELINE_RUNS_DIR = BACKEND_DIR / "data" / "pipeline" / "runs"


def pipeline_runs_dir() -> Path:
    configured = os.getenv("PIPELINE_RUNS_DIR")
    return Path(configured).expanduser() if configured else DEFAULT_PIPELINE_RUNS_DIR


def relative_artifact_location(path: Path, run_dir: Path) -> str:
    resolved_path = path.resolve()
    resolved_run = run_dir.resolve()
    try:
        relative = resolved_path.relative_to(resolved_run)
    except ValueError as exc:
        raise ValueError(f"Artefato fora do diretório da execução: {path}") from exc
    if not relative.parts:
        raise ValueError("O artefato deve ser um arquivo dentro da execução.")
    return relative.as_posix()


def resolve_artifact_location(
    run_id: str,
    location: str,
    *,
    runs_dir: Path | None = None,
) -> Path:
    stored = Path(location)
    if stored.is_absolute():
        # Compatibilidade de leitura com gerações registradas antes dos caminhos portáveis.
        return stored

    relative = PurePosixPath(location)
    if not relative.parts or any(part in {"", ".", ".."} for part in relative.parts):
        raise ValueError(f"Localização relativa de artefato inválida: {location}")
    root = runs_dir if runs_dir is not None else pipeline_runs_dir()
    return root / run_id / Path(*relative.parts)
