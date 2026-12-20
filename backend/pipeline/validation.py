"""Validação cruzada do banco, checkpoints e artefatos de uma geração."""

from __future__ import annotations

from datetime import datetime, timezone
import json
from pathlib import Path
from typing import Any

import pandas as pd
import pyarrow.parquet as pq
from sqlalchemy import text
from sqlalchemy.engine import Engine

from geografia.indicadores import CatalogoMunicipios

from .models import sha256_file
from .artifacts import resolve_artifact_location
from .staging import validate_staging_schema


def distance_group_key(year: int, entity: Any, unit_id: Any, element: Any) -> str:
    return json.dumps(
        [int(year), str(entity), int(unit_id), str(element)],
        ensure_ascii=False,
        separators=(",", ":"),
    )


def collect_database_metrics(engine: Engine, schema: str, years: list[int]) -> dict:
    schema = validate_staging_schema(schema)
    quoted = f'"{schema}"'
    parameters = {"years": years}
    with engine.connect() as connection:
        summary = connection.execute(
            text(f"""
                SELECT
                    count(*) AS empenhos,
                    count(emb.idempenho) AS embeddings,
                    count(*) FILTER (WHERE emb.idempenho IS NULL) AS missing_embeddings,
                    count(*) FILTER (
                        WHERE emb.idempenho IS NOT NULL
                          AND (emb.embedding_array IS NULL OR cardinality(emb.embedding_array) <> 384)
                    ) AS invalid_embeddings
                FROM {quoted}.empenhos e
                LEFT JOIN {quoted}.empenho_embeddings emb ON emb.id_empenho = e.id
                WHERE e.ano = ANY(:years)
            """),
            parameters,
        ).mappings().one()
        orphan_embeddings = connection.execute(
            text(f"""
                SELECT count(*)
                FROM {quoted}.empenho_embeddings emb
                LEFT JOIN {quoted}.empenhos e ON e.id = emb.id_empenho
                WHERE e.id IS NULL
            """)
        ).scalar_one()
        model_metadata = connection.execute(
            text(f"""
                SELECT model_name, model_revision, model_artifact_sha256,
                       framework, dimension, normalization_spec,
                       metadata_schema_version, source, generated_at
                FROM {quoted}.embedding_model_metadata
            """)
        ).mappings().all()
        invalid_distances = connection.execute(
            text(f"""
                SELECT count(*)
                FROM {quoted}.empenho_distancias d
                LEFT JOIN {quoted}.empenhos e1 ON e1.id = d.id_empenho_1
                LEFT JOIN {quoted}.empenhos e2 ON e2.id = d.id_empenho_2
                WHERE d.ano = ANY(:years)
                  AND (
                    d.id_empenho_1 IS NULL OR d.id_empenho_2 IS NULL
                    OR e1.id IS NULL OR e2.id IS NULL
                    OR d.id_empenho_1 = d.id_empenho_2
                    OR d.similaridade < -1 OR d.similaridade > 1
                  )
            """),
            parameters,
        ).scalar_one()
        group_rows = connection.execute(
            text(f"""
                SELECT DISTINCT e.ano, e.ente, e.idunid, e.elemdespesatce
                FROM {quoted}.empenhos e
                JOIN {quoted}.empenho_embeddings emb ON emb.id_empenho = e.id
                WHERE e.ano = ANY(:years) AND emb.embedding_array IS NOT NULL
                  AND e.ente IS NOT NULL AND e.idunid IS NOT NULL
                  AND e.elemdespesatce IS NOT NULL
            """),
            parameters,
        ).all()
        cluster_rows = connection.execute(
            text(f"""
                SELECT ano, count(*) AS rows
                FROM {quoted}.clusters_fracionamento
                WHERE ano = ANY(:years)
                GROUP BY ano
            """),
            parameters,
        ).all()
        autocomplete = connection.execute(
            text(f"""
                SELECT
                    (SELECT count(*) FROM {quoted}.autocomplete_credores)
                        AS credores_catalogo,
                    (SELECT count(DISTINCT btrim(credor))
                     FROM {quoted}.empenhos
                     WHERE credor IS NOT NULL AND btrim(credor) <> '')
                        AS credores_esperados,
                    (SELECT count(*) FROM {quoted}.autocomplete_elementos)
                        AS elementos_catalogo,
                    (
                        (SELECT count(DISTINCT btrim(elemdespesatce))
                         FROM {quoted}.empenhos
                         WHERE elemdespesatce IS NOT NULL
                           AND btrim(elemdespesatce) <> '')
                        +
                        (SELECT count(DISTINCT (btrim(unidade), btrim(elemdespesatce)))
                         FROM {quoted}.empenhos
                         WHERE unidade IS NOT NULL AND btrim(unidade) <> ''
                           AND elemdespesatce IS NOT NULL
                           AND btrim(elemdespesatce) <> '')
                    ) AS elementos_esperados,
                    (
                        (SELECT count(*) FROM {quoted}.autocomplete_credores
                         WHERE valor_normalizado = '' OR frequencia <= 0)
                        +
                        (SELECT count(*) FROM {quoted}.autocomplete_elementos
                         WHERE valor_normalizado = '' OR frequencia <= 0)
                    ) AS autocomplete_invalidos
            """)
        ).mappings().one()
        snapshots = connection.execute(
            text(f"""
                SELECT indicador, ano, periodo_inicio, periodo_fim,
                       data_referencia, processado_em, max_defasagem_dias,
                       politica_versao, registros_fonte, source_sha256, metadata
                FROM {quoted}.indicador_snapshots
                WHERE indicador IN ('fracionamento', 'variabilidade', 'sobrepreco')
                  AND ano = ANY(:years)
                ORDER BY indicador, ano
            """),
            parameters,
        ).mappings().all()
        variability_rows = connection.execute(
            text(f"""
                SELECT ano, count(*) AS municipios,
                       COALESCE(sum(grupos_analisados), 0) AS grupos,
                       COALESCE(sum(pares_analisados), 0) AS pares
                FROM {quoted}.variabilidade_geografica
                WHERE ano = ANY(:years)
                GROUP BY ano ORDER BY ano
            """),
            parameters,
        ).mappings().all()
        variability_group_rows = connection.execute(
            text(f"""
                SELECT ano, count(*) AS grupos
                FROM {quoted}.variabilidade_geografica_grupos
                WHERE ano = ANY(:years)
                GROUP BY ano ORDER BY ano
            """),
            parameters,
        ).mappings().all()
        overprice_rows = connection.execute(
            text(f"""
                SELECT ano, count(*) AS municipios,
                       COALESCE(sum(pivos_elegiveis), 0) AS pivos_elegiveis,
                       COALESCE(sum(pivos_amostra_suficiente), 0) AS pivos_suficientes,
                       COALESCE(sum(sinalizacoes), 0) AS sinalizacoes,
                       COALESCE(sum(valor_sinalizado), 0) AS valor_sinalizado
                FROM {quoted}.sobrepreco_geografico
                WHERE ano = ANY(:years)
                GROUP BY ano ORDER BY ano
            """),
            parameters,
        ).mappings().all()
        overprice_detail_rows = connection.execute(
            text(f"""
                SELECT ano, count(*) AS sinalizacoes,
                       COALESCE(sum(valor), 0) AS valor_sinalizado
                FROM {quoted}.sobrepreco_geografico_sinalizacoes
                WHERE ano = ANY(:years)
                GROUP BY ano ORDER BY ano
            """),
            parameters,
        ).mappings().all()

    return {
        **{key: int(value or 0) for key, value in dict(summary).items()},
        "orphan_embeddings": int(orphan_embeddings or 0),
        "invalid_distances": int(invalid_distances or 0),
        "embedding_model_metadata": [dict(item) for item in model_metadata],
        "distance_group_keys": sorted(
            distance_group_key(year, entity, unit_id, element)
            for year, entity, unit_id, element in group_rows
        ),
        "cluster_rows_by_year": {str(year): int(rows) for year, rows in cluster_rows},
        **{key: int(value or 0) for key, value in dict(autocomplete).items()},
        "indicator_snapshots": [
            {
                key: value.isoformat() if hasattr(value, "isoformat") else value
                for key, value in dict(item).items()
            }
            for item in snapshots
        ],
        "variability_by_year": {
            str(item["ano"]): {
                "municipios": int(item["municipios"] or 0),
                "grupos": int(item["grupos"] or 0),
                "pares": int(item["pares"] or 0),
            }
            for item in variability_rows
        },
        "variability_group_rows_by_year": {
            str(item["ano"]): int(item["grupos"] or 0)
            for item in variability_group_rows
        },
        "overprice_by_year": {
            str(item["ano"]): {
                "municipios": int(item["municipios"] or 0),
                "pivos_elegiveis": int(item["pivos_elegiveis"] or 0),
                "pivos_suficientes": int(item["pivos_suficientes"] or 0),
                "sinalizacoes": int(item["sinalizacoes"] or 0),
                "valor_sinalizado": float(item["valor_sinalizado"] or 0),
            }
            for item in overprice_rows
        },
        "overprice_details_by_year": {
            str(item["ano"]): {
                "sinalizacoes": int(item["sinalizacoes"] or 0),
                "valor_sinalizado": float(item["valor_sinalizado"] or 0),
            }
            for item in overprice_detail_rows
        },
    }


def inspect_artifacts(
    artifacts: list[dict],
    run_id: str,
    years: list[int],
    expected_directory: Path,
    geojson_path: Path,
    aliases_path: Path,
) -> dict:
    by_name = {item["artifact_name"]: item for item in artifacts}
    catalog = CatalogoMunicipios.carregar(geojson_path, aliases_path)
    inspections = {}
    for year in years:
        name = f"fraud_groups_{year}"
        record = by_name.get(name)
        item = {"artifact_name": name, "exists": False, "errors": []}
        if not record:
            item["errors"].append("artefato não registrado")
            inspections[str(year)] = item
            continue
        run_dir = expected_directory.parents[1]
        path = resolve_artifact_location(
            run_id, record["location"], runs_dir=run_dir.parent
        )
        item["location"] = str(path)
        item["exists"] = path.is_file()
        if not path.is_file():
            item["errors"].append("arquivo não encontrado")
            inspections[str(year)] = item
            continue
        if path.resolve().parent != expected_directory.resolve():
            item["errors"].append("arquivo fora do diretório da execução")
        checksum = sha256_file(path)
        item["checksum"] = checksum
        item["checksum_matches"] = checksum == record.get("checksum")
        if not item["checksum_matches"]:
            item["errors"].append("checksum divergente")
        metadata = pq.read_metadata(path)
        item["rows"] = metadata.num_rows
        item["row_count_matches_registry"] = metadata.num_rows == int(record.get("row_count") or 0)
        if not item["row_count_matches_registry"]:
            item["errors"].append("contagem divergente do registro")
        frame = pd.read_parquet(path, columns=["ente"])
        entities = sorted({str(value) for value in frame["ente"].dropna().unique()})
        unmapped = [entity for entity in entities if catalog.codigo_para_ente(entity) is None]
        item["entities"] = len(entities)
        item["unmapped_entities"] = unmapped
        if unmapped:
            item["errors"].append("entes sem correspondência geográfica")
        inspections[str(year)] = item
    return inspections


def evaluate_validation(
    *,
    run_id: str,
    years: list[int],
    database: dict,
    work_units: list[dict],
    artifact_inspections: dict,
    expected_model: str | None = None,
    expected_framework: str | None = None,
    expected_model_revision: str | None = None,
    expected_model_artifact_sha256: str | None = None,
    expected_normalization: dict | None = None,
    expected_metadata_schema_version: int | None = None,
    expected_freshness_days: int | None = None,
    expected_freshness_policy: str | None = None,
    expected_source_mode: str | None = None,
) -> dict:
    errors = []
    if database["missing_embeddings"]:
        errors.append(f'{database["missing_embeddings"]} empenhos sem embedding')
    if database["invalid_embeddings"]:
        errors.append(f'{database["invalid_embeddings"]} embeddings inválidos')
    if database["orphan_embeddings"]:
        errors.append(f'{database["orphan_embeddings"]} embeddings órfãos')
    if database["embeddings"] != database["empenhos"]:
        errors.append(
            "cobertura de embeddings divergente: "
            f'{database["embeddings"]}/{database["empenhos"]}'
        )
    metadata = database.get("embedding_model_metadata", [])
    if len(metadata) != 1:
        errors.append(f"metadados do modelo possuem {len(metadata)} registros")
    else:
        identity = metadata[0]
        if expected_model and identity.get("model_name") != expected_model:
            errors.append("modelo de embeddings diverge do manifesto")
        if expected_framework and identity.get("framework") != expected_framework:
            errors.append("framework de embeddings diverge do manifesto")
        if expected_model_revision is not None and identity.get("model_revision") != expected_model_revision:
            errors.append("revisão do modelo de embeddings diverge do manifesto")
        if expected_model_artifact_sha256 is not None and identity.get("model_artifact_sha256") != expected_model_artifact_sha256:
            errors.append("hash do artefato do modelo diverge do manifesto")
        if expected_normalization is not None and identity.get("normalization_spec") != expected_normalization:
            errors.append("normalização dos embeddings diverge do manifesto")
        if expected_metadata_schema_version is not None and identity.get("metadata_schema_version") != expected_metadata_schema_version:
            errors.append("versão do contrato de metadados diverge do manifesto")
        if not identity.get("model_revision"):
            errors.append("revisão do modelo de embeddings não foi registrada")
        if identity.get("normalization_spec") is None:
            errors.append("normalização dos embeddings não foi registrada")
        if identity.get("metadata_schema_version") != 1:
            errors.append("contrato de metadados dos embeddings é inválido")
        if identity.get("generated_at") is None:
            errors.append("geração dos embeddings não foi marcada como concluída")
        if identity.get("source") != "geracao":
            errors.append("metadados declarados como legado não podem ativar nova geração")
        if int(identity.get("dimension") or 0) != 384:
            errors.append("dimensão registrada dos embeddings é diferente de 384")
    if database["invalid_distances"]:
        errors.append(f'{database["invalid_distances"]} distâncias inválidas')
    if database.get("credores_catalogo") != database.get("credores_esperados"):
        errors.append(
            "catálogo de credores divergente: "
            f'{database.get("credores_catalogo")}/{database.get("credores_esperados")}'
        )
    if database.get("elementos_catalogo") != database.get("elementos_esperados"):
        errors.append(
            "catálogo de elementos divergente: "
            f'{database.get("elementos_catalogo")}/{database.get("elementos_esperados")}'
        )
    if database.get("autocomplete_invalidos", 0):
        errors.append(
            f'{database["autocomplete_invalidos"]} entradas inválidas no autocomplete'
        )
    snapshots = {
        (item["indicador"], int(item["ano"])): item
        for item in database.get("indicator_snapshots", [])
    }
    missing_snapshots = [
        f"{indicator}:{year}"
        for indicator in ("fracionamento", "variabilidade", "sobrepreco")
        for year in years
        if (indicator, year) not in snapshots
    ]
    if missing_snapshots:
        errors.append(
            "anos sem snapshot temporal: " + ", ".join(map(str, missing_snapshots))
        )
    for (indicator, year), snapshot in snapshots.items():
        if year not in years:
            continue
        if not snapshot.get("data_referencia") and int(snapshot.get("registros_fonte") or 0):
            errors.append(f"{indicator}:{year}: snapshot sem data de referência")
        if (
            expected_freshness_days is not None
            and int(snapshot.get("max_defasagem_dias") or 0) != expected_freshness_days
        ):
            errors.append(f"{indicator}:{year}: prazo de atualização diverge do manifesto")
        if (
            expected_freshness_policy
            and snapshot.get("politica_versao") != expected_freshness_policy
        ):
            errors.append(f"{indicator}:{year}: política de atualização diverge do manifesto")
        snapshot_metadata = snapshot.get("metadata") or {}
        if (
            expected_source_mode
            and snapshot_metadata.get("modo_fonte") != expected_source_mode
        ):
            errors.append(f"{indicator}:{year}: modo da fonte diverge do manifesto")

    batch_summaries = {}
    for step_name in ("load_empenhos", "generate_embeddings"):
        units = [item for item in work_units if item["step_name"] == step_name]
        completed = [item for item in units if item["status"] == "completed"]
        incomplete = sorted(
            item["unit_key"] for item in units if item["status"] != "completed"
        )
        output_count = sum(int(item.get("output_count") or 0) for item in completed)
        batch_summaries[step_name] = {
            "completed": len(completed),
            "incomplete": incomplete,
            "output_count": output_count,
        }
        if incomplete:
            errors.append(
                f"{step_name}: {len(incomplete)} lotes sem checkpoint concluído"
            )

    load_summary = batch_summaries["load_empenhos"]
    if database["empenhos"] and not load_summary["completed"]:
        errors.append("carga de empenhos sem checkpoints de lote")
    if load_summary["output_count"] < database["empenhos"]:
        errors.append("checkpoints da carga cobrem menos linhas que o staging")

    embedding_summary = batch_summaries["generate_embeddings"]
    if embedding_summary["output_count"] != database["embeddings"]:
        errors.append(
            "checkpoints de embeddings divergem da tabela: "
            f'{embedding_summary["output_count"]}/{database["embeddings"]}'
        )

    distance_units = {
        item["unit_key"]: item["status"]
        for item in work_units if item["step_name"] == "generate_distances"
    }
    expected_distance_keys = set(database["distance_group_keys"])
    completed_distance_keys = {
        key for key, status in distance_units.items() if status == "completed"
    }
    missing_distance_units = sorted(expected_distance_keys - completed_distance_keys)
    extra_distance_units = sorted(completed_distance_keys - expected_distance_keys)
    if missing_distance_units:
        errors.append(f"{len(missing_distance_units)} grupos de distância sem checkpoint")
    if extra_distance_units:
        errors.append(f"{len(extra_distance_units)} checkpoints de distância sem grupo de origem")

    group_units = {
        item["unit_key"]: item["status"]
        for item in work_units if item["step_name"] == "generate_fraud_groups"
    }
    incomplete_years = [str(year) for year in years if group_units.get(str(year)) != "completed"]
    if incomplete_years:
        errors.append("anos sem grupos concluídos: " + ", ".join(incomplete_years))

    variability_units = {
        item["unit_key"]: item["status"]
        for item in work_units
        if item["step_name"] == "generate_variability_geography"
    }
    incomplete_variability = [
        str(year) for year in years
        if variability_units.get(str(year)) != "completed"
    ]
    if incomplete_variability:
        errors.append(
            "anos sem variabilidade geográfica concluída: "
            + ", ".join(incomplete_variability)
        )
    for year in years:
        summary = database.get("variability_by_year", {}).get(str(year))
        if summary is None:
            errors.append(f"{year}: consolidado geográfico de variabilidade ausente")
            continue
        detail_count = database.get("variability_group_rows_by_year", {}).get(
            str(year), 0
        )
        if int(summary.get("grupos") or 0) != int(detail_count):
            errors.append(
                f"{year}: grupos da variabilidade divergem do consolidado "
                f"({summary.get('grupos')}/{detail_count})"
            )

    overprice_units = {
        item["unit_key"]: item["status"]
        for item in work_units
        if item["step_name"] == "generate_overprice_geography"
    }
    incomplete_overprice = [
        str(year) for year in years
        if overprice_units.get(str(year)) != "completed"
    ]
    if incomplete_overprice:
        errors.append(
            "anos sem sobrepreço geográfico concluído: "
            + ", ".join(incomplete_overprice)
        )
    for year in years:
        summary = database.get("overprice_by_year", {}).get(str(year))
        if summary is None:
            errors.append(f"{year}: consolidado geográfico de sobrepreço ausente")
            continue
        details = database.get("overprice_details_by_year", {}).get(
            str(year), {"sinalizacoes": 0, "valor_sinalizado": 0}
        )
        if int(summary["sinalizacoes"]) != int(details["sinalizacoes"]):
            errors.append(
                f"{year}: sinalizações de sobrepreço divergem do consolidado "
                f"({summary['sinalizacoes']}/{details['sinalizacoes']})"
            )
        if abs(float(summary["valor_sinalizado"]) - float(details["valor_sinalizado"])) > 0.01:
            errors.append(
                f"{year}: valor sinalizado de sobrepreço diverge do detalhamento"
            )

    for year in years:
        inspection = artifact_inspections.get(str(year), {"errors": ["inspeção ausente"]})
        errors.extend(f"{year}: {message}" for message in inspection.get("errors", []))
        parquet_rows = inspection.get("rows")
        database_rows = database["cluster_rows_by_year"].get(str(year), 0)
        if parquet_rows is not None and parquet_rows != database_rows:
            errors.append(
                f"{year}: PostgreSQL possui {database_rows} linhas e Parquet possui {parquet_rows}"
            )

    return {
        "run_id": run_id,
        "validated_at": datetime.now(timezone.utc).isoformat(),
        "valid": not errors,
        "years": years,
        "database": database,
        "work_units": {
            "load_batches": batch_summaries["load_empenhos"],
            "embedding_batches": batch_summaries["generate_embeddings"],
            "distance_expected": len(expected_distance_keys),
            "distance_completed": len(completed_distance_keys),
            "distance_missing": missing_distance_units,
            "distance_extra": extra_distance_units,
            "group_years_incomplete": incomplete_years,
        },
        "artifacts": artifact_inspections,
        "errors": errors,
    }


def validate_generation(
    engine: Engine,
    run: dict,
    work_units: list[dict],
    artifacts: list[dict],
    *,
    artifacts_dir: Path,
    geojson_path: Path,
    aliases_path: Path,
) -> dict:
    years = [int(year) for year in run["parameters"]["years"]]
    database = collect_database_metrics(engine, run["staging_schema"], years)
    inspections = inspect_artifacts(
        artifacts, run["run_id"], years, artifacts_dir, geojson_path, aliases_path
    )
    return evaluate_validation(
        run_id=run["run_id"],
        years=years,
        database=database,
        work_units=work_units,
        artifact_inspections=inspections,
        expected_model=run["parameters"].get("model"),
        expected_framework=run["parameters"].get("framework"),
        expected_model_revision=run["parameters"].get("model_revision"),
        expected_model_artifact_sha256=run["parameters"].get("model_artifact_sha256"),
        expected_normalization=run["parameters"].get("embedding_normalization"),
        expected_metadata_schema_version=run["parameters"].get(
            "embedding_metadata_schema_version"
        ),
        expected_freshness_days=run["parameters"].get("geography_freshness_days"),
        expected_freshness_policy=run["parameters"].get("geography_freshness_policy"),
        expected_source_mode=run["parameters"].get("geography_source_mode"),
    )
