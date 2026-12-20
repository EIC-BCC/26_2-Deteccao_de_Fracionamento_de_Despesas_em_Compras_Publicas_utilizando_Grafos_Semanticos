-- Controle transacional e rastreabilidade das execuções do pipeline NEMESIS.
-- Esta migração apenas cria metadados; não altera a geração atualmente servida.

CREATE TABLE IF NOT EXISTS public.pipeline_runs (
    run_id text PRIMARY KEY,
    status text NOT NULL DEFAULT 'pending' CHECK (
        status IN ('pending', 'running', 'validated', 'active', 'superseded', 'failed', 'rolled_back')
    ),
    source_path text NOT NULL,
    source_sha256 character(64) NOT NULL CHECK (source_sha256 ~ '^[0-9a-f]{64}$'),
    source_size bigint NOT NULL CHECK (source_size >= 0),
    staging_schema text NOT NULL UNIQUE CHECK (staging_schema ~ '^pipeline_[a-z0-9_]+$'),
    parameters jsonb NOT NULL DEFAULT '{}'::jsonb,
    code_revision text,
    code_dirty boolean,
    previous_run_id text REFERENCES public.pipeline_runs(run_id) ON DELETE SET NULL,
    current_step text,
    error_step text,
    error_message text,
    created_at timestamptz NOT NULL DEFAULT now(),
    started_at timestamptz,
    validated_at timestamptz,
    activated_at timestamptz,
    finished_at timestamptz
);

CREATE TABLE IF NOT EXISTS public.pipeline_steps (
    run_id text NOT NULL REFERENCES public.pipeline_runs(run_id) ON DELETE CASCADE,
    step_name text NOT NULL,
    position integer NOT NULL CHECK (position > 0),
    status text NOT NULL DEFAULT 'pending' CHECK (
        status IN ('pending', 'running', 'completed', 'failed', 'skipped')
    ),
    input_count bigint,
    output_count bigint,
    details jsonb NOT NULL DEFAULT '{}'::jsonb,
    error_message text,
    started_at timestamptz,
    finished_at timestamptz,
    PRIMARY KEY (run_id, step_name),
    UNIQUE (run_id, position)
);

CREATE TABLE IF NOT EXISTS public.pipeline_work_units (
    run_id text NOT NULL,
    step_name text NOT NULL,
    unit_key text NOT NULL,
    status text NOT NULL DEFAULT 'pending' CHECK (
        status IN ('pending', 'running', 'completed', 'failed')
    ),
    attempt integer NOT NULL DEFAULT 0 CHECK (attempt >= 0),
    input_count bigint,
    output_count bigint,
    checksum character(64),
    details jsonb NOT NULL DEFAULT '{}'::jsonb,
    error_message text,
    started_at timestamptz,
    finished_at timestamptz,
    PRIMARY KEY (run_id, step_name, unit_key),
    FOREIGN KEY (run_id, step_name)
        REFERENCES public.pipeline_steps(run_id, step_name) ON DELETE CASCADE,
    CHECK (checksum IS NULL OR checksum ~ '^[0-9a-f]{64}$')
);

CREATE TABLE IF NOT EXISTS public.pipeline_artifacts (
    run_id text NOT NULL REFERENCES public.pipeline_runs(run_id) ON DELETE CASCADE,
    artifact_name text NOT NULL,
    artifact_type text NOT NULL CHECK (artifact_type IN ('postgresql', 'parquet', 'json', 'geojson', 'npy')),
    location text NOT NULL,
    checksum character(64),
    row_count bigint,
    metadata jsonb NOT NULL DEFAULT '{}'::jsonb,
    created_at timestamptz NOT NULL DEFAULT now(),
    PRIMARY KEY (run_id, artifact_name),
    CHECK (checksum IS NULL OR checksum ~ '^[0-9a-f]{64}$')
);

CREATE TABLE IF NOT EXISTS public.pipeline_active_generation (
    singleton boolean PRIMARY KEY DEFAULT true CHECK (singleton),
    run_id text NOT NULL REFERENCES public.pipeline_runs(run_id),
    activated_at timestamptz NOT NULL DEFAULT now()
);

CREATE INDEX IF NOT EXISTS idx_pipeline_runs_status_created
    ON public.pipeline_runs(status, created_at DESC);

CREATE INDEX IF NOT EXISTS idx_pipeline_steps_status
    ON public.pipeline_steps(run_id, status, position);

CREATE INDEX IF NOT EXISTS idx_pipeline_work_units_status
    ON public.pipeline_work_units(run_id, step_name, status);

-- Gerações ativas são snapshots somente leitura. O pipeline escreve apenas em
-- staging e ativa o schema depois que todas as validações foram concluídas.
CREATE OR REPLACE FUNCTION public.reject_active_generation_mutation()
RETURNS trigger
LANGUAGE plpgsql
AS $$
BEGIN
    IF EXISTS (
        SELECT 1
        FROM public.pipeline_active_generation active
        JOIN public.pipeline_runs run ON run.run_id = active.run_id
        WHERE active.singleton = true
          AND run.staging_schema = TG_TABLE_SCHEMA
    ) THEN
        RAISE EXCEPTION
            'O schema analítico ativo % é imutável; crie uma nova geração.',
            TG_TABLE_SCHEMA;
    END IF;
    RETURN NULL;
END
$$;

-- Também protege schemas criados antes desta migração.
DO $$
DECLARE
    schema_name text;
    table_name text;
    protected_tables text[] := ARRAY[
        'municipios', 'jurisdicionados', 'empenhos',
        'autocomplete_credores', 'autocomplete_elementos',
        'empenho_embeddings', 'embedding_model_metadata',
        'empenho_distancias', 'clusters_fracionamento',
        'variabilidade_geografica', 'variabilidade_geografica_grupos',
        'sobrepreco_geografico', 'sobrepreco_geografico_sinalizacoes',
        'indicador_snapshots'
    ];
BEGIN
    FOR schema_name IN
        SELECT staging_schema
        FROM public.pipeline_runs
        WHERE staging_schema ~ '^pipeline_[a-z0-9_]+$'
    LOOP
        FOREACH table_name IN ARRAY protected_tables
        LOOP
            IF to_regclass(format('%I.%I', schema_name, table_name)) IS NOT NULL THEN
                EXECUTE format(
                    'DROP TRIGGER IF EXISTS protect_active_generation ON %I.%I',
                    schema_name,
                    table_name
                );
                EXECUTE format(
                    'CREATE TRIGGER protect_active_generation '
                    'BEFORE INSERT OR UPDATE OR DELETE OR TRUNCATE ON %I.%I '
                    'FOR EACH STATEMENT EXECUTE FUNCTION public.reject_active_generation_mutation()',
                    schema_name,
                    table_name
                );
            END IF;
        END LOOP;
    END LOOP;
END
$$;
