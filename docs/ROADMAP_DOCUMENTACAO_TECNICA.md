# Roadmap — Atualização da documentação técnica do NEMESIS

## Objetivo e escopo

Este roadmap orienta a atualização de
`docs/manuais/NEMESIS_Documentacao_Tecnica.tex` para que o documento
represente com precisão o sistema atualmente implementado. A revisão deve
distinguir comportamento existente, limitações conhecidas e evoluções
planejadas, sem apresentar recomendações futuras como funcionalidades já
disponíveis.

O trabalho abrange arquitetura, fluxo de dados, banco de dados, scripts de
processamento, APIs, autenticação, implantação, segurança, observabilidade e
testes. Alterações no código da aplicação ficam fora deste roadmap, exceto
quando forem necessárias para validar exemplos ou gerar artefatos da
documentação.

## Como acompanhar este roadmap

- [x] concluído e validado;
- [ ] pendente;
- **Limitação conhecida:** comportamento atual que precisa ser descrito sem ser
  confundido com a arquitetura desejada;
- **Evolução planejada:** melhoria ainda não implementada;
- **Decisão necessária:** ponto em que a documentação depende de uma definição
  técnica ou de negócio.

Cada afirmação sobre o estado atual deve ser verificável no código, nos arquivos
SQL ou na configuração de implantação. Recomendações devem ficar em subseções
próprias.

## Estado atual

- [x] unificar as versões anteriores da documentação técnica;
- [x] comparar preliminarmente o documento unificado com a implementação;
- [x] identificar divergências nas áreas de busca semântica, embeddings,
  sobrepreço, modelo de dados, APIs, autenticação e operação;
- [x] identificar funcionalidades sem cobertura suficiente, especialmente a
  filtragem por natureza e as visualizações geográficas;
- [x] aplicar as correções ao documento LaTeX;
- [x] compilar e revisar o PDF atualizado;
- [x] validar o conteúdo técnico contra a versão atual do repositório.

## Frente 0 — Convenções e estrutura editorial

- [x] adicionar uma nota de escopo e a versão do sistema ou commit usado como
  referência;
- [x] adotar marcadores claros para comportamento implementado, limitação
  conhecida e evolução planejada;
- [x] separar descrição da arquitetura atual de recomendações futuras;
- [x] padronizar nomes de tabelas, scripts, rotas, parâmetros e variáveis de
  ambiente com formatação monoespaçada;
- [x] revisar referências cruzadas, siglas, glossário e bibliografia;
- [x] eliminar duplicações herdadas dos documentos que foram unificados;
- [x] manter diagramas, tabelas e pseudocódigos consistentes com o texto.

**Critério de saída:** o leitor consegue distinguir, em qualquer capítulo, o
que existe hoje, o que constitui uma limitação e o que está apenas planejado.

## Frente 1 — Arquitetura e fluxo operacional dos dados

- [x] atualizar o diagrama geral da arquitetura;
- [x] documentar o fluxo completo: ingestão, embeddings, distâncias, grupos de
  fracionamento, persistência e consumo pelas APIs;
- [x] identificar o script, as entradas, as saídas e as dependências de cada
  etapa;
- [x] explicar a atualização da view materializada e dos respectivos índices;
- [x] incluir a preparação e a atualização da malha municipal;
- [x] documentar execução incremental, checkpoints, reprocessamento e ordem das
  tarefas;
- [x] registrar quais processos são online, sob demanda ou executados em lote;
- [x] incluir procedimento de recuperação para atualizações parciais quando ele
  existir; até lá, classificá-lo como evolução planejada.

**Critério de saída:** uma pessoa responsável pela operação consegue entender a
ordem das tarefas, seus artefatos e o impacto de uma atualização de dados.

## Frente 2 — Modelo de dados e artefatos persistidos

- [x] corrigir `empenhos.id` como chave primária e `idempenho` como chave
  única;
- [x] incluir `empenho_embeddings.id_empenho` no catálogo;
- [x] registrar que o banco não impõe atualmente uma chave estrangeira entre
  embeddings e empenhos;
- [x] documentar `clusters_fracionamento`;
- [x] documentar `embedding_model_metadata`;
- [x] documentar `nemesis_cache.variabilidade_semantica`;
- [x] corrigir o modelo das tabelas de usuários, papéis e permissões;
- [x] distinguir tabelas PostgreSQL de Parquets, GeoJSON, checkpoints e demais
  arquivos;
- [x] criar uma matriz que identifique produtor, consumidor e política de
  atualização de cada tabela ou artefato;
- [x] revisar constraints, índices e relações diretamente contra os arquivos
  SQL.

**Critério de saída:** todas as entidades persistidas usadas pela aplicação ou
pelos processamentos em lote estão catalogadas sem relações inexistentes.

## Frente 3 — Embeddings e busca semântica

### Geração e gestão dos embeddings

- [x] documentar o modelo padrão e a resolução da configuração em
  `config.yaml`;
- [x] documentar a seleção do modelo por `--model` e os frameworks suportados;
- [x] registrar a dimensão de 384 atualmente exigida;
- [x] explicar geração incremental e tratamento dos embeddings existentes;
- [x] documentar metadados do modelo efetivamente persistidos;
- [x] explicar a trava consultiva usada contra execuções concorrentes;
- [x] documentar o uso de embeddings reduzidos e artefatos externos;
- [x] incluir o script de análise de truncamento dos históricos;
- [x] mover revisionamento, hashes e métricas ainda não persistidos para
  evoluções planejadas.

### Serviço e consulta semântica

- [x] corrigir a descrição do carregamento do modelo e do tokenizer;
- [x] documentar que o `lifespan` centraliza a criação e o encerramento do
  modelo e do engine, compartilhados pelas rotas;
- [x] corrigir a ordem real da busca: vizinhos globais antes dos filtros
  estruturados;
- [x] documentar o limite intermediário de resultados;
- [x] registrar a transformação utilizada na pontuação apresentada como
  similaridade;
- [x] documentar o reranqueamento opcional por LLM, seus limites e variáveis de
  configuração;
- [x] tratar a filtragem posterior ao KNN como limitação conhecida.

**Critério de saída:** o documento permite reproduzir a geração dos embeddings
e descreve a consulta com a mesma ordem, limites e fórmulas usados pelo código.

## Frente 4 — Distâncias, fracionamento e filtro de natureza

### Distâncias

- [x] documentar o processamento em blocos da distância cosseno;
- [x] descrever janela temporal opcional, checkpoints e inserções em lotes;
- [x] explicar atualização de pares existentes e preenchimento de IDs
  numéricos;
- [x] registrar a tabela produzida e sua utilização pelo agrupamento.

### Grupos de fracionamento

- [x] revisar o algoritmo de grafo e componentes conexos;
- [x] registrar parâmetros de linha de comando e respectivos valores padrão;
- [x] documentar snapshot transacional, processamento por elemento e
  paralelização;
- [x] explicar a gravação atômica do Parquet;
- [x] documentar a persistência em `clusters_fracionamento` e o fallback da
  API;
- [x] descrever os metadados e o relatório incorporados ao Parquet.

### Filtragem por natureza da despesa

- [x] explicar a motivação e a relação da política com o manual do SIGFIS;
- [x] documentar a ativação opcional e a substituição do arquivo de política;
- [x] relacionar GNDs e elementos tratados pela política padrão;
- [x] explicar normalização, validação e fallback entre os campos de natureza;
- [x] documentar diagnóstico, `dry-run` e hash da política;
- [x] registrar o impacto da filtragem sobre grupos, cobertura e indicadores
  geográficos.

**Critério de saída:** o leitor consegue reproduzir a geração dos grupos e
identificar exatamente qual política de natureza foi aplicada aos resultados.

## Frente 5 — Módulos analíticos

### Sobrepreço

- [x] corrigir o pseudocódigo para refletir a ausência atual de amostra mínima;
- [x] registrar o multiplicador interquartil fixo de 1,5;
- [x] documentar limites de referências, distância máxima e estrutura da
  resposta;
- [x] explicar quando a análise por LLM é acionada e como ocorre o fallback;
- [x] listar como limitações a falta de amostra mínima e de multiplicador
  configurável.

### Variabilidade semântica

- [x] documentar chaves de agrupamento e cálculo da distância média;
- [x] descrever limites de amostragem, paginação e ordenação;
- [x] documentar o endpoint de detalhamento;
- [x] explicar o cache compartilhado de variabilidade e seus fingerprints de invalidação.

### Projeção tridimensional e preenchimento automático

- [x] revisar parâmetros, limites e tratamento da projeção 3D;
- [x] documentar a estrutura das respostas;
- [x] completar a descrição do preenchimento automático e registrar que o
  ranking implementado é lexical, sem integração com LLM.

**Critério de saída:** fórmula, amostragem, parâmetros, limites e fallback de
cada módulo analítico correspondem à implementação atual.

## Frente 6 — Visualizações e indicadores geográficos

- [x] criar capítulo próprio para a arquitetura geográfica;
- [x] documentar origem, versão e preparação da malha municipal do IBGE;
- [x] explicar código IBGE canônico, aliases e tratamento de correspondências;
- [x] relacionar as fontes PostgreSQL, Parquet e GeoJSON;
- [x] catalogar métricas, numeradores, denominadores e escalas;
- [x] explicar o limite superior pelo percentil 98 e a saturação visual;
- [x] documentar os estados de disponibilidade e cobertura dos municípios;
- [x] descrever filtros, série anual, ranking e detalhamento municipal;
- [x] documentar `INDICADORES_MIN_EMPENHOS` e o valor padrão;
- [x] explicar cache em memória e invalidação por data de modificação;
- [x] documentar os cinco endpoints geográficos e a permissão exigida;
- [x] incluir diagrama do fluxo de dados geográficos;
- [x] manter alinhamento com `docs/ROADMAP_VISUALIZACOES_GEOGRAFICAS.md` sem
  duplicar nele a documentação de referência.

**Critério de saída:** as métricas exibidas no mapa podem ser rastreadas até as
fontes, fórmulas, filtros e registros detalhados que as produziram.

## Frente 7 — API, autenticação e autorização

### Catálogo da API

- [x] reconstruir o catálogo diretamente a partir das rotas FastAPI;
- [x] registrar método, caminho, finalidade, permissão, parâmetros, resposta e
  erros relevantes;
- [x] corrigir as rotas de login e identificação do usuário;
- [x] corrigir as rotas administrativas de usuários, papéis e permissões;
- [x] incluir endpoints auxiliares de fracionamento, variabilidade e geografia;
- [x] revisar exemplos de requisição para impedir divergência com os schemas.

### Autenticação e RBAC

- [x] documentar autenticação por sessão opaca, cookie e proteção CSRF;
- [x] documentar hashing das senhas;
- [x] relacionar papéis, permissões iniciais e operações administrativas;
- [x] corrigir o diagrama RBAC para utilizar apenas colunas existentes;
- [x] documentar as variáveis de sessão, cookie e limitação de login;
- [x] descrever como o frontend envia o cookie e mantém o CSRF em memória.

**Critério de saída:** todas as rotas públicas e protegidas estão catalogadas e
o modelo de autorização do texto corresponde às tabelas e dependências reais.

## Frente 8 — Configuração, implantação e operação

- [x] substituir variáveis inexistentes pela configuração realmente consumida;
- [x] criar tabela de variáveis com componente, padrão, obrigatoriedade,
  finalidade e impacto de segurança;
- [x] documentar a topologia de PostgreSQL, backend, frontend e Caddy;
- [x] descrever volumes, cache de modelos, montagem dos dados e health check;
- [x] documentar proxy de rotas e configuração da URL da API no build;
- [x] registrar que a configuração atual do Caddy serve HTTP;
- [x] revisar se opções declaradas no ambiente são efetivamente utilizadas
  pelos comandos dos contêineres;
- [x] incluir comandos operacionais para iniciar, verificar e atualizar os
  serviços, sem registrar segredos.

**Critério de saída:** a implantação descrita pode ser comparada diretamente
com os Dockerfiles, o Compose e o Caddyfile atuais.

## Frente 9 — Segurança e observabilidade

### Segurança

- [x] diferenciar controles implementados de recomendações de endurecimento;
- [x] registrar as diferenças de segurança dos cookies entre desenvolvimento e
  produção;
- [x] registrar a ausência atual de limitação de tentativas de login;
- [x] documentar a necessidade de TLS no ambiente exposto;
- [x] registrar a existência de uma credencial em código versionado sem
  reproduzir seu valor;
- [x] recomendar revogação, rotação, remoção do código e saneamento do histórico
  conforme o procedimento de segurança adotado pelo projeto.

### Observabilidade

- [x] documentar o log rotativo de acesso, caminho, campos, tamanho e retenção;
- [x] registrar que `X-User` não constitui identidade autenticada confiável;
- [x] classificar métricas, alertas, tracing e auditoria administrativa como
  evoluções planejadas;
- [x] separar metadados técnicos persistidos dos dados de observabilidade que
  ainda não são coletados.

**Critério de saída:** o documento não atribui ao sistema controles de segurança
ou monitoramento que ainda não estão implementados.

## Frente 10 — Testes, limitações e roadmap técnico

- [x] inventariar os testes automatizados existentes por módulo;
- [x] criar comparação entre cobertura atual e lacunas;
- [x] registrar a cobertura parcial de embeddings, filtro de natureza e
  geografia;
- [x] registrar a ausência ou insuficiência de testes para autenticação, busca,
  sobrepreço, variabilidade, fracionamentos, projeção 3D e frontend;
- [x] separar testes existentes de testes recomendados;
- [x] consolidar as limitações conhecidas identificadas nas outras frentes;
- [x] remover do roadmap técnico itens já implementados;
- [x] manter apenas evoluções futuras verificáveis e associadas a uma
  limitação ou objetivo explícito.

**Critério de saída:** a documentação apresenta evidência do que é testado e
não confunde metas de qualidade com cobertura existente.

## Frente 11 — Validação editorial e técnica

- [x] conferir endpoints contra todos os módulos de rotas;
- [x] conferir tabelas, colunas, constraints e índices contra os arquivos SQL;
- [x] conferir variáveis contra o código e os arquivos de implantação;
- [ ] conferir argumentos de linha de comando com a saída `--help` dos scripts;
  A tentativa no Python do host em 27/09/2026 foi impedida pela ausência das
  dependências `pandas` e `python-dotenv`; as definições dos parsers foram
  conferidas diretamente no código.
- [x] validar fórmulas e pseudocódigos contra a implementação;
- [x] procurar rotas, nomes, variáveis e conceitos obsoletos;
- [x] compilar o LaTeX sem erros;
- [x] verificar referências, sumário, figuras, tabelas e quebras de página;
- [x] revisar visualmente o PDF final;
- [x] registrar no documento a data e a revisão usada na validação.

**Critério de saída:** o arquivo LaTeX compila, o PDF é legível e uma revisão
cruzada não encontra afirmações factuais incompatíveis com o repositório.

## Prioridades de execução

### Prioridade 0 — corrigir informações incorretas

1. corrigir busca semântica, carregamento e configuração do modelo;
2. corrigir modelo de dados e relações;
3. corrigir algoritmo de sobrepreço;
4. corrigir catálogo de APIs e RBAC;
5. separar controles implementados de recomendações de segurança e
   observabilidade.

### Prioridade 1 — documentar funcionalidades centrais ausentes

1. documentar geração de embeddings e distâncias;
2. documentar geração dos grupos e filtro por natureza;
3. documentar visualizações geográficas;
4. completar variabilidade, projeção 3D e preenchimento automático;
5. documentar o ciclo de ingestão e atualização dos dados.

### Prioridade 2 — completar operação e governança

1. atualizar configuração e implantação;
2. inventariar testes e limitações;
3. revisar o roadmap técnico do próprio manual;
4. executar validação editorial e técnica;
5. compilar e revisar o PDF final.

## Organização sugerida dos commits

1. `docs: corrigir arquitetura, modelo de dados e APIs`;
2. `docs: documentar embeddings, fracionamento e geografia`;
3. `docs: atualizar segurança, operação, testes e roadmap`.

## Critérios gerais de aceite

O roadmap estará concluído quando:

- [x] toda afirmação sobre o comportamento atual possuir correspondência no
  código, SQL ou configuração;
- [x] limitações e recomendações estiverem explicitamente identificadas;
- [x] todas as funcionalidades principais tiverem fluxo, parâmetros, dados e
  endpoints documentados;
- [x] o catálogo de dados corresponder ao schema atual;
- [x] o catálogo da API corresponder às rotas atuais;
- [x] não houver segredos reproduzidos no documento;
- [x] o LaTeX compilar sem erros e o PDF passar por revisão visual;
- [x] a documentação indicar a revisão do repositório usada como referência.
