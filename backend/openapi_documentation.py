"""Configuração e enriquecimento do contrato OpenAPI da API NEMESIS."""

from __future__ import annotations

import os
from collections.abc import Callable
from typing import Any

from fastapi import FastAPI
from fastapi.openapi.utils import get_openapi


API_TITLE = "NEMESIS API"
API_SUMMARY = "Serviços de análise semântica de notas de empenho"
API_DESCRIPTION = """
A API NEMESIS fornece autenticação por sessão, administração de usuários e
serviços analíticos para consulta semântica, possível fracionamento,
sobrepreço, variabilidade descritiva e indicadores territoriais.

### Autenticação

1. Execute `POST /auth/login`. O servidor grava a sessão em um cookie
   `HttpOnly` e devolve o token CSRF.
2. Envie o cookie nas chamadas seguintes. Navegadores fazem isso
   automaticamente quando a documentação e a API têm a mesma origem.
3. Em operações que alteram estado (`POST`, `PUT`, `PATCH` ou `DELETE`), envie
   também o token no cabeçalho `X-CSRF-Token` e uma origem autorizada.

As respostas analíticas representam sinais para supervisão humana. Elas não
constituem uma conclusão automática sobre irregularidade ou dano ao erário.
""".strip()

OPENAPI_TAGS = [
    {"name": "Operação", "description": "Estado básico do serviço."},
    {"name": "Autenticação", "description": "Sessão opaca em cookie e proteção CSRF."},
    {
        "name": "Administração",
        "description": "Usuários, papéis, permissões e auditoria administrativa.",
    },
    {
        "name": "Consulta semântica",
        "description": "Busca de empenhos por filtros e proximidade semântica.",
    },
    {
        "name": "Visualização 3D",
        "description": "Projeções tridimensionais paginadas dos embeddings.",
    },
    {
        "name": "Preenchimento automático",
        "description": "Catálogos e sugestões para os filtros da interface.",
    },
    {
        "name": "Fracionamento",
        "description": "Grupos pré-processados de possível fracionamento e seus empenhos.",
    },
    {
        "name": "Sobrepreço",
        "description": "Grupos de referência, suficiência estatística e consolidação territorial.",
    },
    {
        "name": "Variabilidade semântica",
        "description": "Dispersão descritiva administrativa e territorial.",
    },
    {
        "name": "Indicadores geográficos",
        "description": "Indicadores municipais, malha, séries e detalhamento.",
    },
]


OPERATION_SUMMARIES = {
    ("post", "/auth/login"): "Iniciar sessão",
    ("get", "/auth/me"): "Consultar a sessão atual",
    ("get", "/auth/csrf"): "Rotacionar o token CSRF",
    ("post", "/auth/logout"): "Encerrar a sessão",
    ("get", "/admin/users"): "Listar usuários",
    ("post", "/admin/users"): "Criar usuário",
    ("get", "/admin/roles"): "Listar papéis",
    ("get", "/admin/permissions"): "Listar permissões",
    ("put", "/admin/users/{user_id}"): "Alterar usuário",
    ("put", "/admin/users/{user_id}/roles"): "Substituir papéis do usuário",
    ("get", "/admin/audit-events"): "Listar eventos de auditoria",
    ("get", "/admin/usage/overview"): "Resumir o uso das funcionalidades",
    ("get", "/admin/usage/events"): "Listar eventos de uso",
    ("get", "/admin/usage/catalog"): "Listar funcionalidades monitoradas",
    ("post", "/api/client-events"): "Registrar uma ação local permitida",
    ("post", "/api/consulta_vs"): "Pesquisar empenhos semanticamente",
    ("post", "/api/empenhos-3d"): "Consultar projeções tridimensionais",
    ("post", "/api/auto-filling"): "Sugerir valores para filtros",
    ("post", "/api/fracionamentos"): "Consultar grupos de possível fracionamento",
    ("get", "/api/empenhos/{idempenho}"): "Detalhar um empenho",
    ("get", "/api/sobrepreco"): "Analisar valores em um grupo semântico",
    (
        "get",
        "/api/sobrepreco/geografia/metadata",
    ): "Consultar metadados territoriais de sobrepreço",
    ("get", "/api/sobrepreco/geografia/malha"): "Obter a malha territorial de sobrepreço",
    ("get", "/api/sobrepreco/geografia"): "Consultar indicadores territoriais de sobrepreço",
    (
        "get",
        "/api/sobrepreco/geografia/municipios/{codigo_ibge}/sinalizacoes",
    ): "Listar sinalizações de sobrepreço do município",
    (
        "get",
        "/api/sobrepreco/geografia/municipios/{codigo_ibge}/serie",
    ): "Consultar série municipal de sobrepreço",
    ("get", "/api/variabilidade-semantica"): "Calcular variabilidade semântica",
    (
        "get",
        "/api/variabilidade-semantica/empenhos",
    ): "Listar empenhos de um grupo de variabilidade",
    (
        "get",
        "/api/variabilidade-semantica/geografia/metadata",
    ): "Consultar metadados territoriais de variabilidade",
    (
        "get",
        "/api/variabilidade-semantica/geografia/malha",
    ): "Obter a malha territorial de variabilidade",
    ("get", "/api/variabilidade-semantica/geografia"): "Consultar variabilidade territorial",
    (
        "get",
        "/api/variabilidade-semantica/geografia/municipios/{codigo_ibge}/grupos",
    ): "Listar grupos de variabilidade do município",
    (
        "get",
        "/api/variabilidade-semantica/geografia/municipios/{codigo_ibge}/serie",
    ): "Consultar série municipal de variabilidade",
    (
        "get",
        "/api/indicadores-geograficos/metadata",
    ): "Consultar metadados dos indicadores geográficos",
    ("get", "/api/indicadores-geograficos/malha"): "Obter a malha municipal",
    ("get", "/api/indicadores-geograficos"): "Consultar indicadores municipais de fracionamento",
    (
        "get",
        "/api/indicadores-geograficos/municipios/{codigo_ibge}/grupos",
    ): "Listar grupos de fracionamento do município",
    (
        "get",
        "/api/indicadores-geograficos/municipios/{codigo_ibge}/serie",
    ): "Consultar série municipal de fracionamento",
    ("get", "/"): "Verificar o estado da API",
}

TAG_OPERATION_DESCRIPTIONS = {
    "Operação": "Retorna uma confirmação simples de que o processo da API está respondendo.",
    "Autenticação": "Executa uma etapa do fluxo de sessão opaca e proteção CSRF.",
    "Administração": (
        "Executa uma operação administrativa protegida pelas permissões RBAC "
        "indicadas pelo serviço."
    ),
    "Consulta semântica": (
        "Combina filtros estruturados e proximidade no espaço de embeddings "
        "da geração ativa."
    ),
    "Visualização 3D": (
        "Retorna uma página da projeção tridimensional associada à geração ativa."
    ),
    "Preenchimento automático": (
        "Consulta catálogos indexados da geração ativa e limita a resposta a "
        "sugestões relevantes."
    ),
    "Fracionamento": (
        "Consulta resultados de possível fracionamento pertencentes à geração "
        "analítica ativa."
    ),
    "Sobrepreço": (
        "Consulta resultados de sobrepreço; as sinalizações são indiciárias e "
        "dependem de suficiência estatística."
    ),
    "Variabilidade semântica": (
        "Consulta a dispersão semântica dos históricos dentro de grupos "
        "administrativos."
    ),
    "Indicadores geográficos": (
        "Consulta resultados municipais e metadados da geração analítica ativa."
    ),
}

MUTATING_METHODS = {"post", "put", "patch", "delete"}
PUBLIC_OPERATIONS = {("post", "/auth/login"), ("get", "/")}
ANALYTICAL_PREFIXES = ("/api/",)


def api_version() -> str:
    return os.getenv("NEMESIS_API_VERSION", "1.0.0").strip() or "1.0.0"


def root_path() -> str:
    value = os.getenv("ROOT_PATH", "").strip()
    if not value or value == "/":
        return ""
    return "/" + value.strip("/")


def _cookie_name() -> str:
    configured = os.getenv("AUTH_SESSION_COOKIE_NAME", "").strip()
    if configured:
        return configured
    environment = os.getenv("APP_ENV", "development").strip().lower()
    production_environments = {"homologation", "staging", "production"}
    return (
        "__Host-nemesis_session"
        if environment in production_environments
        else "nemesis_session"
    )


def _error_response(description: str) -> dict[str, Any]:
    return {
        "description": description,
        "content": {
            "application/json": {
                "schema": {"$ref": "#/components/schemas/HttpError"}
            }
        },
    }


def configure_openapi(app: FastAPI) -> None:
    """Instala um gerador OpenAPI que documenta os controles transversais."""

    def custom_openapi() -> dict[str, Any]:
        if app.openapi_schema:
            return app.openapi_schema

        schema = get_openapi(
            title=app.title,
            version=app.version,
            summary=app.summary,
            description=app.description,
            routes=app.routes,
            tags=app.openapi_tags,
        )
        components = schema.setdefault("components", {})
        components.setdefault("schemas", {})["HttpError"] = {
            "type": "object",
            "required": ["detail"],
            "properties": {
                "detail": {
                    "description": "Descrição segura do erro.",
                    "anyOf": [
                        {"type": "string"},
                        {"type": "array", "items": {"type": "object"}},
                    ],
                }
            },
        }
        components["securitySchemes"] = {
            "SessionCookie": {
                "type": "apiKey",
                "in": "cookie",
                "name": _cookie_name(),
                "description": "Cookie opaco `HttpOnly` emitido por `POST /auth/login`.",
            },
            "CsrfHeader": {
                "type": "apiKey",
                "in": "header",
                "name": "X-CSRF-Token",
                "description": "Token devolvido pelo login ou por `GET /auth/csrf`.",
            },
        }

        for path, path_item in schema.get("paths", {}).items():
            for method, operation in path_item.items():
                method_lower = method.lower()
                if method_lower not in {"get", "post", "put", "patch", "delete"}:
                    continue
                key = (method_lower, path)
                operation["summary"] = OPERATION_SUMMARIES.get(
                    key, operation.get("summary", "Operação da API")
                )
                tag = (operation.get("tags") or ["Operação"])[0]
                operation.setdefault(
                    "description",
                    TAG_OPERATION_DESCRIPTIONS.get(
                        tag, "Operação documentada da API NEMESIS."
                    ),
                )

                if key in PUBLIC_OPERATIONS:
                    operation["security"] = []
                    continue

                security = {"SessionCookie": []}
                if method_lower in MUTATING_METHODS:
                    security["CsrfHeader"] = []
                operation["security"] = [security]
                responses = operation.setdefault("responses", {})
                responses.setdefault(
                    "401",
                    _error_response("Sessão ausente, inválida ou expirada."),
                )
                responses.setdefault(
                    "403",
                    _error_response(
                        "Usuário inativo, permissão insuficiente, origem não "
                        "autorizada ou token CSRF inválido."
                    ),
                )
                if path.startswith(ANALYTICAL_PREFIXES):
                    responses.setdefault(
                        "503",
                        _error_response(
                            "Nenhuma geração analítica está ativa ou seus "
                            "metadados estão indisponíveis."
                        ),
                    )

        login_responses = schema["paths"]["/auth/login"]["post"].setdefault("responses", {})
        login_responses.setdefault("401", _error_response("Credenciais inválidas."))
        login_responses.setdefault(
            "429",
            _error_response("Limite temporário de tentativas de login atingido."),
        )
        app.openapi_schema = schema
        return schema

    app.openapi = custom_openapi  # type: ignore[method-assign]


def create_app_factory(lifespan: Callable[..., Any]) -> FastAPI:
    """Cria a aplicação com URLs estáveis para Swagger, ReDoc e OpenAPI."""
    app = FastAPI(
        title=API_TITLE,
        summary=API_SUMMARY,
        description=API_DESCRIPTION,
        version=api_version(),
        lifespan=lifespan,
        root_path=root_path(),
        docs_url="/api/docs",
        redoc_url="/api/redoc",
        openapi_url="/api/openapi.json",
        openapi_tags=OPENAPI_TAGS,
    )
    configure_openapi(app)
    return app
