"""Criação dos objetos isolados usados por uma geração do pipeline."""

import re

from sqlalchemy import text


SCHEMA_PATTERN = re.compile(r"^pipeline_[a-z0-9_]+$")
IMMUTABLE_GENERATION_TABLES = (
    "municipios",
    "jurisdicionados",
    "empenhos",
    "autocomplete_credores",
    "autocomplete_elementos",
    "empenho_embeddings",
    "embedding_model_metadata",
    "empenho_distancias",
    "clusters_fracionamento",
    "variabilidade_geografica",
    "variabilidade_geografica_grupos",
    "sobrepreco_geografico",
    "sobrepreco_geografico_sinalizacoes",
    "indicador_snapshots",
)


def validate_staging_schema(schema: str) -> str:
    if not SCHEMA_PATTERN.fullmatch(schema):
        raise ValueError(f"Schema de staging inválido: {schema}")
    return schema


def create_staging_schema(connection, schema: str) -> None:
    """Cria as tabelas necessárias para a carga sem compartilhar sequências."""
    schema = validate_staging_schema(schema)
    quoted = f'"{schema}"'
    statements = [
        f"CREATE SCHEMA {quoted}",
        f"CREATE SEQUENCE {quoted}.municipios_id_seq AS integer",
        f"""CREATE TABLE {quoted}.municipios (
            id integer NOT NULL,
            nome text NOT NULL
        )""",
        f"ALTER TABLE {quoted}.municipios ALTER COLUMN id SET DEFAULT nextval('{schema}.municipios_id_seq'::regclass)",
        f"ALTER SEQUENCE {quoted}.municipios_id_seq OWNED BY {quoted}.municipios.id",
        f"ALTER TABLE {quoted}.municipios ADD CONSTRAINT municipios_pkey PRIMARY KEY (id)",
        f"ALTER TABLE {quoted}.municipios ADD CONSTRAINT municipios_nome_key UNIQUE (nome)",
        f"CREATE SEQUENCE {quoted}.jurisdicionados_id_seq AS integer",
        f"""CREATE TABLE {quoted}.jurisdicionados (
            id integer NOT NULL,
            nome text NOT NULL,
            id_municipio integer NOT NULL
        )""",
        f"ALTER TABLE {quoted}.jurisdicionados ALTER COLUMN id SET DEFAULT nextval('{schema}.jurisdicionados_id_seq'::regclass)",
        f"ALTER SEQUENCE {quoted}.jurisdicionados_id_seq OWNED BY {quoted}.jurisdicionados.id",
        f"ALTER TABLE {quoted}.jurisdicionados ADD CONSTRAINT jurisdicionados_pkey PRIMARY KEY (id)",
        f"ALTER TABLE {quoted}.jurisdicionados ADD CONSTRAINT uq_jurisdicionado UNIQUE (nome, id_municipio)",
        f"ALTER TABLE {quoted}.jurisdicionados ADD CONSTRAINT fk_municipio FOREIGN KEY (id_municipio) REFERENCES {quoted}.municipios(id)",
        f"CREATE SEQUENCE {quoted}.empenhos_id_seq AS bigint",
        f"""CREATE TABLE {quoted}.empenhos (
            idempenho character varying NOT NULL,
            ano integer,
            vlr_anulacaoempenho numeric(18,2),
            cdfontetce bigint,
            cdfonteug bigint,
            cnpjraiz character varying(8),
            cpfcnpjcredorqtnrs smallint,
            cpfcnpjcredor character varying(14),
            credor text,
            dtempenho date,
            defontetce text,
            defonteug text,
            deprograma text,
            deprojativ text,
            dtanomes integer,
            elemento bigint,
            elemdespesatce text,
            elemdespesaug text,
            ente text,
            esfera text,
            funcao text,
            historico text,
            idcontrato character varying,
            idfonte bigint,
            idfuncao bigint,
            id_orgao numeric(20,0),
            idprograma bigint,
            idsubfuncao bigint,
            idunid bigint,
            idorgao numeric(20,0),
            nrfonte bigint,
            nrfonteug bigint,
            nrlicitacao character varying,
            nrprojativ bigint,
            nrempenho bigint,
            progtrab text,
            progtrabred text,
            projativ text,
            subfuncao text,
            tp_empenho text,
            unidade text,
            vlr_empenho numeric(18,2),
            vlr_anul_liquidacao numeric(18,2),
            vlr_liquidacao numeric(18,2),
            vlr_pagto numeric(18,2),
            vlr_retencao numeric(18,2),
            vlr_subempenho numeric(18,2),
            vlr_empenhado numeric(18,2),
            vlr_liquidado numeric(18,2),
            vlr_pago numeric(18,2),
            cgelem bigint,
            cgprogtrab bigint,
            cgigual boolean,
            cod_elem numeric(18,2),
            cod_pt bigint,
            cg bigint,
            cgtitulo text,
            cgdesc text,
            cgtittce text,
            cgfreq bigint,
            cglevel text,
            cgpai bigint,
            cgroot bigint,
            cgchild bigint,
            id_jurisdicionado integer,
            id bigint NOT NULL
        )""",
        f"ALTER TABLE {quoted}.empenhos ALTER COLUMN id SET DEFAULT nextval('{schema}.empenhos_id_seq'::regclass)",
        f"ALTER SEQUENCE {quoted}.empenhos_id_seq OWNED BY {quoted}.empenhos.id",
        f"ALTER TABLE {quoted}.empenhos ADD CONSTRAINT empenhos_pkey PRIMARY KEY (id)",
        f"ALTER TABLE {quoted}.empenhos ADD CONSTRAINT empenhos_idempenho_uk UNIQUE (idempenho)",
        f"ALTER TABLE {quoted}.empenhos ADD CONSTRAINT fk_jurisdicionado FOREIGN KEY (id_jurisdicionado) REFERENCES {quoted}.jurisdicionados(id)",
        f"""CREATE TABLE {quoted}.autocomplete_credores (
            credor text PRIMARY KEY,
            valor_normalizado text NOT NULL,
            frequencia bigint NOT NULL CHECK (frequencia > 0)
        )""",
        f"""CREATE TABLE {quoted}.autocomplete_elementos (
            unidade text NOT NULL,
            elemento text NOT NULL,
            valor_normalizado text NOT NULL,
            frequencia bigint NOT NULL CHECK (frequencia > 0),
            PRIMARY KEY (unidade, elemento)
        )""",
        f"""CREATE TABLE {quoted}.empenho_embeddings (
            idempenho character varying NOT NULL,
            embedding public.vector(384),
            embedding_reduced public.vector(3),
            embedding_array real[],
            id_empenho bigint,
            CONSTRAINT empenho_embeddings_pkey PRIMARY KEY (idempenho),
            CONSTRAINT fk_embedding_empenho FOREIGN KEY (id_empenho) REFERENCES {quoted}.empenhos(id)
        )""",
        f"""CREATE TABLE {quoted}.embedding_model_metadata (
            singleton boolean PRIMARY KEY DEFAULT true CHECK (singleton),
            model_name text NOT NULL,
            model_revision text NOT NULL CHECK (btrim(model_revision) <> ''),
            model_artifact_sha256 text CHECK (
                model_artifact_sha256 IS NULL
                OR model_artifact_sha256 ~ '^[0-9a-f]{{64}}$'
            ),
            framework text NOT NULL CHECK (framework IN ('huggingface', 'mindspore')),
            dimension integer NOT NULL CHECK (dimension = 384),
            normalization_spec jsonb NOT NULL,
            metadata_schema_version integer NOT NULL CHECK (metadata_schema_version = 1),
            source text NOT NULL CHECK (source IN ('geracao', 'declaracao_legado')),
            created_at timestamptz NOT NULL DEFAULT now(),
            generated_at timestamptz
        )""",
        f"CREATE INDEX idx_empenho_embeddings_id_empenho ON {quoted}.empenho_embeddings(id_empenho)",
        f"""CREATE TABLE {quoted}.empenho_distancias (
            ente character varying NOT NULL,
            idunid bigint NOT NULL,
            ano integer NOT NULL,
            elemdespesatce character varying NOT NULL,
            idempenho_1 character varying NOT NULL,
            idempenho_2 character varying NOT NULL,
            similaridade double precision NOT NULL,
            id_empenho_1 bigint,
            id_empenho_2 bigint,
            CONSTRAINT empenho_distancias_pkey PRIMARY KEY (
                ente, idunid, ano, elemdespesatce, idempenho_1, idempenho_2
            ),
            CONSTRAINT fk_distancia_empenho_1 FOREIGN KEY (id_empenho_1) REFERENCES {quoted}.empenhos(id),
            CONSTRAINT fk_distancia_empenho_2 FOREIGN KEY (id_empenho_2) REFERENCES {quoted}.empenhos(id)
        )""",
        f"CREATE INDEX idx_dist_ano_grupo_sim ON {quoted}.empenho_distancias(ano, ente, idunid, elemdespesatce, similaridade)",
        f"""CREATE TABLE {quoted}.clusters_fracionamento (
            cluster_id bigint,
            cluster_size integer,
            soma_cluster numeric(18,2),
            min_sim double precision,
            max_sim double precision,
            ano integer,
            ente text,
            idunid bigint,
            elemdespesatce text,
            credor text,
            idempenho character varying,
            data date,
            valor numeric(18,2),
            historico text,
            data_processamento timestamp without time zone DEFAULT now(),
            id_empenho bigint,
            CONSTRAINT fk_cluster_empenho FOREIGN KEY (id_empenho) REFERENCES {quoted}.empenhos(id)
        )""",
        f"CREATE INDEX idx_clusters_fracionamento_ano ON {quoted}.clusters_fracionamento(ano)",
        f"""CREATE TABLE {quoted}.variabilidade_geografica (
            ano integer NOT NULL,
            codigo_ibge character(7) NOT NULL,
            nome_municipio text NOT NULL,
            grupos_analisados integer NOT NULL CHECK (grupos_analisados >= 0),
            empenhos_analisados bigint NOT NULL CHECK (empenhos_analisados >= 0),
            pares_analisados bigint NOT NULL CHECK (pares_analisados >= 0),
            variabilidade_media double precision,
            total_empenhos bigint NOT NULL CHECK (total_empenhos >= 0),
            total_com_embedding bigint NOT NULL CHECK (total_com_embedding >= 0),
            cobertura_embeddings double precision,
            data_referencia date,
            metodo_versao text NOT NULL,
            min_n integer NOT NULL CHECK (min_n >= 2),
            max_n integer NOT NULL CHECK (max_n >= min_n),
            processado_em timestamptz NOT NULL DEFAULT now(),
            PRIMARY KEY (ano, codigo_ibge),
            CHECK (codigo_ibge ~ '^[0-9]{{7}}$'),
            CHECK (variabilidade_media IS NULL OR variabilidade_media BETWEEN 0 AND 2),
            CHECK (cobertura_embeddings IS NULL OR cobertura_embeddings BETWEEN 0 AND 100)
        )""",
        f"""CREATE TABLE {quoted}.variabilidade_geografica_grupos (
            ano integer NOT NULL,
            codigo_ibge character(7) NOT NULL,
            ente text NOT NULL,
            cnpjraiz text NOT NULL,
            n_empenhos integer NOT NULL CHECK (n_empenhos >= 2),
            pares bigint NOT NULL CHECK (pares > 0),
            variabilidade double precision NOT NULL CHECK (variabilidade BETWEEN 0 AND 2),
            data_media date,
            data_referencia date,
            valor_total numeric,
            PRIMARY KEY (ano, codigo_ibge, ente, cnpjraiz),
            FOREIGN KEY (ano, codigo_ibge)
                REFERENCES {quoted}.variabilidade_geografica(ano, codigo_ibge)
                DEFERRABLE INITIALLY DEFERRED
        )""",
        f"CREATE INDEX idx_variabilidade_geografica_grupos_municipio ON {quoted}.variabilidade_geografica_grupos(ano, codigo_ibge, variabilidade DESC)",
        f"""CREATE TABLE {quoted}.sobrepreco_geografico (
            ano integer NOT NULL,
            codigo_ibge character(7) NOT NULL,
            nome_municipio text NOT NULL,
            pivos_elegiveis bigint NOT NULL CHECK (pivos_elegiveis >= 0),
            pivos_com_referencia bigint NOT NULL CHECK (pivos_com_referencia >= 0),
            pivos_amostra_suficiente bigint NOT NULL CHECK (pivos_amostra_suficiente >= 0),
            sinalizacoes bigint NOT NULL CHECK (sinalizacoes >= 0),
            valor_sinalizado numeric NOT NULL CHECK (valor_sinalizado >= 0),
            percentual_sinalizado double precision,
            data_referencia date,
            metodo_versao text NOT NULL,
            max_distance double precision NOT NULL CHECK (max_distance > 0 AND max_distance <= 2),
            reference_limit integer NOT NULL CHECK (reference_limit > 0),
            min_sample integer NOT NULL CHECK (min_sample >= 4),
            min_distinct_values integer NOT NULL CHECK (min_distinct_values >= 2),
            iqr_multiplier double precision NOT NULL CHECK (iqr_multiplier BETWEEN 0.5 AND 5),
            processado_em timestamptz NOT NULL DEFAULT now(),
            PRIMARY KEY (ano, codigo_ibge),
            CHECK (codigo_ibge ~ '^[0-9]{{7}}$'),
            CHECK (percentual_sinalizado IS NULL OR percentual_sinalizado BETWEEN 0 AND 100),
            CHECK (pivos_com_referencia <= pivos_elegiveis),
            CHECK (pivos_amostra_suficiente <= pivos_com_referencia),
            CHECK (sinalizacoes <= pivos_amostra_suficiente)
        )""",
        f"""CREATE TABLE {quoted}.sobrepreco_geografico_sinalizacoes (
            ano integer NOT NULL,
            codigo_ibge character(7) NOT NULL,
            idempenho character varying NOT NULL,
            ente text NOT NULL,
            idunid bigint,
            unidade text,
            elemdespesatce text NOT NULL,
            credor text,
            historico text,
            data date,
            valor numeric NOT NULL CHECK (valor > 0),
            n_referencias integer NOT NULL CHECK (n_referencias > 0),
            n_valores_distintos integer NOT NULL CHECK (n_valores_distintos > 0),
            q1 numeric NOT NULL,
            mediana numeric NOT NULL,
            q3 numeric NOT NULL,
            iqr numeric NOT NULL CHECK (iqr > 0),
            limiar_iqr numeric NOT NULL,
            excesso_sobre_limiar numeric NOT NULL CHECK (excesso_sobre_limiar > 0),
            distancia_min double precision,
            distancia_max double precision,
            PRIMARY KEY (ano, idempenho),
            FOREIGN KEY (ano, codigo_ibge)
                REFERENCES {quoted}.sobrepreco_geografico(ano, codigo_ibge)
                DEFERRABLE INITIALLY DEFERRED
        )""",
        f"CREATE INDEX idx_sobrepreco_geografico_municipio ON {quoted}.sobrepreco_geografico_sinalizacoes(ano, codigo_ibge, valor DESC)",
        f"""CREATE TABLE {quoted}.indicador_snapshots (
            indicador text NOT NULL,
            ano integer NOT NULL,
            periodo_inicio date NOT NULL,
            periodo_fim date NOT NULL,
            data_referencia date,
            extraido_em timestamptz,
            processado_em timestamptz NOT NULL DEFAULT now(),
            max_defasagem_dias integer NOT NULL CHECK (max_defasagem_dias > 0),
            politica_versao text NOT NULL,
            registros_fonte bigint NOT NULL CHECK (registros_fonte >= 0),
            source_sha256 character(64),
            metadata jsonb NOT NULL DEFAULT '{{}}'::jsonb,
            PRIMARY KEY (indicador, ano),
            CHECK (periodo_inicio <= periodo_fim),
            CHECK (data_referencia IS NULL OR data_referencia BETWEEN periodo_inicio AND periodo_fim),
            CHECK (source_sha256 IS NULL OR source_sha256 ~ '^[0-9a-f]{{64}}$')
        )""",
    ]
    for statement in statements:
        connection.execute(text(statement))
    for table_name in IMMUTABLE_GENERATION_TABLES:
        connection.execute(text(
            f"""CREATE TRIGGER protect_active_generation
            BEFORE INSERT OR UPDATE OR DELETE OR TRUNCATE
            ON {quoted}.{table_name}
            FOR EACH STATEMENT
            EXECUTE FUNCTION public.reject_active_generation_mutation()"""
        ))
