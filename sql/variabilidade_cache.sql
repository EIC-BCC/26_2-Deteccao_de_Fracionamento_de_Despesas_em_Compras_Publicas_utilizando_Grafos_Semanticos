-- Cache compartilhado e endereçado pelo conteúdo da análise de variabilidade.
-- A migração é idempotente e pode ser aplicada em bancos existentes.

CREATE EXTENSION IF NOT EXISTS pgcrypto;

CREATE SCHEMA IF NOT EXISTS nemesis_cache;

CREATE TABLE IF NOT EXISTS nemesis_cache.variabilidade_semantica (
    group_by text NOT NULL CHECK (group_by IN ('ente', 'jurisdicionado')),
    group_key text NOT NULL,
    cnpjraiz text NOT NULL,
    input_fingerprint character(64) NOT NULL
        CHECK (input_fingerprint ~ '^[0-9a-f]{64}$'),
    embedding_model_fingerprint character(64) NOT NULL
        CHECK (embedding_model_fingerprint ~ '^[0-9a-f]{64}$'),
    embedding_model_name text NOT NULL,
    embedding_framework text NOT NULL,
    embedding_dimension integer NOT NULL CHECK (embedding_dimension > 0),
    algorithm_version text NOT NULL,
    mode text NOT NULL,
    n_empenhos integer NOT NULL CHECK (n_empenhos >= 2),
    semantic_variability double precision NOT NULL
        CHECK (semantic_variability BETWEEN 0 AND 2),
    source_run_id text NOT NULL,
    created_at timestamptz NOT NULL DEFAULT now(),
    last_used_at timestamptz NOT NULL DEFAULT now(),
    PRIMARY KEY (
        group_by,
        group_key,
        cnpjraiz,
        input_fingerprint,
        embedding_model_fingerprint,
        algorithm_version,
        mode
    )
);

CREATE INDEX IF NOT EXISTS idx_variabilidade_cache_last_used
    ON nemesis_cache.variabilidade_semantica(last_used_at);
