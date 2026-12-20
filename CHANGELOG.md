# Changelog

Este arquivo registra mudanças relevantes no NEMESIS a partir de setembro de
2026. Alterações anteriores não foram catalogadas retroativamente.

## [Não publicado]

### Alterado

- o idioma inicial da interface passou a ser português, preservando a
  preferência já salva pelo usuário;
- os painéis territoriais identificam a base distribuída como recorte
  histórico para validação e reservam alertas de defasagem às fontes de
  atualização contínua.

### Adicionado

- painel administrativo de uso, com acessos, usuários ativos, funcionalidades,
  tempos, erros e eventos recentes, protegido por `admin.usage.read`;
- telemetria funcional minimizada e migração idempotente, sem persistência de
  credenciais, cookies, tokens, corpos, textos pesquisados ou resultados;
- registro anônimo de falhas de login, paginação administrativa, retenção
  automática em serviço dedicado e benchmark de latência da persistência;
- guia canônico de implantação do zero, incluindo configuração, dados,
  primeira geração, HTTPS, aceite, backup, atualização e rollback;
- comando interativo e transacional para criar exclusivamente o primeiro
  administrador, com registro na auditoria;
- snapshots persistidos com a data de referência e a política de atualidade
  dos indicadores geográficos;
- consolidados territoriais, APIs e painéis para variabilidade semântica e
  sobrepreço;
- benchmark anual e somente leitura do processamento territorial de
  sobrepreço;
- sessões opacas persistidas no PostgreSQL e enviadas em cookie `HttpOnly`;
- proteção CSRF vinculada à sessão e validação de origem nas operações que
  alteram estado;
- limitação compartilhada das tentativas de login por conta e por origem;
- trilha de auditoria das alterações administrativas;
- cabeçalho de segurança de conteúdo inicialmente em modo `Report-Only`;
- verificação automatizada de credenciais literais e integração opcional com
  `pre-commit`;
- cache compartilhado da variabilidade semântica, endereçado por fingerprints
  dos dados, embeddings, modelo e versão do algoritmo.
- metadados versionados dos embeddings com revisão imutável, hash de modelos
  locais, normalização, versão do contrato e data de conclusão da geração.
- documentação OpenAPI com Swagger UI, ReDoc, tags funcionais, exemplos,
  autenticação por cookie e CSRF, respostas transversais e contrato JSON
  versionado e verificável no CI.

### Alterado

- READMEs, documentação do pipeline e instruções de backup passaram a apontar
  para o guia canônico, removendo procedimentos de implantação concorrentes;
- o exemplo de ambiente passou a usar endereços locais neutros;
- o frontend deixou de armazenar a credencial de sessão em `localStorage`;
- configurações inseguras de sessão passam a ser rejeitadas fora do ambiente
  de desenvolvimento;
- o importador do Portal da Transparência passou a obter sua credencial
  exclusivamente de `PORTAL_TRANSPARENCIA_API_KEY`;
- a limpeza do pipeline passou a aplicar retenção configurável às entradas não
  utilizadas do cache compartilhado;
- gerações analíticas ativas passaram a rejeitar mutações nas tabelas
  versionadas por triggers do PostgreSQL;
- a projeção 3D passou a usar resposta paginada, escala global calculada no
  PostgreSQL e limite de pontos renderizados no frontend.
- a geração e as consultas semânticas passaram a compartilhar uma política
  explícita de normalização; ativação, retomada e cache consideram a identidade
  completa do modelo.

### Removido

- suporte transitório à autenticação Bearer JWT, incluindo emissão, validação,
  variáveis de ambiente e dependência `python-jose`;

### Corrigido

- a suíte do frontend passou a usar uma versão do React Router compatível com
  o Jest do Create React App e substituiu o teste inicial por verificações do
  roteamento atual;
- a persistência analítica passou a existir somente nos esquemas versionados
  do pipeline; o schema `public` ficou restrito à segurança e ao plano de
  controle;
- as APIs analíticas passaram a exigir uma geração ativa, sem fallback para
  tabelas, Parquets ou CSVs anteriores;
- a busca semântica passou a aplicar filtros estruturados antes do limite de
  vizinhos vetoriais;
- a sinalização de sobrepreço passou a exigir amostra, diversidade e dispersão
  suficientes;
- o preenchimento automático passou a validar os tipos aceitos e consultar
  catálogos indexados por trigramas, sem transferir todos os credores ao
  backend;
- alterações em membros, históricos, valores, datas, embeddings, identidade do
  modelo ou algoritmo passaram a invalidar precisamente o cache de
  variabilidade, permitindo reutilização segura entre gerações idênticas;
- recortes sem projeção 3D passaram a retornar uma página vazia válida, sem
  tentar empilhar um conjunto vazio ou produzir erro interno.

### Segurança

- a credencial anteriormente presente no importador foi revogada ou
  rotacionada;
- branches compartilhadas e referências locais foram reescritas para remover
  a credencial do histórico alcançável;
- clones baseados no histórico anterior devem ser descartados para impedir a
  reintrodução dos objetos removidos.

Os detalhes e as evidências operacionais estão em
[`docs/seguranca/REMEDIACAO_CREDENCIAL_PORTAL.md`](docs/seguranca/REMEDIACAO_CREDENCIAL_PORTAL.md).
