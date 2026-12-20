from sqlalchemy import text
import pandas as pd
from routes.model_utils import create_embeddings
from routes.db import get_engine


SEMANTIC_CANDIDATE_LIMIT = 200
AUTOCOMPLETE_CANDIDATE_LIMIT = 50


def _contains_pattern(value):
    # Trata %, _ e a barra como texto literal, não como curingas do LIKE.
    return "%" + value.strip().replace("\\", "\\\\").replace("%", "\\%").replace("_", "\\_") + "%"


def _structured_filters(ente, unidade, credor, elem_despesa, *, table_alias="e"):
    """Monta os filtros relacionais compartilhados pelas duas formas de busca."""
    filters = []
    params = {}
    prefix = f"{table_alias}." if table_alias else ""

    if ente:
        filters.append(f"{prefix}ente = :ente")
        params["ente"] = ente
    if unidade:
        filters.append(f"{prefix}unidade = :unidade")
        params["unidade"] = unidade
    if credor and credor.strip():
        filters.append(f"{prefix}credor ILIKE :credor")
        params["credor"] = _contains_pattern(credor)
    if elem_despesa and elem_despesa.strip():
        filters.append(f"{prefix}elemdespesatce ILIKE :elemdespesa")
        params["elemdespesa"] = _contains_pattern(elem_despesa)

    return filters, params

def search_db(model, tokenizer, historico, ente, unidade, credor, elem_despesa):
    # create_embeddings aplica a mesma política versionada usada pelo gerador.
    historico_norm = historico or ""
    embed_query = None
    if historico_norm:
        embed_query = create_embeddings(pd.Series(historico_norm), model, tokenizer)[0]

    filters, params = _structured_filters(
        ente, unidade, credor, elem_despesa, table_alias="e"
    )
    where_clause = " AND ".join(filters) if filters else "TRUE"

    with get_engine().connect() as conn:
        if embed_query is not None:
            # O WHERE restringe o universo antes do ORDER BY vetorial. Assim, o
            # limite representa os vizinhos do recorte solicitado, e não os
            # vizinhos globais que por acaso sobreviveram aos filtros.
            params["query_vec"] = "[" + ",".join(
                str(float(value)) for value in embed_query.tolist()
            ) + "]"
            params["candidate_limit"] = SEMANTIC_CANDIDATE_LIMIT
            distance_expression = "emb.embedding <=> (:query_vec)::vector"
            # Índices ANN podem aplicar filtros relacionais somente depois da
            # varredura aproximada. A soma neutra impede esse plano nos
            # recortes filtrados e força o top-k exato dentro do universo já
            # reduzido. A busca global continua apta a usar o índice vetorial.
            order_expression = (
                f"({distance_expression}) + 0.0" if filters else distance_expression
            )
            query_df = text(f"""
                SELECT e.*,
                       {distance_expression} AS cosine_distance
                FROM empenhos e
                JOIN empenho_embeddings emb ON emb.idempenho = e.idempenho
                WHERE {where_clause}
                  AND emb.embedding IS NOT NULL
                ORDER BY {order_expression}
                LIMIT :candidate_limit
            """)
        else:
            query_df = text(f"""
                SELECT e.*
                FROM empenhos e
                WHERE {where_clause}
            """)

        df_results = pd.read_sql(query_df, conn, params=params)

    # A consulta SQL já devolve os candidatos em ordem de proximidade.
    if embed_query is not None:
        df_results["similaridade"] = df_results["cosine_distance"].apply(
            lambda d: 1 / (1 + d) if d is not None else None
        )
        # aplica corte mínimo (ex.: >= 0.6) e mantém top 200 para rerank
        df_results = df_results[df_results["similaridade"].fillna(0) >= 0.6]
        df_results = df_results.sort_values(
            by="similaridade",
            ascending=False,
            na_position="last",
        ).head(200)
    else:
        df_results["similaridade"] = None

    # Colocar no formato aceitável pelo frontend:
    filtered = [
        {
            "document": row["historico"],
            "metadata": {
                "idempenho": str(row["idempenho"]),
                "ente": str(row["ente"]),
                "unidade": str(row["unidade"]),
                "elemdespesatce": str(row["elemdespesatce"]),
                "credor": str(row["credor"]),
                "vlr_empenho": str(row["vlr_empenho"]),
                "dtempenho": (
                    row["dtempenho"].strftime("%Y-%m-%d")
                    if hasattr(row["dtempenho"], "strftime")
                    else str(row["dtempenho"])
                ),
            },
            # O frontend chama de distance; aqui enviamos a similaridade calculada
            "distance": row["similaridade"],
        }
        for _, row in df_results.iterrows()
    ]

    return filtered


def get_unidades_uniques():
    query_df = text("""
        SELECT DISTINCT ente, unidade, idunid
        FROM empenhos
    """)

    with get_engine().connect() as conn:
        df_unidades = pd.read_sql(query_df, conn)

    # Force conversion to plain Python lists/strings
    result = (
        df_unidades
        .groupby("ente")[["unidade", "idunid"]]
        .apply(lambda g: [[str(u), str(i)] for u, i in g.values.tolist()])
        .to_dict()
    )

    return result

    
def get_autocomplete_suggestions(tipo: int, consulta: str, unidade: str = "", limite: int = 5):
    """Consulta um catálogo pequeno e indexado, sem materializar os empenhos."""
    if tipo == 2:
        query = text("""
            WITH nearest AS MATERIALIZED (
                SELECT
                    elemento AS best_match,
                    frequencia,
                    valor_normalizado <-> CAST(:consulta AS text) AS lexical_distance
                FROM autocomplete_elementos
                WHERE unidade = :unidade
                  AND valor_normalizado ILIKE :contains
                ORDER BY valor_normalizado <-> CAST(:consulta AS text)
                LIMIT :candidate_limit
            )
            SELECT
                best_match,
                1.0 / (1.0 + lexical_distance) AS score
            FROM nearest
            ORDER BY lexical_distance, frequencia DESC, best_match
            LIMIT :limite
        """)
        params = {
            "consulta": consulta,
            "contains": _contains_pattern(consulta),
            "unidade": unidade,
            "candidate_limit": AUTOCOMPLETE_CANDIDATE_LIMIT,
            "limite": limite,
        }
    elif tipo == 3:
        query = text("""
            WITH nearest AS MATERIALIZED (
                SELECT
                    credor AS best_match,
                    frequencia,
                    valor_normalizado <-> CAST(:consulta AS text) AS lexical_distance
                FROM autocomplete_credores
                WHERE valor_normalizado ILIKE :contains
                ORDER BY valor_normalizado <-> CAST(:consulta AS text)
                LIMIT :candidate_limit
            )
            SELECT
                best_match,
                1.0 / (1.0 + lexical_distance) AS score
            FROM nearest
            ORDER BY lexical_distance, frequencia DESC, best_match
            LIMIT :limite
        """)
        params = {
            "consulta": consulta,
            "contains": _contains_pattern(consulta),
            "candidate_limit": AUTOCOMPLETE_CANDIDATE_LIMIT,
            "limite": limite,
        }
    else:
        raise ValueError(f"Tipo de autocomplete inválido: {tipo}")

    with get_engine().connect() as conn:
        rows = conn.execute(query, params).mappings().all()

    return [
        {
            "best_match": str(row["best_match"]),
            "score": float(row["score"]),
        }
        for row in rows
    ]

def _projection_stats(connection, source_sql, params):
    """Calcula a escala do recorte inteiro sem materializá-lo no processo web."""
    row = connection.execute(
        text(f"""
            WITH projection_source AS (
                {source_sql}
            ), components AS (
                SELECT
                    ((embedding_reduced::real[])[1])::double precision AS x,
                    ((embedding_reduced::real[])[2])::double precision AS y,
                    ((embedding_reduced::real[])[3])::double precision AS z
                FROM projection_source
            )
            SELECT
                COUNT(*) AS total,
                AVG(x) AS mean_x,
                AVG(y) AS mean_y,
                AVG(z) AS mean_z,
                STDDEV_POP(x) AS std_x,
                STDDEV_POP(y) AS std_y,
                STDDEV_POP(z) AS std_z
            FROM components
        """),
        params,
    ).mappings().one()
    return dict(row)


def get_embeddings_3d_page(ente, unidade, *, limit, offset):
    """Retorna uma página das médias por elemento e a escala do recorte."""
    source_sql = """
        SELECT
            e.elemdespesatce,
            AVG(ee.embedding_reduced) AS embedding_reduced
        FROM empenho_embeddings ee
        JOIN empenhos e ON e.idempenho = ee.idempenho
        WHERE e.ente = :ente
          AND e.unidade = :unidade
          AND ee.embedding_reduced IS NOT NULL
        GROUP BY e.elemdespesatce
    """
    params = {"ente": ente, "unidade": unidade}
    with get_engine().connect() as connection:
        stats = _projection_stats(connection, source_sql, params)
        rows = connection.execute(
            text(f"""
                WITH projection_source AS (
                    {source_sql}
                )
                SELECT elemdespesatce, embedding_reduced::text AS embedding_reduced
                FROM projection_source
                ORDER BY elemdespesatce NULLS LAST
                LIMIT :limit OFFSET :offset
            """),
            {**params, "limit": limit, "offset": offset},
        ).mappings().all()
    return [dict(row) for row in rows], stats


def get_embeddings_3d_detail_page(elemdespesatce, ente, unidade, *, limit, offset):
    """Retorna uma página de empenhos e a escala do recorte detalhado."""
    source_sql = """
        SELECT
            ee.embedding_reduced,
            e.idempenho,
            e.historico,
            e.elemdespesatce,
            e.credor,
            e.dtempenho,
            e.vlr_empenho
        FROM empenho_embeddings ee
        JOIN empenhos e ON e.idempenho = ee.idempenho
        WHERE e.ente = :ente
          AND e.unidade = :unidade
          AND e.elemdespesatce = :elemdespesatce
          AND ee.embedding_reduced IS NOT NULL
    """
    params = {
        "elemdespesatce": elemdespesatce,
        "ente": ente,
        "unidade": unidade,
    }
    with get_engine().connect() as connection:
        stats = _projection_stats(connection, source_sql, params)
        rows = connection.execute(
            text(f"""
                WITH projection_source AS (
                    {source_sql}
                )
                SELECT
                    embedding_reduced::text AS embedding_reduced,
                    idempenho,
                    historico,
                    elemdespesatce,
                    credor,
                    dtempenho,
                    vlr_empenho
                FROM projection_source
                ORDER BY idempenho
                LIMIT :limit OFFSET :offset
            """),
            {**params, "limit": limit, "offset": offset},
        ).mappings().all()
    return [dict(row) for row in rows], stats
