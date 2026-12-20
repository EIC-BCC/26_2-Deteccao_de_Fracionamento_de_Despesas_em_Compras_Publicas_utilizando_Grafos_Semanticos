"""Metadados temporais e política de atualização dos indicadores."""

from __future__ import annotations

from datetime import date, datetime, timedelta, timezone
import json
import math
import os
from typing import Any


FRESHNESS_POLICY_VERSION = "geografia-frescor-v1"
DEFAULT_FRESHNESS_DAYS = 90
SOURCE_MODE_HISTORICAL = "recorte_historico"
SOURCE_MODE_CONTINUOUS = "atualizacao_continua"
SOURCE_MODES = {SOURCE_MODE_HISTORICAL, SOURCE_MODE_CONTINUOUS}
DEFAULT_SOURCE_MODE = SOURCE_MODE_HISTORICAL
DEFAULT_SOURCE_DESCRIPTION = "Recorte histórico fornecido pelo TCE-RJ para validação"


def _date(value: Any) -> date | None:
    if value is None:
        return None
    if isinstance(value, datetime):
        return value.date()
    if isinstance(value, date):
        return value
    try:
        return date.fromisoformat(str(value)[:10])
    except ValueError:
        return None


def _datetime(value: Any) -> datetime | None:
    if value is None:
        return None
    if isinstance(value, datetime):
        parsed = value
    else:
        try:
            parsed = datetime.fromisoformat(str(value).replace("Z", "+00:00"))
        except ValueError:
            return None
    if parsed.tzinfo is None:
        parsed = parsed.replace(tzinfo=timezone.utc)
    return parsed.astimezone(timezone.utc)


def calcular_frescor(snapshot: dict, *, agora: datetime | None = None) -> dict:
    """Serializa o snapshot sem confundir cobertura histórica com atualização."""
    metadata = snapshot.get("metadata") or {}
    if isinstance(metadata, str):
        try:
            metadata = json.loads(metadata)
        except json.JSONDecodeError:
            metadata = {}
    if not isinstance(metadata, dict):
        metadata = {}
    modo_fonte = metadata.get("modo_fonte") or os.getenv(
        "GEOGRAPHY_SOURCE_MODE", DEFAULT_SOURCE_MODE
    )
    if modo_fonte not in SOURCE_MODES:
        modo_fonte = DEFAULT_SOURCE_MODE
    descricao_fonte = metadata.get("descricao_fonte") or os.getenv(
        "GEOGRAPHY_SOURCE_DESCRIPTION", DEFAULT_SOURCE_DESCRIPTION
    )
    referencia = _date(snapshot.get("data_referencia"))
    periodo_inicio = _date(snapshot.get("periodo_inicio"))
    periodo_fim = _date(snapshot.get("periodo_fim"))
    processado_em = _datetime(snapshot.get("processado_em"))
    extraido_em = _datetime(snapshot.get("extraido_em"))
    ativado_em = _datetime(snapshot.get("ativado_em"))
    dias = snapshot.get("max_defasagem_dias")
    try:
        max_defasagem = int(dias) if dias is not None else None
    except (TypeError, ValueError):
        max_defasagem = None

    status = "indeterminado"
    idade = None
    atualizacao_prevista = None
    atualizacao_operacional = extraido_em or processado_em
    if modo_fonte == SOURCE_MODE_HISTORICAL:
        status = "historico"
    elif atualizacao_operacional is not None and max_defasagem is not None and max_defasagem > 0:
        hoje = (agora or datetime.now(timezone.utc)).astimezone(timezone.utc).date()
        data_atualizacao = atualizacao_operacional.date()
        idade = max(0, (hoje - data_atualizacao).days)
        atualizacao_prevista = data_atualizacao + timedelta(days=max_defasagem)
        janela_aviso = max(7, math.ceil(max_defasagem * 0.2))
        if hoje > atualizacao_prevista:
            status = "defasado"
        elif (atualizacao_prevista - hoje).days <= janela_aviso:
            status = "proximo_do_limite"
        else:
            status = "atual"

    return {
        "run_id": snapshot.get("run_id"),
        "indicador": snapshot.get("indicador", "fracionamento"),
        "ano": snapshot.get("ano"),
        "periodo_inicio": periodo_inicio.isoformat() if periodo_inicio else None,
        "periodo_fim": periodo_fim.isoformat() if periodo_fim else None,
        "data_referencia": referencia.isoformat() if referencia else None,
        "modo_fonte": modo_fonte,
        "descricao_fonte": descricao_fonte,
        "periodo_observado_inicio": metadata.get("periodo_observado_inicio"),
        "periodo_observado_fim": metadata.get("periodo_observado_fim"),
        "data_atualizacao_operacional": (
            atualizacao_operacional.isoformat() if atualizacao_operacional else None
        ),
        "extraido_em": extraido_em.isoformat() if extraido_em else None,
        "processado_em": processado_em.isoformat() if processado_em else None,
        "ativado_em": ativado_em.isoformat() if ativado_em else None,
        "max_defasagem_dias": max_defasagem,
        "politica_versao": snapshot.get("politica_versao"),
        "idade_dados_dias": idade,
        "atualizacao_prevista_ate": (
            atualizacao_prevista.isoformat() if atualizacao_prevista else None
        ),
        "status_atualizacao": status,
        "registros_fonte": snapshot.get("registros_fonte"),
        "source_sha256": snapshot.get("source_sha256"),
        "persistido": bool(snapshot.get("persistido", True)),
    }
