# Roadmap — Pipeline transacional e versionado

## Objetivo

Disponibilizar um comando único para atualizar os dados e artefatos do NEMESIS
sem expor resultados parciais. Cada execução deve possuir identidade, entrada,
parâmetros, etapas e artefatos rastreáveis. A publicação deve ocorrer somente
depois da validação completa, e a geração anterior deve permanecer disponível
para rollback.

## Fundação e rastreabilidade

- [x] criar a branch específica de implementação;
- [x] definir um `run_id` estável e validado;
- [x] calcular o SHA-256 e registrar o tamanho da entrada;
- [x] criar manifesto JSON por execução com gravação atômica;
- [x] criar tabelas para execuções, etapas, unidades de trabalho e artefatos;
- [x] implementar trava consultiva global para criação da execução;
- [x] disponibilizar os comandos iniciais `plan`, `create` e `status`;
- [x] aplicar e validar a migração no PostgreSQL local, incluindo idempotência,
  chaves estrangeiras, cascatas e `ON DELETE SET NULL` (27/09/2026).

## Refatoração das etapas

- [x] transformar a carga de empenhos em função reutilizável e permitir a
  seleção validada do schema de destino;
- [x] executar a carga inicial no staging com transições de estado e repetição
  idempotente após truncar somente a tabela de empenhos da geração;
- [x] transformar a geração de embeddings em etapa incremental do orquestrador,
  com schema, modelo e projeções registrados;
- [x] remover execução em tempo de importação do gerador de distâncias;
- [x] substituir o checkpoint de distâncias por unidades de trabalho explícitas;
- [x] integrar geração de grupos, atualização de views e validação geográfica;
- [x] preservar as CLIs existentes como fachadas das mesmas funções.

## Staging e retomada

- [x] criar schema PostgreSQL de staging por `run_id`, com sequências e
  constraints próprias para a carga inicial;
- [x] direcionar carga, embeddings, view, distâncias, grupos e validações para
  a geração em staging;
- [x] registrar lotes, anos e grupos em `pipeline_work_units`;
- [x] reiniciar unidades de distância incompletas de maneira idempotente;
- [x] rejeitar retomada quando entrada, arquivos auxiliares ou revisão forem diferentes;
- [x] impedir duas etapas concorrentes do pipeline por trava consultiva global;

## Artefatos e validação

- [x] escrever os artefatos da execução em `data/pipeline/runs/<run_id>`;
- [x] publicar cada arquivo por renomeação atômica;
- [x] registrar checksum, contagem e metadados de cada artefato;
- [x] conciliar PostgreSQL e Parquet de fracionamentos;
- [x] validar cobertura e identidade dos embeddings e conclusão das distâncias;
- [x] produzir relatório final de validação.
- [x] registrar localizações portáveis relativas à execução e resolvê-las por
  `PIPELINE_RUNS_DIR`;
- [x] permitir escrita no volume de dados do backend e usar o hostname interno
  do PostgreSQL no Docker Compose;

## Ativação, cache e rollback

- [x] fazer a aplicação resolver banco e Parquets pela geração ativa;
- [x] isolar caches por geração ativa;
- [x] implementar ativação transacional após validação;
- [x] implementar `run`, `resume`, `validate`, `activate`, `rollback` e `cleanup`;
- [x] manter quantidade configurável de gerações anteriores e preservar a
  geração disponível para rollback;
- [x] documentar recuperação e operação.

## Testes de aceite

- [x] falha após qualquer lote não altera a geração ativa;
- [x] unidade interrompida pode ser retomada sem interpretar resultados parciais
  como conclusão;
- [x] banco e arquivos ativos são resolvidos pelo mesmo ponteiro de `run_id`;
- [x] rollback restaura banco, arquivos e respostas das APIs;
- [x] execução concorrente é recusada;
- [x] cada resultado pode ser rastreado até entrada, código e parâmetros.
