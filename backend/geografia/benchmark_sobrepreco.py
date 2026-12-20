"""Benchmark somente leitura da consolidação territorial de sobrepreço."""

from __future__ import annotations

from collections import Counter
from datetime import datetime, timezone
import json
import os
from pathlib import Path
import platform
import sys
import time
from typing import Any

from sqlalchemy import text
from sqlalchemy.engine import Engine

from geografia.indicadores import CatalogoMunicipios
from geografia.sobrepreco import (
    DEFAULT_IQR_MULTIPLIER,
    DEFAULT_MAX_DISTANCE,
    DEFAULT_MIN_DISTINCT_VALUES,
    DEFAULT_MIN_SAMPLE,
    DEFAULT_REFERENCE_LIMIT,
    METHOD_VERSION,
    PIVOT_QUERY,
    reference_sample_is_sufficient,
    validate_overprice_parameters,
)
from pipeline.staging import validate_staging_schema


BENCHMARK_VERSION = "sobrepreco-geografico-benchmark-v1"


def _resource_usage() -> dict[str, float | int | None]:
    try:
        import resource
    except ImportError:  # pragma: no cover - resource não existe no Windows
        return {
            "user_cpu_seconds": None,
            "system_cpu_seconds": None,
            "max_rss_bytes": None,
        }
    usage = resource.getrusage(resource.RUSAGE_SELF)
    max_rss = int(usage.ru_maxrss)
    if platform.system() != "Darwin":
        max_rss *= 1024
    return {
        "user_cpu_seconds": float(usage.ru_utime),
        "system_cpu_seconds": float(usage.ru_stime),
        "max_rss_bytes": max_rss,
    }


def _usage_delta(before: dict, after: dict) -> dict:
    def difference(key: str) -> float | int | None:
        if before[key] is None or after[key] is None:
            return None
        return max(0, after[key] - before[key])

    return {
        "user_cpu_seconds": difference("user_cpu_seconds"),
        "system_cpu_seconds": difference("system_cpu_seconds"),
        "max_rss_before_bytes": before["max_rss_bytes"],
        "max_rss_after_bytes": after["max_rss_bytes"],
        "max_rss_increment_bytes": difference("max_rss_bytes"),
        "observacao_memoria": (
            "ru_maxrss é o pico do processo desde sua criação; o incremento pode ser zero "
            "quando um pico anterior foi maior."
        ),
    }


def _nearest_rank(histogram: Counter[int], quantile: float) -> int | None:
    total = sum(histogram.values())
    if not total:
        return None
    target = max(1, int(total * quantile + 0.999999999))
    accumulated = 0
    for value in sorted(histogram):
        accumulated += histogram[value]
        if accumulated >= target:
            return int(value)
    return int(max(histogram))


def _database_metadata(connection, schema: str) -> dict:
    settings = connection.execute(text("""
        SELECT version() AS version,
               current_setting('work_mem') AS work_mem,
               current_setting('shared_buffers') AS shared_buffers,
               current_setting('max_parallel_workers_per_gather') AS max_parallel_workers_per_gather,
               current_setting('track_io_timing') AS track_io_timing,
               current_setting('ivfflat.probes', true) AS ivfflat_probes
    """)).mappings().one()
    indexes = connection.execute(text("""
        SELECT tablename, indexname, indexdef
        FROM pg_indexes
        WHERE schemaname = :schema
          AND tablename IN ('empenhos', 'empenho_embeddings')
        ORDER BY tablename, indexname
    """), {"schema": schema}).mappings().all()
    sizes = connection.execute(text("""
        SELECT item.nome,
               pg_total_relation_size(to_regclass(:schema || '.' || item.nome)) AS total_bytes
        FROM (VALUES ('empenhos'), ('empenho_embeddings')) AS item(nome)
    """), {"schema": schema}).mappings().all()
    return {
        "version": settings["version"],
        "settings": {
            "work_mem": settings["work_mem"],
            "shared_buffers": settings["shared_buffers"],
            "max_parallel_workers_per_gather": settings[
                "max_parallel_workers_per_gather"
            ],
            "track_io_timing": settings["track_io_timing"],
            "ivfflat_probes": settings["ivfflat_probes"],
        },
        "indexes": [dict(row) for row in indexes],
        "relation_sizes_bytes": {
            str(row["nome"]): int(row["total_bytes"] or 0) for row in sizes
        },
    }


def _plan_summary(plan_payload: Any) -> dict:
    if isinstance(plan_payload, str):
        plan_payload = json.loads(plan_payload)
    document = plan_payload[0] if isinstance(plan_payload, list) else plan_payload
    root = document.get("Plan", {})
    index_names: set[str] = set()

    def visit(node: dict) -> None:
        if node.get("Index Name"):
            index_names.add(str(node["Index Name"]))
        for child in node.get("Plans", []):
            visit(child)

    visit(root)
    buffer_keys = (
        "Shared Hit Blocks",
        "Shared Read Blocks",
        "Shared Dirtied Blocks",
        "Shared Written Blocks",
        "Local Hit Blocks",
        "Local Read Blocks",
        "Temp Read Blocks",
        "Temp Written Blocks",
        "I/O Read Time",
        "I/O Write Time",
    )
    return {
        "planning_time_ms": document.get("Planning Time"),
        "execution_time_ms": document.get("Execution Time"),
        "root_node": root.get("Node Type"),
        "planned_rows": root.get("Plan Rows"),
        "actual_rows": root.get("Actual Rows"),
        "actual_loops": root.get("Actual Loops"),
        "indexes_used": sorted(index_names),
        "buffers": {
            key.lower().replace(" ", "_"): root.get(key, 0) for key in buffer_keys
        },
    }


def _explain_analyze(connection, *, schema: str, year: int, parameters: dict) -> dict:
    qualified = f'"{schema}"'
    statement = "EXPLAIN (ANALYZE, BUFFERS, FORMAT JSON) " + PIVOT_QUERY.format(
        schema=qualified
    )
    started = time.perf_counter()
    payload = connection.execute(text(statement), {
        "ano": int(year),
        "max_distance": float(parameters["max_distance"]),
        "reference_limit": int(parameters["reference_limit"]),
    }).scalar_one()
    summary = _plan_summary(payload)
    summary["wall_seconds"] = time.perf_counter() - started
    summary["observacao"] = (
        "EXPLAIN ANALYZE executou uma segunda passagem completa pela consulta; "
        "seu tempo não integra o throughput principal."
    )
    return summary


def benchmark_overprice_geography(
    engine: Engine,
    *,
    schema: str,
    year: int,
    geojson_path: Path,
    aliases_path: Path,
    max_distance: float = DEFAULT_MAX_DISTANCE,
    reference_limit: int = DEFAULT_REFERENCE_LIMIT,
    min_sample: int = DEFAULT_MIN_SAMPLE,
    min_distinct_values: int = DEFAULT_MIN_DISTINCT_VALUES,
    iqr_multiplier: float = DEFAULT_IQR_MULTIPLIER,
    explain_analyze: bool = False,
) -> dict:
    """Mede uma passagem anual equivalente à análise, sem persistir resultados."""
    validate_overprice_parameters(
        max_distance=max_distance,
        reference_limit=reference_limit,
        min_sample=min_sample,
        min_distinct_values=min_distinct_values,
        iqr_multiplier=iqr_multiplier,
    )
    schema = validate_staging_schema(schema)
    qualified = f'"{schema}"'
    parameters = {
        "max_distance": float(max_distance),
        "reference_limit": int(reference_limit),
        "min_sample": int(min_sample),
        "min_distinct_values": int(min_distinct_values),
        "iqr_multiplier": float(iqr_multiplier),
        "metodo": METHOD_VERSION,
    }

    wall_started = time.perf_counter()
    cpu_started = time.process_time()
    usage_started = _resource_usage()
    catalog_started = time.perf_counter()
    catalog = CatalogoMunicipios.carregar(geojson_path, aliases_path)
    catalog_seconds = time.perf_counter() - catalog_started

    counts = {
        "pivos_retornados": 0,
        "pivos_mapeados": 0,
        "pivos_sem_municipio": 0,
        "pivos_com_referencia": 0,
        "pivos_amostra_suficiente": 0,
        "sinalizacoes": 0,
    }
    reference_histogram: Counter[int] = Counter()
    municipalities: set[str] = set()
    unmapped: set[str] = set()

    with engine.connect() as connection:
        connection.execute(text("SET TRANSACTION READ ONLY"))
        metadata_started = time.perf_counter()
        database = _database_metadata(connection, schema)
        metadata_seconds = time.perf_counter() - metadata_started

        query_started = time.perf_counter()
        streamed = connection.execution_options(stream_results=True)
        result = streamed.execute(text(PIVOT_QUERY.format(schema=qualified)), {
            "ano": int(year),
            "max_distance": float(max_distance),
            "reference_limit": int(reference_limit),
        })
        query_open_seconds = time.perf_counter() - query_started
        iteration_started = time.perf_counter()
        for row in result.mappings():
            counts["pivos_retornados"] += 1
            references = int(row["n_referencias"] or 0)
            reference_histogram[references] += 1
            code = catalog.codigo_para_ente(row["ente"])
            if code is None:
                counts["pivos_sem_municipio"] += 1
                unmapped.add(str(row["ente"]))
                continue
            counts["pivos_mapeados"] += 1
            if references:
                counts["pivos_com_referencia"] += 1
            municipalities.add(code)
            q1 = None if row["q1"] is None else float(row["q1"])
            q3 = None if row["q3"] is None else float(row["q3"])
            sufficient, iqr = reference_sample_is_sufficient(
                reference_count=references,
                distinct_values=int(row["n_valores_distintos"] or 0),
                q1=q1,
                q3=q3,
                min_sample=min_sample,
                min_distinct_values=min_distinct_values,
            )
            if not sufficient:
                continue
            counts["pivos_amostra_suficiente"] += 1
            threshold = q3 + iqr_multiplier * iqr
            if float(row["valor"]) > threshold:
                counts["sinalizacoes"] += 1
        iteration_seconds = time.perf_counter() - iteration_started
        query_analysis_seconds = time.perf_counter() - query_started
        explain = (
            _explain_analyze(
                connection,
                schema=schema,
                year=year,
                parameters=parameters,
            )
            if explain_analyze else None
        )

    usage_finished = _resource_usage()
    client_cpu_seconds = time.process_time() - cpu_started
    measured_seconds = query_analysis_seconds
    throughput = (
        counts["pivos_retornados"] / measured_seconds if measured_seconds else None
    )
    report = {
        "benchmark_version": BENCHMARK_VERSION,
        "gerado_em": datetime.now(timezone.utc).isoformat(),
        "somente_leitura": True,
        "schema": schema,
        "ano": int(year),
        "parametros": parameters,
        "resultado": {
            **counts,
            "pivos_elegiveis": counts["pivos_mapeados"],
            "municipios": len(municipalities),
            "entes_nao_mapeados": sorted(unmapped),
        },
        "referencias_por_pivo": {
            "metodo_percentil": "nearest-rank",
            "minimo": min(reference_histogram) if reference_histogram else None,
            "p50": _nearest_rank(reference_histogram, 0.50),
            "p95": _nearest_rank(reference_histogram, 0.95),
            "maximo": max(reference_histogram) if reference_histogram else None,
            "sem_referencia": reference_histogram.get(0, 0),
            "histograma": {
                str(key): reference_histogram[key] for key in sorted(reference_histogram)
            },
        },
        "desempenho": {
            "tempo_total_segundos": time.perf_counter() - wall_started,
            "carregamento_catalogo_segundos": catalog_seconds,
            "coleta_metadados_segundos": metadata_seconds,
            "abertura_consulta_segundos": query_open_seconds,
            "iteracao_resultados_segundos": iteration_seconds,
            "consulta_e_analise_segundos": query_analysis_seconds,
            "pivos_por_segundo": throughput,
            "cpu_cliente_segundos": client_cpu_seconds,
            "recursos_processo_cliente": _usage_delta(usage_started, usage_finished),
        },
        "ambiente_cliente": {
            "python": sys.version.split()[0],
            "plataforma": platform.platform(),
            "processadores_logicos": os.cpu_count(),
        },
        "postgresql": database,
        "explain_analyze": explain,
        "observacoes": [
            "O benchmark não persiste consolidados nem snapshots.",
            "CPU e memória referem-se ao processo cliente; o custo do servidor é "
            "representado pelos metadados e, quando solicitado, pelo EXPLAIN ANALYZE.",
            "O throughput principal cobre a consulta e a análise de uma única passagem.",
        ],
    }
    return report
