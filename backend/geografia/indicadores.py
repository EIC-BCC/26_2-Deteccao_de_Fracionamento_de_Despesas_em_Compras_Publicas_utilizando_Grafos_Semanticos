"""Agregação de resultados de auditoria por município do IBGE."""

from __future__ import annotations

import json
import math
import re
import unicodedata
from dataclasses import dataclass
from pathlib import Path
from typing import Any, Iterable

import pandas as pd


METRICAS = {
    "grupos": {
        "rotulo": "Grupos com indícios",
        "unidade": "grupos",
        "campo": "grupos",
        "campo_numerador": "grupos",
        "unidade_numerador": "grupos",
        "campo_denominador": "total_elegiveis",
        "unidade_denominador": "empenhos",
        "requer_cobertura": False,
        "escala": {"minimo": 0, "maximo": 110},
    },
    "empenhos": {
        "rotulo": "Empenhos associados a indícios",
        "unidade": "empenhos",
        "campo": "empenhos_indiciados",
        "campo_numerador": "empenhos_indiciados",
        "unidade_numerador": "empenhos",
        "campo_denominador": "total_elegiveis",
        "unidade_denominador": "empenhos",
        "requer_cobertura": False,
        "escala": {"minimo": 0, "maximo": 5500},
    },
    "valor": {
        "rotulo": "Valor associado a indícios",
        "unidade": "BRL",
        "campo": "valor_indiciado",
        "campo_numerador": "valor_indiciado",
        "unidade_numerador": "BRL",
        "campo_denominador": "valor_elegivel",
        "unidade_denominador": "BRL",
        "requer_cobertura": False,
        "escala": {"minimo": 0, "maximo": 11000000},
    },
    "grupos_por_mil_empenhos": {
        "rotulo": "Grupos por mil empenhos elegíveis",
        "unidade": "grupos/1.000 empenhos",
        "campo": "grupos_por_mil_empenhos",
        "campo_numerador": "grupos",
        "unidade_numerador": "grupos",
        "campo_denominador": "total_elegiveis",
        "unidade_denominador": "empenhos",
        "requer_cobertura": True,
        "escala": {"minimo": 0, "maximo": 65},
    },
    "percentual_valor": {
        "rotulo": "Percentual do valor elegível associado a indícios",
        "unidade": "%",
        "campo": "percentual_valor_indiciado",
        "campo_numerador": "valor_indiciado",
        "unidade_numerador": "BRL",
        "campo_denominador": "valor_elegivel",
        "unidade_denominador": "BRL",
        "requer_cobertura": True,
        "escala": {"minimo": 0, "maximo": 90},
    },
    "cobertura": {
        "rotulo": "Empenhos elegíveis analisados",
        "unidade": "empenhos",
        "campo": "total_elegiveis",
        "campo_numerador": "total_elegiveis",
        "unidade_numerador": "empenhos",
        "campo_denominador": "total_recebidos",
        "unidade_denominador": "empenhos",
        "requer_cobertura": True,
        "escala": {"minimo": 0, "maximo": 7000},
    },
    "percentual_excluido_natureza": {
        "rotulo": "Empenhos excluídos por natureza",
        "unidade": "%",
        "campo": "percentual_excluido_natureza",
        "campo_numerador": "excluidos_natureza",
        "unidade_numerador": "empenhos",
        "campo_denominador": "base_natureza",
        "unidade_denominador": "empenhos",
        "requer_cobertura": True,
        "escala": {"minimo": 0, "maximo": 80},
    },
}

METODO_ESCALAS = {
    "nome": "percentil-98-arredondado-v1",
    "descricao": (
        "Limites superiores fixados a partir do percentil 98 dos valores municipais "
        "positivos de 2018 a 2021 e arredondados para leitura. Valores superiores "
        "usam a cor máxima."
    ),
    "anos_referencia": [2018, 2019, 2020, 2021],
}


def normalizar_nome(valor: Any) -> str:
    """Normaliza nomes apenas para associação controlada, sem fuzzy matching."""
    texto = unicodedata.normalize("NFKD", str(valor or ""))
    texto = "".join(c for c in texto if not unicodedata.combining(c)).upper()
    texto = re.sub(r"[^A-Z0-9]+", " ", texto)
    return " ".join(texto.split())


def numero_finito(valor: Any, padrao: float = 0.0) -> float:
    try:
        numero = float(valor)
    except (TypeError, ValueError):
        return padrao
    return numero if math.isfinite(numero) else padrao


def numero_ou_nulo(valor: Any) -> float | None:
    try:
        numero = float(valor)
    except (TypeError, ValueError):
        return None
    return numero if math.isfinite(numero) else None


@dataclass(frozen=True)
class Municipio:
    codigo_ibge: str
    nome: str
    uf: str
    area_km2: float | None = None


class CatalogoMunicipios:
    def __init__(self, municipios: Iterable[Municipio], aliases: dict[str, str] | None = None):
        self.municipios = {m.codigo_ibge: m for m in municipios}
        self.por_nome = {normalizar_nome(m.nome): m.codigo_ibge for m in municipios}
        self.aliases = {normalizar_nome(k): str(v) for k, v in (aliases or {}).items()}

    @classmethod
    def carregar(cls, geojson_path: Path, aliases_path: Path | None = None) -> "CatalogoMunicipios":
        geojson = json.loads(geojson_path.read_text(encoding="utf-8"))
        municipios = []
        for feature in geojson.get("features", []):
            props = feature.get("properties") or {}
            municipios.append(Municipio(
                codigo_ibge=str(props["codigo_ibge"]),
                nome=str(props["nome"]),
                uf=str(props.get("uf") or ""),
                area_km2=numero_ou_nulo(props.get("area_km2")),
            ))
        aliases = {}
        if aliases_path and aliases_path.exists():
            aliases = json.loads(aliases_path.read_text(encoding="utf-8")).get("aliases", {})
        return cls(municipios, aliases)

    def codigo_para_ente(self, ente: Any) -> str | None:
        nome = normalizar_nome(ente)
        codigo = self.aliases.get(nome) or self.por_nome.get(nome)
        return codigo if codigo in self.municipios else None

    def municipio(self, codigo_ibge: str) -> Municipio | None:
        return self.municipios.get(str(codigo_ibge))


def filtrar_resultados(
    dataframe: pd.DataFrame,
    *,
    elemento: str | None = None,
    credor: str | None = None,
    idunid: int | None = None,
    data_inicio: str | None = None,
    data_fim: str | None = None,
) -> pd.DataFrame:
    resultado = dataframe
    if elemento:
        resultado = resultado[
            resultado["elemdespesatce"].fillna("").astype(str).str.casefold()
            == elemento.strip().casefold()
        ]
    if credor:
        resultado = resultado[
            resultado["credor"].fillna("").astype(str).str.contains(
                credor.strip(), case=False, regex=False
            )
        ]
    if idunid is not None:
        resultado = resultado[resultado["idunid"].astype(str) == str(idunid)]
    if data_inicio or data_fim:
        datas = pd.to_datetime(resultado["data"], errors="coerce")
        if data_inicio:
            resultado = resultado[datas >= pd.Timestamp(data_inicio)]
            datas = datas.loc[resultado.index]
        if data_fim:
            resultado = resultado[datas <= pd.Timestamp(data_fim)]
    return resultado.copy()


def _agregar_indicios(dataframe: pd.DataFrame, catalogo: CatalogoMunicipios) -> tuple[dict[str, dict], list[str]]:
    if dataframe.empty:
        return {}, []
    dados = dataframe.copy()
    dados["codigo_ibge"] = dados["ente"].map(catalogo.codigo_para_ente)
    nao_mapeados = sorted({str(v) for v in dados.loc[dados["codigo_ibge"].isna(), "ente"].dropna()})
    dados = dados[dados["codigo_ibge"].notna()]
    if dados.empty:
        return {}, nao_mapeados
    agregado = dados.groupby("codigo_ibge", dropna=False).agg(
        grupos=("cluster_id", "nunique"),
        empenhos_indiciados=("idempenho", "nunique"),
        valor_indiciado=("valor", "sum"),
        jurisdicionados=("idunid", "nunique"),
    )
    return agregado.to_dict(orient="index"), nao_mapeados


def _indexar_cobertura(cobertura: pd.DataFrame | None, catalogo: CatalogoMunicipios) -> tuple[dict[str, dict], list[str]]:
    if cobertura is None or cobertura.empty:
        return {}, []
    dados = cobertura.copy()
    dados["codigo_ibge"] = dados["ente"].map(catalogo.codigo_para_ente)
    nao_mapeados = sorted({str(v) for v in dados.loc[dados["codigo_ibge"].isna(), "ente"].dropna()})
    dados = dados[dados["codigo_ibge"].notna()].drop_duplicates("codigo_ibge", keep="last")
    return dados.set_index("codigo_ibge").to_dict(orient="index"), nao_mapeados


def agregar_municipios(
    dataframe: pd.DataFrame,
    cobertura: pd.DataFrame | None,
    catalogo: CatalogoMunicipios,
    *,
    metrica: str,
    minimo_empenhos: int,
) -> tuple[list[dict], list[str]]:
    if metrica not in METRICAS:
        raise ValueError(f"Métrica desconhecida: {metrica}")
    indicios, nao_mapeados_indicios = _agregar_indicios(dataframe, catalogo)
    coberturas, nao_mapeados_cobertura = _indexar_cobertura(cobertura, catalogo)
    campo_metrica = METRICAS[metrica]["campo"]
    municipios = []
    for codigo, municipio in sorted(catalogo.municipios.items(), key=lambda item: item[1].nome):
        ind = indicios.get(codigo, {})
        cob = coberturas.get(codigo, {})
        grupos = int(ind.get("grupos") or 0)
        empenhos_indiciados = int(ind.get("empenhos_indiciados") or 0)
        valor_indiciado = numero_finito(ind.get("valor_indiciado"))
        total_recebidos = int(cob.get("total_recebidos") or 0) if cob else None
        total_elegiveis = int(cob.get("total_elegiveis") or 0) if cob else None
        valor_elegivel = numero_ou_nulo(cob.get("valor_elegivel")) if cob else None
        excluidos_natureza = int(cob.get("excluidos_natureza") or 0) if cob else None
        grupos_por_mil = (
            grupos * 1000.0 / total_elegiveis if total_elegiveis and total_elegiveis > 0 else None
        )
        percentual_valor = (
            valor_indiciado * 100.0 / valor_elegivel if valor_elegivel and valor_elegivel > 0 else None
        )
        base_natureza = (
            total_elegiveis + excluidos_natureza
            if total_elegiveis is not None and excluidos_natureza is not None else None
        )
        percentual_excluido = (
            excluidos_natureza * 100.0 / base_natureza if base_natureza and base_natureza > 0 else None
        )
        suficiencia = total_elegiveis is not None and total_elegiveis >= minimo_empenhos
        if total_recebidos is None:
            situacao = "cobertura_indisponivel" if grupos else "sem_dados"
        elif total_recebidos == 0:
            situacao = "sem_dados"
        elif not suficiencia:
            situacao = "dados_insuficientes"
        elif grupos == 0:
            situacao = "zero_indicios"
        else:
            situacao = "com_indicios"
        item = {
            "codigo_ibge": codigo,
            "nome": municipio.nome,
            "uf": municipio.uf,
            "area_km2": municipio.area_km2,
            "grupos": grupos,
            "empenhos_indiciados": empenhos_indiciados,
            "valor_indiciado": round(valor_indiciado, 2),
            "jurisdicionados": int(ind.get("jurisdicionados") or 0),
            "total_recebidos": total_recebidos,
            "total_elegiveis": total_elegiveis,
            "valor_elegivel": round(valor_elegivel, 2) if valor_elegivel is not None else None,
            "excluidos_natureza": excluidos_natureza,
            "base_natureza": base_natureza,
            "grupos_por_mil_empenhos": round(grupos_por_mil, 6) if grupos_por_mil is not None else None,
            "percentual_valor_indiciado": round(percentual_valor, 6) if percentual_valor is not None else None,
            "percentual_excluido_natureza": round(percentual_excluido, 6) if percentual_excluido is not None else None,
            "suficiencia_dados": suficiencia,
            "situacao": situacao,
        }
        item["valor_metrica"] = item[campo_metrica]
        definicao = METRICAS[metrica]
        item["numerador_metrica"] = item.get(definicao["campo_numerador"])
        item["denominador_metrica"] = item.get(definicao["campo_denominador"])
        municipios.append(item)
    nao_mapeados = sorted(set(nao_mapeados_indicios + nao_mapeados_cobertura))
    return municipios, nao_mapeados


def resumir_grupos(dataframe: pd.DataFrame, catalogo: CatalogoMunicipios, codigo_ibge: str) -> list[dict]:
    municipio = catalogo.municipio(codigo_ibge)
    if not municipio or dataframe.empty:
        return []
    dados = dataframe[dataframe["ente"].map(catalogo.codigo_para_ente) == codigo_ibge].copy()
    if dados.empty:
        return []
    agrupado = dados.groupby(["cluster_id", "idunid", "elemdespesatce"], dropna=False).agg(
        empenhos=("idempenho", "nunique"),
        valor=("valor", "sum"),
        data_inicial=("data", "min"),
        data_final=("data", "max"),
        similaridade_minima=("min_sim", "min"),
        similaridade_maxima=("max_sim", "max"),
        credores=("credor", lambda serie: sorted({str(v) for v in serie.dropna()})[:5]),
    ).reset_index()
    agrupado = agrupado.sort_values(["valor", "empenhos"], ascending=False)
    registros = []
    for item in agrupado.to_dict(orient="records"):
        registros.append({
            "cluster_id": str(item["cluster_id"]),
            "idunid": str(item["idunid"]),
            "elemdespesatce": str(item["elemdespesatce"]),
            "empenhos": int(item["empenhos"]),
            "valor": round(numero_finito(item["valor"]), 2),
            "data_inicial": str(item["data_inicial"]),
            "data_final": str(item["data_final"]),
            "similaridade_minima": numero_ou_nulo(item["similaridade_minima"]),
            "similaridade_maxima": numero_ou_nulo(item["similaridade_maxima"]),
            "credores": item["credores"],
        })
    return registros
