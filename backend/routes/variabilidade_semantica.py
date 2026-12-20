import hashlib
import json
import logging

from fastapi import APIRouter, HTTPException, Query
from fastapi.encoders import jsonable_encoder
from fastapi.responses import FileResponse, JSONResponse
import pandas as pd
from sqlalchemy import text
from geografia.snapshots import calcular_frescor
from routes.db import ACTIVE_SCHEMA_PATTERN, get_engine
from routes.generation import require_active_generation
from routes.indicadores_geograficos import MALHA_PATH, VERSAO_MALHA, calcular_variacoes_serie, catalogo

router = APIRouter()
logger = logging.getLogger(__name__)

VARIABILITY_CACHE_SCHEMA = "nemesis_cache"
VARIABILITY_CACHE_TABLE = "variabilidade_semantica"
VARIABILITY_ALGORITHM_VERSION = "pairwise-cosine-v1"
VARIABILITY_MODE = "pairwise"


def _embedding_model_fingerprint(metadata: dict) -> str:
    """Identifica de forma estável o modelo compatível com os embeddings."""
    identity = {
        "dimension": int(metadata["dimension"]),
        "framework": str(metadata["framework"]),
        "model_name": str(metadata["model_name"]),
        "model_revision": metadata.get("model_revision"),
        "model_artifact_sha256": metadata.get("model_artifact_sha256"),
        "normalization_spec": metadata.get("normalization_spec"),
        "metadata_schema_version": metadata.get("metadata_schema_version"),
    }
    serialized = json.dumps(
        identity,
        ensure_ascii=False,
        sort_keys=True,
        separators=(",", ":"),
    )
    return hashlib.sha256(serialized.encode("utf-8")).hexdigest()

VARIABILITY_GEOGRAPHY_METRICS = {
    "variabilidade_media": {
        "rotulo": "Variabilidade semântica média ponderada",
        "unidade": "distância de cosseno",
        "campo": "variabilidade_media",
        "campo_numerador": "pares_analisados",
        "unidade_numerador": "pares",
        "campo_denominador": "empenhos_analisados",
        "unidade_denominador": "empenhos",
        "requer_cobertura": True,
        "escala": {"minimo": 0, "maximo": 1},
    },
    "grupos_analisados": {
        "rotulo": "Grupos analisados",
        "unidade": "grupos",
        "campo": "grupos_analisados",
        "campo_numerador": "grupos_analisados",
        "unidade_numerador": "grupos",
        "campo_denominador": "total_com_embedding",
        "unidade_denominador": "empenhos com embedding",
        "requer_cobertura": False,
        "escala": {"minimo": 0, "maximo": 500},
    },
    "cobertura_embeddings": {
        "rotulo": "Cobertura de embeddings",
        "unidade": "%",
        "campo": "cobertura_embeddings",
        "campo_numerador": "total_com_embedding",
        "unidade_numerador": "empenhos",
        "campo_denominador": "total_empenhos",
        "unidade_denominador": "empenhos",
        "requer_cobertura": True,
        "escala": {"minimo": 0, "maximo": 100},
    },
}


def _active_schema() -> tuple[dict, str]:
    generation = require_active_generation()
    schema = generation["staging_schema"]
    if not ACTIVE_SCHEMA_PATTERN.fullmatch(schema):
        raise RuntimeError(f"Schema ativo inválido: {schema}")
    return generation, f'"{schema}"'


def _variability_snapshot(year: int, generation: dict | None, schema: str) -> dict:
    with get_engine().connect() as connection:
        row = connection.execute(text(f"""
            SELECT indicador, ano, periodo_inicio, periodo_fim,
                   data_referencia, extraido_em, processado_em,
                   max_defasagem_dias, politica_versao,
                   registros_fonte, source_sha256, metadata
            FROM {schema}.indicador_snapshots
            WHERE indicador = 'variabilidade' AND ano = :ano
        """), {"ano": year}).mappings().first()
    if row is None:
        raise HTTPException(
            status_code=404,
            detail=f"Snapshot territorial da variabilidade de {year} não encontrado.",
        )
    payload = dict(row)
    payload.update({
        "run_id": generation["run_id"] if generation else None,
        "ativado_em": generation.get("activated_at") if generation else None,
        "persistido": True,
    })
    return calcular_frescor(payload)


@router.get("/api/variabilidade-semantica/geografia/metadata")
def get_variabilidade_geografica_metadata():
    generation, schema = _active_schema()
    with get_engine().connect() as connection:
        years = connection.execute(
            text(f"SELECT DISTINCT ano FROM {schema}.variabilidade_geografica ORDER BY ano")
        ).scalars().all()
    return {
        "indicador": "variabilidade",
        "anos": [int(year) for year in years],
        "metricas": VARIABILITY_GEOGRAPHY_METRICS,
        "versao_malha": VERSAO_MALHA,
        "municipios_malha": len(catalogo().municipios),
        "malha_url": "/api/variabilidade-semantica/geografia/malha",
        "run_id": generation["run_id"] if generation else None,
    }


@router.get("/api/variabilidade-semantica/geografia/malha")
def get_variabilidade_geografica_malha():
    if not MALHA_PATH.exists():
        raise HTTPException(status_code=404, detail="Malha municipal não encontrada.")
    return FileResponse(
        MALHA_PATH,
        media_type="application/geo+json",
        headers={"Cache-Control": "public, max-age=86400"},
    )


def _variability_geography_payload(year: int, metric: str) -> dict:
    if metric not in VARIABILITY_GEOGRAPHY_METRICS:
        raise HTTPException(status_code=422, detail="Métrica territorial inválida.")
    generation, schema = _active_schema()
    with get_engine().connect() as connection:
        rows = connection.execute(text(f"""
            SELECT ano, codigo_ibge, nome_municipio, grupos_analisados,
                   empenhos_analisados, pares_analisados, variabilidade_media,
                   total_empenhos, total_com_embedding, cobertura_embeddings,
                   data_referencia, metodo_versao, min_n, max_n, processado_em
            FROM {schema}.variabilidade_geografica
            WHERE ano = :ano ORDER BY nome_municipio
        """), {"ano": year}).mappings().all()
    if not rows:
        raise HTTPException(
            status_code=404,
            detail=f"Consolidado territorial da variabilidade de {year} não encontrado.",
        )
    indexed = {str(row["codigo_ibge"]): dict(row) for row in rows}
    definition = VARIABILITY_GEOGRAPHY_METRICS[metric]
    municipalities = []
    for code, municipality in sorted(catalogo().municipios.items(), key=lambda item: item[1].nome):
        row = indexed.get(code)
        if row is None:
            item = {
                "codigo_ibge": code, "nome": municipality.nome, "uf": municipality.uf,
                "area_km2": municipality.area_km2, "grupos_analisados": 0,
                "empenhos_analisados": 0, "pares_analisados": 0,
                "variabilidade_media": None, "total_empenhos": 0,
                "total_com_embedding": 0, "cobertura_embeddings": None,
                "situacao": "sem_dados",
            }
        else:
            item = {
                "codigo_ibge": code, "nome": municipality.nome, "uf": municipality.uf,
                "area_km2": municipality.area_km2,
                "grupos_analisados": int(row["grupos_analisados"]),
                "empenhos_analisados": int(row["empenhos_analisados"]),
                "pares_analisados": int(row["pares_analisados"]),
                "variabilidade_media": float(row["variabilidade_media"]) if row["variabilidade_media"] is not None else None,
                "total_empenhos": int(row["total_empenhos"]),
                "total_com_embedding": int(row["total_com_embedding"]),
                "cobertura_embeddings": float(row["cobertura_embeddings"]) if row["cobertura_embeddings"] is not None else None,
                "situacao": (
                    "sem_dados" if not row["total_empenhos"] else
                    "sem_grupos_elegiveis" if not row["grupos_analisados"] else
                    "com_resultados"
                ),
            }
        item["valor_metrica"] = item[definition["campo"]]
        item["numerador_metrica"] = item[definition["campo_numerador"]]
        item["denominador_metrica"] = item[definition["campo_denominador"]]
        municipalities.append(item)
    snapshot = _variability_snapshot(year, generation, schema)
    return {
        "indicador": "variabilidade",
        "metrica": metric,
        "definicao_metrica": definition,
        "periodo": {"ano": year, "data_inicio": f"{year}-01-01", "data_fim": f"{year}-12-31"},
        "snapshot": snapshot,
        "processado_em": snapshot["processado_em"],
        "versao_malha": VERSAO_MALHA,
        "avisos": [],
        "municipios": municipalities,
    }


@router.get("/api/variabilidade-semantica/geografia")
def get_variabilidade_geografica(
    ano: int,
    metrica: str = Query("variabilidade_media"),
):
    return _variability_geography_payload(ano, metrica)


@router.get("/api/variabilidade-semantica/geografia/municipios/{codigo_ibge}/grupos")
def get_variabilidade_geografica_grupos(
    codigo_ibge: str,
    ano: int,
    limite: int = Query(50, ge=1, le=500),
):
    if not catalogo().municipio(codigo_ibge):
        raise HTTPException(status_code=404, detail="Município não encontrado na malha adotada.")
    _, schema = _active_schema()
    with get_engine().connect() as connection:
        rows = connection.execute(text(f"""
            SELECT ente, cnpjraiz, n_empenhos, pares, variabilidade,
                   data_media, data_referencia, valor_total
            FROM {schema}.variabilidade_geografica_grupos
            WHERE ano = :ano AND codigo_ibge = :codigo_ibge
            ORDER BY variabilidade DESC, cnpjraiz LIMIT :limite
        """), {"ano": ano, "codigo_ibge": codigo_ibge, "limite": limite}).mappings().all()
    return {
        "codigo_ibge": codigo_ibge,
        "nome": catalogo().municipio(codigo_ibge).nome,
        "ano": ano,
        "grupos": jsonable_encoder([dict(row) for row in rows]),
    }


@router.get("/api/variabilidade-semantica/geografia/municipios/{codigo_ibge}/serie")
def get_variabilidade_geografica_serie(
    codigo_ibge: str,
    metrica: str = Query("variabilidade_media"),
):
    metric = VARIABILITY_GEOGRAPHY_METRICS.get(metrica)
    if metric is None:
        raise HTTPException(status_code=422, detail="Métrica territorial inválida.")
    if not catalogo().municipio(codigo_ibge):
        raise HTTPException(status_code=404, detail="Município não encontrado na malha adotada.")
    _, schema = _active_schema()
    with get_engine().connect() as connection:
        rows = connection.execute(text(f"""
            SELECT ano, {metric['campo']} AS valor,
                   CASE WHEN total_empenhos = 0 THEN 'sem_dados'
                        WHEN grupos_analisados = 0 THEN 'sem_grupos_elegiveis'
                        ELSE 'com_resultados' END AS situacao
            FROM {schema}.variabilidade_geografica
            WHERE codigo_ibge = :codigo_ibge ORDER BY ano
        """), {"codigo_ibge": codigo_ibge}).mappings().all()
    return {
        "codigo_ibge": codigo_ibge,
        "nome": catalogo().municipio(codigo_ibge).nome,
        "metrica": metrica,
        "definicao_metrica": metric,
        "pontos": calcular_variacoes_serie([dict(row) for row in rows]),
        "avisos": [],
    }


@router.get("/api/variabilidade-semantica")
def get_variabilidade_semantica(
    group_by: str = Query("ente", pattern="^(ente|jurisdicionado)$"),
    min_n: int = Query(5, ge=2),
    max_n: int = Query(50, ge=2),
    limit: int = Query(200, ge=1, le=10000),
    offset: int = Query(0, ge=0),
    group_key: str | None = Query(default=None),
    cnpjraiz: str | None = Query(default=None),
):
    """
    Variabilidade semantica administrativa:
    mede consistencia de descricoes ("historico") de um jurisdicionado
    ao registrar compras semelhantes para o mesmo fornecedor (cnpjraiz).
    """
    if group_by not in ("ente", "jurisdicionado"):
        raise HTTPException(status_code=400, detail="group_by deve ser 'ente' ou 'jurisdicionado'.")
    active_generation, active_schema = _active_schema()

    group_col = "ente" if group_by == "ente" else "idunid"
    group_label_col = None if group_by == "ente" else "unidade"
    filters = [
        "e.cnpjraiz IS NOT NULL",
        f"e.{group_col} IS NOT NULL",
    ]
    if max_n < min_n:
        raise HTTPException(status_code=400, detail="max_n deve ser maior ou igual a min_n.")

    params = {"min_n": min_n, "max_n": max_n, "limit": limit, "offset": offset}

    if cnpjraiz:
        filters.append("e.cnpjraiz = :cnpjraiz")
        params["cnpjraiz"] = cnpjraiz
    if group_key:
        filters.append(f"e.{group_col}::text = :group_key")
        params["group_key"] = group_key

    where_clause = " AND ".join(filters)

    query = text(
        f"""
        WITH base AS (
            SELECT
                e.id,
                e.{group_col} AS group_key,
                {f"e.{group_label_col} AS group_label," if group_label_col else ""}
                e.cnpjraiz,
                e.dtempenho,
                e.vlr_empenhado,
                emb.embedding
            FROM empenhos e
            JOIN empenho_embeddings emb ON emb.id_empenho = e.id
            WHERE {where_clause}
        ),
        counts AS (
            SELECT
                group_key,
                {f"MAX(group_label) AS group_label," if group_label_col else ""}
                cnpjraiz,
                COUNT(*) AS n_empenhos,
                to_timestamp(AVG(EXTRACT(EPOCH FROM dtempenho)))::date AS mean_date,
                SUM(vlr_empenhado) AS total_value
            FROM base
            GROUP BY group_key, cnpjraiz
                HAVING COUNT(*) >= :min_n AND COUNT(*) <= :max_n
        ),
        filtered AS (
            SELECT b.*
            FROM base b
            JOIN counts c
              ON c.group_key = b.group_key
             AND c.cnpjraiz = b.cnpjraiz
        ),
        paired AS (
            SELECT
                f1.group_key,
                f1.cnpjraiz,
                (f1.embedding <=> f2.embedding) AS cos_dist
            FROM filtered f1
            JOIN filtered f2
              ON f1.group_key = f2.group_key
             AND f1.cnpjraiz = f2.cnpjraiz
             AND f1.id < f2.id
        ),
        stats AS (
            SELECT
                group_key,
                cnpjraiz,
                AVG(cos_dist) AS semantic_variability
            FROM paired
            GROUP BY group_key, cnpjraiz
        )
        SELECT
            c.group_key,
            {f"c.group_label," if group_label_col else ""}
            c.cnpjraiz,
            c.n_empenhos,
            s.semantic_variability,
            c.mean_date,
            c.total_value
        FROM counts c
        JOIN stats s
          ON s.group_key = c.group_key
         AND s.cnpjraiz = c.cnpjraiz
        ORDER BY s.semantic_variability DESC
        LIMIT :limit OFFSET :offset;
        """
    )

    agg = None
    cache_identity = None
    with get_engine().connect() as conn:
        if group_key and cnpjraiz:
            agg_query = text(
                f"""
                SELECT
                    COUNT(*) AS n_empenhos,
                    {f"MAX(e.{group_label_col}) AS group_label," if group_label_col else ""}
                    to_timestamp(AVG(EXTRACT(EPOCH FROM e.dtempenho)))::date AS mean_date,
                    SUM(e.vlr_empenhado) AS total_value
                FROM empenhos e
                JOIN empenho_embeddings emb ON emb.id_empenho = e.id
                WHERE e.cnpjraiz = :cnpjraiz
                  AND e.{group_col}::text = :group_key
                """
            )
            group_parameters = {"cnpjraiz": cnpjraiz, "group_key": group_key}
            agg = conn.execute(agg_query, group_parameters).mappings().first()
            if not agg or agg["n_empenhos"] < min_n or agg["n_empenhos"] > max_n:
                return JSONResponse(content=[])

            fingerprint_query = text(
                f"""
                SELECT
                    encode(
                        digest(
                            string_agg(
                                encode(
                                    digest(
                                        jsonb_build_array(
                                            e.idempenho,
                                            e.historico,
                                            e.vlr_empenhado,
                                            e.dtempenho,
                                            emb.embedding::text
                                        )::text,
                                        'sha256'
                                    ),
                                    'hex'
                                ),
                                '' ORDER BY e.idempenho
                            ),
                            'sha256'
                        ),
                        'hex'
                    ) AS input_fingerprint
                FROM empenhos e
                JOIN empenho_embeddings emb ON emb.id_empenho = e.id
                WHERE e.cnpjraiz = :cnpjraiz
                  AND e.{group_col}::text = :group_key
                """
            )
            input_fingerprint = conn.execute(
                fingerprint_query, group_parameters
            ).scalar_one()

            model_metadata = conn.execute(
                text(
                    f"""
                    SELECT model_name, framework, dimension,
                           to_jsonb(m)->>'model_revision' AS model_revision,
                           to_jsonb(m)->>'model_artifact_sha256' AS model_artifact_sha256,
                           to_jsonb(m)->'normalization_spec' AS normalization_spec,
                           (to_jsonb(m)->>'metadata_schema_version')::integer
                               AS metadata_schema_version
                    FROM {active_schema}.embedding_model_metadata m
                    WHERE singleton = true
                    """
                )
            ).mappings().first()
            if model_metadata is None:
                raise HTTPException(
                    status_code=503,
                    detail="A geração ativa não possui identidade do modelo de embeddings.",
                )

            cache_identity = {
                "group_by": group_by,
                "group_key": group_key,
                "cnpjraiz": cnpjraiz,
                "input_fingerprint": input_fingerprint,
                "embedding_model_fingerprint": _embedding_model_fingerprint(
                    dict(model_metadata)
                ),
                "embedding_model_name": model_metadata["model_name"],
                "embedding_framework": model_metadata["framework"],
                "embedding_dimension": int(model_metadata["dimension"]),
                "algorithm_version": VARIABILITY_ALGORITHM_VERSION,
                "mode": VARIABILITY_MODE,
            }

            cache_query = text(
                f"""
                SELECT
                    group_by,
                    group_key,
                    cnpjraiz,
                    mode,
                    n_empenhos,
                    semantic_variability
                FROM {VARIABILITY_CACHE_SCHEMA}.{VARIABILITY_CACHE_TABLE}
                WHERE group_by = :group_by
                  AND group_key = :group_key
                  AND cnpjraiz = :cnpjraiz
                  AND input_fingerprint = :input_fingerprint
                  AND embedding_model_fingerprint = :embedding_model_fingerprint
                  AND algorithm_version = :algorithm_version
                  AND mode = :mode
                """
            )
            cache = conn.execute(cache_query, cache_identity).mappings().first()

            if cache:
                with get_engine().begin() as write_conn:
                    write_conn.execute(
                        text(
                            f"""
                            UPDATE {VARIABILITY_CACHE_SCHEMA}.{VARIABILITY_CACHE_TABLE}
                            SET last_used_at = now()
                            WHERE group_by = :group_by
                              AND group_key = :group_key
                              AND cnpjraiz = :cnpjraiz
                              AND input_fingerprint = :input_fingerprint
                              AND embedding_model_fingerprint = :embedding_model_fingerprint
                              AND algorithm_version = :algorithm_version
                              AND mode = :mode
                            """
                        ),
                        cache_identity,
                    )
                logger.info(
                    "variability_cache_hit",
                    extra={
                        "run_id": active_generation["run_id"],
                        "group_by": group_by,
                        "input_fingerprint": input_fingerprint[:12],
                    },
                )
                cached_payload = jsonable_encoder(
                    [
                        {
                            "group_key": cache["group_key"],
                            "group_label": agg.get("group_label"),
                            "cnpjraiz": cache["cnpjraiz"],
                            "n_empenhos": cache["n_empenhos"],
                            "semantic_variability": cache["semantic_variability"],
                            "mean_date": agg["mean_date"],
                            "total_value": agg["total_value"],
                        }
                    ]
                )
                return JSONResponse(content=cached_payload)
            logger.info(
                "variability_cache_miss",
                extra={
                    "run_id": active_generation["run_id"],
                    "group_by": group_by,
                    "input_fingerprint": input_fingerprint[:12],
                },
            )

        df = pd.read_sql(query, conn, params=params)

    if cache_identity and not df.empty:
        row = df.iloc[0].to_dict()
        with get_engine().begin() as write_conn:
            write_conn.execute(
                text(
                    f"""
                    INSERT INTO {VARIABILITY_CACHE_SCHEMA}.{VARIABILITY_CACHE_TABLE} (
                        group_by,
                        group_key,
                        cnpjraiz,
                        input_fingerprint,
                        embedding_model_fingerprint,
                        embedding_model_name,
                        embedding_framework,
                        embedding_dimension,
                        algorithm_version,
                        mode,
                        n_empenhos,
                        semantic_variability,
                        source_run_id,
                        created_at,
                        last_used_at
                    ) VALUES (
                        :group_by,
                        :group_key,
                        :cnpjraiz,
                        :input_fingerprint,
                        :embedding_model_fingerprint,
                        :embedding_model_name,
                        :embedding_framework,
                        :embedding_dimension,
                        :algorithm_version,
                        :mode,
                        :n_empenhos,
                        :semantic_variability,
                        :source_run_id,
                        now(),
                        now()
                    )
                    ON CONFLICT (
                        group_by,
                        group_key,
                        cnpjraiz,
                        input_fingerprint,
                        embedding_model_fingerprint,
                        algorithm_version,
                        mode
                    )
                    DO UPDATE SET
                        n_empenhos = EXCLUDED.n_empenhos,
                        semantic_variability = EXCLUDED.semantic_variability,
                        source_run_id = EXCLUDED.source_run_id,
                        last_used_at = now()
                    """
                ),
                {
                    **cache_identity,
                    "n_empenhos": int(row["n_empenhos"]),
                    "semantic_variability": float(row["semantic_variability"]),
                    "source_run_id": active_generation["run_id"],
                },
            )

    payload = jsonable_encoder(df.to_dict(orient="records"))
    return JSONResponse(content=payload)


@router.get("/api/variabilidade-semantica/empenhos")
def get_empenhos_variabilidade(
    group_by: str = Query("ente", pattern="^(ente|jurisdicionado)$"),
    group_key: str = Query(...),
    cnpjraiz: str = Query(...),
    limit: int = Query(50, ge=1, le=500),
    offset: int = Query(0, ge=0),
    order_by: str = Query("dtempenho", pattern="^(dtempenho|vlr_empenhado|idempenho)$"),
    order_dir: str = Query("desc", pattern="^(asc|desc)$"),
):
    if group_by not in ("ente", "jurisdicionado"):
        raise HTTPException(status_code=400, detail="group_by deve ser 'ente' ou 'jurisdicionado'.")

    group_col = "ente" if group_by == "ente" else "idunid"
    order_col = {"dtempenho": "e.dtempenho", "vlr_empenhado": "e.vlr_empenhado", "idempenho": "e.idempenho"}[order_by]
    order_direction = "ASC" if order_dir == "asc" else "DESC"

    query = text(
        f"""
        SELECT
            e.id,
            e.idempenho,
            e.ente,
            e.idorgao,
            e.unidade,
            e.idunid,
            e.credor,
            e.cnpjraiz,
            e.elemdespesatce,
            e.dtempenho,
            e.vlr_empenhado,
            e.historico
        FROM empenhos e
        WHERE e.cnpjraiz = :cnpjraiz
          AND e.{group_col}::text = :group_key
        ORDER BY {order_col} {order_direction}
        LIMIT :limit OFFSET :offset;
        """
    )

    with get_engine().connect() as conn:
        df = pd.read_sql(
            query,
            conn,
            params={
                "cnpjraiz": cnpjraiz,
                "group_key": group_key,
                "limit": limit,
                "offset": offset,
            },
        )

    payload = jsonable_encoder(df.to_dict(orient="records"))
    return JSONResponse(content=payload)
