# <img src="frontend/react/src/assets/logo.png" alt="NEmesis" width="32" /> NEmesis — Notas de EMPenho com Estratégia Semântica e Inteligência de Sistemas

Plataforma de auditoria pública que combina busca semântica, filtros estruturados e módulos analíticos (sobrepreço, fracionamento, variabilidade semântica) para apoiar a investigação de despesas públicas. Projeto em parceria entre **TCE-RJ** e **CEFET/RJ**.

![Python](https://img.shields.io/badge/python-3.11+-blue.svg)
![FastAPI](https://img.shields.io/badge/FastAPI-0.100+-green.svg)
![React](https://img.shields.io/badge/React-19+-61DAFB.svg)
![PostgreSQL](https://img.shields.io/badge/PostgreSQL-15+-336791.svg)
![pgvector](https://img.shields.io/badge/pgvector-enabled-5A4FCF.svg)

## 📋 Table of Contents

- [Features](#-features)
- [Architecture](#-architecture)
- [Installation](#-installation)
- [Configuration](#-configuration)
- [Usage](#-usage)
- [API Reference](#-api-reference)
- [Audit Workflows](#-audit-workflows)
- [Modules](#-modules)
- [Examples](#-examples)
- [Project Structure](#-project-structure)
- [Security & Permissions](#-security--permissions)
- [Deployment](#-deployment)
- [Troubleshooting](#-troubleshooting)
- [Contributing](#-contributing)
- [License](#-license)

---

## ✨ Features

### Core Capabilities
- **Busca semântica de empenhos** com embeddings e PostgreSQL + pgvector
- **Filtros estruturados** por município, jurisdicionado, elemento de despesa e credor
- **Módulos analíticos**: sobrepreço, fracionamento e variabilidade semântica
- **Painel geográfico** de indícios de fracionamento, cobertura e evolução municipal
- **Consistência Semântica** para identificar desvios no histórico e descrições
- **Rerank opcional com LLM** para priorização dos resultados
- **Autenticação e autorização** por papéis e permissões

### Production Features
- API REST com **FastAPI**
- CORS configurável por ambiente
- Logs com rotação de arquivo
- Dockerfiles para frontend e backend
- Reverse proxy com **Caddy** servindo `/nemesis`

---

## 🏗️ Architecture

### System Overview

```
┌─────────────┐
│   Browser   │
└──────┬──────┘
       │ HTTP
       │
┌──────▼─────────────────────────────────────┐
│              Caddy (proxy)                  │
│  /nemesis → frontend (estático)            │
│  /nemesis/api → backend (FastAPI)          │
└───────────────┬────────────────────────────┘
                │
┌───────────────▼────────────────────────────┐
│              FastAPI Backend                │
│  • consulta_vs • sobrepreco • fracionamentos│
│  • variabilidade_semantica • auth/admin     │
└───────────────┬────────────────────────────┘
                │
┌───────────────▼────────────────────────────┐
│        PostgreSQL + pgvector                │
│  • embeddings • empenhos • análises         │
└────────────────────────────────────────────┘
```

### Retrieval & Ranking (Consulta de Empenhos)

```
Consulta do Auditor
       │
       ▼
Filtros estruturados + histórico
       │
       ▼
Busca semântica (pgvector)
       │
       ▼
Rerank (opcional, LLM)
       │
       ▼
Resultados ordenados
```

---

## 🚀 Installation

### Prerequisites
- **Python 3.11+**
- **Node.js 20+**
- **PostgreSQL 15+** com extensões **pgvector**, **pg_trgm** e **pgcrypto**
- **Docker** (opcional, recomendado para stack completa)

### Step 1: Clone the Repository

```bash
git clone <url-do-repo>
cd nemesis
```

### Step 2: Backend (local)

```bash
conda create -n nemesis python=3.11.13
conda activate nemesis
pip install -r backend/requirements.txt

cd backend
python -m uvicorn main:app --reload
```

### Step 3: Frontend (local)

```bash
cd frontend/react
npm install
npm start
```

Acesse: `http://localhost:3000` (modo dev)  
Deploy padrão: `http://localhost:8080/nemesis`

---

## ⚙️ Configuration

Copie `deploy/env.example` para `deploy/.env`. A relação atual das variáveis,
os valores locais, as exigências de produção e a configuração do modelo e dos
dados ficam centralizados no [guia de implantação](docs/DEPLOY.md#4-configurar-o-ambiente).

---

## 📖 Usage

### Importar empenhos do Portal da Transparência

O importador exige a chave somente no ambiente e nunca a grava no CSV:

```bash
export PORTAL_TRANSPARENCIA_API_KEY='<credencial>'
python backend/get_empenhos_from_api.py 16/08/2025 \
  --limite 100 --output-dir backend/data/importacoes
```

A variável deve ser fornecida pelo ambiente ou pelo mecanismo institucional de
segredos. Consulte o [`CHANGELOG.md`](CHANGELOG.md) para o histórico de
alterações relevantes.

### Starting the stack with Docker

```bash
cp deploy/env.example deploy/.env
docker compose --env-file deploy/.env \
  -f deploy/docker-compose.yml up -d --build
```

- Frontend: `http://localhost:8080/nemesis`
- API: `http://localhost:8080/nemesis/api`

Esse comando sobe a infraestrutura, mas uma instalação nova ainda precisa do
primeiro administrador e de uma geração analítica ativa. Siga o
[guia completo de implantação](docs/DEPLOY.md).

---

## 🔌 API Reference

A referência interativa está disponível no Swagger UI em
`http://localhost:8000/api/docs` no backend local ou em
`http://localhost:8080/nemesis/api/docs` pelo Docker Compose. O ReDoc e o
contrato versionado estão descritos em [docs/API.md](docs/API.md).

### Auth
- `POST /auth/login` — cria uma sessão em cookie `HttpOnly`
- `GET /auth/me` — usuário e permissões da sessão atual
- `GET /auth/csrf` — rotaciona o token CSRF mantido em memória pelo frontend
- `POST /auth/logout` — revoga a sessão e remove o cookie

### Consulta e análise
- `POST /api/consulta_vs` — consulta semântica de empenhos
- `POST /api/auto-filling` — preenchimento automático indexado de filtros; aceita apenas os tipos 1, 2 e 3
- `POST /api/fracionamentos` — análise de fracionamento
- `GET /api/sobrepreco` — análise de sobrepreço
- `GET /api/variabilidade-semantica` — análise de variabilidade
- `GET /api/variabilidade-semantica/empenhos` — detalhes por empenho
- `GET /api/empenhos/{idempenho}` — detalhe do empenho
- `GET /api/indicadores-geograficos` — indicadores de fracionamento por município
- `GET /api/indicadores-geograficos/malha` — malha municipal simplificada

### Administração
- `GET /admin/users` / `POST /admin/users` / `PUT /admin/users/{user_id}`
- `GET /admin/audit-events` — trilha paginada de alterações administrativas
- `GET /admin/roles`
- `GET /admin/permissions`

---

## 🔍 Audit Workflows

### 1) Consulta de Empenhos
- Combine **filtros estruturados** + **histórico**
- Rerank opcional com LLM
- Resultados ordenados por similaridade

### 2) Sobrepreço
- Filtra um conjunto de empenhos similares
- Compara com estatísticas do grupo de referência
- Aplica filtro inteligente (LLM) quando habilitado

### 3) Fracionamento
- Agrega ocorrências por município/jurisdicionado/ano
- Destaca suspeitas por padrões de repetição

### 4) Consistência Semântica
- Compara variações semânticas entre descrições e padrões esperados
- Ajuda a identificar desvios na linguagem do histórico

---

## 🧰 Modules

- **Consulta Semântica** (`/query`)
- **Sobrepreço** (`/sobrepreco`)
- **Fracionamento** (`/fracionamento`)
- **Consistência Semântica** (`/variabilidade-semantica`)
- **Admin** (`/admin`)

---

## 💡 Examples

### Consulta básica

```bash
curl -X POST "http://localhost:8000/api/consulta_vs" \
  -H "Content-Type: application/json" \
  -d '{
    "ente": "NITEROI",
    "unidade": "PGM",
    "elementoDespesa": "",
    "credor": "",
    "historico": "água mineral"
  }'
```

### Sobrepreço

```bash
curl "http://localhost:8000/api/sobrepreco?ano=2019&descricao=água%20mineral"
```

---

## 📁 Project Structure

```
nemesis/
├── backend/                 # FastAPI + rotas de análise
├── frontend/react/          # UI em React + Tailwind
├── deploy/                  # Dockerfiles + Caddyfile
├── docs/                    # Documentação complementar
├── sql/                     # Bootstrap, controle e migrações SQL
└── README.md                # Este arquivo
```

---

## 🔒 Security & Permissions

- **Sessão opaca** persistida somente por hash e enviada em cookie `HttpOnly`
- **CSRF vinculado à sessão** para requisições autenticadas pelo cookie
- **Permissões por módulo** (consulta, sobrepreço, fracionamento, admin)
- **CORS configurável** via `CORS_ORIGINS`

Antes de habilitar as sessões em uma base existente, aplique a migração:

```bash
psql "$DATABASE_URL" -f sql/auth_security.sql
```

Em homologação e produção, o cookie deve usar o prefixo `__Host-`, HTTPS deve
estar ativo e `AUTH_SESSION_SECURE=1`. A aplicação recusa a inicialização
quando essa configuração é insegura.

O Caddy publica inicialmente a política de conteúdo por
`Content-Security-Policy-Report-Only`. Depois de validar no navegador os fluxos
com Plotly, Three.js e os mapas, substitua o cabeçalho por
`Content-Security-Policy` e habilite HSTS somente no endereço HTTPS definitivo.

---

## 🚀 Deployment

O procedimento canônico está em
[docs/DEPLOY.md](docs/DEPLOY.md). Ele cobre requisitos, variáveis, artefatos de
entrada, inicialização do banco, primeiro administrador, primeira geração,
testes de aceite, HTTPS, systemd, backup, atualização, rollback e diagnóstico.

---

## Documentação de processamento

- [Implantação completa](docs/DEPLOY.md): instalar e operar uma instância do zero.
- [Diagnóstico de tokens dos históricos](docs/ANALISE_TOKENS_HISTORICOS.md): medir a porcentagem de históricos que excedem limites de tokens com o tokenizer escolhido.
- [Pipeline transacional](docs/PIPELINE_TRANSACIONAL.md): gerar, validar e ativar os dados analíticos.
- [Índice da documentação](docs/README.md): demais etapas de preparação e análise.

---

## 🐛 Troubleshooting

**1. Erro de conexão com o banco**
- Confirme `POSTGRES_HOST/PORT` e se o `pgvector` está habilitado.

**2. Frontend não encontra API**
- Verifique `REACT_APP_API_BASE_URL` e o proxy do Caddy.

**3. LLM filter não funciona**
- Cheque `OPENAI_API_KEY` e `CONSULTA_LLM_RERANK=1`.

---

## 🤝 Contributing

Antes de criar um commit, execute a verificação local de credenciais:

```bash
python backend/scripts/check_secrets.py
```

Quem utiliza `pre-commit` pode instalar o hook versionado com
`pre-commit install`.

1. Fork do repositório
2. Crie uma branch (`git checkout -b feature/minha-melhoria`)
3. Commit (`git commit -m 'Minha melhoria'`)
4. Push (`git push origin feature/minha-melhoria`)
5. Abra um Pull Request

---

## 📄 License

MIT License — ver `LICENSE`.

---

## Créditos

Projeto desenvolvido por **CEFET/RJ** em parceria com o **Tribunal de Contas do Estado do Rio de Janeiro (TCE-RJ)**.
