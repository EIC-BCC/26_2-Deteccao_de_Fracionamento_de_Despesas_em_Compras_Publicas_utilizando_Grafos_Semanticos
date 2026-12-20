"""Identidade única, versionada e auditável do conjunto de embeddings."""

import json
import re

from sqlalchemy import text


METADATA_SCHEMA_VERSION = 1


def _qualified(schema):
    if schema is None:
        raise ValueError("Informe o schema versionado da geração")
    if not re.fullmatch(r"[a-z_][a-z_0-9]*", schema):
        raise ValueError("Schema inválido")
    return (
        f'"{schema}".embedding_model_metadata',
        f'"{schema}".empenho_embeddings',
    )


def model_identity(model_name, framework, dimension, model_revision,
                   model_artifact_sha256, normalization_spec,
                   metadata_schema_version=METADATA_SCHEMA_VERSION):
    return {
        "model_name": model_name,
        "model_revision": model_revision,
        "model_artifact_sha256": model_artifact_sha256,
        "framework": framework,
        "dimension": dimension,
        "normalization_spec": normalization_spec,
        "metadata_schema_version": metadata_schema_version,
    }


def ensure_compatible(conn, model_name, framework, dimension, existing_model=None,
                      existing_framework=None, schema=None, *, model_revision,
                      model_artifact_sha256=None, normalization_spec,
                      existing_model_revision=None):
    metadata, embeddings = _qualified(schema)
    conn.execute(text(f"LOCK TABLE {metadata} IN SHARE ROW EXCLUSIVE MODE"))
    registered = conn.execute(text(f"""
        SELECT model_name, model_revision, model_artifact_sha256, framework,
               dimension, normalization_spec, metadata_schema_version
        FROM {metadata} WHERE singleton
    """)).mappings().first()
    identity = model_identity(
        model_name, framework, dimension, model_revision,
        model_artifact_sha256, normalization_spec,
    )
    if registered:
        if dict(registered) != identity:
            raise RuntimeError(
                f"Modelo incompatível com o conjunto existente: {dict(registered)}; "
                f"solicitado: {identity}. Use uma geração isolada para outro modelo."
            )
        if existing_model is not None and (
            existing_model != model_name
            or existing_framework != framework
            or existing_model_revision != model_revision
        ):
            raise RuntimeError("A declaração do legado difere do modelo já registrado")
        return

    has_embeddings = conn.execute(
        text(f"SELECT EXISTS(SELECT 1 FROM {embeddings})")
    ).scalar()
    source = "geracao"
    if has_embeddings:
        if existing_model is None or existing_framework is None or existing_model_revision is None:
            raise RuntimeError(
                "Embeddings antigos sem origem registrada. Informe --existing-model, "
                "--existing-model-revision e --existing-framework; não será feita "
                "inferência pela configuração."
            )
        if (
            existing_model != model_name
            or existing_framework != framework
            or existing_model_revision != model_revision
        ):
            raise RuntimeError("O modelo solicitado difere da origem declarada dos embeddings antigos")
        invalid = conn.execute(text(f"""SELECT EXISTS(
            SELECT 1 FROM {embeddings}
            WHERE embedding IS NULL OR embedding_array IS NULL
               OR vector_dims(embedding) <> :dimension
               OR cardinality(embedding_array) <> :dimension
        )"""), {"dimension": dimension}).scalar()
        if invalid:
            raise RuntimeError("Embeddings antigos possuem vetores ausentes ou dimensão incompatível")
        source = "declaracao_legado"

    conn.execute(text(f"""
        INSERT INTO {metadata} (
            model_name, model_revision, model_artifact_sha256, framework,
            dimension, normalization_spec, metadata_schema_version, source
        ) VALUES (
            :model_name, :model_revision, :model_artifact_sha256, :framework,
            :dimension, CAST(:normalization_spec AS jsonb),
            :metadata_schema_version, :source
        )
    """), {
        **identity,
        "normalization_spec": json.dumps(normalization_spec, sort_keys=True),
        "source": source,
    })


def mark_generation_complete(conn, schema):
    metadata, _ = _qualified(schema)
    conn.execute(text(f"""
        UPDATE {metadata}
        SET generated_at = COALESCE(generated_at, now())
        WHERE singleton AND source = 'geracao'
    """))


def read_embedding_metadata(conn, schema, *, allow_legacy=True):
    """Lê colunas novas e antigas sem alterar uma geração ativa legada."""
    metadata, _ = _qualified(schema)
    row = conn.execute(text(f"""
        SELECT to_jsonb(m) AS metadata
        FROM {metadata} m
        WHERE singleton
    """)).mappings().first()
    if row is None:
        return None
    value = dict(row["metadata"])
    complete = all(value.get(field) is not None for field in (
        "model_revision", "normalization_spec", "generated_at",
        "metadata_schema_version",
    ))
    value["metadata_status"] = "complete" if complete else "legacy_incomplete"
    if not complete and not allow_legacy:
        raise RuntimeError("A geração não possui metadados completos do modelo de embeddings")
    return value
