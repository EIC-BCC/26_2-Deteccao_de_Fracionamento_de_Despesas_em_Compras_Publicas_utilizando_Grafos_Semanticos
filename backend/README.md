# Backend NEMESIS

API FastAPI e pipeline transacional da plataforma NEMESIS.

## Instalação

```bash
python -m venv .venv
source .venv/bin/activate
pip install -r backend/requirements.txt
```

Configure a conexão PostgreSQL pelas variáveis `POSTGRES_HOST`,
`POSTGRES_PORT`, `POSTGRES_USER`, `POSTGRES_PASSWORD` e `POSTGRES_DB`.

## Modelo de persistência

O schema `public` contém somente o plano de controle: usuários, papéis,
permissões, sessões, auditoria administrativa e tabelas `pipeline_*`. Dados de
empenhos e resultados analíticos pertencem ao schema versionado de cada
execução, no formato `pipeline_<run_id>`. O schema estável `nemesis_cache`
armazena somente resultados derivados endereçados por fingerprint de conteúdo.

O bootstrap atual aplica apenas:

- `sql/01_init_extensions.sql`;
- `sql/02_init_pg_trgm.sql`;
- `sql/auth_schema.sql`;
- `sql/auth_security.sql`;
- `sql/pipeline_runs.sql`;
- `sql/variabilidade_cache.sql`.

## Pipeline recomendado

Para uma instalação completa, incluindo configuração do Compose e criação do
primeiro administrador, siga [`../docs/DEPLOY.md`](../docs/DEPLOY.md). Os
comandos abaixo resumem somente o processamento analítico.

Execute os comandos a partir de `backend`:

```bash
python -m pipeline plan --input data/tce_large.parquet --anos 2020
python -m pipeline run --input data/tce_large.parquet --anos 2020
```

Para processar sem ativar automaticamente:

```bash
python -m pipeline run --input data/tce_large.parquet --anos 2020 --no-activate
```

O orquestrador cria o schema versionado e executa carga, embeddings,
distâncias, grupos, consolidações geográficas, validação e ativação. Consulte
[`../docs/PIPELINE_TRANSACIONAL.md`](../docs/PIPELINE_TRANSACIONAL.md) para os
comandos de retomada, rollback, benchmark e retenção.

Os scripts internos ainda aceitam `--schema` porque o pipeline os executa
contra o schema isolado da geração. Eles não devem ser direcionados a
`public`.

## Diagnóstico dos históricos

Informe explicitamente o schema versionado:

```bash
python analisar_tokens_historicos.py \
  --schema pipeline_<run_id> \
  --limites-tokens 128 256 512 \
  --output data/relatorios/tokens_historicos.json
```

## Migração de instalações anteriores

Depois de validar e ativar uma geração atual, remova os objetos analíticos
antigos de `public` com:

```bash
psql "$DATABASE_URL" -f ../sql/drop_public_analytical_objects.sql
```

A migração verifica a existência de uma geração ativa válida antes de executar
qualquer remoção. Ela preserva as tabelas de segurança e controle.

## Testes

```bash
cd backend
python -m unittest discover -s tests -v
```

Os testes que usam PostgreSQL real exigem `NEMESIS_TEST_POSTGRES=1`.
