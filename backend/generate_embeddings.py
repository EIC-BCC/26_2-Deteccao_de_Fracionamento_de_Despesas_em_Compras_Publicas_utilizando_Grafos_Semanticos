# TODO: Mostrar uma barra de progresso global (para saber quanto falta).
# TODO: Usar multiprocessamento (aproveitar mais núcleos da sua máquina).

import os
import argparse
import pandas as pd
import numpy as np
from sqlalchemy import create_engine, text
from dotenv import load_dotenv
from tqdm import tqdm
import zipfile
import requests
import tempfile
import shutil
from pathlib import Path
from sqlalchemy.engine import URL
from embedding_config import (
    resolve_model, resolve_model_identity, GLOVE_MODEL, GLOVE_REVISION, DIMENSION,
)
from embedding_metadata import ensure_compatible, mark_generation_complete
from embedding_normalization import normalization_spec, normalize_embedding_texts
import re

BATCH_SIZE = 128
CACHE_DIR = Path.home() / ".mindspore_examples"


# ==========================
# GloVe Utilities (MindSpore mode)
# ==========================
def http_get(url: str, temp_file):
    """Download file with progress bar"""
    req = requests.get(url, stream=True)
    total = int(req.headers.get("Content-Length", 0))
    progress = tqdm(total=total, unit="B", unit_scale=True, desc="Downloading")
    for chunk in req.iter_content(chunk_size=1024):
        if chunk:
            temp_file.write(chunk)
            progress.update(len(chunk))
    progress.close()

def download(file_name: str, url: str):
    """Download file if not in cache"""
    cache_path = CACHE_DIR / file_name
    if not cache_path.exists():
        print(f"Downloading {file_name}...")
        with tempfile.NamedTemporaryFile(delete=False) as temp_file:
            http_get(url, temp_file)
            temp_file.flush()
            temp_file.seek(0)
            with open(cache_path, "wb") as f:
                shutil.copyfileobj(temp_file, f)
        os.unlink(temp_file.name)
    return str(cache_path)

def load_glove():
    """Load GloVe embeddings and create vocabulary"""
    import mindspore.dataset as ds
    CACHE_DIR.mkdir(exist_ok=True)
    glove_zip = download(
        "glove.6B.zip",
        "https://mindspore-website.obs.myhuaweicloud.com/notebook/datasets/glove.6B.zip"
    )
    
    glove_txt = CACHE_DIR / "glove.6B.100d.txt"
    if not glove_txt.exists():
        print("Extracting GloVe vectors...")
        with zipfile.ZipFile(glove_zip) as z:
            z.extractall(CACHE_DIR)

    print("Loading GloVe embeddings...")
    tokens, embeddings = [], []
    with open(glove_txt, encoding="utf-8") as f:
        for line in tqdm(f, desc="Loading GloVe"):
            word, vec = line.split(maxsplit=1)
            tokens.append(word)
            embeddings.append(np.fromstring(vec, sep=" ", dtype=np.float32))

    # Add special tokens
    embeddings.append(np.random.rand(100).astype(np.float32))  # <unk>
    embeddings.append(np.zeros(100, dtype=np.float32))         # <pad>

    vocab = ds.text.Vocab.from_list(
        tokens,
        special_tokens=["<unk>", "<pad>"],
        special_first=False
    )

    return vocab, np.array(embeddings, dtype=np.float32)

class MindSporeEmbedder:
    """GloVe-based embedder using MindSpore vocabulary"""
    
    def __init__(self):
        self.vocab, self.embeddings = load_glove()
        self.unk_id = self.vocab.tokens_to_ids("<unk>")
        self.pad_id = self.vocab.tokens_to_ids("<pad>")
        print(f"Loaded vocabulary with {len(self.vocab.vocab())} tokens")
        print(f"Embedding dimension: {self.embeddings.shape[1]}d")
    
    def encode(self, texts, batch_size=None, show_progress_bar=False):
        """
        Encode texts to 384-dimensional embeddings.
        Strategy: Pad/truncate to exactly 384 tokens, then average pool to 384d
        """
        results = []
        iterator = tqdm(texts, desc="Encoding") if show_progress_bar else texts
        
        MAX_TOKENS = 384  # Match target dimension
        
        for text in iterator:
            # Tokenize (simple whitespace split + lowercase)
            tokens = text.lower().split()
            
            # Convert to IDs
            ids = []
            for token in tokens:
                token_id = self.vocab.tokens_to_ids(token)
                # If token not found, use <unk>
                if token_id is None:
                    token_id = self.unk_id
                ids.append(token_id)
            
            # Truncate if too long (don't pad - we only average real tokens)
            if len(ids) > MAX_TOKENS:
                ids = ids[:MAX_TOKENS]
            
            # Lookup embeddings for actual tokens only: Shape [num_actual_tokens, 100]
            token_embeddings = self.embeddings[ids]
            
            # Average pooling across ONLY actual tokens (no padding dilution)
            # Short text (50 tokens): average those 50 vectors
            # Long text (384+ tokens): average first 384 vectors
            mean_embedding = token_embeddings.mean(axis=0) if ids else np.zeros(100, dtype=np.float32)
            
            # Repeat to fill 384 dimensions (3.84 times)
            # Strategy: concatenate 3 full copies + partial 4th copy
            final_embedding = np.concatenate([
                mean_embedding,  # 100d
                mean_embedding,  # 100d
                mean_embedding,  # 100d
                mean_embedding[:84]  # 84d (to reach 384 total)
            ])
            
            results.append(final_embedding)
    
        return np.array(results, dtype=np.float32)

def validate_database_schema(conn, schema):
    if not re.fullmatch(r"[a-z_][a-z_0-9]*", schema):
        raise ValueError("Schema inválido")
    required_tables = {"empenhos", "empenho_embeddings", "embedding_model_metadata"}
    required_embeddings_columns = {
        "idempenho",
        "embedding",
        "embedding_reduced",
        "embedding_array",
        "id_empenho",
    }
    required_empenhos_columns = {"id", "idempenho", "historico"}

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
            {"tables": list(required_tables), "schema": schema},
        )
    }
    missing_tables = sorted(required_tables - tables)
    if missing_tables:
        raise RuntimeError(
            f"Tabelas ausentes no schema {schema}: "
            f"{missing_tables}. Crie a geração pelo orquestrador transacional."
        )

    embeddings_columns = {
        row[0]
        for row in conn.execute(
            text(
                """
                SELECT column_name
                FROM information_schema.columns
                WHERE table_schema = :schema
                  AND table_name = 'empenho_embeddings'
                """
            ), {"schema": schema}
        )
    }
    missing_embedding_columns = sorted(required_embeddings_columns - embeddings_columns)
    if missing_embedding_columns:
        raise RuntimeError(
            f"Colunas ausentes em {schema}.empenho_embeddings: "
            f"{missing_embedding_columns}. O schema esperado inclui id_empenho."
        )

    empenhos_columns = {
        row[0]
        for row in conn.execute(
            text(
                """
                SELECT column_name
                FROM information_schema.columns
                WHERE table_schema = :schema
                  AND table_name = 'empenhos'
                """
            ), {"schema": schema}
        )
    }
    missing_empenhos_columns = sorted(required_empenhos_columns - empenhos_columns)
    if missing_empenhos_columns:
        raise RuntimeError(f"Colunas ausentes em {schema}.empenhos: {missing_empenhos_columns}")

    pkey = conn.execute(
        text(
            """
            SELECT constraint_name
            FROM information_schema.table_constraints
            WHERE table_schema = :schema
              AND table_name = 'empenho_embeddings'
              AND constraint_type = 'PRIMARY KEY'
              AND constraint_name = 'empenho_embeddings_pkey'
            """
        ), {"schema": schema}
    ).scalar()
    if not pkey:
        raise RuntimeError(f"Constraint empenho_embeddings_pkey ausente em {schema}.empenho_embeddings.")
    vector_type = conn.execute(text("""
        SELECT format_type(a.atttypid, a.atttypmod)
        FROM pg_attribute a JOIN pg_class c ON c.oid = a.attrelid
        JOIN pg_namespace n ON n.oid = c.relnamespace
        WHERE n.nspname = :schema AND c.relname = 'empenho_embeddings'
          AND a.attname = 'embedding' AND NOT a.attisdropped
    """), {"schema": schema}).scalar()
    if vector_type != 'vector(384)':
        raise RuntimeError(f"A coluna embedding deve ser vector(384); encontrada: {vector_type}")


def backfill_id_empenho(conn, schema):
    result = conn.execute(text(f'''
        UPDATE "{schema}".empenho_embeddings emb SET id_empenho = e.id
        FROM "{schema}".empenhos e
        WHERE emb.idempenho = e.idempenho AND emb.id_empenho IS NULL
    '''))
    print(f"Embeddings existentes atualizados com id_empenho: {result.rowcount}")


def get_reduced_batch(reduced_embeds, batch, start, end):
    max_id = int(batch["id_empenho"].max())
    if len(reduced_embeds) >= max_id:
        positions = batch["id_empenho"].astype(int).to_numpy() - 1
        return reduced_embeds[positions]

    if len(reduced_embeds) >= end:
        if start == 0:
            print(
                "Aviso: reduced_embeds.npy não cobre o maior id_empenho; "
                "usando alinhamento sequencial pela query atual."
            )
        return reduced_embeds[start:end]

    raise RuntimeError(
        "Arquivo de embeddings reduzidos insuficiente: "
        f"{len(reduced_embeds)} vetores para processar lote até a posição {end} "
        f"e id_empenho máximo {max_id}."
    )



def build_parser():
    parser = argparse.ArgumentParser(description="Generate embeddings for empenhos")
    parser.add_argument("--framework", choices=["mindspore", "huggingface"], default="huggingface")
    parser.add_argument("--model", help="Modelo SentenceTransformer do Hugging Face ou diretório local; padrão: config.yaml")
    parser.add_argument("--model-revision", help="Commit, revisão imutável ou versão do modelo")
    parser.add_argument("--reduced-embeds", default="data/reduced_embeds.npy", help="Arquivo .npy alinhado aos empenhos para visualização 3D")
    parser.add_argument("--existing-model", help="Declara a origem dos embeddings antigos ainda sem metadados")
    parser.add_argument("--existing-model-revision", help="Revisão imutável dos embeddings antigos")
    parser.add_argument("--existing-framework", choices=["mindspore", "huggingface"], help="Framework usado nos embeddings antigos")
    parser.add_argument("--schema", help="Schema versionado pipeline_<run_id> de destino")
    parser.add_argument("--batch-size", type=int, default=BATCH_SIZE, help="Quantidade de históricos por lote")
    return parser


def load_model(name, framework, revision):
    if framework == "mindspore":
        return MindSporeEmbedder()
    from sentence_transformers import SentenceTransformer
    return SentenceTransformer(name, revision=revision)


def validate_vectors(vectors, rows, dimension, label):
    vectors = np.asarray(vectors, dtype=np.float32)
    if vectors.shape != (rows, dimension) or not np.isfinite(vectors).all():
        raise ValueError(f"{label}: esperado ({rows}, {dimension}) com valores finitos; recebido {vectors.shape}")
    return vectors


def main(argv=None, *, model_factory=None, db_engine=None, schema=None, checkpoint=None):
    parser = build_parser()
    args = parser.parse_args(argv)
    if args.framework == "mindspore" and args.model is not None:
        parser.error("--model só pode ser usado com --framework huggingface")
    if args.framework == "mindspore" and args.model_revision is not None:
        parser.error("--model-revision só pode ser usado com --framework huggingface")
    legacy_values = (
        args.existing_model, args.existing_model_revision, args.existing_framework,
    )
    if any(value is not None for value in legacy_values) and not all(
        value is not None for value in legacy_values
    ):
        parser.error(
            "Informe --existing-model, --existing-model-revision e "
            "--existing-framework juntos"
        )
    if args.batch_size <= 0:
        parser.error("--batch-size deve ser maior que zero")
    target_schema = schema or args.schema
    if target_schema is None:
        parser.error("Informe --schema com a geração pipeline_<run_id>")
    if not re.fullmatch(r"[a-z_][a-z_0-9]*", target_schema):
        parser.error("Schema inválido")
    name, source = (GLOVE_MODEL, "implementação GloVe") if args.framework == "mindspore" else resolve_model(args.model)
    requested_revision = GLOVE_REVISION if args.framework == "mindspore" else args.model_revision
    revision, artifact_sha256 = resolve_model_identity(name, requested_revision)
    normalization = normalization_spec()
    existing_model = args.existing_model
    if existing_model is not None:
        existing_model = resolve_model(existing_model)[0]
    model = (model_factory or load_model)(name, args.framework, revision)
    if args.framework == "huggingface":
        dimension = model.get_sentence_embedding_dimension()
        if dimension != DIMENSION:
            raise ValueError(f"Modelo {name}: dimensão {dimension}; o banco exige {DIMENSION}. Nenhum vetor será truncado ou preenchido.")
    validate_vectors(model.encode(normalize_embedding_texts(["Validação da dimensão do histórico de empenho"]), batch_size=1,
                                 show_progress_bar=False), 1, DIMENSION, "Verificação do modelo")
    print(
        f"Modelo: {name}; revisão: {revision}; origem: {source}; "
        f"framework: {args.framework}; dimensão: {DIMENSION}"
    )
    load_dotenv(Path(__file__).with_name('.env'))
    engine = db_engine if db_engine is not None else create_engine(URL.create(
        "postgresql+psycopg2", username=os.getenv("POSTGRES_USER"), password=os.getenv("POSTGRES_PASSWORD"),
        host=os.getenv("POSTGRES_HOST"), port=int(os.getenv("POSTGRES_PORT", "5432")), database=os.getenv("POSTGRES_DB")))
    # Serializa os geradores desta versão durante toda a execução, inclusive entre lotes.
    lock_key = 731902384
    try:
        with engine.connect() as conn:
            acquired = conn.execute(text("SELECT pg_try_advisory_lock(:key)"), {"key": lock_key}).scalar()
            conn.commit()
            if not acquired:
                raise RuntimeError("Já existe uma geração de embeddings em andamento neste banco")
            try:
                with conn.begin():
                    validate_database_schema(conn, target_schema)
                    missing_predicate = "" if checkpoint is not None else f'''\n                        WHERE NOT EXISTS (\n                            SELECT 1 FROM "{target_schema}".empenho_embeddings emb\n                            WHERE emb.idempenho = e.idempenho\n                        )'''
                    df = pd.read_sql(text(f'''
                        SELECT e.id AS id_empenho, e.idempenho, e.historico
                        FROM "{target_schema}".empenhos e
                        {missing_predicate}
                        ORDER BY e.id
                    '''), conn)
                reduced_embeds = None
                if not df.empty:
                    reduced_embeds = np.load(args.reduced_embeds, mmap_mode="r")
                    if reduced_embeds.ndim != 2 or reduced_embeds.shape[1] != 3:
                        raise ValueError("O arquivo de embeddings reduzidos deve ter formato (N, 3)")
                    # Confere cobertura antes do registro de origem e backfill.
                    get_reduced_batch(reduced_embeds, df, 0, len(df))
                with conn.begin():
                    ensure_compatible(
                        conn, name, args.framework, DIMENSION, existing_model,
                        args.existing_framework, target_schema,
                        model_revision=revision,
                        model_artifact_sha256=artifact_sha256,
                        normalization_spec=normalization,
                        existing_model_revision=args.existing_model_revision,
                    )
                    backfill_id_empenho(conn, target_schema)
                print(f"Registros a processar: {len(df)}")
                df["historico"] = df["historico"].fillna("")
                skipped = 0
                for start in tqdm(range(0, len(df), args.batch_size)):
                    end = min(start + args.batch_size, len(df))
                    unit_key = f"rows:{start:012d}:{end:012d}"
                    if checkpoint is not None and checkpoint.is_completed(unit_key):
                        skipped += end - start
                        continue
                    batch = df.iloc[start:end]
                    if checkpoint is not None:
                        checkpoint.start(unit_key)
                    try:
                        vectors = validate_vectors(
                            model.encode(
                                normalize_embedding_texts(batch["historico"].tolist()),
                                batch_size=args.batch_size,
                                show_progress_bar=True,
                            ),
                            len(batch), DIMENSION, "Lote",
                        )
                        reduced = validate_vectors(
                            get_reduced_batch(reduced_embeds, batch, start, end),
                            len(batch), 3, "Projeção 3D",
                        )
                        with conn.begin():
                            ensure_compatible(
                                conn, name, args.framework, DIMENSION,
                                schema=target_schema,
                                model_revision=revision,
                                model_artifact_sha256=artifact_sha256,
                                normalization_spec=normalization,
                            )
                            for id_empenho, idempenho, emb, red in zip(batch["id_empenho"], batch["idempenho"], vectors, reduced):
                                conn.execute(text(f'''
                                    INSERT INTO "{target_schema}".empenho_embeddings
                                        (idempenho, embedding, embedding_reduced, embedding_array, id_empenho)
                                    VALUES (:id, :vec, :red, :arr, :numeric_id)
                                    ON CONFLICT (idempenho) DO UPDATE SET id_empenho = EXCLUDED.id_empenho
                                '''), dict(id=idempenho, vec="["+",".join(f"{x:.6f}" for x in emb)+"]",
                                             red="["+",".join(f"{x:.6f}" for x in red)+"]", arr=emb.tolist(), numeric_id=int(id_empenho)))
                        if checkpoint is not None:
                            checkpoint.complete(unit_key, len(batch), len(batch))
                    except Exception as exc:
                        if checkpoint is not None:
                            checkpoint.fail(unit_key, str(exc))
                        raise
                    print(f"Processado lote {start} - {end}")
                if skipped:
                    print(f"Registros preservados por checkpoint: {skipped}")
                with conn.begin():
                    mark_generation_complete(conn, target_schema)
                print("Embeddings gerados e armazenados com sucesso!" if len(df) else "Todos os embeddings já foram gerados.")
                return len(df)
            finally:
                conn.execute(text("SELECT pg_advisory_unlock(:key)"), {"key": lock_key})
                conn.commit()
    finally:
        if db_engine is None:
            engine.dispose()


if __name__ == "__main__":
    try:
        main()
    except (ValueError, RuntimeError, OSError) as exc:
        build_parser().exit(2, f"Erro: {exc}\n")
