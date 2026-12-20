import logging

from sqlalchemy import text

from embedding_config import resolve_model, resolve_model_identity, DIMENSION
from embedding_metadata import read_embedding_metadata
from embedding_normalization import normalization_spec, normalize_embedding_texts


logger = logging.getLogger(__name__)


def create_embeddings(samples, model, tokenizer=None, batch_size=64):
    """Usa o mesmo encode de SentenceTransformer utilizado na geração do corpus."""
    return model.encode(
        normalize_embedding_texts(samples.tolist()),
        batch_size=batch_size,
        show_progress_bar=False,
    )


def load_model_tokenizer():
    from sentence_transformers import SentenceTransformer
    model_name, _ = resolve_model()
    revision, _ = resolve_model_identity(model_name)
    model = SentenceTransformer(model_name, revision=revision)
    if model.get_sentence_embedding_dimension() != DIMENSION:
        raise RuntimeError(f"O modelo de consulta deve produzir {DIMENSION} dimensões")
    # Mantém a interface das rotas existentes; encode já executa a tokenização.
    return model, None


def validate_active_embedding_identity(engine):
    """Impede que a API consulte vetores com uma identidade incompatível."""
    model_name, _ = resolve_model()
    model_revision, artifact_sha256 = resolve_model_identity(model_name)
    with engine.connect() as connection:
        generation = connection.execute(text("""
            SELECT r.staging_schema
            FROM public.pipeline_active_generation a
            JOIN public.pipeline_runs r ON r.run_id = a.run_id
            WHERE a.singleton = true
        """)).mappings().first()
        if generation is None:
            return
        metadata = read_embedding_metadata(
            connection, generation["staging_schema"], allow_legacy=True
        )
    if metadata is None:
        raise RuntimeError("A geração ativa não registra o modelo de embeddings")

    expected = {
        "model_name": model_name,
        "framework": "huggingface",
        "dimension": DIMENSION,
    }
    for field, value in expected.items():
        if metadata.get(field) != value:
            raise RuntimeError(
                f"A identidade do modelo da aplicação diverge da geração ativa: {field}"
            )
    if metadata["metadata_status"] == "legacy_incomplete":
        logger.warning(
            "A geração ativa usa metadados legados incompletos; gere uma nova versão."
        )
        return
    if metadata.get("model_revision") != model_revision:
        raise RuntimeError("A revisão do modelo da aplicação diverge da geração ativa")
    if metadata.get("model_artifact_sha256") != artifact_sha256:
        raise RuntimeError("O hash do modelo da aplicação diverge da geração ativa")
    if metadata.get("normalization_spec") != normalization_spec():
        raise RuntimeError("A normalização da aplicação diverge da geração ativa")
