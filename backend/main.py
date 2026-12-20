import json
import logging
from logging.handlers import RotatingFileHandler
import os
import sys
from datetime import datetime, timezone
from pathlib import Path
from uuid import UUID, uuid4

from fastapi import Depends, Request
from fastapi.middleware.cors import CORSMiddleware
from starlette.background import BackgroundTask, BackgroundTasks
from routes.auth import router as auth_router
from routes.auth_utils import require_permission
from routes.admin import router as admin_router
from routes.usage_analytics import router as usage_analytics_router
from routes.usage_tracking import (
    record_usage_event,
    router as usage_tracking_router,
    route_template,
    usage_definition,
)
from routes.visualizacao3d import router as visualizacao3d_router
from routes.consulta_vs import router as consulta_vs_router
from routes.auto_filling import router as auto_filling
from routes.fracionamentos import router as fracionamentos
from routes.sobrepreco import router as sobrepreco_router
from routes.variabilidade_semantica import router as variabilidade_semantica_router
from routes.indicadores_geograficos import router as indicadores_geograficos_router
from routes.generation import require_active_generation
from routes.resources import application_lifespan
from openapi_documentation import create_app_factory


# Logger de acesso com rotação em arquivo
access_logger = logging.getLogger("access")
access_logger.setLevel(logging.INFO)
if not access_logger.handlers:
    logs_dir = Path(__file__).resolve().parent / "logs"
    logs_dir.mkdir(parents=True, exist_ok=True)
    log_file = logs_dir / "access.log"
    handler = RotatingFileHandler(log_file, maxBytes=5 * 1024 * 1024, backupCount=3)
    formatter = logging.Formatter('%(message)s')
    handler.setFormatter(formatter)
    access_logger.addHandler(handler)


app = create_app_factory(application_lifespan)


# Configurar CORS para permitir frontend local
allowed_origins = os.getenv("CORS_ORIGINS", "http://localhost:3000,http://aquarii.eic.cefet-rj.br").split(",")
allowed_origins = [origin.strip() for origin in allowed_origins if origin.strip()]
app.add_middleware(
    CORSMiddleware,
    allow_origins=allowed_origins,
    allow_credentials=True,
    allow_methods=["*"],
    allow_headers=["*"],
)

# Incluir rotas
app.include_router(auth_router, tags=["Autenticação"])
app.include_router(admin_router, tags=["Administração"])
app.include_router(usage_analytics_router)
app.include_router(usage_tracking_router)
active_generation_dependency = Depends(require_active_generation)
app.include_router(
    fracionamentos,
    tags=["Fracionamento"],
    dependencies=[Depends(require_permission("fracionamento.read")), active_generation_dependency],
)
app.include_router(
    indicadores_geograficos_router,
    dependencies=[Depends(require_permission("fracionamento.read")), active_generation_dependency],
)
app.include_router(
    visualizacao3d_router,
    tags=["Visualização 3D"],
    dependencies=[Depends(require_permission("consulta.read")), active_generation_dependency],
)
app.include_router(
    consulta_vs_router,
    tags=["Consulta semântica"],
    dependencies=[Depends(require_permission("consulta.read")), active_generation_dependency],
)
app.include_router(
    auto_filling,
    tags=["Preenchimento automático"],
    dependencies=[Depends(require_permission("consulta.read")), active_generation_dependency],
)
app.include_router(
    sobrepreco_router,
    tags=["Sobrepreço"],
    dependencies=[Depends(require_permission("sobrepreco.read")), active_generation_dependency],
)
app.include_router(
    variabilidade_semantica_router,
    tags=["Variabilidade semântica"],
    dependencies=[Depends(require_permission("variabilidade.read")), active_generation_dependency],
)
#app.include_router(sobrepreco.router)


@app.middleware("http")
async def log_requests(request: Request, call_next):
    start = datetime.now(timezone.utc)
    supplied_request_id = request.headers.get("X-Request-ID", "")
    try:
        request_id = str(UUID(supplied_request_id))
    except (TypeError, ValueError):
        request_id = str(uuid4())
    request.state.request_id = request_id
    ua = request.headers.get("user-agent", "")
    client_host = request.client.host if request.client else ""
    method = request.method
    path = request.url.path

    response = await call_next(request)
    duration_ms = (datetime.now(timezone.utc) - start).total_seconds() * 1000
    authenticated_user = getattr(request.state, "authenticated_user", None) or {}
    response.headers["X-Request-ID"] = request_id

    log_payload = {
        "ts": start.isoformat(),
        "request_id": request_id,
        "user_id": authenticated_user.get("id"),
        "user": authenticated_user.get("username", "anonymous"),
        "auth_method": getattr(request.state, "auth_method", None),
        "method": method,
        "path": path,
        "status": response.status_code,
        "duration_ms": round(duration_ms, 2),
        "ip": client_host,
        "user_agent": ua,
    }
    access_logger.info(json.dumps(log_payload, ensure_ascii=False))
    template = route_template(request)
    definition = usage_definition(method, template)
    if definition is not None:
        usage_task = BackgroundTask(
            record_usage_event,
            occurred_at=start,
            request_id=request_id,
            user=authenticated_user or None,
            definition=definition,
            route=template,
            method=method,
            status=response.status_code,
            duration_ms=duration_ms,
        )
        if response.background is None:
            response.background = usage_task
        else:
            response.background = BackgroundTasks([response.background, usage_task])
    return response


@app.get("/", tags=["Operação"])
def root():
    return {"message": "API do NEMESIS ativa"}
