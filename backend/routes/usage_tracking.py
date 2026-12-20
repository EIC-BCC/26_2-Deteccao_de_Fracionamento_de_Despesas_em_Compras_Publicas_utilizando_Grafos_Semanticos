"""Captura minimizada de uso das funcionalidades do NEMESIS."""

from __future__ import annotations

import logging
import os
from dataclasses import dataclass
from datetime import datetime, timezone
from typing import Any, Literal

from fastapi import APIRouter, BackgroundTasks, Depends, Request, Response
from pydantic import BaseModel
from sqlalchemy import text

from routes.auth_utils import get_current_user
from routes.db import get_engine


logger = logging.getLogger(__name__)
router = APIRouter(tags=["Operação"])


@dataclass(frozen=True)
class UsageDefinition:
    feature: str
    action: str


# Lista fechada: chamadas auxiliares (CSRF, autocomplete, malha e metadados)
# não são contabilizadas como uso primário de uma funcionalidade.
TRACKED_ROUTES: dict[tuple[str, str], UsageDefinition] = {
    ("POST", "/auth/login"): UsageDefinition("autenticacao", "login"),
    ("POST", "/auth/logout"): UsageDefinition("autenticacao", "logout"),
    ("POST", "/api/consulta_vs"): UsageDefinition("consulta_semantica", "consultar"),
    ("POST", "/api/fracionamentos"): UsageDefinition("fracionamento", "consultar_grupos"),
    ("GET", "/api/empenhos/{idempenho}"): UsageDefinition("fracionamento", "detalhar_empenho"),
    ("GET", "/api/indicadores-geograficos"): UsageDefinition("fracionamento_geografico", "consultar_painel"),
    ("GET", "/api/indicadores-geograficos/municipios/{codigo_ibge}/grupos"): UsageDefinition("fracionamento_geografico", "detalhar_municipio"),
    ("GET", "/api/indicadores-geograficos/municipios/{codigo_ibge}/serie"): UsageDefinition("fracionamento_geografico", "consultar_serie"),
    ("GET", "/api/sobrepreco"): UsageDefinition("sobrepreco", "analisar"),
    ("GET", "/api/sobrepreco/geografia"): UsageDefinition("sobrepreco_geografico", "consultar_painel"),
    ("GET", "/api/sobrepreco/geografia/municipios/{codigo_ibge}/sinalizacoes"): UsageDefinition("sobrepreco_geografico", "detalhar_municipio"),
    ("GET", "/api/sobrepreco/geografia/municipios/{codigo_ibge}/serie"): UsageDefinition("sobrepreco_geografico", "consultar_serie"),
    ("GET", "/api/variabilidade-semantica"): UsageDefinition("variabilidade", "analisar"),
    ("GET", "/api/variabilidade-semantica/empenhos"): UsageDefinition("variabilidade", "detalhar_grupo"),
    ("GET", "/api/variabilidade-semantica/geografia"): UsageDefinition("variabilidade_geografica", "consultar_painel"),
    ("GET", "/api/variabilidade-semantica/geografia/municipios/{codigo_ibge}/grupos"): UsageDefinition("variabilidade_geografica", "detalhar_municipio"),
    ("GET", "/api/variabilidade-semantica/geografia/municipios/{codigo_ibge}/serie"): UsageDefinition("variabilidade_geografica", "consultar_serie"),
    ("POST", "/api/empenhos-3d"): UsageDefinition("visualizacao_3d", "consultar"),
}

CLIENT_EVENTS = {
    "fracionamento_geografico.exportar_csv": UsageDefinition(
        "fracionamento_geografico", "exportar_csv"
    ),
}


class ClientUsageEvent(BaseModel):
    event: Literal["fracionamento_geografico.exportar_csv"]


def usage_analytics_enabled() -> bool:
    return os.getenv("USAGE_ANALYTICS_ENABLED", "1").strip().lower() in {
        "1", "true", "yes", "on"
    }


def route_template(request: Any) -> str | None:
    route = request.scope.get("route")
    path = getattr(route, "path", None)
    return str(path) if path else None


def usage_definition(method: str, template: str | None) -> UsageDefinition | None:
    if not template:
        return None
    return TRACKED_ROUTES.get((method.upper(), template))


def record_usage_event(
    *,
    occurred_at: datetime,
    request_id: str,
    user: dict[str, Any] | None,
    definition: UsageDefinition,
    route: str,
    method: str,
    status: int,
    duration_ms: float,
    source: str = "api",
) -> None:
    """Persiste um evento sem afetar a resposta em caso de falha."""

    anonymous_login_failure = (
        definition == UsageDefinition("autenticacao", "login") and status >= 400
    )
    if not usage_analytics_enabled() or (not user and not anonymous_login_failure):
        return
    try:
        with get_engine().begin() as conn:
            conn.execute(
                text(
                    """
                    INSERT INTO public.usage_events (
                        occurred_at, request_id, user_id, username_snapshot,
                        feature_code, action_code, source, route_template,
                        http_method, response_status, duration_ms, metadata
                    ) VALUES (
                        :occurred_at, CAST(:request_id AS uuid), :user_id,
                        :username, :feature, :action, :source, :route,
                        :method, :status, :duration_ms, '{}'::jsonb
                    )
                    ON CONFLICT (request_id) DO NOTHING
                    """
                ),
                {
                    "occurred_at": occurred_at,
                    "request_id": request_id,
                    "user_id": user.get("id") if user else None,
                    "username": (
                        str(user.get("username") or "unknown")
                        if user
                        else "anonymous"
                    ),
                    "feature": definition.feature,
                    "action": definition.action,
                    "source": source,
                    "route": route,
                    "method": method.upper(),
                    "status": status,
                    "duration_ms": round(max(0.0, duration_ms), 2),
                },
            )
    except Exception:
        logger.exception("Falha ao persistir evento de uso", extra={"request_id": request_id})


@router.post("/api/client-events", status_code=204)
def client_usage_event(
    payload: ClientUsageEvent,
    request: Request,
    background_tasks: BackgroundTasks,
    user: dict = Depends(get_current_user),
):
    """Registra somente ações locais pertencentes à lista fechada."""

    definition = CLIENT_EVENTS.get(payload.event)
    if definition is not None:
        background_tasks.add_task(
            record_usage_event,
            occurred_at=datetime.now(timezone.utc),
            request_id=request.state.request_id,
            user=user,
            definition=definition,
            route="/ui/indicadores-geograficos",
            method="POST",
            status=204,
            duration_ms=0,
            source="web",
        )
    return Response(status_code=204)
