from __future__ import annotations

import json
import os
from datetime import date, datetime
from pathlib import Path
import tempfile
from typing import Callable

from sqlalchemy.engine import Engine
from sqlalchemy import text

from geografia.snapshots import DEFAULT_SOURCE_DESCRIPTION, DEFAULT_SOURCE_MODE
from .models import sha256_file
from .artifacts import relative_artifact_location
from .registry import PipelineRegistry
from .staging import validate_staging_schema


LOAD_STEP = "load_empenhos"
EMBEDDINGS_STEP = "generate_embeddings"
DISTANCES_STEP = "generate_distances"
GROUPS_STEP = "generate_fraud_groups"
VARIABILITY_GEOGRAPHY_STEP = "generate_variability_geography"
OVERPRICE_GEOGRAPHY_STEP = "generate_overprice_geography"
VALIDATION_STEP = "validate_artifacts"
VIEWS_STEP = "refresh_materialized_views"


def ensure_semantic_search_indexes(engine: Engine, schema: str) -> None:
    """Cria os índices vetoriais depois de a geração de embeddings terminar."""
    schema = validate_staging_schema(schema)
    quoted = f'"{schema}"'
    with engine.begin() as connection:
        connection.execute(text(f"""
            CREATE UNIQUE INDEX IF NOT EXISTS idx_empenho_embeddings_id_empenho_uk
            ON {quoted}.empenho_embeddings (id_empenho)
            WHERE id_empenho IS NOT NULL
        """))
        connection.execute(text(f"""
            CREATE INDEX IF NOT EXISTS idx_empenho_embeddings_cosine
            ON {quoted}.empenho_embeddings
            USING ivfflat (embedding public.vector_cosine_ops)
            WITH (lists = 100)
        """))
        connection.execute(text(f"ANALYZE {quoted}.empenho_embeddings"))


def json_default(value):
    if isinstance(value, (date, datetime)):
        return value.isoformat()
    raise TypeError(f"Tipo não serializável: {type(value).__name__}")


def write_json_atomic(path: Path, payload: dict) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    descriptor, temporary = tempfile.mkstemp(dir=path.parent, suffix=".json.tmp")
    try:
        with os.fdopen(descriptor, "w", encoding="utf-8") as output:
            json.dump(
                payload,
                output,
                ensure_ascii=False,
                indent=2,
                default=json_default,
            )
            output.write("\n")
            output.flush()
            os.fsync(output.fileno())
        os.replace(temporary, path)
    finally:
        if os.path.exists(temporary):
            os.unlink(temporary)


def persist_indicator_snapshot(
    engine: Engine,
    *,
    schema: str,
    year: int,
    report: dict,
    source_sha256: str | None,
    max_freshness_days: int,
    policy_version: str,
    artifact_checksum: str | None,
    indicator: str = "fracionamento",
    source_mode: str = DEFAULT_SOURCE_MODE,
    source_description: str = DEFAULT_SOURCE_DESCRIPTION,
) -> dict:
    """Persiste a referência temporal usada por um indicador territorial."""
    schema = validate_staging_schema(schema)
    quoted = f'"{schema}"'
    period_start = date.fromisoformat(str(report.get("data_inicio", f"{year}-01-01"))[:10])
    period_end = date.fromisoformat(str(report.get("data_fim", f"{year}-12-31"))[:10])
    metadata = {
        "artifact_checksum": artifact_checksum,
        "filtragem_ativa": bool(report.get("filtragem_ativa", False)),
        "parametros": report.get("parametros", {}),
        "modo_fonte": source_mode,
        "descricao_fonte": source_description,
    }
    with engine.begin() as connection:
        source = connection.execute(
            text(f"""
                SELECT
                    min(dtempenho)::date AS periodo_observado_inicio,
                    max(dtempenho)::date AS data_referencia,
                    count(*) AS registros_fonte
                FROM {quoted}.empenhos
                WHERE ano = :ano
                  AND dtempenho BETWEEN :periodo_inicio AND :periodo_fim
            """),
            {
                "ano": int(year),
                "periodo_inicio": period_start,
                "periodo_fim": period_end,
            },
        ).mappings().one()
        metadata["periodo_observado_inicio"] = (
            source["periodo_observado_inicio"].isoformat()
            if source["periodo_observado_inicio"] else None
        )
        metadata["periodo_observado_fim"] = (
            source["data_referencia"].isoformat() if source["data_referencia"] else None
        )
        row = connection.execute(
            text(f"""
                INSERT INTO {quoted}.indicador_snapshots (
                    indicador, ano, periodo_inicio, periodo_fim,
                    data_referencia, extraido_em, processado_em,
                    max_defasagem_dias, politica_versao,
                    registros_fonte, source_sha256, metadata
                ) VALUES (
                    :indicador, :ano, :periodo_inicio, :periodo_fim,
                    :data_referencia, NULL, now(),
                    :max_defasagem_dias, :politica_versao,
                    :registros_fonte, :source_sha256, CAST(:metadata AS jsonb)
                )
                ON CONFLICT (indicador, ano) DO UPDATE SET
                    periodo_inicio = EXCLUDED.periodo_inicio,
                    periodo_fim = EXCLUDED.periodo_fim,
                    data_referencia = EXCLUDED.data_referencia,
                    extraido_em = EXCLUDED.extraido_em,
                    processado_em = now(),
                    max_defasagem_dias = EXCLUDED.max_defasagem_dias,
                    politica_versao = EXCLUDED.politica_versao,
                    registros_fonte = EXCLUDED.registros_fonte,
                    source_sha256 = EXCLUDED.source_sha256,
                    metadata = EXCLUDED.metadata
                RETURNING indicador, ano, periodo_inicio, periodo_fim,
                          data_referencia, processado_em, max_defasagem_dias,
                          politica_versao, registros_fonte, source_sha256
            """),
            {
                "ano": int(year),
                "indicador": indicator,
                "periodo_inicio": period_start,
                "periodo_fim": period_end,
                "data_referencia": source["data_referencia"],
                "max_defasagem_dias": int(max_freshness_days),
                "politica_versao": policy_version,
                "registros_fonte": int(source["registros_fonte"] or 0),
                "source_sha256": source_sha256,
                "metadata": json.dumps(metadata, ensure_ascii=False),
            },
        ).mappings().one()
    return dict(row)


def execute_variability_geography_step(
    registry: PipelineRegistry,
    engine: Engine,
    run_id: str,
    *,
    geojson_path: Path,
    aliases_path: Path,
    consolidator: Callable,
) -> dict:
    """Consolida variabilidade por município com checkpoint anual."""
    run = registry.get_run(run_id)
    step_status = {item["step_name"]: item["status"] for item in run["steps"]}
    if step_status.get(EMBEDDINGS_STEP) != "completed":
        raise RuntimeError("A consolidação territorial exige embeddings concluídos.")
    parameters = run["parameters"]
    registry.start_step(run_id, VARIABILITY_GEOGRAPHY_STEP)
    input_count = 0
    output_count = 0
    reports = []
    try:
        for year in parameters["years"]:
            unit_key = str(year)
            if registry.work_unit_completed(run_id, VARIABILITY_GEOGRAPHY_STEP, unit_key):
                output_count += registry.work_unit_output_count(
                    run_id, VARIABILITY_GEOGRAPHY_STEP, unit_key
                )
                continue
            registry.start_work_unit(run_id, VARIABILITY_GEOGRAPHY_STEP, unit_key)
            try:
                report = consolidator(
                    engine,
                    schema=run["staging_schema"],
                    year=int(year),
                    geojson_path=geojson_path,
                    aliases_path=aliases_path,
                    min_n=int(parameters.get("variability_min_group", 5)),
                    max_n=int(parameters.get("variability_max_group", 50)),
                )
                analyzed = int(report.get("empenhos_analisados", 0))
                municipalities = int(report.get("municipios", 0))
                persist_indicator_snapshot(
                    engine,
                    schema=run["staging_schema"],
                    year=int(year),
                    report=report,
                    source_sha256=run.get("source_sha256"),
                    max_freshness_days=int(parameters.get("geography_freshness_days", 90)),
                    policy_version=str(
                        parameters.get("geography_freshness_policy", "geografia-frescor-v1")
                    ),
                    source_mode=str(parameters.get("geography_source_mode", DEFAULT_SOURCE_MODE)),
                    source_description=str(parameters.get(
                        "geography_source_description", DEFAULT_SOURCE_DESCRIPTION,
                    )),
                    artifact_checksum=None,
                    indicator="variabilidade",
                )
                registry.complete_work_unit(
                    run_id, VARIABILITY_GEOGRAPHY_STEP, unit_key, analyzed, municipalities
                )
                input_count += analyzed
                output_count += municipalities
                reports.append(report)
            except Exception as exc:
                registry.fail_work_unit(
                    run_id, VARIABILITY_GEOGRAPHY_STEP, unit_key, str(exc)
                )
                raise
        result = {"input_count": input_count, "output_count": output_count, "reports": reports}
        registry.complete_step(run_id, VARIABILITY_GEOGRAPHY_STEP, result)
        return result
    except Exception as exc:
        registry.fail_step(run_id, VARIABILITY_GEOGRAPHY_STEP, str(exc))
        raise


def execute_overprice_geography_step(
    registry: PipelineRegistry,
    engine: Engine,
    run_id: str,
    *,
    geojson_path: Path,
    aliases_path: Path,
    consolidator: Callable,
) -> dict:
    """Consolida sinalizações de sobrepreço por município e exercício."""
    run = registry.get_run(run_id)
    step_status = {item["step_name"]: item["status"] for item in run["steps"]}
    if step_status.get(EMBEDDINGS_STEP) != "completed":
        raise RuntimeError("A consolidação territorial de sobrepreço exige embeddings concluídos.")
    parameters = run["parameters"]
    registry.start_step(run_id, OVERPRICE_GEOGRAPHY_STEP)
    input_count = 0
    output_count = 0
    reports = []
    try:
        for year in parameters["years"]:
            unit_key = str(year)
            if registry.work_unit_completed(run_id, OVERPRICE_GEOGRAPHY_STEP, unit_key):
                output_count += registry.work_unit_output_count(
                    run_id, OVERPRICE_GEOGRAPHY_STEP, unit_key
                )
                continue
            registry.start_work_unit(run_id, OVERPRICE_GEOGRAPHY_STEP, unit_key)
            try:
                report = consolidator(
                    engine,
                    schema=run["staging_schema"],
                    year=int(year),
                    geojson_path=geojson_path,
                    aliases_path=aliases_path,
                    max_distance=float(parameters.get("overprice_max_distance", 0.30)),
                    reference_limit=int(parameters.get("overprice_reference_limit", 200)),
                    min_sample=int(parameters.get("overprice_min_sample", 20)),
                    min_distinct_values=int(
                        parameters.get("overprice_min_distinct_values", 4)
                    ),
                    iqr_multiplier=float(parameters.get("overprice_iqr_multiplier", 1.5)),
                )
                pivots = int(report.get("pivos_elegiveis", 0))
                municipalities = int(report.get("municipios", 0))
                persist_indicator_snapshot(
                    engine,
                    schema=run["staging_schema"],
                    year=int(year),
                    report=report,
                    source_sha256=run.get("source_sha256"),
                    max_freshness_days=int(parameters.get("geography_freshness_days", 90)),
                    policy_version=str(
                        parameters.get("geography_freshness_policy", "geografia-frescor-v1")
                    ),
                    source_mode=str(parameters.get("geography_source_mode", DEFAULT_SOURCE_MODE)),
                    source_description=str(parameters.get(
                        "geography_source_description", DEFAULT_SOURCE_DESCRIPTION,
                    )),
                    artifact_checksum=None,
                    indicator="sobrepreco",
                )
                registry.complete_work_unit(
                    run_id, OVERPRICE_GEOGRAPHY_STEP, unit_key, pivots, municipalities
                )
                input_count += pivots
                output_count += municipalities
                reports.append(report)
            except Exception as exc:
                registry.fail_work_unit(run_id, OVERPRICE_GEOGRAPHY_STEP, unit_key, str(exc))
                raise
        result = {"input_count": input_count, "output_count": output_count, "reports": reports}
        registry.complete_step(run_id, OVERPRICE_GEOGRAPHY_STEP, result)
        return result
    except Exception as exc:
        registry.fail_step(run_id, OVERPRICE_GEOGRAPHY_STEP, str(exc))
        raise


class RegistryCheckpoint:
    def __init__(self, registry: PipelineRegistry, run_id: str, step_name: str):
        self.registry = registry
        self.run_id = run_id
        self.step_name = step_name

    def is_completed(self, unit_key: str) -> bool:
        return self.registry.work_unit_completed(self.run_id, self.step_name, unit_key)

    def has_completed(self) -> bool:
        return self.registry.has_completed_work_units(self.run_id, self.step_name)

    def start(self, unit_key: str) -> None:
        self.registry.start_work_unit(self.run_id, self.step_name, unit_key)

    def complete(self, unit_key: str, input_count: int, output_count: int) -> None:
        self.registry.complete_work_unit(
            self.run_id, self.step_name, unit_key, input_count, output_count
        )

    def fail(self, unit_key: str, error: str) -> None:
        self.registry.fail_work_unit(self.run_id, self.step_name, unit_key, error)


def execute_load_step(
    registry: PipelineRegistry,
    engine: Engine,
    run_id: str,
    *,
    loader: Callable,
) -> dict:
    run = registry.get_run(run_id)
    if run is None:
        raise RuntimeError(f"Execução não encontrada: {run_id}")

    source = Path(run["source_path"])
    if not source.is_file():
        raise RuntimeError(f"Arquivo de entrada não encontrado: {source}")
    current_hash = sha256_file(source)
    if current_hash != run["source_sha256"]:
        raise RuntimeError("O arquivo de entrada mudou desde a criação da execução.")

    checkpoint = RegistryCheckpoint(registry, run_id, LOAD_STEP)
    batch_size = int(run.get("parameters", {}).get("load_batch_size", 5000))
    registry.start_step(run_id, LOAD_STEP)
    try:
        result = loader(
            [
                "--input",
                str(source),
                "--schema",
                run["staging_schema"],
                "--truncate-empenhos",
                "--ensure-indexes",
                "--batch-size",
                str(batch_size),
            ],
            db_engine=engine,
            checkpoint=checkpoint,
        )
        registry.complete_step(run_id, LOAD_STEP, result)
        return result
    except Exception as exc:
        registry.fail_step(run_id, LOAD_STEP, str(exc))
        raise


def execute_embeddings_step(
    registry: PipelineRegistry,
    engine: Engine,
    run_id: str,
    *,
    generator: Callable,
) -> dict:
    run = registry.get_run(run_id)
    if run is None:
        raise RuntimeError(f"Execução não encontrada: {run_id}")
    step_status = {step["step_name"]: step["status"] for step in run["steps"]}
    if step_status.get(LOAD_STEP) != "completed":
        raise RuntimeError("A carga de empenhos deve ser concluída antes dos embeddings.")

    reduced_path = run["parameters"].get("reduced_embeds")
    reduced_hash = run["parameters"].get("reduced_embeds_sha256")
    if not reduced_path or not reduced_hash:
        raise RuntimeError("A execução não registra o arquivo de projeções reduzidas.")
    reduced = Path(reduced_path)
    if not reduced.is_file() or sha256_file(reduced) != reduced_hash:
        raise RuntimeError("O arquivo de projeções reduzidas está ausente ou foi alterado.")

    arguments = [
        "--schema",
        run["staging_schema"],
        "--reduced-embeds",
        str(reduced),
        "--batch-size",
        str(run["parameters"].get("embedding_batch_size", 128)),
    ]
    model = run["parameters"].get("model")
    framework = run["parameters"].get("framework", "huggingface")
    arguments.extend(["--framework", framework])
    model_revision = run["parameters"].get("model_revision")
    if model_revision:
        arguments.extend(["--model-revision", model_revision])
    if model and framework == "huggingface":
        arguments.extend(["--model", model])

    checkpoint = RegistryCheckpoint(registry, run_id, EMBEDDINGS_STEP)
    registry.start_step(run_id, EMBEDDINGS_STEP)
    try:
        generated = generator(arguments, db_engine=engine, checkpoint=checkpoint)
        ensure_semantic_search_indexes(engine, run["staging_schema"])
        result = {
            "status": "completed",
            "schema": run["staging_schema"],
            "output_count": generated,
            "model": model,
            "framework": framework,
            "model_revision": model_revision,
        }
        registry.complete_step(run_id, EMBEDDINGS_STEP, result)
        return result
    except Exception as exc:
        registry.fail_step(run_id, EMBEDDINGS_STEP, str(exc))
        raise


def execute_distances_step(
    registry: PipelineRegistry,
    engine: Engine,
    run_id: str,
    *,
    generator: Callable,
) -> dict:
    run = registry.get_run(run_id)
    if run is None:
        raise RuntimeError(f"Execução não encontrada: {run_id}")
    step_status = {step["step_name"]: step["status"] for step in run["steps"]}
    if step_status.get(EMBEDDINGS_STEP) != "completed":
        raise RuntimeError("A geração de embeddings deve ser concluída antes das distâncias.")

    parameters = run["parameters"]
    arguments = [
        "--schema", run["staging_schema"],
        "--anos", *[str(year) for year in parameters["years"]],
        "--batch-size", str(parameters.get("distance_batch_size", 100000)),
        "--block-size", str(parameters.get("distance_block_size", 500)),
    ]
    window = parameters.get("distance_window_days")
    if window is not None:
        arguments.extend(["--janela-dias", str(window)])

    checkpoint = RegistryCheckpoint(registry, run_id, DISTANCES_STEP)
    registry.start_step(run_id, DISTANCES_STEP)
    try:
        result = generator(arguments, db_engine=engine, checkpoint=checkpoint)
        registry.complete_step(run_id, DISTANCES_STEP, result)
        return result
    except Exception as exc:
        registry.fail_step(run_id, DISTANCES_STEP, str(exc))
        raise


def execute_views_step(
    registry: PipelineRegistry,
    engine: Engine,
    run_id: str,
) -> dict:
    run = registry.get_run(run_id)
    if run is None:
        raise RuntimeError(f"Execução não encontrada: {run_id}")
    step_status = {step["step_name"]: step["status"] for step in run["steps"]}
    if step_status.get(EMBEDDINGS_STEP) != "completed":
        raise RuntimeError("Os embeddings devem ser concluídos antes da view materializada.")
    schema = validate_staging_schema(run["staging_schema"])
    quoted = f'"{schema}"'

    registry.start_step(run_id, VIEWS_STEP)
    try:
        with engine.begin() as connection:
            connection.execute(text(f"DROP MATERIALIZED VIEW IF EXISTS {quoted}.empenhos_por_ano"))
            connection.execute(text(f"""
                CREATE MATERIALIZED VIEW {quoted}.empenhos_por_ano AS
                SELECT e.ano, e.idempenho, e.ente, e.idunid, e.elemdespesatce,
                       e.credor, e.cnpjraiz, e.cpfcnpjcredorqtnrs,
                       e.cpfcnpjcredor, e.vlr_empenhado, e.dtempenho,
                       e.historico, e.nrlicitacao, e.idcontrato,
                       emb.embedding, emb.embedding_array
                FROM {quoted}.empenhos e
                LEFT JOIN {quoted}.empenho_embeddings emb
                  ON e.idempenho = emb.idempenho
            """))
            connection.execute(text(
                f"CREATE INDEX idx_empenhos_ano ON {quoted}.empenhos_por_ano (ano)"
            ))
            connection.execute(text(
                f"CREATE INDEX idx_empenhos_idempenho ON {quoted}.empenhos_por_ano (idempenho)"
            ))
            connection.execute(text(f"""
                CREATE INDEX idx_empenhos_ente_unid_elem_data
                ON {quoted}.empenhos_por_ano (ente, idunid, elemdespesatce, dtempenho)
            """))
            connection.execute(text(f"""
                CREATE INDEX idx_empenhos_valor_limiar
                ON {quoted}.empenhos_por_ano (ano, idunid, elemdespesatce, dtempenho)
                WHERE vlr_empenhado <= 8000
            """))
            connection.execute(text(f"ANALYZE {quoted}.empenhos_por_ano"))
            rows = connection.execute(
                text(f"SELECT count(*) FROM {quoted}.empenhos_por_ano")
            ).scalar_one()
        result = {
            "status": "completed",
            "schema": schema,
            "output_count": int(rows),
        }
        registry.complete_step(run_id, VIEWS_STEP, result)
        return result
    except Exception as exc:
        registry.fail_step(run_id, VIEWS_STEP, str(exc))
        raise


def execute_groups_step(
    registry: PipelineRegistry,
    engine: Engine,
    run_id: str,
    *,
    run_dir: Path,
    artifacts_dir: Path,
    generator: Callable,
) -> dict:
    run = registry.get_run(run_id)
    if run is None:
        raise RuntimeError(f"Execução não encontrada: {run_id}")
    step_status = {step["step_name"]: step["status"] for step in run["steps"]}
    if step_status.get(DISTANCES_STEP) != "completed":
        raise RuntimeError("As distâncias devem ser concluídas antes dos grupos.")

    parameters = run["parameters"]
    policy = parameters.get("nature_policy")
    policy_hash = parameters.get("nature_policy_sha256")
    if parameters.get("filter_nature"):
        policy_path = Path(policy) if policy else None
        if not policy_path or not policy_path.is_file() or sha256_file(policy_path) != policy_hash:
            raise RuntimeError("A política de natureza está ausente ou foi alterada.")

    artifacts_dir.mkdir(parents=True, exist_ok=True)
    registry.start_step(run_id, GROUPS_STEP)
    reports = []
    output_count = 0
    try:
        for year in parameters["years"]:
            unit_key = str(year)
            if registry.work_unit_completed(run_id, GROUPS_STEP, unit_key):
                output_count += registry.work_unit_output_count(run_id, GROUPS_STEP, unit_key)
                continue
            registry.start_work_unit(run_id, GROUPS_STEP, unit_key)
            arguments = [
                "--schema", run["staging_schema"],
                "--ano", str(year),
                "--valor_limiar", str(parameters.get("fraud_value_threshold", 8000)),
                "--janela_dias", str(parameters.get("fraud_window_days", 60)),
                "--sim_limiar", str(parameters.get("fraud_similarity_threshold", 0.85)),
                "--min_cluster", str(parameters.get("fraud_min_cluster", 3)),
                "--n_jobs", str(parameters.get("fraud_jobs", -1)),
            ]
            if parameters.get("filter_nature"):
                arguments.extend(["--filtrar_natureza", "--politica_natureza", str(policy)])
            try:
                report = generator(
                    arguments,
                    db_engine=engine,
                    output_dir=artifacts_dir,
                )
                artifact = Path(report["artifact"])
                rows = int(report.get("linhas_resultado", 0))
                location = relative_artifact_location(artifact, run_dir)
                artifact_checksum = sha256_file(artifact)
                registry.register_artifact(
                    run_id,
                    f"fraud_groups_{year}",
                    "parquet",
                    location,
                    checksum=artifact_checksum,
                    row_count=rows,
                    metadata={**report, "artifact": location},
                )
                persist_indicator_snapshot(
                    engine,
                    schema=run["staging_schema"],
                    year=int(year),
                    report=report,
                    source_sha256=run.get("source_sha256"),
                    max_freshness_days=int(
                        parameters.get("geography_freshness_days", 90)
                    ),
                    policy_version=str(
                        parameters.get(
                            "geography_freshness_policy", "geografia-frescor-v1"
                        )
                    ),
                    source_mode=str(parameters.get("geography_source_mode", DEFAULT_SOURCE_MODE)),
                    source_description=str(parameters.get(
                        "geography_source_description", DEFAULT_SOURCE_DESCRIPTION,
                    )),
                    artifact_checksum=artifact_checksum,
                )
                registry.complete_work_unit(
                    run_id, GROUPS_STEP, unit_key,
                    int(report.get("total_depois", 0)), rows,
                )
            except Exception as exc:
                registry.fail_work_unit(run_id, GROUPS_STEP, unit_key, str(exc))
                raise
            reports.append(report)
            output_count += rows
        result = {
            "status": "completed",
            "schema": run["staging_schema"],
            "years": list(parameters["years"]),
            "output_count": output_count,
            "reports": reports,
        }
        registry.complete_step(run_id, GROUPS_STEP, result)
        return result
    except Exception as exc:
        registry.fail_step(run_id, GROUPS_STEP, str(exc))
        raise


def execute_validation_step(
    registry: PipelineRegistry,
    engine: Engine,
    run_id: str,
    *,
    run_dir: Path,
    report_path: Path,
    artifacts_dir: Path,
    geojson_path: Path,
    aliases_path: Path,
    validator: Callable,
) -> dict:
    run = registry.get_run(run_id)
    if run is None:
        raise RuntimeError(f"Execução não encontrada: {run_id}")
    step_status = {step["step_name"]: step["status"] for step in run["steps"]}
    if step_status.get(VARIABILITY_GEOGRAPHY_STEP) != "completed":
        raise RuntimeError(
            "A consolidação geográfica da variabilidade deve ser concluída antes da validação."
        )
    if step_status.get(OVERPRICE_GEOGRAPHY_STEP) != "completed":
        raise RuntimeError(
            "A consolidação geográfica do sobrepreço deve ser concluída antes da validação."
        )

    registry.start_step(run_id, VALIDATION_STEP)
    try:
        report = validator(
            engine,
            run,
            registry.get_work_units(run_id),
            registry.get_artifacts(run_id),
            artifacts_dir=artifacts_dir,
            geojson_path=geojson_path,
            aliases_path=aliases_path,
        )
        write_json_atomic(report_path, report)
        registry.register_artifact(
            run_id,
            "validation_report",
            "json",
            relative_artifact_location(report_path, run_dir),
            checksum=sha256_file(report_path),
            metadata={"valid": report["valid"], "errors": report["errors"]},
        )
        if not report["valid"]:
            raise RuntimeError(
                "Validação reprovada: " + "; ".join(report["errors"][:10])
            )
        result = {
            "status": "completed",
            "valid": True,
            "output_count": len(report.get("artifacts", {})) + 1,
            "report": str(report_path.resolve()),
        }
        registry.complete_step(run_id, VALIDATION_STEP, result)
        registry.mark_validated(run_id)
        return report
    except Exception as exc:
        registry.fail_step(run_id, VALIDATION_STEP, str(exc))
        raise
