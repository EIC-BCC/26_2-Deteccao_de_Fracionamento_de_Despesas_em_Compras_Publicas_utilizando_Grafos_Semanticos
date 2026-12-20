# Documentação do NEMESIS

## Referências principais

- [DEPLOY.md](DEPLOY.md): implantação completa em uma máquina nova,
  configuração, primeiro administrador, geração inicial, HTTPS, backup,
  atualização e diagnóstico. Este é o runbook operacional canônico.
- [PIPELINE_TRANSACIONAL.md](PIPELINE_TRANSACIONAL.md): criação, validação,
  ativação, retomada e retenção das gerações analíticas em detalhe.
- [ANALISE_TOKENS_HISTORICOS.md](ANALISE_TOKENS_HISTORICOS.md): diagnóstico
  do comprimento dos históricos em uma geração versionada.
- [VISUALIZACOES_GEOGRAFICAS.md](VISUALIZACOES_GEOGRAFICAS.md): dados,
  métricas e preparação da malha municipal.
- [manuais/NEMESIS_Documentacao_Tecnica.tex](manuais/NEMESIS_Documentacao_Tecnica.tex):
  arquitetura e operação atuais.

## Fluxo rápido

A persistência analítica fica somente em schemas `pipeline_<run_id>`. O schema
`public` contém RBAC, sessões, auditoria administrativa e o registro do
pipeline.

```bash
cd backend
python -m pipeline plan --input data/tce_large.parquet --anos 2020
python -m pipeline run --input data/tce_large.parquet --anos 2020
```

O pipeline cria o schema da execução, carrega os empenhos, gera embeddings,
distâncias, grupos, indicadores e artefatos, valida o conjunto e ativa a nova
geração de forma transacional. As APIs analíticas retornam HTTP 503 enquanto
não existir uma geração ativa.

Para remover as antigas tabelas analíticas de `public` em uma instalação já
existente, primeiro ative e valide uma geração e então execute:

```bash
psql "$DATABASE_URL" -f sql/drop_public_analytical_objects.sql
```

O script recusa a remoção quando não encontra uma geração ativa válida.
