from __future__ import annotations

from contextlib import contextmanager
import json
import os

from dotenv import load_dotenv
from sqlalchemy import create_engine, text
from sqlalchemy.engine import Engine, URL

from .models import PipelineManifest
from .staging import create_staging_schema, validate_staging_schema


PIPELINE_LOCK_KEY = 564_706_501


def create_registry_engine() -> Engine:
    load_dotenv()
    required = {
        "POSTGRES_USER": os.getenv("POSTGRES_USER"),
        "POSTGRES_PASSWORD": os.getenv("POSTGRES_PASSWORD"),
        "POSTGRES_HOST": os.getenv("POSTGRES_HOST"),
        "POSTGRES_DB": os.getenv("POSTGRES_DB"),
    }
    missing = [name for name, value in required.items() if not value]
    if missing:
        raise RuntimeError(f"Variáveis de ambiente ausentes: {', '.join(missing)}")
    configured_port = os.getenv("POSTGRES_PORT")
    return create_engine(
        URL.create(
            "postgresql+psycopg2",
            username=required["POSTGRES_USER"],
            password=required["POSTGRES_PASSWORD"],
            host=required["POSTGRES_HOST"],
            port=int(configured_port) if configured_port else 5432,
            database=required["POSTGRES_DB"],
        ),
        pool_pre_ping=True,
    )


class PipelineRegistry:
    def __init__(self, engine: Engine):
        self.engine = engine

    @contextmanager
    def exclusive_lock(self):
        with self.engine.connect() as connection:
            acquired = connection.execute(
                text("SELECT pg_try_advisory_lock(:key)"),
                {"key": PIPELINE_LOCK_KEY},
            ).scalar_one()
            if not acquired:
                raise RuntimeError("Já existe uma atualização do pipeline em andamento.")
            try:
                yield
            finally:
                connection.execute(
                    text("SELECT pg_advisory_unlock(:key)"),
                    {"key": PIPELINE_LOCK_KEY},
                )

    def create_run(self, manifest: PipelineManifest) -> None:
        with self.engine.begin() as connection:
            connection.execute(
                text(
                    """
                    INSERT INTO public.pipeline_runs (
                        run_id, status, source_path, source_sha256, source_size,
                        staging_schema, parameters, code_revision, code_dirty
                    ) VALUES (
                        :run_id, :status, :source_path, :source_sha256, :source_size,
                        :staging_schema, CAST(:parameters AS jsonb), :code_revision, :code_dirty
                    )
                    """
                ),
                {
                    **manifest.to_dict(),
                    "parameters": json.dumps(manifest.parameters),
                },
            )
            connection.execute(
                text(
                    """
                    INSERT INTO public.pipeline_steps (run_id, step_name, position)
                    VALUES (:run_id, :step_name, :position)
                    """
                ),
                [
                    {"run_id": manifest.run_id, "step_name": step, "position": position}
                    for position, step in enumerate(manifest.steps, start=1)
                ],
            )
            create_staging_schema(connection, manifest.staging_schema)

    def get_run(self, run_id: str) -> dict | None:
        with self.engine.connect() as connection:
            run = connection.execute(
                text("SELECT * FROM public.pipeline_runs WHERE run_id = :run_id"),
                {"run_id": run_id},
            ).mappings().first()
            if not run:
                return None
            steps = connection.execute(
                text(
                    """
                    SELECT step_name, position, status, input_count, output_count,
                           details, error_message, started_at, finished_at
                    FROM public.pipeline_steps
                    WHERE run_id = :run_id
                    ORDER BY position
                    """
                ),
                {"run_id": run_id},
            ).mappings().all()
        result = dict(run)
        result["steps"] = [dict(step) for step in steps]
        return result

    def get_active_run(self) -> dict | None:
        with self.engine.connect() as connection:
            row = connection.execute(
                text(
                    """
                    SELECT r.*
                    FROM public.pipeline_active_generation a
                    JOIN public.pipeline_runs r ON r.run_id = a.run_id
                    WHERE a.singleton = true
                    """
                )
            ).mappings().first()
        return dict(row) if row else None

    def recover_interrupted_steps(self, run_id: str) -> None:
        """Transforma estados deixados em execução por queda em estados retomáveis."""
        with self.engine.begin() as connection:
            connection.execute(
                text(
                    """
                    UPDATE public.pipeline_work_units
                    SET status = 'failed', finished_at = now(),
                        error_message = 'Interrompida antes da conclusão; será retomada.'
                    WHERE run_id = :run_id AND status = 'running'
                    """
                ),
                {"run_id": run_id},
            )
            connection.execute(
                text(
                    """
                    UPDATE public.pipeline_steps
                    SET status = 'failed', finished_at = now(),
                        error_message = 'Interrompida antes da conclusão; será retomada.'
                    WHERE run_id = :run_id AND status = 'running'
                    """
                ),
                {"run_id": run_id},
            )
            connection.execute(
                text(
                    """
                    UPDATE public.pipeline_runs
                    SET status = 'failed', current_step = NULL,
                        error_message = 'Execução anterior interrompida; retomada iniciada.'
                    WHERE run_id = :run_id AND status = 'running'
                    """
                ),
                {"run_id": run_id},
            )

    def start_step(self, run_id: str, step_name: str) -> None:
        with self.engine.begin() as connection:
            run = connection.execute(
                text(
                    """
                    UPDATE public.pipeline_runs
                    SET status = 'running', current_step = :step_name,
                        started_at = COALESCE(started_at, now()),
                        error_step = NULL, error_message = NULL
                    WHERE run_id = :run_id
                      AND status IN ('pending', 'running', 'failed')
                    """
                ),
                {"run_id": run_id, "step_name": step_name},
            )
            if run.rowcount != 1:
                raise RuntimeError(f"Execução {run_id} não aceita novas etapas.")
            step = connection.execute(
                text(
                    """
                    UPDATE public.pipeline_steps
                    SET status = 'running', started_at = now(), finished_at = NULL,
                        error_message = NULL
                    WHERE run_id = :run_id
                      AND step_name = :step_name
                      AND status IN ('pending', 'failed')
                    """
                ),
                {"run_id": run_id, "step_name": step_name},
            )
            if step.rowcount != 1:
                raise RuntimeError(
                    f"Etapa {step_name} não está pendente nem marcada como falha."
                )

    def complete_step(self, run_id: str, step_name: str, result: dict) -> None:
        with self.engine.begin() as connection:
            updated = connection.execute(
                text(
                    """
                    UPDATE public.pipeline_steps
                    SET status = 'completed', finished_at = now(),
                        input_count = :input_count, output_count = :output_count,
                        details = CAST(:details AS jsonb), error_message = NULL
                    WHERE run_id = :run_id
                      AND step_name = :step_name
                      AND status = 'running'
                    """
                ),
                {
                    "run_id": run_id,
                    "step_name": step_name,
                    "input_count": result.get("input_count", result.get("input_rows")),
                    "output_count": result.get("output_count", result.get("empenhos")),
                    "details": json.dumps(result),
                },
            )
            if updated.rowcount != 1:
                raise RuntimeError(f"Etapa {step_name} não estava em execução.")
            connection.execute(
                text(
                    """
                    UPDATE public.pipeline_runs
                    SET current_step = NULL
                    WHERE run_id = :run_id
                    """
                ),
                {"run_id": run_id},
            )

    def skip_step(self, run_id: str, step_name: str, reason: str) -> None:
        with self.engine.begin() as connection:
            updated = connection.execute(
                text(
                    """
                    UPDATE public.pipeline_steps
                    SET status = 'skipped', started_at = COALESCE(started_at, now()),
                        finished_at = now(), details = CAST(:details AS jsonb),
                        error_message = NULL
                    WHERE run_id = :run_id AND step_name = :step_name
                      AND status IN ('pending', 'failed')
                    """
                ),
                {
                    "run_id": run_id,
                    "step_name": step_name,
                    "details": json.dumps({"reason": reason}),
                },
            )
            if updated.rowcount != 1:
                raise RuntimeError(f"Etapa {step_name} não pôde ser ignorada.")

    def fail_step(self, run_id: str, step_name: str, error: str) -> None:
        message = error[:4000]
        with self.engine.begin() as connection:
            connection.execute(
                text(
                    """
                    UPDATE public.pipeline_steps
                    SET status = 'failed', finished_at = now(), error_message = :error
                    WHERE run_id = :run_id AND step_name = :step_name
                    """
                ),
                {"run_id": run_id, "step_name": step_name, "error": message},
            )
            connection.execute(
                text(
                    """
                    UPDATE public.pipeline_runs
                    SET status = 'failed', current_step = NULL,
                        error_step = :step_name, error_message = :error
                    WHERE run_id = :run_id
                    """
                ),
                {"run_id": run_id, "step_name": step_name, "error": message},
            )

    def work_unit_completed(self, run_id: str, step_name: str, unit_key: str) -> bool:
        with self.engine.connect() as connection:
            status = connection.execute(
                text(
                    """
                    SELECT status FROM public.pipeline_work_units
                    WHERE run_id = :run_id AND step_name = :step_name
                      AND unit_key = :unit_key
                    """
                ),
                {"run_id": run_id, "step_name": step_name, "unit_key": unit_key},
            ).scalar()
        return status == "completed"

    def has_completed_work_units(self, run_id: str, step_name: str) -> bool:
        with self.engine.connect() as connection:
            exists = connection.execute(
                text(
                    """
                    SELECT EXISTS (
                        SELECT 1
                        FROM public.pipeline_work_units
                        WHERE run_id = :run_id AND step_name = :step_name
                          AND status = 'completed'
                    )
                    """
                ),
                {"run_id": run_id, "step_name": step_name},
            ).scalar()
        return bool(exists)

    def start_work_unit(self, run_id: str, step_name: str, unit_key: str) -> None:
        with self.engine.begin() as connection:
            connection.execute(
                text(
                    """
                    INSERT INTO public.pipeline_work_units (
                        run_id, step_name, unit_key, status, attempt, started_at
                    ) VALUES (
                        :run_id, :step_name, :unit_key, 'running', 1, now()
                    )
                    ON CONFLICT (run_id, step_name, unit_key) DO UPDATE
                    SET status = 'running', attempt = pipeline_work_units.attempt + 1,
                        started_at = now(), finished_at = NULL, error_message = NULL
                    """
                ),
                {"run_id": run_id, "step_name": step_name, "unit_key": unit_key},
            )

    def complete_work_unit(
        self,
        run_id: str,
        step_name: str,
        unit_key: str,
        input_count: int,
        output_count: int,
    ) -> None:
        with self.engine.begin() as connection:
            connection.execute(
                text(
                    """
                    UPDATE public.pipeline_work_units
                    SET status = 'completed', input_count = :input_count,
                        output_count = :output_count, finished_at = now(),
                        error_message = NULL
                    WHERE run_id = :run_id AND step_name = :step_name
                      AND unit_key = :unit_key
                    """
                ),
                {
                    "run_id": run_id, "step_name": step_name, "unit_key": unit_key,
                    "input_count": input_count, "output_count": output_count,
                },
            )

    def fail_work_unit(
        self,
        run_id: str,
        step_name: str,
        unit_key: str,
        error: str,
    ) -> None:
        with self.engine.begin() as connection:
            connection.execute(
                text(
                    """
                    UPDATE public.pipeline_work_units
                    SET status = 'failed', error_message = :error, finished_at = now()
                    WHERE run_id = :run_id AND step_name = :step_name
                      AND unit_key = :unit_key
                    """
                ),
                {
                    "run_id": run_id, "step_name": step_name,
                    "unit_key": unit_key, "error": error[:4000],
                },
            )

    def work_unit_output_count(self, run_id: str, step_name: str, unit_key: str) -> int:
        with self.engine.connect() as connection:
            value = connection.execute(
                text(
                    """
                    SELECT output_count FROM public.pipeline_work_units
                    WHERE run_id = :run_id AND step_name = :step_name
                      AND unit_key = :unit_key AND status = 'completed'
                    """
                ),
                {"run_id": run_id, "step_name": step_name, "unit_key": unit_key},
            ).scalar()
        return int(value or 0)

    def register_artifact(
        self,
        run_id: str,
        artifact_name: str,
        artifact_type: str,
        location: str,
        *,
        checksum: str | None = None,
        row_count: int | None = None,
        metadata: dict | None = None,
    ) -> None:
        with self.engine.begin() as connection:
            connection.execute(
                text(
                    """
                    INSERT INTO public.pipeline_artifacts (
                        run_id, artifact_name, artifact_type, location,
                        checksum, row_count, metadata
                    ) VALUES (
                        :run_id, :artifact_name, :artifact_type, :location,
                        :checksum, :row_count, CAST(:metadata AS jsonb)
                    )
                    ON CONFLICT (run_id, artifact_name) DO UPDATE
                    SET artifact_type = EXCLUDED.artifact_type,
                        location = EXCLUDED.location,
                        checksum = EXCLUDED.checksum,
                        row_count = EXCLUDED.row_count,
                        metadata = EXCLUDED.metadata,
                        created_at = now()
                    """
                ),
                {
                    "run_id": run_id,
                    "artifact_name": artifact_name,
                    "artifact_type": artifact_type,
                    "location": location,
                    "checksum": checksum,
                    "row_count": row_count,
                    "metadata": json.dumps(metadata or {}),
                },
            )

    def get_work_units(self, run_id: str) -> list[dict]:
        with self.engine.connect() as connection:
            rows = connection.execute(
                text(
                    """
                    SELECT step_name, unit_key, status, attempt, input_count,
                           output_count, checksum, details, error_message,
                           started_at, finished_at
                    FROM public.pipeline_work_units
                    WHERE run_id = :run_id
                    ORDER BY step_name, unit_key
                    """
                ),
                {"run_id": run_id},
            ).mappings().all()
        return [dict(row) for row in rows]

    def get_artifacts(self, run_id: str) -> list[dict]:
        with self.engine.connect() as connection:
            rows = connection.execute(
                text(
                    """
                    SELECT artifact_name, artifact_type, location, checksum,
                           row_count, metadata, created_at
                    FROM public.pipeline_artifacts
                    WHERE run_id = :run_id
                    ORDER BY artifact_name
                    """
                ),
                {"run_id": run_id},
            ).mappings().all()
        return [dict(row) for row in rows]

    def mark_validated(self, run_id: str) -> None:
        with self.engine.begin() as connection:
            updated = connection.execute(
                text(
                    """
                    UPDATE public.pipeline_runs
                    SET status = 'validated', validated_at = now(),
                        finished_at = now(), current_step = NULL,
                        error_step = NULL, error_message = NULL
                    WHERE run_id = :run_id AND status = 'running'
                    """
                ),
                {"run_id": run_id},
            )
            if updated.rowcount != 1:
                raise RuntimeError(f"Execução {run_id} não pôde ser validada.")

    def activate_generation(self, run_id: str) -> dict:
        with self.engine.begin() as connection:
            target = connection.execute(
                text(
                    """
                    SELECT status, staging_schema
                    FROM public.pipeline_runs
                    WHERE run_id = :run_id
                    FOR UPDATE
                    """
                ),
                {"run_id": run_id},
            ).mappings().first()
            if not target:
                raise RuntimeError(f"Execução não encontrada: {run_id}")
            if target["status"] != "validated":
                raise RuntimeError("Somente uma execução validada pode ser ativada.")
            previous = connection.execute(
                text(
                    """
                    SELECT run_id FROM public.pipeline_active_generation
                    WHERE singleton = true
                    FOR UPDATE
                    """
                )
            ).scalar()
            if previous and previous != run_id:
                connection.execute(
                    text(
                        """
                        UPDATE public.pipeline_runs
                        SET status = 'superseded', finished_at = now()
                        WHERE run_id = :previous AND status = 'active'
                        """
                    ),
                    {"previous": previous},
                )
            connection.execute(
                text(
                    """
                    INSERT INTO public.pipeline_active_generation (singleton, run_id, activated_at)
                    VALUES (true, :run_id, now())
                    ON CONFLICT (singleton) DO UPDATE
                    SET run_id = EXCLUDED.run_id, activated_at = EXCLUDED.activated_at
                    """
                ),
                {"run_id": run_id},
            )
            connection.execute(
                text(
                    """
                    UPDATE public.pipeline_runs
                    SET status = 'active', previous_run_id = :previous,
                        activated_at = now(), finished_at = now(),
                        current_step = NULL, error_step = NULL, error_message = NULL
                    WHERE run_id = :run_id
                    """
                ),
                {"run_id": run_id, "previous": previous},
            )
            connection.execute(
                text(
                    """
                    UPDATE public.pipeline_steps
                    SET status = 'completed', started_at = COALESCE(started_at, now()),
                        finished_at = now(), details = CAST(:details AS jsonb),
                        error_message = NULL
                    WHERE run_id = :run_id AND step_name = 'activate_generation'
                      AND status IN ('pending', 'failed')
                    """
                ),
                {
                    "run_id": run_id,
                    "details": json.dumps({"previous_run_id": previous}),
                },
            )
        return {
            "run_id": run_id,
            "status": "active",
            "staging_schema": target["staging_schema"],
            "previous_run_id": previous,
        }

    def rollback_generation(self, target_run_id: str | None = None) -> dict:
        with self.engine.begin() as connection:
            active = connection.execute(
                text(
                    """
                    SELECT r.run_id, r.previous_run_id
                    FROM public.pipeline_active_generation a
                    JOIN public.pipeline_runs r ON r.run_id = a.run_id
                    WHERE a.singleton = true
                    FOR UPDATE OF a, r
                    """
                )
            ).mappings().first()
            if not active:
                raise RuntimeError("Não existe geração ativa para rollback.")
            target_id = target_run_id or active["previous_run_id"]
            if not target_id:
                raise RuntimeError("A geração ativa não registra uma geração anterior.")
            if target_id == active["run_id"]:
                raise RuntimeError("A geração de rollback deve ser diferente da geração ativa.")
            target = connection.execute(
                text(
                    """
                    SELECT status, staging_schema
                    FROM public.pipeline_runs
                    WHERE run_id = :target_run_id
                    FOR UPDATE
                    """
                ),
                {"target_run_id": target_id},
            ).mappings().first()
            if not target or target["status"] not in {"superseded", "validated", "rolled_back"}:
                raise RuntimeError("A geração indicada não está disponível para rollback.")
            connection.execute(
                text(
                    """
                    UPDATE public.pipeline_runs
                    SET status = 'rolled_back', finished_at = now()
                    WHERE run_id = :active_run_id
                    """
                ),
                {"active_run_id": active["run_id"]},
            )
            connection.execute(
                text(
                    """
                    UPDATE public.pipeline_runs
                    SET status = 'active', activated_at = now(), finished_at = now(),
                        current_step = NULL, error_step = NULL, error_message = NULL
                    WHERE run_id = :target_run_id
                    """
                ),
                {"target_run_id": target_id},
            )
            connection.execute(
                text(
                    """
                    UPDATE public.pipeline_active_generation
                    SET run_id = :target_run_id, activated_at = now()
                    WHERE singleton = true
                    """
                ),
                {"target_run_id": target_id},
            )
        return {
            "run_id": target_id,
            "status": "active",
            "staging_schema": target["staging_schema"],
            "rolled_back_run_id": active["run_id"],
        }

    def list_cleanup_candidates(self, keep: int) -> list[dict]:
        if keep < 0:
            raise ValueError("A retenção não pode ser negativa.")
        with self.engine.connect() as connection:
            rows = connection.execute(
                text(
                    """
                    WITH protected AS (
                        SELECT a.run_id
                        FROM public.pipeline_active_generation a
                        UNION
                        SELECT r.previous_run_id
                        FROM public.pipeline_active_generation a
                        JOIN public.pipeline_runs r ON r.run_id = a.run_id
                        WHERE r.previous_run_id IS NOT NULL
                    ), eligible AS (
                        SELECT r.run_id, r.status, r.staging_schema, r.created_at,
                               row_number() OVER (ORDER BY r.created_at DESC) AS retention_position
                        FROM public.pipeline_runs r
                        WHERE r.status IN ('superseded', 'rolled_back', 'failed')
                          AND NOT EXISTS (
                              SELECT 1 FROM protected p WHERE p.run_id = r.run_id
                          )
                    )
                    SELECT run_id, status, staging_schema, created_at
                    FROM eligible
                    WHERE retention_position > :keep
                    ORDER BY created_at
                    """
                ),
                {"keep": keep},
            ).mappings().all()
        return [dict(row) for row in rows]

    def delete_generation(self, run_id: str) -> dict:
        with self.engine.begin() as connection:
            row = connection.execute(
                text(
                    """
                    SELECT r.status, r.staging_schema
                    FROM public.pipeline_runs r
                    WHERE r.run_id = :run_id
                    FOR UPDATE
                    """
                ),
                {"run_id": run_id},
            ).mappings().first()
            if not row:
                raise RuntimeError(f"Execução não encontrada: {run_id}")
            if row["status"] not in {"superseded", "rolled_back", "failed"}:
                raise RuntimeError("A geração não está elegível para limpeza.")
            active = connection.execute(
                text(
                    """
                    SELECT 1 FROM public.pipeline_active_generation
                    WHERE run_id = :run_id
                    """
                ),
                {"run_id": run_id},
            ).scalar()
            if active:
                raise RuntimeError("A geração ativa não pode ser removida.")
            schema = validate_staging_schema(row["staging_schema"])
            connection.execute(text(f'DROP SCHEMA "{schema}" CASCADE'))
            connection.execute(
                text("DELETE FROM public.pipeline_runs WHERE run_id = :run_id"),
                {"run_id": run_id},
            )
        return {"run_id": run_id, "staging_schema": schema, "status": "deleted"}
