"""Consolidação territorial de sinalizações estatísticas de sobrepreço."""

from __future__ import annotations

from collections import defaultdict
from datetime import date
from pathlib import Path
from typing import Any

from sqlalchemy import text
from sqlalchemy.engine import Engine

from geografia.indicadores import CatalogoMunicipios
from pipeline.staging import validate_staging_schema


DEFAULT_MAX_DISTANCE = 0.30
DEFAULT_REFERENCE_LIMIT = 200
DEFAULT_MIN_SAMPLE = 20
DEFAULT_MIN_DISTINCT_VALUES = 4
DEFAULT_IQR_MULTIPLIER = 1.5
METHOD_VERSION = "semantic-intermunicipal-iqr-v1"


PIVOT_QUERY = """
WITH pivots AS (
    SELECT e.id, e.idempenho, e.ano, e.ente, e.idunid, e.unidade,
           e.elemdespesatce, e.credor, e.historico, e.dtempenho,
           e.vlr_empenhado::double precision AS valor, emb.embedding
    FROM {schema}.empenhos e
    JOIN {schema}.empenho_embeddings emb ON emb.id_empenho = e.id
    WHERE e.ano = :ano
      AND e.ente IS NOT NULL
      AND e.elemdespesatce IS NOT NULL
      AND e.vlr_empenhado > 0
      AND emb.embedding IS NOT NULL
)
SELECT p.idempenho, p.ente, p.idunid, p.unidade, p.elemdespesatce,
       p.credor, p.historico, p.dtempenho, p.valor,
       refs.n_referencias, refs.n_valores_distintos,
       refs.q1, refs.mediana, refs.q3,
       refs.distancia_min, refs.distancia_max
FROM pivots p
CROSS JOIN LATERAL (
    SELECT count(*) AS n_referencias,
           count(DISTINCT c.valor) AS n_valores_distintos,
           percentile_cont(0.25) WITHIN GROUP (ORDER BY c.valor) AS q1,
           percentile_cont(0.50) WITHIN GROUP (ORDER BY c.valor) AS mediana,
           percentile_cont(0.75) WITHIN GROUP (ORDER BY c.valor) AS q3,
           min(c.distancia) AS distancia_min,
           max(c.distancia) AS distancia_max
    FROM (
        SELECT e2.vlr_empenhado::double precision AS valor,
               emb2.embedding <=> p.embedding AS distancia
        FROM {schema}.empenhos e2
        JOIN {schema}.empenho_embeddings emb2 ON emb2.id_empenho = e2.id
        WHERE e2.ano = p.ano
          AND e2.ente IS NOT NULL
          AND e2.ente <> p.ente
          AND e2.elemdespesatce = p.elemdespesatce
          AND e2.vlr_empenhado > 0
          AND emb2.embedding IS NOT NULL
          AND (emb2.embedding <=> p.embedding) <= :max_distance
        ORDER BY emb2.embedding <=> p.embedding
        LIMIT :reference_limit
    ) c
) refs
ORDER BY p.id
"""


def _float(value: Any) -> float | None:
    return None if value is None else float(value)


def validate_overprice_parameters(
    *,
    max_distance: float,
    reference_limit: int,
    min_sample: int,
    min_distinct_values: int,
    iqr_multiplier: float,
) -> None:
    """Valida os parâmetros compartilhados pela consolidação e pelo benchmark."""
    if not 0 < max_distance <= 2:
        raise ValueError("A distância máxima deve estar entre zero e dois.")
    if reference_limit < min_sample or min_sample < 4:
        raise ValueError("O limite de referências deve cobrir a amostra mínima.")
    if min_distinct_values < 2 or min_distinct_values > min_sample:
        raise ValueError("A diversidade mínima do grupo de referência é inválida.")
    if not 0.5 <= iqr_multiplier <= 5:
        raise ValueError("O multiplicador IQR deve estar entre 0,5 e 5.")


def reference_sample_is_sufficient(
    *,
    reference_count: int,
    distinct_values: int,
    q1: float | None,
    q3: float | None,
    min_sample: int,
    min_distinct_values: int,
) -> tuple[bool, float | None]:
    """Retorna a suficiência e o IQR sem duplicar a regra analítica."""
    iqr = None if q1 is None or q3 is None else q3 - q1
    sufficient = (
        reference_count >= min_sample
        and distinct_values >= min_distinct_values
        and iqr is not None
        and iqr > 1e-12
    )
    return sufficient, iqr


def consolidate_overprice_geography(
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
) -> dict:
    """Calcula pivôs intermunicipais e substitui o consolidado de um ano."""
    validate_overprice_parameters(
        max_distance=max_distance,
        reference_limit=reference_limit,
        min_sample=min_sample,
        min_distinct_values=min_distinct_values,
        iqr_multiplier=iqr_multiplier,
    )

    schema = validate_staging_schema(schema)
    qualified = f'"{schema}"'
    catalog = CatalogoMunicipios.carregar(geojson_path, aliases_path)
    summaries: dict[str, dict] = defaultdict(lambda: {
        "pivos_elegiveis": 0,
        "pivos_com_referencia": 0,
        "pivos_amostra_suficiente": 0,
        "sinalizacoes": 0,
        "valor_sinalizado": 0.0,
        "data_referencia": None,
    })
    detail_rows: list[dict] = []
    unmapped: set[str] = set()

    with engine.connect() as connection:
        result = connection.execution_options(stream_results=True).execute(
            text(PIVOT_QUERY.format(schema=qualified)),
            {
                "ano": int(year),
                "max_distance": float(max_distance),
                "reference_limit": int(reference_limit),
            },
        )
        for row in result.mappings():
            code = catalog.codigo_para_ente(row["ente"])
            if code is None:
                unmapped.add(str(row["ente"]))
                continue
            summary = summaries[code]
            summary["pivos_elegiveis"] += 1
            n_references = int(row["n_referencias"] or 0)
            distinct = int(row["n_valores_distintos"] or 0)
            if n_references:
                summary["pivos_com_referencia"] += 1
            reference = row["dtempenho"]
            if reference and (
                summary["data_referencia"] is None
                or reference > summary["data_referencia"]
            ):
                summary["data_referencia"] = reference

            q1 = _float(row["q1"])
            q3 = _float(row["q3"])
            sufficient, iqr = reference_sample_is_sufficient(
                reference_count=n_references,
                distinct_values=distinct,
                q1=q1,
                q3=q3,
                min_sample=min_sample,
                min_distinct_values=min_distinct_values,
            )
            if not sufficient:
                continue
            summary["pivos_amostra_suficiente"] += 1
            threshold = q3 + iqr_multiplier * iqr
            value = float(row["valor"])
            if value <= threshold:
                continue
            summary["sinalizacoes"] += 1
            summary["valor_sinalizado"] += value
            detail_rows.append({
                "ano": int(year),
                "codigo_ibge": code,
                "idempenho": str(row["idempenho"]),
                "ente": str(row["ente"]),
                "idunid": row["idunid"],
                "unidade": row["unidade"],
                "elemdespesatce": str(row["elemdespesatce"]),
                "credor": row["credor"],
                "historico": row["historico"],
                "data": reference,
                "valor": value,
                "n_referencias": n_references,
                "n_valores_distintos": distinct,
                "q1": q1,
                "mediana": _float(row["mediana"]),
                "q3": q3,
                "iqr": iqr,
                "limiar_iqr": threshold,
                "excesso_sobre_limiar": value - threshold,
                "distancia_min": _float(row["distancia_min"]),
                "distancia_max": _float(row["distancia_max"]),
            })

    municipal_rows = []
    for code, summary in summaries.items():
        sufficient = summary["pivos_amostra_suficiente"]
        municipal_rows.append({
            "ano": int(year),
            "codigo_ibge": code,
            "nome_municipio": catalog.municipio(code).nome,
            **summary,
            "percentual_sinalizado": (
                summary["sinalizacoes"] * 100.0 / sufficient if sufficient else None
            ),
            "metodo_versao": METHOD_VERSION,
            "max_distance": float(max_distance),
            "reference_limit": int(reference_limit),
            "min_sample": int(min_sample),
            "min_distinct_values": int(min_distinct_values),
            "iqr_multiplier": float(iqr_multiplier),
        })

    with engine.begin() as connection:
        connection.execute(text(
            f"DELETE FROM {qualified}.sobrepreco_geografico_sinalizacoes WHERE ano = :ano"
        ), {"ano": int(year)})
        connection.execute(text(
            f"DELETE FROM {qualified}.sobrepreco_geografico WHERE ano = :ano"
        ), {"ano": int(year)})
        if municipal_rows:
            connection.execute(text(f"""
                INSERT INTO {qualified}.sobrepreco_geografico (
                    ano, codigo_ibge, nome_municipio, pivos_elegiveis,
                    pivos_com_referencia, pivos_amostra_suficiente, sinalizacoes,
                    valor_sinalizado, percentual_sinalizado, data_referencia,
                    metodo_versao, max_distance, reference_limit, min_sample,
                    min_distinct_values, iqr_multiplier
                ) VALUES (
                    :ano, :codigo_ibge, :nome_municipio, :pivos_elegiveis,
                    :pivos_com_referencia, :pivos_amostra_suficiente, :sinalizacoes,
                    :valor_sinalizado, :percentual_sinalizado, :data_referencia,
                    :metodo_versao, :max_distance, :reference_limit, :min_sample,
                    :min_distinct_values, :iqr_multiplier
                )
            """), municipal_rows)
        if detail_rows:
            connection.execute(text(f"""
                INSERT INTO {qualified}.sobrepreco_geografico_sinalizacoes (
                    ano, codigo_ibge, idempenho, ente, idunid, unidade,
                    elemdespesatce, credor, historico, data, valor,
                    n_referencias, n_valores_distintos, q1, mediana, q3, iqr,
                    limiar_iqr, excesso_sobre_limiar, distancia_min, distancia_max
                ) VALUES (
                    :ano, :codigo_ibge, :idempenho, :ente, :idunid, :unidade,
                    :elemdespesatce, :credor, :historico, :data, :valor,
                    :n_referencias, :n_valores_distintos, :q1, :mediana, :q3, :iqr,
                    :limiar_iqr, :excesso_sobre_limiar, :distancia_min, :distancia_max
                )
            """), detail_rows)

    return {
        "ano": int(year),
        "data_inicio": date(year, 1, 1).isoformat(),
        "data_fim": date(year, 12, 31).isoformat(),
        "municipios": len(municipal_rows),
        "pivos_elegiveis": sum(r["pivos_elegiveis"] for r in municipal_rows),
        "pivos_amostra_suficiente": sum(
            r["pivos_amostra_suficiente"] for r in municipal_rows
        ),
        "sinalizacoes": len(detail_rows),
        "entes_nao_mapeados": sorted(unmapped),
        "parametros": {
            "max_distance": max_distance,
            "reference_limit": reference_limit,
            "min_sample": min_sample,
            "min_distinct_values": min_distinct_values,
            "iqr_multiplier": iqr_multiplier,
            "metodo": METHOD_VERSION,
        },
    }
