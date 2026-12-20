"""Consolidação territorial da variabilidade semântica."""

from __future__ import annotations

from collections import defaultdict
from datetime import date
from pathlib import Path
from typing import Any

from sqlalchemy import text
from sqlalchemy.engine import Engine

from geografia.indicadores import CatalogoMunicipios
from pipeline.staging import validate_staging_schema


DEFAULT_MIN_GROUP_SIZE = 5
DEFAULT_MAX_GROUP_SIZE = 50
METHOD_VERSION = "pairwise-municipal-weighted-v1"


GROUP_QUERY = """
WITH base AS (
    SELECT e.id, e.ente, e.cnpjraiz, e.dtempenho, e.vlr_empenhado,
           emb.embedding
    FROM {schema}.empenhos e
    JOIN {schema}.empenho_embeddings emb ON emb.id_empenho = e.id
    WHERE e.ano = :ano
      AND e.ente IS NOT NULL
      AND e.cnpjraiz IS NOT NULL
      AND emb.embedding IS NOT NULL
), eligible AS (
    SELECT ente, cnpjraiz, count(*) AS n_empenhos,
           avg(EXTRACT(EPOCH FROM dtempenho)) AS mean_epoch,
           max(dtempenho)::date AS data_referencia,
           sum(vlr_empenhado) AS valor_total
    FROM base
    GROUP BY ente, cnpjraiz
    HAVING count(*) BETWEEN :min_n AND :max_n
), pairs AS (
    SELECT b1.ente, b1.cnpjraiz,
           (b1.embedding <=> b2.embedding) AS distancia
    FROM base b1
    JOIN base b2 ON b2.ente = b1.ente
                AND b2.cnpjraiz = b1.cnpjraiz
                AND b1.id < b2.id
    JOIN eligible e ON e.ente = b1.ente AND e.cnpjraiz = b1.cnpjraiz
), stats AS (
    SELECT ente, cnpjraiz, count(*) AS pares,
           avg(distancia) AS variabilidade
    FROM pairs
    GROUP BY ente, cnpjraiz
)
SELECT e.ente, e.cnpjraiz, e.n_empenhos, s.pares,
       s.variabilidade, to_timestamp(e.mean_epoch)::date AS data_media,
       e.data_referencia, e.valor_total
FROM eligible e
JOIN stats s USING (ente, cnpjraiz)
ORDER BY e.ente, e.cnpjraiz
"""


COVERAGE_QUERY = """
SELECT e.ente,
       count(*) AS total_empenhos,
       count(emb.id_empenho) FILTER (WHERE emb.embedding IS NOT NULL) AS total_com_embedding,
       max(e.dtempenho)::date AS data_referencia
FROM {schema}.empenhos e
LEFT JOIN {schema}.empenho_embeddings emb ON emb.id_empenho = e.id
WHERE e.ano = :ano AND e.ente IS NOT NULL
GROUP BY e.ente
ORDER BY e.ente
"""


def _number(value: Any) -> float:
    return float(value or 0)


def consolidate_variability_geography(
    engine: Engine,
    *,
    schema: str,
    year: int,
    geojson_path: Path,
    aliases_path: Path,
    min_n: int = DEFAULT_MIN_GROUP_SIZE,
    max_n: int = DEFAULT_MAX_GROUP_SIZE,
) -> dict:
    """Calcula e substitui o consolidado municipal de um exercício."""
    if min_n < 2 or max_n < min_n:
        raise ValueError("Os limites de tamanho dos grupos de variabilidade são inválidos.")
    schema = validate_staging_schema(schema)
    qualified = f'"{schema}"'
    catalog = CatalogoMunicipios.carregar(geojson_path, aliases_path)

    with engine.connect() as connection:
        groups = connection.execute(
            text(GROUP_QUERY.format(schema=qualified)),
            {"ano": int(year), "min_n": int(min_n), "max_n": int(max_n)},
        ).mappings().all()
        coverage = connection.execute(
            text(COVERAGE_QUERY.format(schema=qualified)), {"ano": int(year)}
        ).mappings().all()

    unmapped: set[str] = set()
    summaries: dict[str, dict] = defaultdict(
        lambda: {
            "grupos_analisados": 0,
            "empenhos_analisados": 0,
            "pares_analisados": 0,
            "soma_distancias": 0.0,
            "total_empenhos": 0,
            "total_com_embedding": 0,
            "data_referencia": None,
        }
    )
    group_rows = []
    for row in groups:
        code = catalog.codigo_para_ente(row["ente"])
        if code is None:
            unmapped.add(str(row["ente"]))
            continue
        pairs = int(row["pares"] or 0)
        variability = _number(row["variabilidade"])
        summary = summaries[code]
        summary["grupos_analisados"] += 1
        summary["empenhos_analisados"] += int(row["n_empenhos"] or 0)
        summary["pares_analisados"] += pairs
        summary["soma_distancias"] += variability * pairs
        reference = row["data_referencia"]
        if reference and (summary["data_referencia"] is None or reference > summary["data_referencia"]):
            summary["data_referencia"] = reference
        group_rows.append({
            "ano": int(year),
            "codigo_ibge": code,
            "ente": str(row["ente"]),
            "cnpjraiz": str(row["cnpjraiz"]),
            "n_empenhos": int(row["n_empenhos"] or 0),
            "pares": pairs,
            "variabilidade": variability,
            "data_media": row["data_media"],
            "data_referencia": reference,
            "valor_total": _number(row["valor_total"]),
        })

    for row in coverage:
        code = catalog.codigo_para_ente(row["ente"])
        if code is None:
            unmapped.add(str(row["ente"]))
            continue
        summary = summaries[code]
        summary["total_empenhos"] += int(row["total_empenhos"] or 0)
        summary["total_com_embedding"] += int(row["total_com_embedding"] or 0)
        reference = row["data_referencia"]
        if reference and (summary["data_referencia"] is None or reference > summary["data_referencia"]):
            summary["data_referencia"] = reference

    municipal_rows = []
    for code, summary in summaries.items():
        pairs = summary["pares_analisados"]
        total = summary["total_empenhos"]
        embedded = summary["total_com_embedding"]
        municipal_rows.append({
            "ano": int(year),
            "codigo_ibge": code,
            "nome_municipio": catalog.municipio(code).nome,
            "grupos_analisados": summary["grupos_analisados"],
            "empenhos_analisados": summary["empenhos_analisados"],
            "pares_analisados": pairs,
            "variabilidade_media": summary["soma_distancias"] / pairs if pairs else None,
            "total_empenhos": total,
            "total_com_embedding": embedded,
            "cobertura_embeddings": embedded * 100.0 / total if total else None,
            "data_referencia": summary["data_referencia"],
            "metodo_versao": METHOD_VERSION,
            "min_n": int(min_n),
            "max_n": int(max_n),
        })

    with engine.begin() as connection:
        connection.execute(
            text(f"DELETE FROM {qualified}.variabilidade_geografica_grupos WHERE ano = :ano"),
            {"ano": int(year)},
        )
        connection.execute(
            text(f"DELETE FROM {qualified}.variabilidade_geografica WHERE ano = :ano"),
            {"ano": int(year)},
        )
        if group_rows:
            connection.execute(text(f"""
                INSERT INTO {qualified}.variabilidade_geografica_grupos (
                    ano, codigo_ibge, ente, cnpjraiz, n_empenhos, pares,
                    variabilidade, data_media, data_referencia, valor_total
                ) VALUES (
                    :ano, :codigo_ibge, :ente, :cnpjraiz, :n_empenhos, :pares,
                    :variabilidade, :data_media, :data_referencia, :valor_total
                )
            """), group_rows)
        if municipal_rows:
            connection.execute(text(f"""
                INSERT INTO {qualified}.variabilidade_geografica (
                    ano, codigo_ibge, nome_municipio, grupos_analisados,
                    empenhos_analisados, pares_analisados, variabilidade_media,
                    total_empenhos, total_com_embedding, cobertura_embeddings,
                    data_referencia, metodo_versao, min_n, max_n
                ) VALUES (
                    :ano, :codigo_ibge, :nome_municipio, :grupos_analisados,
                    :empenhos_analisados, :pares_analisados, :variabilidade_media,
                    :total_empenhos, :total_com_embedding, :cobertura_embeddings,
                    :data_referencia, :metodo_versao, :min_n, :max_n
                )
            """), municipal_rows)

    return {
        "ano": int(year),
        "data_inicio": date(year, 1, 1).isoformat(),
        "data_fim": date(year, 12, 31).isoformat(),
        "municipios": len(municipal_rows),
        "grupos": len(group_rows),
        "empenhos_analisados": sum(row["empenhos_analisados"] for row in municipal_rows),
        "pares_analisados": sum(row["pares_analisados"] for row in municipal_rows),
        "entes_nao_mapeados": sorted(unmapped),
        "parametros": {"min_n": min_n, "max_n": max_n, "metodo": METHOD_VERSION},
    }
