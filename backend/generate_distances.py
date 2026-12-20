"""Gera similaridades entre empenhos, com retomada segura por grupo."""

from __future__ import annotations

import argparse
import json
import os
import re
from pathlib import Path

from dotenv import load_dotenv
import numpy as np
import pandas as pd
from sqlalchemy import create_engine, text
from sqlalchemy.engine import Engine, URL
from tqdm import tqdm


SCHEMA_PATTERN = re.compile(r"^[a-z_][a-z0-9_]*$")


def validated_schema(schema: str) -> str:
    if not SCHEMA_PATTERN.fullmatch(schema):
        raise ValueError(f"Schema inválido: {schema}")
    return schema


def table(schema: str, name: str) -> str:
    return f'"{validated_schema(schema)}"."{name}"'


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        description="Geração de distâncias entre empenhos de múltiplos anos"
    )
    parser.add_argument("--anos", type=int, nargs="+", required=True)
    parser.add_argument("--schema", required=True)
    parser.add_argument("--limite-grupo", "--limite_grupo", type=int, default=None)
    parser.add_argument("--batch-size", "--batch_size", type=int, default=100000)
    parser.add_argument("--block-size", "--block_size", type=int, default=500)
    parser.add_argument("--janela-dias", "--janela_dias", type=int, default=None)
    parser.add_argument("--debug", action="store_true")
    parser.add_argument("--skip-backfill-ids", "--skip_backfill_ids", action="store_true")
    return parser


def parse_args(argv=None) -> argparse.Namespace:
    parser = build_parser()
    args = parser.parse_args(argv)
    try:
        validated_schema(args.schema)
    except ValueError as exc:
        parser.error(str(exc))
    if not args.anos or any(year < 2000 or year > 2100 for year in args.anos):
        parser.error("--anos contém valor inválido")
    if args.batch_size <= 0 or args.block_size <= 0:
        parser.error("--batch-size e --block-size devem ser maiores que zero")
    if args.limite_grupo is not None and args.limite_grupo < 2:
        parser.error("--limite-grupo deve ser pelo menos 2")
    if args.janela_dias is not None and args.janela_dias < 0:
        parser.error("--janela-dias não pode ser negativa")
    return args


def create_database_engine() -> Engine:
    load_dotenv(Path(__file__).with_name(".env"))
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
        )
    )


def validar_schema(engine: Engine, schema: str) -> None:
    schema = validated_schema(schema)
    required_tables = {"empenhos", "empenho_embeddings", "empenho_distancias"}
    required_dist_columns = {
        "ente", "idunid", "ano", "elemdespesatce", "idempenho_1",
        "idempenho_2", "similaridade", "id_empenho_1", "id_empenho_2",
    }
    required_embedding_columns = {"id_empenho", "embedding_array"}
    with engine.begin() as connection:
        tables = {
            row[0]
            for row in connection.execute(
                text(
                    """
                    SELECT table_name FROM information_schema.tables
                    WHERE table_schema = :schema AND table_name = ANY(:tables)
                    """
                ),
                {"schema": schema, "tables": list(required_tables)},
            )
        }
        missing = sorted(required_tables - tables)
        if missing:
            raise RuntimeError(f"Tabelas ausentes no schema {schema}: {missing}")
        distance_columns = {
            row[0]
            for row in connection.execute(
                text(
                    """
                    SELECT column_name FROM information_schema.columns
                    WHERE table_schema = :schema AND table_name = 'empenho_distancias'
                    """
                ),
                {"schema": schema},
            )
        }
        missing = sorted(required_dist_columns - distance_columns)
        if missing:
            raise RuntimeError(f"Colunas ausentes em {schema}.empenho_distancias: {missing}")
        embedding_columns = {
            row[0]
            for row in connection.execute(
                text(
                    """
                    SELECT column_name FROM information_schema.columns
                    WHERE table_schema = :schema AND table_name = 'empenho_embeddings'
                    """
                ),
                {"schema": schema},
            )
        }
        missing = sorted(required_embedding_columns - embedding_columns)
        if missing:
            raise RuntimeError(f"Colunas ausentes em {schema}.empenho_embeddings: {missing}")


def backfill_ids_existentes(engine: Engine, schema: str) -> None:
    distances = table(schema, "empenho_distancias")
    empenhos = table(schema, "empenhos")
    with engine.begin() as connection:
        result_1 = connection.execute(text(f"""
            UPDATE {distances} d SET id_empenho_1 = e.id FROM {empenhos} e
            WHERE d.id_empenho_1 IS NULL AND d.idempenho_1 = e.idempenho
        """))
        result_2 = connection.execute(text(f"""
            UPDATE {distances} d SET id_empenho_2 = e.id FROM {empenhos} e
            WHERE d.id_empenho_2 IS NULL AND d.idempenho_2 = e.idempenho
        """))
    print(f"[INFO] Backfill id_empenho_1: {result_1.rowcount} linhas atualizadas")
    print(f"[INFO] Backfill id_empenho_2: {result_2.rowcount} linhas atualizadas")


def cosine_similarity_matrix(left: np.ndarray, right: np.ndarray) -> np.ndarray:
    """Calcula similaridade cosseno sem depender de scikit-learn/SciPy."""
    left = np.asarray(left, dtype=np.float32)
    right = np.asarray(right, dtype=np.float32)
    left_norms = np.linalg.norm(left, axis=1, keepdims=True)
    right_norms = np.linalg.norm(right, axis=1, keepdims=True).T
    denominators = left_norms * right_norms
    products = left @ right.T
    return np.divide(
        products,
        denominators,
        out=np.zeros_like(products, dtype=np.float32),
        where=denominators != 0,
    )


def gerar_pares_em_blocos(vectors, block_size):
    size = vectors.shape[0]
    for start in range(0, size, block_size):
        similarities = cosine_similarity_matrix(vectors[start:start + block_size], vectors)
        for offset in range(similarities.shape[0]):
            for other in range(size):
                current = start + offset
                if current < other:
                    yield current, other, similarities[offset, other]


def gerar_pares_com_janela(vectors, dates, window_days):
    for current in range(len(vectors)):
        for other in range(current + 1, len(vectors)):
            if (dates[other] - dates[current]).days > window_days:
                break
            similarity = cosine_similarity_matrix(
                vectors[current:current + 1], vectors[other:other + 1]
            )[0][0]
            yield current, other, similarity


def group_key(year, entity, unit_id, element) -> str:
    return json.dumps(
        [int(year), str(entity), int(unit_id), str(element)],
        ensure_ascii=False,
        separators=(",", ":"),
    )


class NullCheckpoint:
    def is_completed(self, _unit_key: str) -> bool:
        return False

    def start(self, _unit_key: str) -> None:
        return None

    def complete(self, _unit_key: str, _input_count: int, _output_count: int) -> None:
        return None

    def fail(self, _unit_key: str, _error: str) -> None:
        return None


def delete_group(engine, schema, year, entity, unit_id, element) -> None:
    distances = table(schema, "empenho_distancias")
    with engine.begin() as connection:
        connection.execute(
            text(f"""
                DELETE FROM {distances}
                WHERE ano = :ano AND ente = :ente AND idunid = :idunid
                  AND elemdespesatce = :elemento
            """),
            {"ano": year, "ente": entity, "idunid": int(unit_id), "elemento": element},
        )


def insert_records(engine, schema, records) -> None:
    if not records:
        return
    distances = table(schema, "empenho_distancias")
    with engine.begin() as connection:
        connection.execute(
            text(f"""
                INSERT INTO {distances} (
                    ente, idunid, ano, elemdespesatce, idempenho_1,
                    idempenho_2, similaridade, id_empenho_1, id_empenho_2
                ) VALUES (
                    :ente, :idunid, :ano, :elemdespesatce, :idempenho_1,
                    :idempenho_2, :similaridade, :id_empenho_1, :id_empenho_2
                )
                ON CONFLICT (ente, idunid, ano, elemdespesatce, idempenho_1, idempenho_2)
                DO UPDATE SET similaridade = EXCLUDED.similaridade,
                    id_empenho_1 = EXCLUDED.id_empenho_1,
                    id_empenho_2 = EXCLUDED.id_empenho_2
            """),
            records,
        )


def load_group(engine, schema, year, entity, unit_id, element) -> pd.DataFrame:
    empenhos = table(schema, "empenhos")
    embeddings = table(schema, "empenho_embeddings")
    query = text(f"""
        SELECT e.id AS id_empenho, e.idempenho, e.dtempenho, emb.embedding_array
        FROM {empenhos} e
        JOIN {embeddings} emb ON emb.id_empenho = e.id
        WHERE e.ano = :ano AND e.ente = :ente AND e.idunid = :idunid
          AND e.elemdespesatce = :elemento AND emb.embedding_array IS NOT NULL
        ORDER BY e.dtempenho NULLS LAST, e.id
    """)
    with engine.connect() as connection:
        return pd.read_sql(
            query,
            connection,
            params={"ano": year, "ente": entity, "idunid": int(unit_id), "elemento": element},
        )


def process_group(engine, schema, args, year, entity, unit_id, element) -> tuple[int, int]:
    frame = load_group(engine, schema, year, entity, unit_id, element)
    if args.limite_grupo and len(frame) > args.limite_grupo:
        frame = frame.sample(args.limite_grupo, random_state=42)

    dates = None
    if args.janela_dias is not None and not frame.empty:
        frame["dtempenho"] = pd.to_datetime(frame["dtempenho"], errors="coerce")
        before = len(frame)
        frame = frame.dropna(subset=["dtempenho"]).sort_values(["dtempenho", "id_empenho"])
        if args.debug and len(frame) != before:
            print(
                f"[DEBUG] {before - len(frame)} empenhos sem data ignorados em "
                f"{year}-{entity}-{unit_id}-{element}"
            )
        dates = frame["dtempenho"].tolist()

    if len(frame) < 2:
        return len(frame), 0

    vectors = np.stack(
        frame["embedding_array"].apply(lambda value: np.array(value, dtype=np.float32))
    )
    identifiers = frame["idempenho"].tolist()
    numeric_ids = frame["id_empenho"].astype(int).tolist()
    pairs = (
        gerar_pares_em_blocos(vectors, args.block_size)
        if args.janela_dias is None
        else gerar_pares_com_janela(vectors, dates, args.janela_dias)
    )
    records = []
    pair_count = 0
    for first, second, similarity in pairs:
        records.append({
            "ano": int(year), "ente": entity, "idunid": int(unit_id),
            "elemdespesatce": element, "idempenho_1": identifiers[first],
            "idempenho_2": identifiers[second], "similaridade": float(similarity),
            "id_empenho_1": numeric_ids[first], "id_empenho_2": numeric_ids[second],
        })
        pair_count += 1
        if len(records) >= args.batch_size:
            insert_records(engine, schema, records)
            records = []
    insert_records(engine, schema, records)
    return len(frame), pair_count


def list_groups(engine, schema, year) -> pd.DataFrame:
    empenhos = table(schema, "empenhos")
    embeddings = table(schema, "empenho_embeddings")
    with engine.connect() as connection:
        return pd.read_sql(
            text(f"""
                SELECT DISTINCT e.ente, e.idunid, e.elemdespesatce
                FROM {empenhos} e
                JOIN {embeddings} emb ON emb.id_empenho = e.id
                WHERE e.ano = :ano AND emb.embedding_array IS NOT NULL
                  AND e.ente IS NOT NULL AND e.idunid IS NOT NULL
                  AND e.elemdespesatce IS NOT NULL
                ORDER BY e.ente, e.idunid, e.elemdespesatce
            """),
            connection,
            params={"ano": year},
        )


def run_generation(args, engine: Engine, checkpoint=None) -> dict:
    schema = validated_schema(args.schema)
    checkpoint = checkpoint or NullCheckpoint()
    validar_schema(engine, schema)
    if not args.skip_backfill_ids:
        backfill_ids_existentes(engine, schema)

    summary = {
        "status": "completed", "schema": schema, "groups": 0,
        "groups_completed": 0, "groups_skipped": 0,
        "input_count": 0, "output_count": 0,
    }
    for year in args.anos:
        groups = list_groups(engine, schema, year)
        summary["groups"] += len(groups)
        for row in tqdm(groups.itertuples(), total=len(groups), desc=f"Processando {year}"):
            key = group_key(year, row.ente, row.idunid, row.elemdespesatce)
            if checkpoint.is_completed(key):
                summary["groups_skipped"] += 1
                continue
            checkpoint.start(key)
            try:
                delete_group(engine, schema, year, row.ente, row.idunid, row.elemdespesatce)
                input_count, output_count = process_group(
                    engine, schema, args, year, row.ente, row.idunid, row.elemdespesatce
                )
                checkpoint.complete(key, input_count, output_count)
            except Exception as exc:
                checkpoint.fail(key, str(exc))
                raise
            summary["groups_completed"] += 1
            summary["input_count"] += input_count
            summary["output_count"] += output_count
    return summary


def main(argv=None, *, db_engine=None, checkpoint=None) -> dict:
    args = parse_args(argv)
    engine = db_engine or create_database_engine()
    try:
        return run_generation(args, engine, checkpoint)
    finally:
        if db_engine is None:
            engine.dispose()


if __name__ == "__main__":
    try:
        result = main()
        print(json.dumps(result, ensure_ascii=False))
    except (OSError, RuntimeError, ValueError) as exc:
        build_parser().exit(2, f"Erro: {exc}\n")
