# Roadmap — Indicadores e visualizações territoriais

**Última atualização:** 27 de setembro de 2026

**Branch de referência:** `feature/geografia-frescor-dados`

Este roadmap registra o estado real da implementação territorial do NEMESIS e
ordena as atividades necessárias para concluir sua validação técnica e
institucional. A infraestrutura geográfica, os três painéis, a atualização
transacional dos dados e o instrumento de benchmark já estão implementados. O
encerramento desta etapa depende da medição em uma base representativa e da
validação dos indicadores pelos auditores.

## Legenda

- `[x]`: implementado e verificado tecnicamente;
- `[ ]`: execução ou implementação pendente;
- **Decisão externa**: requer validação dos auditores ou da operação;
- **Gatilho futuro**: deve ser executado quando houver novo exercício, nova
  política analítica ou mudança relevante da base.

## Estado atual

- A malha municipal do IBGE de 2025 contém os 92 municípios do Estado do Rio
  de Janeiro e usa o código IBGE como chave territorial canônica.
- O painel geográfico apresenta indicadores de fracionamento, variabilidade
  semântica e sobrepreço, com detalhamento municipal e séries anuais.
- As gerações são isoladas por `run_id`, validadas antes da ativação e podem
  ser retomadas ou revertidas por troca transacional do ponteiro ativo.
- Os três conjuntos de indicadores registram a data de referência dos dados e
  informam defasagem operacional. O limite padrão é de 90 dias.
- O benchmark anual dos pivôs de sobrepreço pode medir duração, vazão, consumo
  do cliente, contexto do PostgreSQL e planos de execução opcionais.
- O documento para validação pelos auditores está pronto em
  `docs/VALIDACAO_AUDITORES_INDICADORES_TERRITORIAIS.md`.
- Ainda não foi executado o benchmark na base completa nem realizada a sessão
  formal de validação com os auditores.

## Marco 1 — Dados, atualização e rastreabilidade

### Concluído

- [x] Versionar a malha municipal simplificada, a origem, os hashes e o sistema
  de referência espacial.
- [x] Normalizar os nomes dos entes e associá-los deterministicamente aos
  códigos IBGE, com aliases explícitos e relatório de divergências.
- [x] Conciliar a malha, os entes e os resultados de fracionamento dos
  exercícios de 2018 a 2021.
- [x] Integrar carga, embeddings, distâncias, grupos, agregados territoriais,
  validação e ativação no comando `python -m pipeline run`.
- [x] Criar checkpoints por etapa e unidade de trabalho, com retomada
  idempotente e recusa quando entradas, parâmetros ou revisão do código mudam.
- [x] Isolar tabelas e artefatos por geração e ativar o resultado por uma troca
  transacional do ponteiro ativo.
- [x] Implementar rollback e retenção sem remover a geração ativa ou sua
  antecessora direta.
- [x] Validar contagens, checksums, cobertura, identidade do modelo, artefatos
  e associação geográfica antes da ativação.
- [x] Pré-calcular e versionar os agregados de variabilidade e sobrepreço por
  município.
- [x] Persistir snapshots de atualidade para fracionamento, variabilidade e
  sobrepreço, com data de referência, data de processamento e estado de
  defasagem.
- [x] Resolver tabelas, artefatos e caches com base na geração ativa.

### Pendente

- [ ] Executar um ensaio operacional de interrupção, retomada, ativação e
  rollback em ambiente representativo e guardar as evidências.
- [ ] Executar o benchmark anual de sobrepreço na base completa e anexar os
  relatórios ao registro da validação.

### Gatilhos futuros

- **Gatilho futuro:** recalcular as escalas comparáveis entre anos quando um
  novo exercício ou uma nova política de seleção for incorporado.
- **Gatilho futuro:** revisar aliases e o relatório de correspondência quando a
  malha ou o catálogo de entes mudar.

## Marco 2 — Painéis territoriais

### Fracionamento

- [x] Exibir mapa coroplético, ranking, cartões de resumo e legenda.
- [x] Distinguir municípios com indícios, sem indícios, com dados
  insuficientes, sem dados e com cobertura indisponível.
- [x] Expor métricas absolutas, normalizadas e seus denominadores.
- [x] Aplicar filtros de exercício, elemento, credor, jurisdicionado e período.
- [x] Exibir grupos prioritários do município e série anual.
- [x] Apresentar a data de referência e o alerta de defasagem.

### Variabilidade semântica

- [x] Consolidar os grupos elegíveis por município e exercício.
- [x] Expor quantidade de grupos, empenhos, valor, variabilidade média e alta
  variabilidade.
- [x] Permitir detalhamento dos grupos e dos empenhos associados.
- [x] Exibir série anual e situação de disponibilidade dos dados.
- [x] Apresentar a data de referência e o alerta de defasagem.

### Sobrepreço

- [x] Construir pivôs semânticos anuais e consolidar os resultados por
  município.
- [x] Expor pivôs analisados, amostras suficientes, empenhos sinalizados,
  valores e proporções.
- [x] Preservar os parâmetros analíticos e os diagnósticos de suficiência no
  resultado versionado.
- [x] Permitir detalhamento por pivô e pelos empenhos do grupo de referência.
- [x] Exibir série anual e situação de disponibilidade dos dados.
- [x] Apresentar a data de referência e o alerta de defasagem.

### Melhorias de uso pendentes

- [ ] Substituir a entrada numérica de `idunid` por um seletor pesquisável.
- [ ] Exibir na própria interface a metodologia, o denominador, a escala e a
  data de referência de cada métrica.
- [ ] Persistir filtros, exercício, métrica e município na URL para permitir
  compartilhamento e retorno ao mesmo recorte.
- [ ] Explicitar que a série usa exercícios completos quando a tela principal
  estiver filtrada por um período parcial.
- [ ] Permitir exportar os detalhes filtrados em CSV com parâmetros e data de
  referência.
- [ ] Unificar a navegação entre os três painéis e preservar o município
  selecionado durante a troca de indicador.

## Marco 3 — Desempenho e operação

### Concluído

- [x] Manter a malha e os aliases em cache de processo.
- [x] Separar a consulta resumida do detalhamento municipal.
- [x] Invalidar a leitura dos Parquets por caminho e data de modificação.
- [x] Isolar caches e artefatos pela geração ativa.
- [x] Pré-calcular os agregados territoriais de variabilidade e sobrepreço em
  vez de recomputá-los nas requisições do painel.
- [x] Disponibilizar o comando
  `python -m pipeline benchmark-overprice <run_id> --anos <ano>`.
- [x] Registrar no benchmark duração por fase, vazão, memória máxima, CPU,
  distribuição dos grupos de referência, índices, tamanhos de tabelas e
  configurações relevantes do PostgreSQL.
- [x] Permitir coleta controlada de `EXPLAIN (ANALYZE, BUFFERS, FORMAT JSON)`.

### Pendente

- [ ] Executar o benchmark de um exercício representativo sem
  `EXPLAIN ANALYZE` e guardar o JSON como linha de base.
- [ ] Repetir a medição com planos de execução em ambiente controlado, sem
  competir com uma carga de produção.
- [ ] Medir latência e volume de resposta dos endpoints de mapa, série e
  detalhamento com filtros representativos.
- [ ] Definir, com a operação, orçamentos de duração anual, vazão, memória,
  latência e tamanho dos artefatos.
- [ ] Otimizar as consultas repetidas de cobertura usadas nas séries anuais se
  as medições demonstrarem necessidade.
- [ ] Definir caches adicionais somente depois de medir cardinalidade, taxa de
  acerto e custo de invalidação.
- [ ] Criar verificações de saúde para malha, artefatos da geração ativa,
  cobertura e datas de referência.
- [ ] Registrar métricas operacionais por indicador, exercício e resultado,
  sem incluir conteúdo sensível dos filtros.
- [ ] Executar testes de carga e concorrência sobre os endpoints territoriais.

## Marco 4 — Qualidade e validação institucional

### Concluído

- [x] Cobrir agregações, contratos da API, roteamento de geração e etapas do
  pipeline com testes automatizados do backend.
- [x] Verificar o build de produção do frontend.
- [x] Usar uma paleta territorial consistente e estados visuais distintos para
  ausência, insuficiência e indisponibilidade de dados.
- [x] Documentar as fórmulas, os parâmetros, as limitações e as perguntas de
  validação em `docs/VALIDACAO_AUDITORES_INDICADORES_TERRITORIAIS.md`.

### Decisões externas pendentes

- [ ] Validar fórmulas, denominadores e linguagem dos indicadores com os
  auditores.
- [ ] Ratificar ou ajustar a cobertura mínima de 100 empenhos usada no painel
  de fracionamento.
- [ ] Ratificar ou ajustar, no sobrepreço, distância máxima 0,30, até 200
  referências, amostra mínima 20, quatro valores distintos e multiplicador IQR
  1,5.
- [ ] Ratificar ou ajustar, na variabilidade, grupos de 5 a 50 empenhos e a
  agregação que atribui o mesmo peso a cada par, fazendo grupos maiores terem
  maior influência no resultado municipal.
- [ ] Validar o prazo padrão de 90 dias para o alerta de defasagem.
- [ ] Definir se haverá faixas institucionais de severidade; até essa decisão,
  as escalas permanecem recursos de visualização e priorização.
- [ ] Aprovar os textos que explicam que os sinais apoiam a auditoria e não
  constituem conclusão de irregularidade.

### Testes pendentes

- [ ] Criar testes de componentes para filtros, mapa, legenda, alertas de
  atualidade, estados vazios e detalhamento.
- [ ] Criar testes de ponta a ponta para navegação entre mapa, município, grupo
  e empenho.
- [ ] Verificar acessibilidade por teclado, foco, leitores de tela, contraste e
  alternativas que não dependam somente de cor.
- [ ] Verificar responsividade em telas menores e com ampliação de texto.
- [ ] Cobrir a exportação CSV e a preservação dos filtros na URL quando essas
  melhorias forem implementadas.

## Marco 5 — Expansões posteriores

### Fornecedores

- [ ] Criar visão territorial de concentração de fornecedores.
- [ ] Exibir participação dos maiores fornecedores e dependência por
  município.
- [ ] Relacionar credores recorrentes entre municípios e indicadores.
- [ ] Definir critérios de privacidade para identificadores pessoais antes de
  qualquer exportação.

### Análise espacial e comparação

- [ ] Avaliar autocorrelação espacial e detecção de agrupamentos somente
  depois da estabilização dos indicadores básicos.
- [ ] Criar comparação lado a lado entre municípios e períodos.
- [ ] Avaliar um índice composto apenas após a validação dos componentes,
  pesos, normalização e interpretação institucional.
- [ ] Registrar incerteza, cobertura e versão dos componentes em qualquer
  resultado composto.

## Decisões que ainda controlam o encerramento

| Decisão | Responsável principal | Evidência necessária |
|---|---|---|
| Fórmulas e denominadores | Auditores e equipe analítica | Documento de validação preenchido |
| Parâmetros de sobrepreço e variabilidade | Auditores e equipe analítica | Casos revisados e decisão registrada |
| Cobertura mínima e prazo de defasagem | Auditores e operação | Impacto nos exercícios disponíveis |
| Faixas de severidade | Auditores | Interpretação e uso institucional aprovados |
| Orçamentos de desempenho | Operação e desenvolvimento | Benchmark e medições dos endpoints |
| Estratégia adicional de cache | Desenvolvimento e operação | Perfil de carga e taxa de acerto esperada |
| Índice composto | Auditores e governança | Componentes previamente validados |

## Próximas prioridades

### P0 — Encerrar validação e capacidade operacional

1. Executar o benchmark anual de sobrepreço em um exercício representativo.
2. Coletar planos de execução controlados e identificar os maiores custos.
3. Realizar a sessão com os auditores usando o documento de validação.
4. Registrar os parâmetros aprovados, ajustes solicitados e responsáveis.
5. Definir os orçamentos de desempenho e decidir se alguma otimização é
   obrigatória antes da implantação.

### P1 — Fortalecer qualidade e operação

1. Implementar testes de componentes, ponta a ponta e acessibilidade.
2. Otimizar séries e consultas de cobertura com base nas medições.
3. Adicionar verificações de saúde e métricas operacionais dos artefatos.
4. Melhorar seleção de jurisdicionado, explicação metodológica e URLs
   compartilháveis.
5. Ensaiar retomada e rollback em ambiente representativo.

### P2 — Melhorar investigação e exportação

1. Implementar exportações rastreáveis em CSV.
2. Preservar o contexto durante a navegação entre indicadores.
3. Iniciar a visão territorial de fornecedores.

### P3 — Ampliar a análise

1. Implementar comparações entre municípios e períodos.
2. Avaliar métodos espaciais.
3. Considerar um índice composto somente após as decisões institucionais.

## Critérios de saída desta etapa

- [ ] Os três indicadores foram aceitos pelos auditores ou possuem condições e
  ajustes registrados com responsáveis.
- [ ] O relatório do benchmark anual está anexado à validação técnica.
- [ ] Os orçamentos operacionais foram definidos e atendidos no ambiente de
  referência.
- [x] A API distingue ausência, insuficiência, indisponibilidade e defasagem de
  dados.
- [x] Todo agregado territorial pode ser reconciliado com sua geração,
  parâmetros e registros de origem.
- [x] Os três painéis exibem data de referência e alertas de defasagem.
- [ ] Os fluxos críticos possuem testes de interface e acessibilidade.
- [ ] Retomada e rollback foram exercitados em ambiente representativo.
- [ ] A documentação técnica reflete os parâmetros aprovados ao fim da
  validação.

## Fora do escopo imediato

- inferir causalidade a partir da distribuição territorial;
- classificar automaticamente um município como irregular;
- usar a cor do mapa como parecer de auditoria;
- publicar um índice composto sem validação de seus componentes;
- substituir a inspeção dos empenhos, grupos de referência e parâmetros.

## Referências de implementação

- `docs/VALIDACAO_AUDITORES_INDICADORES_TERRITORIAIS.md`
- `docs/PIPELINE_TRANSACIONAL.md`
- `backend/geografia/benchmark_sobrepreco.py`
- `backend/geografia/sobrepreco.py`
- `backend/routes/indicadores_geograficos.py`
- `backend/routes/variabilidade_semantica.py`
- `backend/routes/sobrepreco.py`
- `frontend/react/src/pages/geografia/PainelGeograficoPage.tsx`
- `frontend/react/src/pages/variabilidade/PainelVariabilidadeGeograficaPage.tsx`
- `frontend/react/src/pages/sobrepreco/PainelSobreprecoGeograficoPage.tsx`
