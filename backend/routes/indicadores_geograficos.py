"""API do painel geográfico de indícios."""

from __future__ import annotations

import json
import os
from datetime import date
from functools import lru_cache
from pathlib import Path
from typing import Literal

import pandas as pd
import pyarrow.parquet as pq
from fastapi import APIRouter, HTTPException, Query
from fastapi.responses import FileResponse
from sqlalchemy import text
from sqlalchemy.exc import SQLAlchemyError

from auditoria.filtro_natureza import POLITICA_PADRAO, carregar_politica
from geografia.indicadores import (
    METODO_ESCALAS,
    METRICAS,
    CatalogoMunicipios,
    agregar_municipios,
    filtrar_resultados,
    resumir_grupos,
)
from geografia.snapshots import calcular_frescor
from routes.db import ACTIVE_SCHEMA_PATTERN, get_engine
from routes.generation import (
    active_artifacts,
    require_active_generation,
    resolve_artifact,
)


router = APIRouter(prefix="/api/indicadores-geograficos", tags=["Indicadores geográficos"])

BACKEND_DIR = Path(__file__).resolve().parents[1]
GEOGRAFIA_DIR = BACKEND_DIR / "data" / "geografia"
MALHA_PATH = GEOGRAFIA_DIR / "municipios_rj_2025.geojson"
ALIASES_PATH = GEOGRAFIA_DIR / "aliases_entes_rj.json"
VERSAO_MALHA = "IBGE 2025"
MINIMO_EMPENHOS = int(os.getenv("INDICADORES_MIN_EMPENHOS", "100"))

Metrica = Literal[
    "grupos",
    "empenhos",
    "valor",
    "grupos_por_mil_empenhos",
    "percentual_valor",
    "cobertura",
    "percentual_excluido_natureza",
]


SQL_COBERTURA = """
WITH candidatos AS (
    SELECT e.*,
           CASE WHEN e.cod_elem BETWEEN 10000000 AND 99999999
                     AND e.cod_elem = trunc(e.cod_elem)
                THEN e.cod_elem::bigint::text END AS codigo_principal,
           CASE WHEN e.elemento >= 10000000
                THEN right(e.elemento::text, 8) END AS codigo_sufixo
    FROM empenhos e
    WHERE e.ano = :ano
      AND e.dtempenho BETWEEN :data_inicio AND :data_fim
      {filtros}
), normalizados AS (
    SELECT candidatos.*,
           CASE WHEN codigo_principal ~ '^[34][1-6][0-9]{{2}}(0[1-9]|[1-9][0-9])[0-9]{{2}}$'
                THEN codigo_principal
                WHEN codigo_sufixo ~ '^[34][1-6][0-9]{{2}}(0[1-9]|[1-9][0-9])[0-9]{{2}}$'
                THEN codigo_sufixo END AS natureza
    FROM candidatos
), classificados AS (
    SELECT normalizados.*,
           CASE WHEN :filtrar AND substring(natureza, 2, 1) = ANY(CAST(:gnds AS text[]))
                THEN 'gnd'
                WHEN :filtrar AND substring(natureza, 5, 2) = ANY(CAST(:elementos AS text[]))
                THEN 'elemento' ELSE 'mantido' END AS motivo
    FROM normalizados
)
SELECT ente,
       count(*) AS total_recebidos,
       count(*) FILTER (
           WHERE vlr_empenhado <= :limite AND motivo = 'mantido'
       ) AS total_elegiveis,
       count(*) FILTER (
           WHERE vlr_empenhado <= :limite AND motivo <> 'mantido'
       ) AS excluidos_natureza,
       COALESCE(sum(vlr_empenhado) FILTER (
           WHERE vlr_empenhado <= :limite AND motivo = 'mantido'
       ), 0) AS valor_elegivel
FROM classificados
GROUP BY ente
ORDER BY ente
"""


@lru_cache(maxsize=1)
def catalogo() -> CatalogoMunicipios:
    return CatalogoMunicipios.carregar(MALHA_PATH, ALIASES_PATH)


def anos_disponiveis() -> list[int]:
    _, artifacts = active_artifacts("fraud_groups_")
    anos = []
    for name in artifacts:
        try:
            anos.append(int(name.rsplit("_", 1)[-1]))
        except ValueError:
            continue
    return sorted(set(anos))


def caminho_resultado(ano: int) -> Path:
    try:
        _, path = resolve_artifact(f"fraud_groups_{ano}")
    except FileNotFoundError as exc:
        raise HTTPException(status_code=404, detail=str(exc)) from exc
    if not path.exists():
        raise HTTPException(status_code=404, detail=f"Resultados de fracionamento de {ano} não encontrados.")
    return path


@lru_cache(maxsize=2)
def _carregar_resultado_cache(caminho: str, mtime_ns: int) -> pd.DataFrame:
    del mtime_ns
    return pd.read_parquet(caminho)


def carregar_resultado(ano: int) -> tuple[pd.DataFrame, Path]:
    path = caminho_resultado(ano)
    return _carregar_resultado_cache(str(path), path.stat().st_mtime_ns), path


def metadados_resultado(path: Path) -> dict:
    metadata = pq.read_metadata(path).metadata or {}
    bruto = metadata.get(b"nemesis_relatorio")
    if bruto:
        try:
            return json.loads(bruto.decode("utf-8"))
        except (UnicodeDecodeError, json.JSONDecodeError):
            pass
    raise HTTPException(
        status_code=422,
        detail="O artefato da geração ativa não contém nemesis_relatorio válido.",
    )


def snapshot_resultado(ano: int, path: Path, configuracao: dict) -> dict:
    """Obtém o snapshot persistido na geração analítica ativa."""
    generation = require_active_generation()
    schema = generation["staging_schema"]
    if not ACTIVE_SCHEMA_PATTERN.fullmatch(schema):
        raise RuntimeError(f"Schema ativo inválido: {schema}")
    snapshots_table = f'"{schema}".indicador_snapshots'
    with get_engine().connect() as connection:
        row = connection.execute(
            text(f"""
                SELECT indicador, ano, periodo_inicio, periodo_fim,
                       data_referencia, extraido_em, processado_em,
                       max_defasagem_dias, politica_versao,
                       registros_fonte, source_sha256, metadata
                FROM {snapshots_table}
                WHERE indicador = 'fracionamento' AND ano = :ano
            """),
            {"ano": ano},
        ).mappings().first()

    if row:
        payload = dict(row)
        payload.update({
            "run_id": generation["run_id"],
            "ativado_em": generation.get("activated_at"),
            "persistido": True,
        })
        return calcular_frescor(payload)

    raise HTTPException(
        status_code=404,
        detail=f"Snapshot de fracionamento de {ano} não encontrado na geração ativa.",
    )


def _data_configurada(configuracao: dict, campo: str, padrao: date) -> date:
    valor = configuracao.get(campo)
    if not valor:
        return padrao
    try:
        return date.fromisoformat(str(valor)[:10])
    except ValueError:
        return padrao


def validar_periodo(
    ano: int,
    data_inicio: date | None,
    data_fim: date | None,
    configuracao: dict | None = None,
) -> tuple[date, date]:
    configuracao = configuracao or {}
    disponivel_inicio = _data_configurada(configuracao, "data_inicio", date(ano, 1, 1))
    disponivel_fim = _data_configurada(configuracao, "data_fim", date(ano, 12, 31))
    inicio = data_inicio or disponivel_inicio
    fim = data_fim or disponivel_fim
    if inicio > fim or inicio.year != ano or fim.year != ano:
        raise HTTPException(status_code=422, detail="O período deve estar ordenado e contido no ano selecionado.")
    if inicio < disponivel_inicio or fim > disponivel_fim:
        raise HTTPException(
            status_code=422,
            detail=(
                "O período solicitado ultrapassa o intervalo processado no arquivo de resultados "
                f"({disponivel_inicio.isoformat()} a {disponivel_fim.isoformat()})."
            ),
        )
    return inicio, fim


def calcular_variacoes_serie(pontos: list[dict]) -> list[dict]:
    """Compara cada valor com o último ano anterior que possua dado."""
    anterior = None
    resultado = []
    for ponto in sorted(pontos, key=lambda item: item["ano"]):
        atual = dict(ponto)
        atual.update({
            "ano_referencia": anterior["ano"] if anterior else None,
            "variacao_absoluta": None,
            "variacao_percentual": None,
        })
        valor = atual.get("valor")
        if valor is not None and anterior is not None:
            diferenca = float(valor) - float(anterior["valor"])
            atual["variacao_absoluta"] = round(diferenca, 6)
            if float(anterior["valor"]) != 0:
                atual["variacao_percentual"] = round(
                    diferenca * 100.0 / float(anterior["valor"]), 6
                )
            elif float(valor) == 0:
                atual["variacao_percentual"] = 0.0
        if valor is not None:
            anterior = atual
        resultado.append(atual)
    return resultado


def consultar_cobertura(
    *,
    ano: int,
    inicio: date,
    fim: date,
    configuracao: dict,
    elemento: str | None,
    credor: str | None,
    idunid: int | None,
) -> pd.DataFrame:
    filtros = []
    params = {
        "ano": ano,
        "data_inicio": inicio,
        "data_fim": fim,
        "limite": float(configuracao.get("parametros", {}).get("valor_limiar", 8000)),
        "filtrar": bool(configuracao.get("filtragem_ativa", False)),
        "gnds": [],
        "elementos": [],
    }
    if params["filtrar"]:
        politica = configuracao.get("politica") or carregar_politica(POLITICA_PADRAO)
        params["gnds"] = politica["gnds_excluidos"]
        params["elementos"] = politica["elementos_excluidos"]
    if elemento:
        filtros.append("AND lower(COALESCE(e.elemdespesatce, '')) = lower(:elemento_despesa)")
        params["elemento_despesa"] = elemento.strip()
    if credor:
        filtros.append("AND COALESCE(e.credor, '') ILIKE :credor")
        params["credor"] = f"%{credor.strip()}%"
    if idunid is not None:
        filtros.append("AND e.idunid = :idunid")
        params["idunid"] = idunid
    query = text(SQL_COBERTURA.format(filtros="\n      ".join(filtros)))
    with get_engine().connect() as conn:
        return pd.read_sql(query, conn, params=params)


def montar_indicadores(
    *,
    ano: int,
    metrica: str,
    elemento: str | None,
    credor: str | None,
    idunid: int | None,
    data_inicio: date | None,
    data_fim: date | None,
) -> dict:
    dataframe, path = carregar_resultado(ano)
    configuracao = metadados_resultado(path)
    snapshot = snapshot_resultado(ano, path, configuracao)
    inicio, fim = validar_periodo(ano, data_inicio, data_fim, configuracao)
    filtrado = filtrar_resultados(
        dataframe,
        elemento=elemento,
        credor=credor,
        idunid=idunid,
        data_inicio=inicio.isoformat(),
        data_fim=fim.isoformat(),
    )
    avisos = []
    cobertura = None
    try:
        cobertura = consultar_cobertura(
            ano=ano,
            inicio=inicio,
            fim=fim,
            configuracao=configuracao,
            elemento=elemento,
            credor=credor,
            idunid=idunid,
        )
    except SQLAlchemyError:
        avisos.append(
            "A cobertura do banco não pôde ser consultada; métricas normalizadas estão indisponíveis."
        )
    municipios, nao_mapeados = agregar_municipios(
        filtrado,
        cobertura,
        catalogo(),
        metrica=metrica,
        minimo_empenhos=MINIMO_EMPENHOS,
    )
    if nao_mapeados:
        avisos.append(f"{len(nao_mapeados)} ente(s) não possuem correspondência validada com o IBGE.")
    return {
        "indicador": "fracionamento",
        "metrica": metrica,
        "definicao_metrica": METRICAS[metrica],
        "metodo_escalas": METODO_ESCALAS,
        "periodo": {"ano": ano, "data_inicio": inicio.isoformat(), "data_fim": fim.isoformat()},
        "filtros": {"elemento": elemento, "credor": credor, "idunid": idunid},
        "processado_em": snapshot["processado_em"],
        "snapshot": snapshot,
        "versao_malha": VERSAO_MALHA,
        "minimo_empenhos": MINIMO_EMPENHOS,
        "cobertura_disponivel": cobertura is not None,
        "configuracao_resultado": configuracao,
        "avisos": avisos,
        "entes_nao_mapeados": nao_mapeados,
        "municipios": municipios,
    }


@router.get("/metadata")
def obter_metadata():
    generation = require_active_generation()
    return {
        "indicadores": ["fracionamento"],
        "anos": anos_disponiveis(),
        "metricas": METRICAS,
        "metodo_escalas": METODO_ESCALAS,
        "versao_malha": VERSAO_MALHA,
        "municipios_malha": len(catalogo().municipios),
        "minimo_empenhos": MINIMO_EMPENHOS,
        "fonte_malha": "IBGE - Malha Municipal Digital 2025",
        "malha_url": "/api/indicadores-geograficos/malha",
        "run_id": generation["run_id"],
    }


@router.get("/malha")
def obter_malha():
    if not MALHA_PATH.exists():
        raise HTTPException(status_code=404, detail="Malha municipal não encontrada.")
    return FileResponse(
        MALHA_PATH,
        media_type="application/geo+json",
        headers={"Cache-Control": "public, max-age=86400"},
    )


@router.get("")
def obter_indicadores(
    ano: int,
    metrica: Metrica = "grupos",
    elemento: str | None = None,
    credor: str | None = None,
    idunid: int | None = None,
    data_inicio: date | None = None,
    data_fim: date | None = None,
):
    return montar_indicadores(
        ano=ano,
        metrica=metrica,
        elemento=elemento,
        credor=credor,
        idunid=idunid,
        data_inicio=data_inicio,
        data_fim=data_fim,
    )


@router.get("/municipios/{codigo_ibge}/grupos")
def obter_grupos_municipio(
    codigo_ibge: str,
    ano: int,
    elemento: str | None = None,
    credor: str | None = None,
    idunid: int | None = None,
    data_inicio: date | None = None,
    data_fim: date | None = None,
    limite: int = Query(50, ge=1, le=500),
):
    if not catalogo().municipio(codigo_ibge):
        raise HTTPException(status_code=404, detail="Município não encontrado na malha adotada.")
    dataframe, path = carregar_resultado(ano)
    inicio, fim = validar_periodo(ano, data_inicio, data_fim, metadados_resultado(path))
    filtrado = filtrar_resultados(
        dataframe,
        elemento=elemento,
        credor=credor,
        idunid=idunid,
        data_inicio=inicio.isoformat(),
        data_fim=fim.isoformat(),
    )
    grupos = resumir_grupos(filtrado, catalogo(), codigo_ibge)
    return {
        "codigo_ibge": codigo_ibge,
        "nome": catalogo().municipio(codigo_ibge).nome,
        "ano": ano,
        "total": len(grupos),
        "limite": limite,
        "grupos": grupos[:limite],
    }


@router.get("/municipios/{codigo_ibge}/serie")
def obter_serie_municipio(
    codigo_ibge: str,
    metrica: Metrica = "grupos",
    elemento: str | None = None,
    credor: str | None = None,
    idunid: int | None = None,
):
    if not catalogo().municipio(codigo_ibge):
        raise HTTPException(status_code=404, detail="Município não encontrado na malha adotada.")
    pontos = []
    avisos = set()
    for ano in anos_disponiveis():
        resultado = montar_indicadores(
            ano=ano,
            metrica=metrica,
            elemento=elemento,
            credor=credor,
            idunid=idunid,
            data_inicio=None,
            data_fim=None,
        )
        item = next(m for m in resultado["municipios"] if m["codigo_ibge"] == codigo_ibge)
        pontos.append({"ano": ano, "valor": item["valor_metrica"], "situacao": item["situacao"]})
        avisos.update(resultado["avisos"])
    return {
        "codigo_ibge": codigo_ibge,
        "nome": catalogo().municipio(codigo_ibge).nome,
        "metrica": metrica,
        "definicao_metrica": METRICAS[metrica],
        "pontos": calcular_variacoes_serie(pontos),
        "avisos": sorted(avisos),
    }
