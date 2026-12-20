-- Remove o modelo analítico anterior do schema public.
-- Execute somente depois de validar e ativar uma geração pipeline_<run_id>.

BEGIN;

DO $$
DECLARE
    active_schema text;
BEGIN
    IF to_regclass('public.pipeline_active_generation') IS NULL
       OR to_regclass('public.pipeline_runs') IS NULL THEN
        RAISE EXCEPTION
            'O controle do pipeline não está instalado; nenhum objeto foi removido.';
    END IF;

    SELECT r.staging_schema
      INTO active_schema
      FROM public.pipeline_active_generation a
      JOIN public.pipeline_runs r ON r.run_id = a.run_id
     WHERE a.singleton = true
       AND r.status = 'active'
       FOR SHARE OF a, r;

    IF active_schema IS NULL
       OR active_schema !~ '^pipeline_[a-z0-9_]+$'
       OR to_regnamespace(active_schema) IS NULL THEN
        RAISE EXCEPTION
            'Nenhuma geração analítica ativa e válida; nenhum objeto foi removido.';
    END IF;
END
$$;

DROP MATERIALIZED VIEW IF EXISTS public.empenhos_por_ano CASCADE;

DROP TABLE IF EXISTS
    public.sobrepreco_geografico_sinalizacoes,
    public.sobrepreco_geografico,
    public.variabilidade_geografica_grupos,
    public.variabilidade_geografica,
    public.indicador_snapshots,
    public.clusters_fracionamento,
    public.empenho_distancias,
    public.variabilidade_cache,
    public.autocomplete_elementos,
    public.autocomplete_credores,
    public.embedding_model_metadata,
    public.empenho_embeddings,
    public.empenhos,
    public.jurisdicionados,
    public.municipios
CASCADE;

DROP PROCEDURE IF EXISTS public.fill_id_empenho_1(integer);
DROP PROCEDURE IF EXISTS public.fill_id_empenho_2(integer);

COMMIT;
