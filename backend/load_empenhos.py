import argparse
import numbers
import os
import re
import time
from typing import Iterable

import pandas as pd
from dotenv import load_dotenv
from psycopg2.extras import execute_batch, execute_values
from sqlalchemy import create_engine, text
from sqlalchemy.engine import Engine, URL


load_dotenv()


DB_USER = os.getenv("POSTGRES_USER")
DB_PASS = os.getenv("POSTGRES_PASSWORD")
DB_HOST = os.getenv("POSTGRES_HOST")
DB_PORT = os.getenv("POSTGRES_PORT")
DB_NAME = os.getenv("POSTGRES_DB")


EMPENHOS_SOURCE_COLUMNS = {
    "idempenho",
    "ano",
    "vlr_anulacaoempenho",
    "cdfontetce",
    "cdfonteug",
    "cnpjraiz",
    "cpfcnpjcredorqtnrs",
    "cpfcnpjcredor",
    "credor",
    "dtempenho",
    "defontetce",
    "defonteug",
    "deprograma",
    "deprojativ",
    "dtanomes",
    "elemento",
    "elemdespesatce",
    "elemdespesaug",
    "ente",
    "esfera",
    "funcao",
    "historico",
    "idcontrato",
    "idfonte",
    "idfuncao",
    "id_orgao",
    "idprograma",
    "idsubfuncao",
    "idunid",
    "idorgao",
    "nrfonte",
    "nrfonteug",
    "nrlicitacao",
    "nrprojativ",
    "nrempenho",
    "progtrab",
    "progtrabred",
    "projativ",
    "subfuncao",
    "tp_empenho",
    "unidade",
    "vlr_empenho",
    "vlr_anul_liquidacao",
    "vlr_liquidacao",
    "vlr_pagto",
    "vlr_retencao",
    "vlr_subempenho",
    "vlr_empenhado",
    "vlr_liquidado",
    "vlr_pago",
    "cgelem",
    "cgprogtrab",
    "cgigual",
    "cod_elem",
    "cod_pt",
    "cg",
    "cgtitulo",
    "cgdesc",
    "cgtittce",
    "cgfreq",
    "cglevel",
    "cgpai",
    "cgroot",
    "cgchild",
}

EMPENHOS_INSERT_COLUMNS = [
    "idempenho",
    "ano",
    "vlr_anulacaoempenho",
    "cdfontetce",
    "cdfonteug",
    "cnpjraiz",
    "cpfcnpjcredorqtnrs",
    "cpfcnpjcredor",
    "credor",
    "dtempenho",
    "defontetce",
    "defonteug",
    "deprograma",
    "deprojativ",
    "dtanomes",
    "elemento",
    "elemdespesatce",
    "elemdespesaug",
    "ente",
    "esfera",
    "funcao",
    "historico",
    "idcontrato",
    "idfonte",
    "idfuncao",
    "id_orgao",
    "idprograma",
    "idsubfuncao",
    "idunid",
    "idorgao",
    "nrfonte",
    "nrfonteug",
    "nrlicitacao",
    "nrprojativ",
    "nrempenho",
    "progtrab",
    "progtrabred",
    "projativ",
    "subfuncao",
    "tp_empenho",
    "unidade",
    "vlr_empenho",
    "vlr_anul_liquidacao",
    "vlr_liquidacao",
    "vlr_pagto",
    "vlr_retencao",
    "vlr_subempenho",
    "vlr_empenhado",
    "vlr_liquidado",
    "vlr_pago",
    "cgelem",
    "cgprogtrab",
    "cgigual",
    "cod_elem",
    "cod_pt",
    "cg",
    "cgtitulo",
    "cgdesc",
    "cgtittce",
    "cgfreq",
    "cglevel",
    "cgpai",
    "cgroot",
    "cgchild",
    "id_jurisdicionado",
]

CRITICAL_COLUMNS = ["idempenho", "ente", "ano", "idunid", "nrempenho", "elemdespesatce", "unidade"]

INTEGER_COLUMNS = [
    "ano",
    "cdfontetce",
    "cdfonteug",
    "cpfcnpjcredorqtnrs",
    "dtanomes",
    "elemento",
    "idfonte",
    "idfuncao",
    "idprograma",
    "idsubfuncao",
    "idunid",
    "nrfonte",
    "nrfonteug",
    "nrprojativ",
    "nrempenho",
    "cgelem",
    "cgprogtrab",
    "cod_pt",
    "cg",
    "cgfreq",
    "cgpai",
    "cgroot",
    "cgchild",
    "id_jurisdicionado",
]

NUMERIC_COLUMNS = [
    "vlr_anulacaoempenho",
    "id_orgao",
    "idorgao",
    "vlr_empenho",
    "vlr_anul_liquidacao",
    "vlr_liquidacao",
    "vlr_pagto",
    "vlr_retencao",
    "vlr_subempenho",
    "vlr_empenhado",
    "vlr_liquidado",
    "vlr_pago",
    "cod_elem",
]


SCHEMA_PATTERN = re.compile(r"^[a-z_][a-z0-9_]*$")


def validated_schema(schema: str) -> str:
    if not SCHEMA_PATTERN.fullmatch(schema):
        raise ValueError(f"Nome de schema inválido: {schema}")
    return schema


def qualified_table(schema: str, table: str) -> str:
    return f'"{validated_schema(schema)}"."{table}"'


def parse_args(argv=None) -> argparse.Namespace:
    parser = argparse.ArgumentParser(description="Carrega empenhos no schema atual do PostgreSQL.")
    parser.add_argument("--input", default="data/tce_large.parquet", help="Arquivo parquet de entrada.")
    parser.add_argument("--batch-size", type=int, default=5000, help="Tamanho dos lotes de insert.")
    parser.add_argument(
        "--schema",
        required=True,
        help="Schema versionado pipeline_<run_id> de destino.",
    )
    parser.add_argument("--dry-run", action="store_true", help="Valida e prepara os dados sem inserir.")
    parser.add_argument("--validate-only", action="store_true", help="Apenas valida o schema do banco.")
    parser.add_argument(
        "--truncate-empenhos",
        action="store_true",
        help="Executa TRUNCATE em empenhos no schema de destino antes da carga.",
    )
    parser.add_argument(
        "--upsert",
        action="store_true",
        help="Atualiza registros existentes quando idempenho já estiver carregado.",
    )
    parser.add_argument(
        "--ensure-indexes",
        action="store_true",
        help="Garante índices básicos caso o schema tenha sido criado sem eles.",
    )
    args = parser.parse_args(argv)
    try:
        validated_schema(args.schema)
    except ValueError as exc:
        parser.error(str(exc))
    if args.batch_size <= 0:
        parser.error("--batch-size deve ser maior que zero")
    return args


def get_engine() -> Engine:
    missing = [
        name
        for name, value in {
            "POSTGRES_USER": DB_USER,
            "POSTGRES_PASSWORD": DB_PASS,
            "POSTGRES_HOST": DB_HOST,
            "POSTGRES_PORT": DB_PORT,
            "POSTGRES_DB": DB_NAME,
        }.items()
        if not value
    ]
    if missing:
        raise RuntimeError(f"Variáveis de ambiente ausentes: {', '.join(missing)}")

    url = URL.create(
        "postgresql+psycopg2",
        username=DB_USER,
        password=DB_PASS,
        host=DB_HOST,
        port=int(DB_PORT),
        database=DB_NAME,
    )
    return create_engine(url)


def normalize_identifier(value, width: int | None = None) -> str | None:
    if pd.isna(value):
        return None

    if isinstance(value, numbers.Integral):
        value = str(value)
    elif isinstance(value, numbers.Real) and float(value).is_integer():
        value = str(int(value))
    else:
        value = str(value).strip()

    if not value:
        return None

    digits = re.sub(r"\D", "", value)
    if not digits:
        return value

    if width:
        return digits.zfill(width)[-width:]
    return digits


def normalize_string(value) -> str | None:
    if pd.isna(value):
        return None
    value = str(value).strip()
    return value or None


def normalize_bool(value):
    if pd.isna(value):
        return None
    if isinstance(value, bool):
        return value
    normalized = str(value).strip().lower()
    if normalized in {"true", "t", "1", "sim", "s", "yes", "y"}:
        return True
    if normalized in {"false", "f", "0", "nao", "não", "n", "no"}:
        return False
    return None


def load_dataframe(path: str) -> pd.DataFrame:
    print(f"Lendo arquivo parquet: {path}")
    df = pd.read_parquet(path)

    if "index" in df.columns:
        df = df.drop(columns=["index"])

    df.columns = [c.lower() for c in df.columns]
    df = df[[c for c in df.columns if c in EMPENHOS_SOURCE_COLUMNS]]

    missing = [c for c in CRITICAL_COLUMNS if c not in df.columns]
    if missing:
        raise ValueError(f"Campos críticos ausentes no DataFrame: {missing}")

    before = len(df)
    df = df.drop_duplicates(subset=["idempenho"], keep="first")
    print(f"Linhas após remover duplicatas por idempenho: {len(df)} de {before}")
    print(f"idempenho únicos: {df['idempenho'].nunique()}")
    return df


def convert_types(df: pd.DataFrame) -> pd.DataFrame:
    print("Convertendo e normalizando tipos...")
    df = df.copy()

    if "dtempenho" in df.columns:
        df["dtempenho"] = pd.to_datetime(df["dtempenho"], errors="coerce").dt.date

    for col in INTEGER_COLUMNS:
        if col in df.columns:
            df[col] = pd.to_numeric(df[col], errors="coerce").astype("Int64")

    for col in NUMERIC_COLUMNS:
        if col in df.columns:
            df[col] = pd.to_numeric(df[col], errors="coerce")

    for col in ["idempenho", "idcontrato", "nrlicitacao"]:
        if col in df.columns:
            df[col] = df[col].map(normalize_string)

    if "cnpjraiz" in df.columns:
        df["cnpjraiz"] = df["cnpjraiz"].map(lambda value: normalize_identifier(value, 8))

    if "cpfcnpjcredor" in df.columns:
        df["cpfcnpjcredor"] = df["cpfcnpjcredor"].map(normalize_identifier)

    if "cgigual" in df.columns:
        df["cgigual"] = df["cgigual"].map(normalize_bool)

    before = len(df)
    df = df.drop_duplicates(subset=["idempenho"], keep="first")
    if len(df) != before:
        print(f"Duplicatas adicionais após normalizar idempenho: {before - len(df)}")

    print("Conversão concluída")
    return df


def validate_database_schema(engine: Engine, schema: str) -> None:
    schema = validated_schema(schema)
    print(f"Validando schema {schema} do banco...")
    required_tables = {"empenhos", "municipios", "jurisdicionados"}
    required_empenhos_columns = set(EMPENHOS_INSERT_COLUMNS) | {"id"}

    with engine.begin() as conn:
        tables = {
            row[0]
            for row in conn.execute(
                text(
                    """
                    SELECT table_name
                    FROM information_schema.tables
                    WHERE table_schema = :schema
                      AND table_name = ANY(:tables)
                    """
                ),
                {"schema": schema, "tables": list(required_tables)},
            )
        }
        missing_tables = sorted(required_tables - tables)
        if missing_tables:
            raise RuntimeError(
                f"Tabelas ausentes no schema {schema}: "
                f"{missing_tables}. Crie a geração pelo orquestrador transacional."
            )

        columns = {
            row[0]
            for row in conn.execute(
                text(
                    """
                    SELECT column_name
                    FROM information_schema.columns
                    WHERE table_schema = :schema
                      AND table_name = 'empenhos'
                    """
                ),
                {"schema": schema},
            )
        }
        missing_columns = sorted(required_empenhos_columns - columns)
        if missing_columns:
            raise RuntimeError(f"Colunas ausentes em {schema}.empenhos: {missing_columns}")

        constraints = {
            row[0]
            for row in conn.execute(
                text(
                    """
                    SELECT constraint_name
                    FROM information_schema.table_constraints
                    WHERE table_schema = :schema
                      AND table_name = 'empenhos'
                      AND constraint_name IN ('empenhos_pkey', 'empenhos_idempenho_uk', 'fk_jurisdicionado')
                    """
                ),
                {"schema": schema},
            )
        }
        missing_constraints = sorted(
            {"empenhos_pkey", "empenhos_idempenho_uk", "fk_jurisdicionado"} - constraints
        )
        if missing_constraints:
            raise RuntimeError(f"Constraints ausentes em {schema}.empenhos: {missing_constraints}")

        id_default = conn.execute(
            text(
                """
                SELECT column_default
                FROM information_schema.columns
                WHERE table_schema = :schema
                  AND table_name = 'empenhos'
                  AND column_name = 'id'
                """
            ),
            {"schema": schema},
        ).scalar()
        if not id_default or "nextval" not in id_default:
            raise RuntimeError(f"{schema}.empenhos.id não possui default de sequence.")

    print("Schema validado")


def truncate_empenhos(engine: Engine, schema: str) -> None:
    table = qualified_table(schema, "empenhos")
    with engine.begin() as conn:
        print(f"Truncando {schema}.empenhos com RESTART IDENTITY CASCADE...")
        conn.execute(text(f"TRUNCATE TABLE {table} RESTART IDENTITY CASCADE"))


def clean_dimension_pairs(df: pd.DataFrame) -> pd.DataFrame:
    pairs = df[["ente", "unidade"]].copy()
    pairs["ente"] = pairs["ente"].map(normalize_string)
    pairs["unidade"] = pairs["unidade"].map(normalize_string)
    return pairs.dropna(subset=["ente", "unidade"]).drop_duplicates()


def upsert_municipios(raw_conn, df: pd.DataFrame, schema: str) -> None:
    municipios_table = qualified_table(schema, "municipios")
    municipios = sorted(clean_dimension_pairs(df)["ente"].drop_duplicates().tolist())
    if not municipios:
        print("Nenhum município válido encontrado para carregar.")
        return

    with raw_conn.cursor() as cur:
        execute_values(
            cur,
            f"""
            INSERT INTO {municipios_table} (nome)
            VALUES %s
            ON CONFLICT (nome) DO NOTHING
            """,
            [(nome,) for nome in municipios],
            page_size=5000,
        )
    print(f"Municípios verificados/inseridos: {len(municipios)}")


def upsert_jurisdicionados(raw_conn, df: pd.DataFrame, schema: str) -> None:
    jurisdicionados_table = qualified_table(schema, "jurisdicionados")
    municipios_table = qualified_table(schema, "municipios")
    pairs = clean_dimension_pairs(df)
    if pairs.empty:
        print("Nenhum jurisdicionado válido encontrado para carregar.")
        return

    with raw_conn.cursor() as cur:
        execute_values(
            cur,
            f"""
            INSERT INTO {jurisdicionados_table} (nome, id_municipio)
            VALUES %s
            ON CONFLICT (nome, id_municipio) DO NOTHING
            """,
            [(row.unidade, row.ente) for row in pairs.itertuples(index=False)],
            template=f"""
            (
                %s,
                (SELECT id FROM {municipios_table} WHERE nome = %s)
            )
            """,
            page_size=5000,
        )
    print(f"Jurisdicionados verificados/inseridos: {len(pairs)}")


def attach_id_jurisdicionado(
    engine: Engine,
    df: pd.DataFrame,
    schema: str,
) -> pd.DataFrame:
    print("Resolvendo id_jurisdicionado...")
    jurisdicionados_table = qualified_table(schema, "jurisdicionados")
    municipios_table = qualified_table(schema, "municipios")
    query = f"""
        SELECT
            m.nome AS ente,
            j.nome AS unidade,
            j.id AS id_jurisdicionado
        FROM {jurisdicionados_table} j
        JOIN {municipios_table} m ON m.id = j.id_municipio
    """
    mapping = pd.read_sql(query, engine)

    prepared = df.copy()
    prepared["ente"] = prepared["ente"].map(normalize_string)
    prepared["unidade"] = prepared["unidade"].map(normalize_string)
    prepared = prepared.drop(columns=["id_jurisdicionado"], errors="ignore")
    prepared = prepared.merge(mapping, how="left", on=["ente", "unidade"])
    prepared["id_jurisdicionado"] = pd.to_numeric(
        prepared["id_jurisdicionado"], errors="coerce"
    ).astype("Int64")

    missing_fk = prepared["id_jurisdicionado"].isna().sum()
    if missing_fk:
        print(f"Aviso: {missing_fk} empenhos ficaram sem id_jurisdicionado.")
    return prepared


def ensure_columns(df: pd.DataFrame, columns: Iterable[str]) -> pd.DataFrame:
    df = df.copy()
    for col in columns:
        if col not in df.columns:
            df[col] = None
    return df[list(columns)]


def dataframe_records(df: pd.DataFrame) -> list[tuple]:
    obj = df.astype(object)
    obj = obj.where(pd.notna(obj), None)
    return [tuple(row) for row in obj.itertuples(index=False, name=None)]


def build_insert_sql(upsert: bool, schema: str) -> str:
    colnames = ", ".join(EMPENHOS_INSERT_COLUMNS)
    placeholders = ", ".join(["%s"] * len(EMPENHOS_INSERT_COLUMNS))

    if not upsert:
        conflict_clause = "ON CONFLICT (idempenho) DO NOTHING"
    else:
        assignments = ", ".join(
            f"{col} = EXCLUDED.{col}"
            for col in EMPENHOS_INSERT_COLUMNS
            if col != "idempenho"
        )
        conflict_clause = f"ON CONFLICT (idempenho) DO UPDATE SET {assignments}"

    return f"""
        INSERT INTO {qualified_table(schema, 'empenhos')} ({colnames})
        VALUES ({placeholders})
        {conflict_clause}
    """


def insert_empenhos(
    engine: Engine,
    df: pd.DataFrame,
    batch_size: int,
    upsert: bool,
    schema: str,
    checkpoint=None,
) -> dict:
    insert_df = ensure_columns(df, EMPENHOS_INSERT_COLUMNS)
    total = len(insert_df)
    insert_sql = build_insert_sql(upsert, schema)

    print(f"Inserindo empenhos em lotes de {batch_size}...")
    start_time = time.time()
    last_log_time = start_time
    processed = 0
    skipped = 0

    raw_conn = engine.raw_connection()
    try:
        with raw_conn.cursor() as cur:
            for start in range(0, total, batch_size):
                end = min(start + batch_size, total)
                unit_key = f"rows:{start:012d}:{end:012d}"
                if checkpoint is not None and checkpoint.is_completed(unit_key):
                    processed += end - start
                    skipped += end - start
                    continue
                batch = dataframe_records(insert_df.iloc[start:end])
                if checkpoint is not None:
                    checkpoint.start(unit_key)
                try:
                    execute_batch(cur, insert_sql, batch, page_size=batch_size)
                    raw_conn.commit()
                    if checkpoint is not None:
                        checkpoint.complete(unit_key, len(batch), len(batch))
                except Exception as exc:
                    raw_conn.rollback()
                    if checkpoint is not None:
                        checkpoint.fail(unit_key, str(exc))
                    raise
                processed += len(batch)

                if processed % 100000 < batch_size or processed == total:
                    now = time.time()
                    elapsed = now - start_time
                    interval = now - last_log_time
                    print(
                        f"{processed}/{total} registros processados "
                        f"(tempo total: {elapsed:.1f}s, intervalo: {interval:.1f}s)"
                    )
                    last_log_time = now
    finally:
        raw_conn.close()

    print(f"Inserção concluída em {time.time() - start_time:.1f} segundos")
    return {"processed_rows": processed, "skipped_rows": skipped}


def ensure_indexes(engine: Engine, schema: str) -> None:
    schema = validated_schema(schema)
    empenhos_table = qualified_table(schema, "empenhos")
    with engine.begin() as conn:
        print("Garantindo índices básicos...")
        conn.execute(text(f'CREATE INDEX IF NOT EXISTS "{schema}".idx_ano ON {empenhos_table}(ano)'))
        conn.execute(text(f'CREATE INDEX IF NOT EXISTS "{schema}".idx_cnpj ON {empenhos_table}(cpfcnpjcredor)'))
        conn.execute(text(f'CREATE INDEX IF NOT EXISTS "{schema}".idx_nrlicitacao ON {empenhos_table}(nrlicitacao)'))
        conn.execute(text(f'CREATE INDEX IF NOT EXISTS "{schema}".idx_empenhos_idempenho ON {empenhos_table}(idempenho)'))
        conn.execute(text(
            f'CREATE INDEX IF NOT EXISTS "{schema}".idx_empenhos_consulta_recorte '
            f'ON {empenhos_table}(ente, unidade, elemdespesatce)'
        ))
        conn.execute(text(
            f'CREATE INDEX IF NOT EXISTS "{schema}".idx_empenhos_consulta_credor '
            f'ON {empenhos_table}(credor)'
        ))
        conn.execute(text(f"ANALYZE {empenhos_table}"))


def rebuild_autocomplete_catalogs(engine: Engine, schema: str) -> dict:
    """Reconstrói os catálogos lexicais consumidos pelo autocomplete."""
    schema = validated_schema(schema)
    quoted = f'"{schema}"'
    with engine.begin() as conn:
        has_pg_trgm = conn.execute(
            text("SELECT EXISTS (SELECT 1 FROM pg_extension WHERE extname = 'pg_trgm')")
        ).scalar_one()
        if not has_pg_trgm:
            raise RuntimeError(
                "A extensão pg_trgm é obrigatória; execute sql/02_init_pg_trgm.sql."
            )

        conn.execute(text(f"""
            CREATE TABLE IF NOT EXISTS {quoted}.autocomplete_credores (
                credor text PRIMARY KEY,
                valor_normalizado text NOT NULL,
                frequencia bigint NOT NULL CHECK (frequencia > 0)
            )
        """))
        conn.execute(text(f"""
            CREATE TABLE IF NOT EXISTS {quoted}.autocomplete_elementos (
                unidade text NOT NULL,
                elemento text NOT NULL,
                valor_normalizado text NOT NULL,
                frequencia bigint NOT NULL CHECK (frequencia > 0),
                PRIMARY KEY (unidade, elemento)
            )
        """))
        conn.execute(text(f"TRUNCATE {quoted}.autocomplete_credores"))
        conn.execute(text(f"TRUNCATE {quoted}.autocomplete_elementos"))

        conn.execute(text(f"""
            INSERT INTO {quoted}.autocomplete_credores
                (credor, valor_normalizado, frequencia)
            SELECT
                btrim(credor),
                lower(regexp_replace(btrim(credor), '[[:space:]]+', ' ', 'g')),
                count(*)
            FROM {quoted}.empenhos
            WHERE credor IS NOT NULL AND btrim(credor) <> ''
            GROUP BY 1, 2
        """))
        conn.execute(text(f"""
            INSERT INTO {quoted}.autocomplete_elementos
                (unidade, elemento, valor_normalizado, frequencia)
            SELECT
                '',
                btrim(elemdespesatce),
                lower(regexp_replace(btrim(elemdespesatce), '[[:space:]]+', ' ', 'g')),
                count(*)
            FROM {quoted}.empenhos
            WHERE elemdespesatce IS NOT NULL AND btrim(elemdespesatce) <> ''
            GROUP BY 2, 3
            UNION ALL
            SELECT
                btrim(unidade),
                btrim(elemdespesatce),
                lower(regexp_replace(btrim(elemdespesatce), '[[:space:]]+', ' ', 'g')),
                count(*)
            FROM {quoted}.empenhos
            WHERE unidade IS NOT NULL AND btrim(unidade) <> ''
              AND elemdespesatce IS NOT NULL AND btrim(elemdespesatce) <> ''
            GROUP BY 1, 2, 3
        """))
        conn.execute(text(f"""
            CREATE INDEX IF NOT EXISTS idx_autocomplete_credores_trgm
            ON {quoted}.autocomplete_credores
            USING gist (valor_normalizado public.gist_trgm_ops)
        """))
        conn.execute(text(f"""
            CREATE INDEX IF NOT EXISTS idx_autocomplete_elementos_unidade
            ON {quoted}.autocomplete_elementos (unidade)
        """))
        conn.execute(text(f"""
            CREATE INDEX IF NOT EXISTS idx_autocomplete_elementos_trgm
            ON {quoted}.autocomplete_elementos
            USING gist (valor_normalizado public.gist_trgm_ops)
        """))
        conn.execute(text(f"ANALYZE {quoted}.autocomplete_credores"))
        conn.execute(text(f"ANALYZE {quoted}.autocomplete_elementos"))
        creditor_count = conn.execute(
            text(f"SELECT count(*) FROM {quoted}.autocomplete_credores")
        ).scalar_one()
        element_count = conn.execute(
            text(f"SELECT count(*) FROM {quoted}.autocomplete_elementos")
        ).scalar_one()

    return {
        "autocomplete_credores": int(creditor_count),
        "autocomplete_elementos": int(element_count),
    }


def final_checks(engine: Engine, schema: str) -> dict:
    empenhos_table = qualified_table(schema, "empenhos")
    municipios_table = qualified_table(schema, "municipios")
    jurisdicionados_table = qualified_table(schema, "jurisdicionados")
    with engine.begin() as conn:
        checks = conn.execute(
            text(
                f"""
                SELECT
                    (SELECT COUNT(*) FROM {empenhos_table}) AS empenhos,
                    (SELECT COUNT(*) FROM {empenhos_table} WHERE id IS NULL) AS empenhos_sem_id,
                    (SELECT COUNT(*) FROM {empenhos_table} WHERE idempenho IS NULL) AS empenhos_sem_idempenho,
                    (SELECT COUNT(*) FROM {empenhos_table} WHERE id_jurisdicionado IS NULL) AS empenhos_sem_jurisdicionado,
                    (SELECT COUNT(*) FROM {municipios_table}) AS municipios,
                    (SELECT COUNT(*) FROM {jurisdicionados_table}) AS jurisdicionados
                """
            )
        ).mappings().one()

        duplicates = conn.execute(
            text(
                f"""
                SELECT COUNT(*)
                FROM (
                    SELECT idempenho
                    FROM {empenhos_table}
                    GROUP BY idempenho
                    HAVING COUNT(*) > 1
                ) d
                """
            )
        ).scalar_one()

    result = dict(checks)
    result["idempenho_duplicados"] = duplicates
    print("Verificações finais:")
    for key, value in result.items():
        print(f"- {key}: {value}")
    return result


def load_dimensions(
    engine: Engine,
    df: pd.DataFrame,
    dry_run: bool,
    schema: str,
) -> None:
    if dry_run:
        pairs = clean_dimension_pairs(df)
        print(f"Dry-run: municípios distintos: {pairs['ente'].nunique()}")
        print(f"Dry-run: jurisdicionados distintos: {len(pairs)}")
        return

    raw_conn = engine.raw_connection()
    try:
        upsert_municipios(raw_conn, df, schema)
        upsert_jurisdicionados(raw_conn, df, schema)
        raw_conn.commit()
    except Exception:
        raw_conn.rollback()
        raise
    finally:
        raw_conn.close()


def run_load(args: argparse.Namespace, engine: Engine, checkpoint=None) -> dict:
    schema = validated_schema(args.schema)
    validate_database_schema(engine, schema)
    if args.validate_only:
        return {"status": "validated", "schema": schema}

    if args.truncate_empenhos and not args.dry_run:
        if checkpoint is not None and checkpoint.has_completed():
            print("Retomada detectada: preservando lotes já concluídos no staging.")
        else:
            truncate_empenhos(engine, schema)

    df = load_dataframe(args.input)
    df = convert_types(df)

    load_dimensions(engine, df, dry_run=args.dry_run, schema=schema)

    if args.dry_run:
        print("Dry-run finalizado sem alterações em empenhos.")
        return {"status": "dry_run", "schema": schema, "input_rows": len(df)}

    df = attach_id_jurisdicionado(engine, df, schema)
    batch_result = insert_empenhos(
        engine,
        df,
        batch_size=args.batch_size,
        upsert=args.upsert,
        schema=schema,
        checkpoint=checkpoint,
    )

    if args.ensure_indexes:
        ensure_indexes(engine, schema)

    autocomplete = rebuild_autocomplete_catalogs(engine, schema)
    checks = final_checks(engine, schema)
    print("Carga finalizada")
    return {
        "status": "completed",
        "schema": schema,
        "input_rows": len(df),
        **batch_result,
        **autocomplete,
        **checks,
    }


def main(argv=None, *, db_engine: Engine | None = None, checkpoint=None) -> dict:
    args = parse_args(argv)
    engine = db_engine or get_engine()
    try:
        return run_load(args, engine, checkpoint=checkpoint)
    finally:
        if db_engine is None:
            engine.dispose()


if __name__ == "__main__":
    main()
