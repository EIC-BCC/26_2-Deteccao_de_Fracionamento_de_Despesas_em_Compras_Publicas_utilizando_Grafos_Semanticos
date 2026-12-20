# Scripts analíticos

Os processamentos analíticos do NEMESIS são coordenados pelo comando
`python -m pipeline`. Cada execução grava exclusivamente em seu schema
`pipeline_<run_id>` e em seu diretório versionado de artefatos.

## Fluxo principal

```bash
cd backend
python -m pipeline plan --input data/tce_large.parquet --anos 2020
python -m pipeline run --input data/tce_large.parquet --anos 2020
```

O fluxo executa carga, embeddings, índices vetoriais, distâncias, grupos de
fracionamento, consolidações territoriais, validação e ativação. Scripts como
`load_empenhos.py`, `generate_embeddings.py` e `generate_distances.py` são
componentes internos e recebem do orquestrador o schema versionado correto.
O modelo remoto é carregado pela revisão imutável de `backend/config.yaml` ou
por `--model-revision`. Nome, revisão, dimensão, normalização e data de
conclusão são conciliados com o manifesto antes da ativação.

## Utilitários

- `scripts/preparar_malha_municipal.py`: prepara o GeoJSON municipal e audita
  a correspondência dos entes; requer GDAL/`ogr2ogr`.
- `analisar_tokens_historicos.py`: mede o comprimento dos históricos sem
  alterar o banco; exige `--schema pipeline_<run_id>`.
- `pipeline benchmark-overprice`: mede o processamento anual de sobrepreço em
  transação somente leitura.

Os resultados são sinais para priorização e exigem análise humana. As regras e
os parâmetros ficam registrados no manifesto e nos snapshots da geração.
