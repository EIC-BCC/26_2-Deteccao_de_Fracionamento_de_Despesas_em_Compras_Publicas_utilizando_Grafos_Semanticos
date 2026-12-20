# Implantação do NEMESIS do zero

Este é o procedimento operacional canônico para instalar o NEMESIS em uma
máquina nova com Docker Compose, criar o primeiro administrador, gerar os dados
analíticos e publicar a aplicação. Os demais documentos explicam detalhes dos
módulos; uma implantação completa deve poder ser concluída somente com este
guia e com os arquivos de entrada autorizados.

Os comandos partem da raiz do repositório. Substitua os identificadores em
maiúsculas pelos valores do ambiente e fixe uma tag ou um commit aprovado em
vez de implantar uma branch móvel.

## 1. Resultado esperado

A composição cria quatro serviços:

| Serviço | Função | Exposição |
|---|---|---|
| `db` | PostgreSQL com `pgvector`, `pg_trgm` e `pgcrypto` | somente na rede do Compose |
| `backend` | API FastAPI e comandos do pipeline | somente na rede do Compose |
| `usage-retention` | remoção periódica da telemetria acima da retenção | somente na rede do Compose |
| `frontend` | SPA e proxy Caddy | porta 8080 do host |

O acesso local ocorre em `http://localhost:8080/nemesis`. O schema `public`
mantém somente autenticação, autorização, sessões, auditoria administrativa e
controle do pipeline. Empenhos, embeddings e resultados analíticos ficam em
schemas versionados no formato `pipeline_<run_id>`.

Uma instalação sem geração ativa permite autenticação e administração, mas as
APIs analíticas permanecem indisponíveis até a conclusão da seção 8.

## 2. Requisitos

Instale no host:

- Git;
- Docker Engine;
- plugin Docker Compose v2;
- `curl` para as verificações básicas;
- espaço para a imagem de entrada, o banco, os artefatos de cada geração e os
  backups.

Confirme os comandos e a porta pública:

```bash
git --version
docker --version
docker compose version
ss -ltn | grep ':8080 ' || true
```

O dimensionamento depende do volume de empenhos. O cálculo de distâncias e dos
indicadores pode exigir muito mais CPU, memória, espaço e tempo que a execução
da API. Reserve espaço adicional para manter ao menos a geração ativa, sua
antecessora e um backup. A primeira geração com Hugging Face também precisa de
acesso ao repositório do modelo, salvo quando o cache já estiver preparado.
O arquivo `backend/config.yaml` fixa o nome e a revisão imutável do modelo.
Uma alteração em qualquer um desses valores exige uma nova geração completa.

## 3. Obter uma versão aprovada

```bash
sudo mkdir -p /opt/nemesis
sudo chown "$(id -u):$(id -g)" /opt/nemesis
git clone URL_DO_REPOSITORIO /opt/nemesis
cd /opt/nemesis
git fetch --tags
git checkout TAG_OU_COMMIT_APROVADO
git status --short
```

O último comando deve ficar sem saída. O pipeline registra a revisão e o estado
do repositório no manifesto e recusa determinadas retomadas quando eles mudam.

## 4. Configurar o ambiente

Crie o arquivo local, que é ignorado pelo Git:

```bash
cp deploy/env.example deploy/.env
chmod 600 deploy/.env
```

Edite `deploy/.env`. Para uma instalação local por HTTP, use como base:

```dotenv
POSTGRES_DB=empenhos
POSTGRES_USER=nemesis
POSTGRES_PASSWORD=<senha-forte-e-exclusiva>
POSTGRES_HOST=db
POSTGRES_PORT=5432

APP_ENV=development
NEMESIS_API_VERSION=1.0.0
CORS_ORIGINS=http://localhost:8080
CSRF_TRUSTED_ORIGINS=http://localhost:8080
AUTH_SESSION_COOKIE_NAME=nemesis_session
AUTH_SESSION_SECURE=0
AUTH_SESSION_SAMESITE=strict
AUTH_SESSION_EXPIRE_MINUTES=480
AUTH_LOGIN_WINDOW_SECONDS=900
AUTH_LOGIN_ACCOUNT_LIMIT=5
AUTH_LOGIN_ORIGIN_LIMIT=30
AUTH_LOGIN_LOCK_SECONDS=900
REACT_APP_API_BASE_URL=http://localhost:8080/nemesis
TRANSFORMERS_CACHE=/models

OPENAI_API_KEY=
OPENAI_FILTER_MODEL=gpt-4o-mini
PORTAL_TRANSPARENCIA_API_KEY=
SOBREPRECO_MIN_AMOSTRA=20
SOBREPRECO_MIN_VALORES_DISTINTOS=4
SOBREPRECO_IQR_MULTIPLIER=1.5
```

Para homologação ou produção por HTTPS, altere pelo menos:

```dotenv
APP_ENV=production
CORS_ORIGINS=https://nemesis.exemplo.gov.br
CSRF_TRUSTED_ORIGINS=https://nemesis.exemplo.gov.br
AUTH_SESSION_COOKIE_NAME=__Host-nemesis_session
AUTH_SESSION_SECURE=1
REACT_APP_API_BASE_URL=https://nemesis.exemplo.gov.br/nemesis
```

`OPENAI_API_KEY` e `PORTAL_TRANSPARENCIA_API_KEY` são opcionais. A primeira
habilita filtros e reranqueamentos por LLM; a segunda é usada somente pelo
importador avulso. O comando atual do contêiner inicia um único processo do
Uvicorn.

Valide a interpolação sem imprimir nem arquivar o resultado em locais públicos,
pois ele contém os valores resolvidos:

```bash
docker compose --env-file deploy/.env \
  -f deploy/docker-compose.yml config --quiet
```

Mudanças em `REACT_APP_API_BASE_URL` exigem reconstruir o `frontend`, pois o
valor é incorporado durante o build.

O Compose define `ROOT_PATH=/nemesis` diretamente para o backend. Esse prefixo
faz o Swagger UI e o ReDoc gerarem links compatíveis com a publicação pelo
Caddy. `NEMESIS_API_VERSION` identifica o contrato exposto e deve acompanhar
mudanças versionadas da API.

## 5. Preparar os dados de entrada

O Parquet principal não é versionado. Copie-o para:

```text
backend/data/tce_large.parquet
```

O carregador exige ao menos as colunas `idempenho`, `ente`, `ano`, `idunid`,
`nrempenho`, `elemdespesatce` e `unidade`. O arquivo
`backend/data/data_dictionary_empenhos.json` descreve os dados distribuídos
com o projeto, e `backend/load_empenhos.py` contém o contrato integral aceito
pelo carregador.

Estes artefatos acompanham o repositório, mas devem ser conferidos para a fonte
que será processada:

- `backend/data/reduced_embeds.npy`: matriz `(N, 3)` usada pela visualização;
- `backend/data/geografia/municipios_rj_2025.geojson`: malha municipal;
- `backend/data/geografia/aliases_entes_rj.json`: correspondências territoriais;
- `backend/auditoria/politica_natureza_sigfis_2026.json`: política opcional de
  natureza da despesa.

As projeções reduzidas precisam corresponder ao conjunto de empenhos. O pipeline
interrompe a geração quando o arquivo não cobre os identificadores necessários.
Confira a existência e as permissões sem exibir o conteúdo:

```bash
test -r backend/data/tce_large.parquet
test -r backend/data/reduced_embeds.npy
test -r backend/data/geografia/municipios_rj_2025.geojson
test -r backend/data/geografia/aliases_entes_rj.json
test -w backend/data
```

O diretório `backend/data` é montado no contêiner como `/app/data`. Os caminhos
dos comandos executados pelo Compose devem, portanto, começar por `/app/data`.

## 6. Construir e iniciar os serviços

```bash
docker compose --env-file deploy/.env \
  -f deploy/docker-compose.yml up --build -d

docker compose --env-file deploy/.env \
  -f deploy/docker-compose.yml ps

curl --fail --silent --show-error http://localhost:8080/health
```

Depois da inicialização, confira a documentação e o contrato sem depender de
uma geração analítica ativa:

```bash
curl --fail --silent --show-error \
  http://localhost:8080/nemesis/api/openapi.json > /dev/null
```

O Swagger UI fica em `http://localhost:8080/nemesis/api/docs` e o ReDoc em
`http://localhost:8080/nemesis/api/redoc`. O fluxo de autenticação interativa e
a exportação versionada são descritos em [`docs/API.md`](API.md).

Na primeira criação do volume `db_data`, o PostgreSQL executa automaticamente:

1. `sql/01_init_extensions.sql`;
2. `sql/02_init_pg_trgm.sql`;
3. `sql/auth_schema.sql`;
4. `sql/auth_security.sql`;
5. `sql/usage_analytics.sql`;
6. `sql/pipeline_runs.sql`;
7. `sql/variabilidade_cache.sql`.

Os scripts de `/docker-entrypoint-initdb.d` não são repetidos em um volume já
existente. Não use `docker compose down -v` em uma instalação que deva preservar
dados.

Confirme as extensões e tabelas de controle:

```bash
docker compose --env-file deploy/.env \
  -f deploy/docker-compose.yml exec -T db sh -lc \
  'psql -U "$POSTGRES_USER" -d "$POSTGRES_DB" -v ON_ERROR_STOP=1 -c \
  "SELECT extname FROM pg_extension WHERE extname IN ('\''vector'\'', '\''pg_trgm'\'', '\''pgcrypto'\'') ORDER BY extname; \
   SELECT to_regclass('\''public.users'\'') AS users, \
          to_regclass('\''public.pipeline_runs'\'') AS pipeline_runs, \
          to_regclass('\''nemesis_cache.variabilidade_semantica'\'') AS variabilidade_cache;"'
```

Se algum serviço não estiver saudável, examine os logs antes de continuar:

```bash
docker compose --env-file deploy/.env \
  -f deploy/docker-compose.yml logs --tail=200 db backend frontend
```

## 7. Criar o primeiro administrador

O bootstrap aceita somente um banco sem usuários. Ele solicita a senha sem
colocá-la na linha de comando, exige ao menos 12 caracteres, grava apenas o hash
`pbkdf2_sha256`, atribui o papel `admin` e registra o evento administrativo.

```bash
docker compose --env-file deploy/.env \
  -f deploy/docker-compose.yml run --rm backend \
  python bootstrap_admin.py --username USUARIO_ADMIN
```

Depois do primeiro usuário, o comando se recusa a executar novamente. Crie e
altere os demais usuários pelas rotas administrativas ou pela interface usando
uma conta com `admin.manage`.

## 8. Criar a primeira geração analítica

Escolha explicitamente os exercícios da fonte. Primeiro valide os caminhos e o
plano sem alterar o banco:

```bash
docker compose --env-file deploy/.env \
  -f deploy/docker-compose.yml run --rm backend \
  python -m pipeline plan \
  --input /app/data/tce_large.parquet \
  --anos 2018 2019 2020 2021
```

Acrescente `--filtrar-natureza` somente quando a política SIGFIS tiver sido
aprovada para essa geração. O hash da política e a decisão ficam no manifesto.

Na primeira implantação institucional, processe e valide antes de publicar:

```bash
docker compose --env-file deploy/.env \
  -f deploy/docker-compose.yml run --rm backend \
  python -m pipeline run \
  --input /app/data/tce_large.parquet \
  --anos 2018 2019 2020 2021 \
  --no-activate
```

O processamento pode ser demorado. O resultado final informa o `run_id`; anote
esse identificador. Se houver interrupção, retome os checkpoints confirmados:

```bash
docker compose --env-file deploy/.env \
  -f deploy/docker-compose.yml run --rm backend \
  python -m pipeline resume RUN_ID --no-activate
```

Consulte o estado e revise o relatório preservado no host:

```bash
docker compose --env-file deploy/.env \
  -f deploy/docker-compose.yml run --rm backend \
  python -m pipeline status RUN_ID

less backend/data/pipeline/runs/RUN_ID/validation_report.json
```

O estado deve ser `validated`. Publique a geração aprovada:

```bash
docker compose --env-file deploy/.env \
  -f deploy/docker-compose.yml run --rm backend \
  python -m pipeline activate RUN_ID
```

Confirme o ponteiro ativo:

```bash
docker compose --env-file deploy/.env \
  -f deploy/docker-compose.yml exec -T db sh -lc \
  'psql -U "$POSTGRES_USER" -d "$POSTGRES_DB" -c \
  "SELECT a.run_id, r.status, r.staging_schema, a.activated_at \
     FROM public.pipeline_active_generation a \
     JOIN public.pipeline_runs r ON r.run_id = a.run_id \
    WHERE a.singleton = true;"'
```

O comando `pipeline run` sem `--no-activate` valida e ativa automaticamente.
Use essa forma apenas quando a política operacional permitir publicação sem
revisão intermediária. Opções avançadas e execução etapa a etapa estão em
[PIPELINE_TRANSACIONAL.md](PIPELINE_TRANSACIONAL.md).

## 9. Testes de aceite

Execute as verificações básicas:

```bash
docker compose --env-file deploy/.env \
  -f deploy/docker-compose.yml ps

curl --fail --silent --show-error http://localhost:8080/health

curl --silent --output /dev/null --write-out '%{http_code}\n' \
  http://localhost:8080/nemesis/auth/me
```

A última chamada deve retornar `401`, confirmando que a rota existe e exige
autenticação. Em seguida:

1. abra `http://localhost:8080/nemesis` ou o endereço HTTPS definitivo;
2. entre com o administrador criado na seção 7;
3. confirme que a interface apresenta as permissões administrativas;
4. abra uma consulta semântica e verifique que ela não retorna erro de geração
   ausente;
5. abra ao menos um painel analítico referente a um ano processado;
6. reinicie os serviços e confirme que sessão, banco e geração permanecem:

```bash
docker compose --env-file deploy/.env \
  -f deploy/docker-compose.yml restart
```

Como aceite adicional do pipeline em homologação:

```bash
docker compose --env-file deploy/.env \
  -f deploy/docker-compose.yml run --rm \
  -e NEMESIS_TEST_POSTGRES=1 backend \
  python -m unittest tests.test_pipeline_acceptance_postgres -v
```

Os testes integrados criam e removem suas próprias execuções temporárias.

## 10. Publicar por HTTPS

O Caddy versionado escuta HTTP na porta interna 80, publicada como 8080 no
host. Em produção, termine TLS em um proxy institucional e encaminhe
`/nemesis` para o Caddy. Exemplo mínimo de Nginx:

```nginx
location = /nemesis {
    return 301 /nemesis/;
}

location = /health {
    proxy_pass http://127.0.0.1:8080/health;
    proxy_set_header Host $host;
    proxy_set_header X-Forwarded-Proto https;
    proxy_set_header X-Real-IP $remote_addr;
}

location /nemesis/ {
    proxy_pass http://127.0.0.1:8080;
    proxy_set_header Host $host;
    proxy_set_header X-Forwarded-Proto https;
    proxy_set_header X-Real-IP $remote_addr;
    proxy_set_header X-Forwarded-For $proxy_add_x_forwarded_for;
}
```

O certificado, DNS e HSTS devem seguir a política institucional. Restrinja a
porta 8080 à interface local ou por firewall quando o proxy externo estiver na
mesma máquina. Antes de impor a Content Security Policy, valide os fluxos com
Plotly, Three.js e mapas; o arquivo atual publica a política em modo
`Report-Only`.

Depois de alterar a URL pública ou os controles de cookie em `deploy/.env`,
reconstrua os serviços:

```bash
docker compose --env-file deploy/.env \
  -f deploy/docker-compose.yml up --build -d
```

## 11. Inicialização após reinício do host

O Compose atual não declara uma política de reinício. Em hosts com systemd,
crie `/etc/systemd/system/nemesis-compose.service` e ajuste apenas o caminho se
o repositório não estiver em `/opt/nemesis`:

```ini
[Unit]
Description=NEMESIS via Docker Compose
Requires=docker.service
After=docker.service network-online.target
Wants=network-online.target

[Service]
Type=oneshot
RemainAfterExit=yes
WorkingDirectory=/opt/nemesis
ExecStart=/usr/bin/docker compose --env-file deploy/.env -f deploy/docker-compose.yml up -d
ExecStop=/usr/bin/docker compose --env-file deploy/.env -f deploy/docker-compose.yml stop
TimeoutStartSec=0

[Install]
WantedBy=multi-user.target
```

Ative e verifique:

```bash
sudo systemctl daemon-reload
sudo systemctl enable --now nemesis-compose
sudo systemctl status nemesis-compose
```

Use o caminho retornado por `command -v docker` no `ExecStart` e no `ExecStop`
quando ele não for `/usr/bin/docker`.

## 12. Backup e restauração

Um backup recuperável inclui o PostgreSQL e os artefatos versionados sob
`backend/data/pipeline/runs`. Preserve também os arquivos de entrada e a versão
do código usada na geração. O cache de modelos pode ser reconstruído.

Crie o backup em uma área com acesso restrito:

```bash
mkdir -p backups
chmod 700 backups

docker compose --env-file deploy/.env \
  -f deploy/docker-compose.yml exec -T db sh -lc \
  'pg_dump -U "$POSTGRES_USER" -d "$POSTGRES_DB" -Fc' \
  > backups/nemesis_$(date +%Y%m%d_%H%M%S).dump

tar -czf backups/nemesis_pipeline_$(date +%Y%m%d_%H%M%S).tar.gz \
  -C backend/data pipeline/runs
```

Teste periodicamente a restauração em outra instância. Para restaurar, pare os
consumidores, use um banco de destino vazio ou descartável, restaure o dump e
depois recoloque exatamente a árvore de artefatos correspondente. O comando
abaixo substitui objetos existentes e deve ser executado somente no destino
escolhido para recuperação:

```bash
docker compose --env-file deploy/.env \
  -f deploy/docker-compose.yml stop backend frontend

docker compose --env-file deploy/.env \
  -f deploy/docker-compose.yml exec -T db sh -lc \
  'pg_restore -U "$POSTGRES_USER" -d "$POSTGRES_DB" \
   --clean --if-exists --no-owner' \
  < backups/BACKUP.dump

tar -xzf backups/ARTEFATOS.tar.gz -C backend/data

docker compose --env-file deploy/.env \
  -f deploy/docker-compose.yml up -d backend frontend
```

Depois da restauração, repita as verificações das seções 8 e 9. Um dump sem a
árvore `pipeline/runs` pode deixar registros de artefatos sem os Parquets que a
API espera encontrar.

## 13. Atualizar uma instalação

1. registre a versão ativa e faça backup;
2. obtenha a nova tag ou commit;
3. revise mudanças em `deploy/env.example`, SQL e requisitos;
4. valide o Compose;
5. aplique as migrações idempotentes atuais;
6. reconstrua os serviços;
7. execute novamente os testes de aceite.

```bash
cd /opt/nemesis
git fetch --tags
git checkout NOVA_TAG_OU_COMMIT

docker compose --env-file deploy/.env \
  -f deploy/docker-compose.yml config --quiet

for migration in \
  sql/01_init_extensions.sql \
  sql/02_init_pg_trgm.sql \
  sql/auth_schema.sql \
  sql/auth_security.sql \
  sql/usage_analytics.sql \
  sql/pipeline_runs.sql \
  sql/variabilidade_cache.sql
do
  docker compose --env-file deploy/.env \
    -f deploy/docker-compose.yml exec -T db sh -lc \
    'psql -U "$POSTGRES_USER" -d "$POSTGRES_DB" -v ON_ERROR_STOP=1' \
    < "$migration"
done

# A retenção apenas informa o plano sem --execute.
docker compose --env-file deploy/.env \
  -f deploy/docker-compose.yml exec -T backend \
  python cleanup_usage_events.py --days 180

docker compose --env-file deploy/.env \
  -f deploy/docker-compose.yml exec -T backend \
  python cleanup_usage_events.py --days 180 --execute

# O serviço dedicado executa a limpeza automaticamente no início e depois no
# intervalo definido por USAGE_RETENTION_INTERVAL_SECONDS (padrão: 24 horas).
docker compose --env-file deploy/.env \
  -f deploy/docker-compose.yml logs usage-retention

# Benchmark controlado: cria eventos anônimos sintéticos, mede a persistência,
# valida o p95 e remove todos os registros criados antes de encerrar.
docker compose --env-file deploy/.env \
  -f deploy/docker-compose.yml exec -T backend \
  python benchmark_usage_tracking.py --iterations 100 --max-p95-ms 250

docker compose --env-file deploy/.env \
  -f deploy/docker-compose.yml up --build -d
```

Uma mudança no modelo, na entrada, nas projeções ou nos parâmetros analíticos
exige nova geração pelo pipeline. Atualizar os contêineres não regenera dados.

Instalações anteriores que ainda possuam tabelas analíticas em `public` devem
primeiro validar e ativar uma geração versionada. Depois, execute uma única vez:

```bash
docker compose --env-file deploy/.env \
  -f deploy/docker-compose.yml exec -T db sh -lc \
  'psql -U "$POSTGRES_USER" -d "$POSTGRES_DB" -v ON_ERROR_STOP=1' \
  < sql/drop_public_analytical_objects.sql
```

O script recusa a remoção quando não encontra uma geração ativa válida e
preserva as tabelas administrativas e de controle.

## 14. Rollback e retenção de gerações

Restaure a antecessora direta da geração ativa:

```bash
docker compose --env-file deploy/.env \
  -f deploy/docker-compose.yml run --rm backend \
  python -m pipeline rollback
```

Ou escolha uma geração preservada:

```bash
docker compose --env-file deploy/.env \
  -f deploy/docker-compose.yml run --rm backend \
  python -m pipeline rollback RUN_ID
```

Visualize o plano de limpeza e só depois execute-o:

```bash
docker compose --env-file deploy/.env \
  -f deploy/docker-compose.yml run --rm backend \
  python -m pipeline cleanup --keep 2 --cache-max-age-days 90

docker compose --env-file deploy/.env \
  -f deploy/docker-compose.yml run --rm backend \
  python -m pipeline cleanup --keep 2 --cache-max-age-days 90 --execute
```

A geração ativa e sua antecessora direta são sempre preservadas. O rollback de
geração não reverte código, migrações nem configuração. A limpeza também trata
entradas do cache compartilhado cujo último uso exceda o prazo informado; sem
`--execute`, apenas apresenta a contagem.

## 15. Diagnóstico

### Serviço não inicia

```bash
docker compose --env-file deploy/.env \
  -f deploy/docker-compose.yml ps
docker compose --env-file deploy/.env \
  -f deploy/docker-compose.yml logs --tail=200 db backend frontend
```

Em produção, confira especialmente `AUTH_SESSION_SECURE`, o prefixo `__Host-`,
e as origens CSRF.

### Frontend chama endereço incorreto

Confirme `REACT_APP_API_BASE_URL` e reconstrua o `frontend`. Alterar somente o
arquivo `.env` não modifica um bundle já compilado.

### API retorna 401 ou 403

- `401`: sessão ausente, inválida ou expirada;
- `403`: usuário inativo, permissão insuficiente, origem não autorizada ou
  token CSRF inválido.

Confira se a origem do navegador aparece exatamente em `CORS_ORIGINS` e
`CSRF_TRUSTED_ORIGINS`, sem caminho adicional.

### API analítica retorna 503

Verifique se existe uma geração ativa e se o backend consegue acessar seus
artefatos:

```bash
docker compose --env-file deploy/.env \
  -f deploy/docker-compose.yml run --rm backend \
  python -m pipeline status RUN_ID

ls -la backend/data/pipeline/runs/RUN_ID
```

### Pipeline foi interrompido

Não apague o schema nem o diretório da execução. Use `pipeline resume` com o
mesmo código, entrada, projeções e política registrados no manifesto.

### Banco não recebeu os scripts de inicialização

Os scripts automáticos só executam quando o diretório de dados do PostgreSQL
está vazio. Em uma instalação existente, aplique as migrações da seção 13. Não
remova o volume como mecanismo de migração.

## 16. Checklist final

- [ ] código fixado em tag ou commit aprovado;
- [ ] `deploy/.env` protegido e validado;
- [ ] segredos exclusivos e fora do Git;
- [ ] Parquet e projeções correspondentes disponíveis;
- [ ] serviços `db`, `backend`, `usage-retention` e `frontend` ativos;
- [ ] extensões e tabelas de controle criadas;
- [ ] primeiro administrador criado;
- [ ] geração com estado `validated` e depois `active`;
- [ ] login e consulta analítica verificados;
- [ ] HTTPS, CORS, CSRF e cookie configurados para o endereço definitivo;
- [ ] inicialização após reboot configurada;
- [ ] backup do banco e dos artefatos produzido e testado;
- [ ] procedimento de rollback conhecido pela equipe responsável.

Para detalhes internos das etapas e parâmetros do processamento, consulte
[PIPELINE_TRANSACIONAL.md](PIPELINE_TRANSACIONAL.md). Para arquitetura,
contratos e decisões de projeto, consulte
[NEMESIS_Documentacao_Tecnica.tex](manuais/NEMESIS_Documentacao_Tecnica.tex).
