# Pipeline transacional do NEMESIS

O pipeline mantém cada reconstrução em uma geração isolada e somente publica
resultados depois da validação. Ele cobre carga, embeddings, view materializada,
distâncias, grupos de fracionamento, consolidações territoriais, validação,
ativação, rollback e retenção.

## Execução completa

O comando único cria a execução, mantém a trava global durante o processamento,
valida os resultados e ativa a geração aprovada:

```bash
python -m pipeline run \
  --input data/tce_large.parquet \
  --anos 2018 2019 2020 2021 \
  --load-batch-size 5000 \
  --embedding-batch-size 128 \
  --geography-freshness-days 90 \
  --filtrar-natureza
```

Use `--no-activate` para encerrar no estado `validated`. Se houver falha ou
interrupção, retome sem recriar as etapas concluídas:

```bash
python -m pipeline resume <run_id>
```

Na retomada, estados deixados como `running` são convertidos para unidades
retomáveis. Carga e embeddings registram intervalos determinísticos de linhas
em `pipeline_work_units`; lotes concluídos são preservados e lotes incompletos
são repetidos de forma idempotente. O comando recalcula apenas unidades incompletas e recusa continuar
se a entrada, projeções, política de natureza, revisão Git ou estado de
alterações locais divergir do manifesto.

Após os embeddings, a orquestração recria `empenhos_por_ano` dentro do schema
da geração, com seus índices e estatísticas. Scripts auxiliares que consultam
essa view passam a resolvê-la pelo `search_path` quando a geração é ativada.

## Preparação do banco

Aplique a migração de controle antes de usar os comandos que registram
execuções:

```bash
psql "$DATABASE_URL" -f sql/pipeline_runs.sql
```

A migração cria somente tabelas de controle. Ela não modifica a geração
atualmente consumida pela aplicação. Em instalações anteriores, depois de
validar e ativar uma geração versionada, remova as tabelas analíticas de
`public` com:

```bash
psql "$DATABASE_URL" -f sql/drop_public_analytical_objects.sql
```

Esse script recusa a operação sem uma geração ativa válida e preserva RBAC,
sessões, auditoria administrativa e as tabelas de controle do pipeline.

## Planejamento sem gravação

A partir do diretório `backend`, valide a entrada e visualize as etapas:

```bash
python -m pipeline plan \
  --input data/tce_large.parquet \
  --anos 2018 2019 2020 2021 \
  --filtrar-natureza
```

O comando `plan` não calcula o hash integral da entrada, não cria diretórios e
não acessa o PostgreSQL.

## Registro de uma execução

```bash
python -m pipeline create \
  --input data/tce_large.parquet \
  --anos 2018 2019 2020 2021 \
  --model sentence-transformers/paraphrase-multilingual-MiniLM-L12-v2 \
  --reduced-embeds data/reduced_embeds.npy \
  --filtrar-natureza
```

O comando calcula o SHA-256 do arquivo e da política de natureza, registra a
revisão do Git e se havia alterações locais, cria um manifesto em
`data/pipeline/runs/<run_id>/manifest.json`, obtém uma trava consultiva e
registra a execução e suas etapas como pendentes. Na mesma transação, também
cria um schema isolado com as tabelas `municipios`, `jurisdicionados` e
`empenhos`, incluindo sequências e constraints próprias.

Os tamanhos de lote da carga e dos embeddings ficam gravados no manifesto por
`--load-batch-size` e `--embedding-batch-size`. A retomada reutiliza esses
valores para manter as mesmas fronteiras dos checkpoints.

O manifesto também registra `--geography-source-mode`,
`--geography-source-description`, `--geography-freshness-days` e
`--geography-freshness-policy`. O padrão identifica a entrada como
`recorte_historico`; nesse modo, o painel apresenta proveniência e cobertura
temporal sem alerta de defasagem. O prazo só classifica a atualidade quando o
modo é `atualizacao_continua`. Esses parâmetros não alteram o resultado
analítico.

`create` não executa a carga. Os dados ativos não são alterados.

## Consulta do estado

```bash
python -m pipeline status <run_id>
```

O resultado inclui dados da entrada, parâmetros, revisão do código e o estado
de cada etapa. As etapas concluídas podem ser retomadas pelos comandos
específicos abaixo ou pelo comando integrado `resume`.

## Carga isolada de empenhos

Depois de criar a execução, a primeira etapa pode ser executada com:

```bash
python -m pipeline run-load <run_id>
```

O comando confere novamente o SHA-256 da entrada e carrega os empenhos no
schema de staging registrado. Na primeira tentativa, a tabela de empenhos é
truncada. Cada lote confirmado recebe uma unidade `rows:<início>:<fim>`; uma
retomada preserva a tabela e pula essas unidades. O lote que falhou é repetido
com inserção idempotente. Dimensões também são atualizadas de forma idempotente.
Falhas são registradas em `pipeline_runs`, `pipeline_steps` e
`pipeline_work_units`, sem alterar `public`.

## Geração isolada de embeddings

Depois da conclusão de `run-load`, execute:

```bash
python -m pipeline run-embeddings <run_id>
```

O comando verifica novamente o hash do arquivo de projeções tridimensionais e
divide todos os empenhos, ordenados pelo identificador interno, em intervalos
determinísticos. Cada transação de embeddings é confirmada antes de sua unidade
`rows:<início>:<fim>` ser marcada como concluída. Uma retomada pula os lotes
confirmados e repete somente o lote interrompido e os seguintes. O modelo, a
dimensão e o framework continuam sujeitos às validações do gerador existente.

## Cálculo isolado de distâncias

Depois da conclusão de `run-embeddings`, execute:

```bash
python -m pipeline run-distances <run_id>
```

O comando calcula os pares no schema de staging e registra cada combinação de
ano, ente, unidade e elemento como unidade de trabalho. Grupos concluídos são
pulados. Se houver interrupção durante um grupo, a tentativa seguinte apaga
somente os pares daquele grupo e o reconstrói antes de marcar sua conclusão.
Assim, a existência de um lote parcial nunca é interpretada como checkpoint.

Os tamanhos dos lotes e blocos e a janela temporal são fixados na criação:

```bash
python -m pipeline create \
  --input data/tce_large.parquet \
  --anos 2018 2019 2020 2021 \
  --distance-batch-size 100000 \
  --distance-block-size 500 \
  --distance-window-days 60
```

## Grupos de fracionamento e artefatos

Depois da conclusão de `run-distances`, execute:

```bash
python -m pipeline run-groups <run_id>
```

Cada ano é uma unidade de trabalho retomável. A etapa lê os empenhos e as
distâncias do staging, substitui somente o ano correspondente em
`clusters_fracionamento` desse schema e grava o Parquet em:

```text
data/pipeline/runs/<run_id>/artifacts/fracionamento/grupo_fracionamento_<ano>.parquet
```

O arquivo é preparado temporariamente e publicado por renomeação atômica. O
registro em `pipeline_artifacts` contém caminho relativo ao diretório da
execução, SHA-256, número de linhas e relatório da seleção. A aplicação resolve
esse caminho sob `PIPELINE_RUNS_DIR/<run_id>`, o que permite compartilhar os
artefatos entre host e contêiner sem persistir o prefixo específico de um deles.
Os parâmetros do detector também ficam fixados
no manifesto e podem ser definidos em `plan` e `create`:

```text
--fraud-value-threshold 8000
--fraud-window-days 60
--fraud-similarity-threshold 0.85
--fraud-min-cluster 3
--fraud-jobs -1
--geography-freshness-days 90
--geography-freshness-policy geografia-frescor-v1
--geography-source-mode recorte_historico
--geography-source-description "Recorte histórico fornecido pelo TCE-RJ para validação"
```

Ao concluir cada ano, a etapa grava `indicador_snapshots` no schema da geração.
O registro contém o período solicitado, as datas mínima e máxima de `dtempenho`
efetivamente observadas, a quantidade de registros de origem, o horário de
processamento, o SHA-256 da entrada, a natureza da fonte e a política de
atualização. A validação exige um snapshot coerente para cada ano antes de
permitir a ativação.

## Consolidação geográfica da variabilidade

Depois dos embeddings, a execução completa também processa uma unidade por
ano na etapa `generate_variability_geography`. Para executar somente essa
etapa:

```bash
python -m pipeline run-variability-geography <run_id>
```

Os limites dos grupos fornecedor--município são configurados por
`--variability-min-group` e `--variability-max-group`, com padrões 5 e 50. A
etapa substitui atomicamente o resumo e os grupos detalhados de cada ano,
registra checkpoint e persiste o snapshot do indicador `variabilidade`.

## Consolidação geográfica do sobrepreço

Depois dos embeddings, a etapa `generate_overprice_geography` avalia cada
empenho com valor positivo como pivô. O grupo de referência contém até 200
empenhos semanticamente próximos, do mesmo elemento da despesa e de outros
municípios. A sinalização exige ao menos 20 referências, quatro valores
distintos e IQR positivo. A etapa isolada é executada por:

```bash
python -m pipeline run-overprice-geography <run_id>
```

Os parâmetros ficam no manifesto por `--overprice-max-distance`,
`--overprice-reference-limit`, `--overprice-min-sample`,
`--overprice-min-distinct-values` e `--overprice-iqr-multiplier`. O resumo e as
sinalizações são substituídos por ano, recebem checkpoint e snapshot, e são
conciliados antes da ativação.

## Benchmark anual do sobrepreço

O benchmark executa a mesma consulta e a mesma regra estatística da
consolidação, mas abre uma transação somente leitura e não substitui resumos,
sinalizações, checkpoints ou snapshots:

```bash
python -m pipeline benchmark-overprice <run_id> --anos 2020
```

Sem `--anos`, todos os exercícios do manifesto são medidos. O relatório é
gravado por padrão em
`data/pipeline/runs/<run_id>/benchmarks/sobrepreco_<anos>.json`; outro destino
pode ser informado com `--output`.

O JSON registra tempos por fase, pivôs por segundo, CPU e pico de memória do
processo cliente, contagens analíticas, percentis e histograma da quantidade de
referências, versão e parâmetros do PostgreSQL, tamanhos das relações e índices
disponíveis. CPU e memória não representam o processo servidor do PostgreSQL.

Para medir buffers, arquivos temporários e índices efetivamente usados, execute
uma segunda passagem explícita:

```bash
python -m pipeline benchmark-overprice <run_id> --anos 2020 \
  --explain-analyze
```

`--explain-analyze` dobra o trabalho principal porque o PostgreSQL executa a
consulta novamente. Essa opção deve ser usada em janela controlada e seu tempo
é registrado separadamente do throughput da primeira passagem.

## Validação consolidada

Depois de gerar os grupos e consolidar variabilidade e sobrepreço, execute:

```bash
python -m pipeline validate <run_id>
```

A validação somente aprova a geração quando confirma:

- um embedding válido de 384 dimensões para cada empenho, sem referências
  órfãs, e identidade de modelo e framework igual ao manifesto;
- ausência de pares de distância inválidos e checkpoint concluído para cada
  combinação de ano, ente, unidade e elemento;
- conclusão da geração de grupos para todos os anos;
- existência, SHA-256 e contagem de linhas de cada Parquet;
- igualdade entre as contagens dos Parquets e de
  `clusters_fracionamento` no staging;
- correspondência geográfica de todos os entes presentes nos resultados.

O relatório é publicado atomicamente em
`data/pipeline/runs/<run_id>/validation_report.json` e registrado em
`pipeline_artifacts`. Relatórios reprovados também são preservados para
diagnóstico. Somente uma aprovação muda o estado da execução para `validated`.

## Ativação e rollback

Uma geração aprovada pode ser publicada com:

```bash
python -m pipeline activate <run_id>
```

A ativação recusa execuções não validadas e também exige que o modelo e o
framework dos embeddings correspondam ao modelo configurado na aplicação. A
transação marca a geração anterior como `superseded`, atualiza
`pipeline_active_generation` e conclui a etapa `activate_generation`.

As conexões da API consultam esse ponteiro ao sair do pool e configuram o
`search_path` como `<schema-da-geração>, public`. Assim, dados analíticos vêm do
schema ativo e tabelas administrativas continuam disponíveis em `public`. Sem
uma geração ativa, as rotas analíticas recusam a requisição; não existe fallback
para tabelas analíticas em `public`.

Triggers instalados nas tabelas de cada geração recusam `INSERT`, `UPDATE`,
`DELETE` e `TRUNCATE` enquanto o schema estiver ativo. Qualquer alteração de
dados ou embeddings deve produzir uma nova geração; schemas em staging
continuam graváveis até a ativação.

Os endpoints de fracionamento e indicadores geográficos resolvem os Parquets
registrados para o mesmo `run_id`. O caminho da geração faz parte da chave dos
caches de arquivos. A variabilidade administrativa usa o schema estável
`nemesis_cache`: uma entrada só é reutilizada quando coincidem o grupo, o hash
dos registros e embeddings, a identidade do modelo e a versão do algoritmo.
Assim, gerações com conteúdo idêntico compartilham o cálculo sem misturar
resultados incompatíveis.

Para restaurar a geração anterior:

```bash
python -m pipeline rollback
```

Também é possível indicar uma geração preservada:

```bash
python -m pipeline rollback <run_id>
```

O rollback troca o ponteiro em uma única transação. A geração substituída fica
com estado `rolled_back`, e banco e Parquets passam a ser resolvidos pela
geração restaurada nas novas requisições.

## Retenção e limpeza

Por padrão, `cleanup` apenas mostra as gerações elegíveis:

```bash
python -m pipeline cleanup --keep 2 --cache-max-age-days 90
```

A geração ativa e sua antecessora direta são sempre preservadas. `--keep`
mantém ainda a quantidade informada de gerações inativas mais recentes. Para
remover os demais schemas, registros de controle e diretórios da execução:

```bash
python -m pipeline cleanup --keep 2 --cache-max-age-days 90 --execute
```

A remoção do schema e dos metadados ocorre primeiro em uma transação. Uma falha
posterior ao remover o diretório produz somente um aviso e pode deixar arquivos
órfãos, sem afetar a geração ativa.

O mesmo comando lista e, com `--execute`, remove entradas de
`nemesis_cache.variabilidade_semantica` sem uso além do prazo definido por
`--cache-max-age-days`. O padrão é 90 dias. A remoção de uma geração não apaga
imediatamente entradas compartilhadas, pois elas podem ser reutilizadas por
outra geração com o mesmo conteúdo.

## Execução com Docker Compose

O serviço `backend` acessa o PostgreSQL pelo nome interno `db` e monta
`backend/data` com escrita em `/app/data`. A variável `PIPELINE_RUNS_DIR` aponta
para `/app/data/pipeline/runs`, a mesma árvore persistida no host. Assim, o
pipeline pode ser executado em um contêiner temporário:

```bash
docker compose --env-file deploy/.env -f deploy/docker-compose.yml run --rm \
  backend python -m pipeline run \
  --input /app/data/tce_large.parquet \
  --anos 2020 \
  --no-activate
```

Use `--no-activate` em homologação até revisar o relatório de validação. O
PostgreSQL não publica sua porta no host; comandos Python executados diretamente
no macOS precisam de outra instância acessível ou de uma publicação de porta
configurada especificamente para desenvolvimento.

## Testes de aceite no PostgreSQL

Os testes integrados criam somente registros e artefatos temporários, validam a
trava concorrente, a preservação do ponteiro ativo após falha, ativação,
rollback, resolução de arquivos, resposta da rota de fracionamentos e
rastreabilidade. Para executá-los na rede do Compose:

```bash
docker compose --env-file deploy/.env -f deploy/docker-compose.yml run --rm \
  -e NEMESIS_TEST_POSTGRES=1 backend \
  python -m unittest tests.test_pipeline_acceptance_postgres -v
```
