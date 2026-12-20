from fastapi import APIRouter, HTTPException, Query, Request
from fastapi.encoders import jsonable_encoder
from fastapi.responses import FileResponse
import json
import math
import os
from dotenv import load_dotenv
import pandas as pd
from openai import OpenAI
from sqlalchemy import text

from embedding_normalization import normalize_embedding_text
from geografia.snapshots import calcular_frescor
from routes.db import ACTIVE_SCHEMA_PATTERN, get_engine
from routes.generation import require_active_generation
from routes.indicadores_geograficos import (
    MALHA_PATH,
    VERSAO_MALHA,
    calcular_variacoes_serie,
    catalogo,
)

router = APIRouter()

load_dotenv()
OPENAI_API_KEY = os.getenv("OPENAI_API_KEY")
OPENAI_FILTER_MODEL = os.getenv("OPENAI_FILTER_MODEL", "gpt-4o-mini")


def _ler_inteiro_configuracao(
    nome: str, padrao: int, minimo: int, maximo: int
) -> int:
    try:
        valor = int(os.getenv(nome, str(padrao)))
    except (TypeError, ValueError):
        return padrao
    return valor if minimo <= valor <= maximo else padrao


def _ler_float_configuracao(
    nome: str, padrao: float, minimo: float, maximo: float
) -> float:
    try:
        valor = float(os.getenv(nome, str(padrao)))
    except (TypeError, ValueError):
        return padrao
    return valor if math.isfinite(valor) and minimo <= valor <= maximo else padrao


SOBREPRECO_MIN_AMOSTRA = _ler_inteiro_configuracao(
    "SOBREPRECO_MIN_AMOSTRA", 20, 4, 500
)
SOBREPRECO_MIN_VALORES_DISTINTOS = _ler_inteiro_configuracao(
    "SOBREPRECO_MIN_VALORES_DISTINTOS", 4, 2, 500
)
SOBREPRECO_IQR_MULTIPLIER = _ler_float_configuracao(
    "SOBREPRECO_IQR_MULTIPLIER", 1.5, 0.5, 5.0
)

MIN_AMOSTRA_PERMITIDA = 4
MAX_AMOSTRA_PERMITIDA = 500
MIN_MULTIPLICADOR_IQR = 0.5
MAX_MULTIPLICADOR_IQR = 5.0

openai_client = OpenAI(api_key=OPENAI_API_KEY) if OPENAI_API_KEY else None

OVERPRICE_GEOGRAPHY_METRICS = {
    "sinalizacoes": {
        "rotulo": "Empenhos com sinalização estatística",
        "unidade": "empenhos",
        "campo": "sinalizacoes",
        "campo_numerador": "sinalizacoes",
        "unidade_numerador": "empenhos",
        "campo_denominador": "pivos_amostra_suficiente",
        "unidade_denominador": "pivôs com amostra suficiente",
        "requer_cobertura": False,
        "escala": {"minimo": 0, "maximo": 100},
    },
    "valor_sinalizado": {
        "rotulo": "Valor dos empenhos sinalizados",
        "unidade": "BRL",
        "campo": "valor_sinalizado",
        "campo_numerador": "valor_sinalizado",
        "unidade_numerador": "BRL",
        "campo_denominador": "pivos_amostra_suficiente",
        "unidade_denominador": "pivôs com amostra suficiente",
        "requer_cobertura": False,
        "escala": {"minimo": 0, "maximo": 10000000},
    },
    "percentual_sinalizado": {
        "rotulo": "Pivôs suficientes com sinalização",
        "unidade": "%",
        "campo": "percentual_sinalizado",
        "campo_numerador": "sinalizacoes",
        "unidade_numerador": "empenhos",
        "campo_denominador": "pivos_amostra_suficiente",
        "unidade_denominador": "pivôs com amostra suficiente",
        "requer_cobertura": True,
        "escala": {"minimo": 0, "maximo": 100},
    },
    "cobertura_amostra": {
        "rotulo": "Cobertura de amostras suficientes",
        "unidade": "%",
        "campo": "cobertura_amostra",
        "campo_numerador": "pivos_amostra_suficiente",
        "unidade_numerador": "empenhos",
        "campo_denominador": "pivos_elegiveis",
        "unidade_denominador": "pivôs elegíveis",
        "requer_cobertura": True,
        "escala": {"minimo": 0, "maximo": 100},
    },
}

# ======================================================
# Função de negócio
# ======================================================
def montar_resumo(
    ano: int,
    descricao: str,
    registros: list[dict],
    *,
    min_amostra: int = SOBREPRECO_MIN_AMOSTRA,
    multiplicador_iqr: float = SOBREPRECO_IQR_MULTIPLIER,
    min_valores_distintos: int = SOBREPRECO_MIN_VALORES_DISTINTOS,
) -> dict:
    valores_validos: list[float] = []
    for registro in registros:
        try:
            valor = float(registro["vlr_empenhado"])
        except (KeyError, TypeError, ValueError):
            continue
        if math.isfinite(valor):
            valores_validos.append(valor)

    n_valores_validos = len(valores_validos)
    n_valores_invalidos = len(registros) - n_valores_validos
    n_valores_distintos = len(set(valores_validos))
    motivos: list[str] = []

    resumo = {
        "ano": ano,
        "descricao": descricao,
        "n_resultados": len(registros),
        "n_valores_validos": n_valores_validos,
        "n_valores_invalidos": n_valores_invalidos,
        "n_valores_distintos": n_valores_distintos,
        "min_amostra": min_amostra,
        "min_valores_distintos": min_valores_distintos,
        "multiplicador_iqr": float(multiplicador_iqr),
        "metodo_quartil": "linear",
        "valor_medio": None,
        "valor_mediano": None,
        "valor_min": None,
        "valor_max": None,
        "q1": None,
        "q3": None,
        "iqr": None,
        "limiar_iqr": None,
        "limiar_iqr_exploratorio": None,
        "status_amostra": "sem_dados" if not registros else "sem_valores_validos",
        "amostra_suficiente": False,
        "sinalizacao_habilitada": False,
        "motivos": motivos,
    }

    if not registros:
        motivos.append("Nenhum empenho foi encontrado para o grupo de referência.")
        return resumo

    if not valores_validos:
        motivos.append("O grupo de referência não possui valores numéricos válidos.")
        return resumo

    valores = pd.Series(valores_validos, dtype="float64")
    q1, q3 = valores.quantile([0.25, 0.75], interpolation="linear")
    iqr = float(q3 - q1)
    limiar_exploratorio = float(q3 + multiplicador_iqr * iqr)

    resumo.update(
        {
            "valor_medio": float(valores.mean()),
            "valor_mediano": float(valores.median()),
            "valor_min": float(valores.min()),
            "valor_max": float(valores.max()),
            "q1": float(q1),
            "q3": float(q3),
            "iqr": iqr,
            "limiar_iqr_exploratorio": limiar_exploratorio,
        }
    )

    if n_valores_validos < min_amostra:
        resumo["status_amostra"] = "amostra_insuficiente"
        motivos.append(
            f"A amostra possui {n_valores_validos} valores válidos; "
            f"o mínimo configurado é {min_amostra}."
        )
    if n_valores_distintos < min_valores_distintos:
        if resumo["status_amostra"] not in {"amostra_insuficiente"}:
            resumo["status_amostra"] = "valores_distintos_insuficientes"
        motivos.append(
            f"A amostra possui {n_valores_distintos} valores distintos; "
            f"o mínimo configurado é {min_valores_distintos}."
        )
    if math.isclose(iqr, 0.0, abs_tol=1e-12):
        if resumo["status_amostra"] not in {
            "amostra_insuficiente",
            "valores_distintos_insuficientes",
        }:
            resumo["status_amostra"] = "dispersao_nula"
        motivos.append("O intervalo interquartil é zero e não sustenta uma sinalização.")

    if not motivos:
        resumo.update(
            {
                "status_amostra": "amostra_suficiente",
                "amostra_suficiente": True,
                "sinalizacao_habilitada": True,
                "limiar_iqr": limiar_exploratorio,
            }
        )

    return resumo


def sinalizar_sobrepreco(
    ano: int,
    descricao: str,
    *,
    model,
    engine,
    max_dist: float = 0.3,
    limite: int = 500,
    min_amostra: int = SOBREPRECO_MIN_AMOSTRA,
    multiplicador_iqr: float = SOBREPRECO_IQR_MULTIPLIER,
):
    # gera embedding da descrição (normalizada para maiúsculas, alinhado aos embeddings da base)
    descricao_norm = normalize_embedding_text(descricao)
    embedding_desc = model.encode([descricao_norm])[0].astype("float32").tolist()

    # monta vetor SQL no formato ARRAY[...]::vector
    embedding_sql = "ARRAY[" + ",".join(str(x) for x in embedding_desc) + "]::vector"

    # consulta no banco usando pgvector
    query = f"""
        SELECT e.idempenho, e.ano, e.ente, e.historico, 
               e.vlr_empenhado, e.elemdespesatce, e.dtempenho,
               emb.embedding <=> {embedding_sql} AS distancia
        FROM empenhos e
        JOIN empenho_embeddings emb USING (idempenho)
        WHERE e.ano = {ano}
          AND (emb.embedding <=> {embedding_sql}) <= {max_dist}
        ORDER BY distancia
        LIMIT {limite}
    """

    df = pd.read_sql(query, engine)

    if df.empty:
        return montar_resumo(
            ano,
            descricao,
            [],
            min_amostra=min_amostra,
            multiplicador_iqr=multiplicador_iqr,
        ), []

    # Renomear coluna dtempenho para data
    df = df.rename(columns={"dtempenho": "data"})

    # Calcular similaridade (1 - distância)
    df["similaridade"] = 1 - df["distancia"]

    registros = df.to_dict(orient="records")
    resumo = montar_resumo(
        ano,
        descricao,
        registros,
        min_amostra=min_amostra,
        multiplicador_iqr=multiplicador_iqr,
    )

    return resumo, registros


def filtrar_empenhos_com_llm(
    descricao: str,
    empenhos: list[dict],
    max_itens: int = 100,
    lang: str = "pt",
):
    if not openai_client or not OPENAI_API_KEY or not empenhos:
        return empenhos, None

    candidatos = [
        {
            "idempenho": e["idempenho"],
            "historico": e.get("historico", ""),
            "ente": e.get("ente", "")
        }
        for e in empenhos[:max_itens]
    ]

    language = lang if lang in {"en", "pt"} else "pt"
    prompt_templates = {
        "pt": (
            "Consulta do auditor: {consulta}\n\n"
            "Empenhos candidatos (JSON):\n{candidatos}\n\n"
            "Sua tarefa:\n"
            "1. Decida quais históricos descrevem contratações compatíveis com a consulta.\n"
            "2. Elimine falsos positivos óbvios (ex.: itens com materiais/serviços totalmente distintos).\n"
            "3. Considere apenas conhecimento geral e o próprio histórico informado.\n"
            "4. Produza um resumo breve explicando o critério utilizado.\n"
            "5. Responda OBRIGATORIAMENTE com um JSON válido sem texto extra, seguindo o formato a seguir (sem comentários, sem markdown):\n"
            "{{\n"
            '  "explicacao": "texto breve em pt-BR",\n'
            '  "filtrados": [\n'
            '     {{"idempenho": 123, "historico": "texto original", "motivo": "por que manteve"}}\n'
            "  ]\n"
            "}}\n"
            "Inclua apenas empenhos relevantes para a consulta."
        ),
        "en": (
            "Audit query: {consulta}\n\n"
            "Candidate commitments (JSON):\n{candidatos}\n\n"
            "Your task:\n"
            "1. Decide which histories describe procurements compatible with the query.\n"
            "2. Eliminate obvious false positives (e.g., items with completely different goods/services).\n"
            "3. Consider only general knowledge and the provided history.\n"
            "4. Provide a brief summary explaining the criteria used.\n"
            "5. Respond STRICTLY with valid JSON and no extra text, following this format (no comments, no markdown):\n"
            "{{\n"
            '  "explicacao": "brief text in English",\n'
            '  "filtrados": [\n'
            '     {{"idempenho": 123, "historico": "original text", "motivo": "why kept"}}\n'
            "  ]\n"
            "}}\n"
            "Include only commitments relevant to the query."
        ),
    }

    user_prompt = prompt_templates[language].format(
        consulta=descricao,
        candidatos=json.dumps(candidatos, ensure_ascii=False, indent=2),
    )

    system_prompt = (
        "Você é um auditor experiente. Seja conservador e responda apenas com JSON válido."
        if language == "pt"
        else "You are an experienced auditor. Be conservative and respond with valid JSON only."
    )

    try:
        response = openai_client.responses.create(
            model=OPENAI_FILTER_MODEL,
            input=[
                {
                    "role": "system",
                    "content": [
                        {
                            "type": "input_text",
                            "text": system_prompt
                        }
                    ]
                },
                {
                    "role": "user",
                    "content": [
                        {
                            "type": "input_text",
                            "text": user_prompt
                        }
                    ]
                }
            ]
        )

        extracted_chunks: list[str] = []

        # Alguns modelos expõem um helper output_text
        helper_text = getattr(response, "output_text", None)
        if isinstance(helper_text, list):
            extracted_chunks.extend(helper_text)
        elif isinstance(helper_text, str):
            extracted_chunks.append(helper_text)

        if not extracted_chunks:
            for item in getattr(response, "output", []) or []:
                # Pode vir como ResponseOutputText ou ResponseOutputMessage
                item_type = getattr(item, "type", "")
                if item_type == "output_text":
                    for chunk in getattr(item, "content", []) or []:
                        chunk_type = getattr(chunk, "type", "")
                        text_value = None
                        if isinstance(chunk, dict):
                            text_value = chunk.get("text")
                        else:
                            text_value = getattr(chunk, "text", None)
                        if text_value:
                            extracted_chunks.append(text_value)
                elif item_type == "message":
                    for message in getattr(item, "content", []) or []:
                        text_value = getattr(message, "text", None)
                        if text_value:
                            extracted_chunks.append(text_value)

        raw_json = "".join(filter(None, extracted_chunks)).strip()
        if raw_json.startswith("```"):
            raw_json = raw_json.strip("`")
            if raw_json.lower().startswith("json"):
                raw_json = raw_json[4:].strip()

        if not raw_json:
            raise ValueError("LLM não retornou texto para ser parseado.")

        parsed = json.loads(raw_json)
        if not isinstance(parsed, dict):
            raise ValueError("Resposta do LLM não é um objeto JSON.")

        ids_filtrados: set[int] = set()
        for item in parsed.get("filtrados", []) or []:
            if not isinstance(item, dict):
                continue
            idempenho = item.get("idempenho")
            if idempenho is None:
                continue
            try:
                idempenho_int = int(str(idempenho).strip())
            except (ValueError, TypeError):
                continue
            ids_filtrados.add(idempenho_int)

        empenhos_filtrados = []
        if ids_filtrados:
            for e in empenhos:
                try:
                    idempenho_val = int(e["idempenho"])
                except (ValueError, TypeError):
                    continue
                if idempenho_val in ids_filtrados:
                    empenhos_filtrados.append(e)

        return empenhos_filtrados, {
            "explicacao": parsed.get("explicacao", ""),
            "total_recebido": len(empenhos),
            "avaliados": len(candidatos),
            "retornados": len(empenhos_filtrados),
            "modelo": OPENAI_FILTER_MODEL,
            "aplicado": True
        }
    except Exception as exc:
        print(f"[LLM] Falha ao filtrar resultados: {exc}")
        fallback_message = (
            "Não foi possível aplicar o filtro inteligente. Mostrando todos os resultados."
            if language == "pt"
            else "Unable to apply the smart filter. Showing all results."
        )
        return empenhos, {
            "explicacao": fallback_message,
            "erro": str(exc),
            "aplicado": False
        }


def _overprice_active_schema() -> tuple[dict, str]:
    generation = require_active_generation()
    schema = generation["staging_schema"]
    if not ACTIVE_SCHEMA_PATTERN.fullmatch(schema):
        raise RuntimeError(f"Schema ativo inválido: {schema}")
    return generation, f'"{schema}"'


def _overprice_snapshot(year: int, generation: dict | None, schema: str) -> dict:
    with get_engine().connect() as connection:
        row = connection.execute(text(f"""
            SELECT indicador, ano, periodo_inicio, periodo_fim,
                   data_referencia, extraido_em, processado_em,
                   max_defasagem_dias, politica_versao,
                   registros_fonte, source_sha256, metadata
            FROM {schema}.indicador_snapshots
            WHERE indicador = 'sobrepreco' AND ano = :ano
        """), {"ano": year}).mappings().first()
    if row is None:
        raise HTTPException(
            status_code=404,
            detail=f"Snapshot territorial do sobrepreço de {year} não encontrado.",
        )
    payload = dict(row)
    payload.update({
        "run_id": generation["run_id"] if generation else None,
        "ativado_em": generation.get("activated_at") if generation else None,
        "persistido": True,
    })
    return calcular_frescor(payload)


@router.get("/api/sobrepreco/geografia/metadata")
def get_sobrepreco_geografico_metadata():
    generation, schema = _overprice_active_schema()
    with get_engine().connect() as connection:
        years = connection.execute(text(
            f"SELECT DISTINCT ano FROM {schema}.sobrepreco_geografico ORDER BY ano"
        )).scalars().all()
    return {
        "indicador": "sobrepreco",
        "anos": [int(year) for year in years],
        "metricas": OVERPRICE_GEOGRAPHY_METRICS,
        "versao_malha": VERSAO_MALHA,
        "municipios_malha": len(catalogo().municipios),
        "malha_url": "/api/sobrepreco/geografia/malha",
        "run_id": generation["run_id"] if generation else None,
    }


@router.get("/api/sobrepreco/geografia/malha")
def get_sobrepreco_geografico_malha():
    if not MALHA_PATH.exists():
        raise HTTPException(status_code=404, detail="Malha municipal não encontrada.")
    return FileResponse(
        MALHA_PATH,
        media_type="application/geo+json",
        headers={"Cache-Control": "public, max-age=86400"},
    )


def _overprice_geography_payload(year: int, metric: str) -> dict:
    definition = OVERPRICE_GEOGRAPHY_METRICS.get(metric)
    if definition is None:
        raise HTTPException(status_code=422, detail="Métrica territorial inválida.")
    generation, schema = _overprice_active_schema()
    with get_engine().connect() as connection:
        rows = connection.execute(text(f"""
            SELECT ano, codigo_ibge, nome_municipio, pivos_elegiveis,
                   pivos_com_referencia, pivos_amostra_suficiente,
                   sinalizacoes, valor_sinalizado, percentual_sinalizado,
                   data_referencia, metodo_versao, max_distance,
                   reference_limit, min_sample, min_distinct_values,
                   iqr_multiplier, processado_em
            FROM {schema}.sobrepreco_geografico
            WHERE ano = :ano ORDER BY nome_municipio
        """), {"ano": year}).mappings().all()
    if not rows:
        raise HTTPException(
            status_code=404,
            detail=f"Consolidado territorial do sobrepreço de {year} não encontrado.",
        )
    indexed = {str(row["codigo_ibge"]): dict(row) for row in rows}
    municipalities = []
    for code, municipality in sorted(
        catalogo().municipios.items(), key=lambda item: item[1].nome
    ):
        row = indexed.get(code)
        if row is None:
            item = {
                "codigo_ibge": code,
                "nome": municipality.nome,
                "uf": municipality.uf,
                "area_km2": municipality.area_km2,
                "pivos_elegiveis": 0,
                "pivos_com_referencia": 0,
                "pivos_amostra_suficiente": 0,
                "sinalizacoes": 0,
                "valor_sinalizado": 0.0,
                "percentual_sinalizado": None,
                "cobertura_amostra": None,
                "situacao": "sem_dados",
            }
        else:
            eligible = int(row["pivos_elegiveis"])
            sufficient = int(row["pivos_amostra_suficiente"])
            signals = int(row["sinalizacoes"])
            item = {
                "codigo_ibge": code,
                "nome": municipality.nome,
                "uf": municipality.uf,
                "area_km2": municipality.area_km2,
                "pivos_elegiveis": eligible,
                "pivos_com_referencia": int(row["pivos_com_referencia"]),
                "pivos_amostra_suficiente": sufficient,
                "sinalizacoes": signals,
                "valor_sinalizado": float(row["valor_sinalizado"]),
                "percentual_sinalizado": (
                    float(row["percentual_sinalizado"])
                    if row["percentual_sinalizado"] is not None else None
                ),
                "cobertura_amostra": sufficient * 100.0 / eligible if eligible else None,
                "situacao": (
                    "sem_dados" if not eligible else
                    "amostra_insuficiente" if not sufficient else
                    "com_sinalizacoes" if signals else
                    "zero_sinalizacoes"
                ),
            }
        item["valor_metrica"] = item[definition["campo"]]
        item["numerador_metrica"] = item[definition["campo_numerador"]]
        item["denominador_metrica"] = item[definition["campo_denominador"]]
        municipalities.append(item)
    snapshot = _overprice_snapshot(year, generation, schema)
    return {
        "indicador": "sobrepreco",
        "metrica": metric,
        "definicao_metrica": definition,
        "periodo": {"ano": year, "data_inicio": f"{year}-01-01", "data_fim": f"{year}-12-31"},
        "snapshot": snapshot,
        "processado_em": snapshot["processado_em"],
        "versao_malha": VERSAO_MALHA,
        "avisos": [
            "O valor sinalizado soma empenhos priorizados e não representa dano estimado."
        ],
        "municipios": municipalities,
    }


@router.get("/api/sobrepreco/geografia")
def get_sobrepreco_geografico(
    ano: int,
    metrica: str = Query("sinalizacoes"),
):
    return _overprice_geography_payload(ano, metrica)


@router.get("/api/sobrepreco/geografia/municipios/{codigo_ibge}/sinalizacoes")
def get_sobrepreco_geografico_sinalizacoes(
    codigo_ibge: str,
    ano: int,
    elemento: str | None = Query(default=None),
    credor: str | None = Query(default=None),
    idunid: int | None = Query(default=None),
    limite: int = Query(50, ge=1, le=500),
):
    municipality = catalogo().municipio(codigo_ibge)
    if not municipality:
        raise HTTPException(status_code=404, detail="Município não encontrado na malha adotada.")
    _, schema = _overprice_active_schema()
    filters = ["ano = :ano", "codigo_ibge = :codigo_ibge"]
    params = {"ano": ano, "codigo_ibge": codigo_ibge, "limite": limite}
    if elemento:
        filters.append("lower(elemdespesatce) = lower(:elemento)")
        params["elemento"] = elemento
    if credor:
        filters.append("credor ILIKE :credor")
        params["credor"] = f"%{credor}%"
    if idunid is not None:
        filters.append("idunid = :idunid")
        params["idunid"] = idunid
    with get_engine().connect() as connection:
        rows = connection.execute(text(f"""
            SELECT idempenho, ente, idunid, unidade, elemdespesatce, credor,
                   historico, data, valor, n_referencias, n_valores_distintos,
                   q1, mediana, q3, iqr, limiar_iqr, excesso_sobre_limiar,
                   distancia_min, distancia_max
            FROM {schema}.sobrepreco_geografico_sinalizacoes
            WHERE {' AND '.join(filters)}
            ORDER BY valor DESC, idempenho LIMIT :limite
        """), params).mappings().all()
    return {
        "codigo_ibge": codigo_ibge,
        "nome": municipality.nome,
        "ano": ano,
        "filtros": {"elemento": elemento, "credor": credor, "idunid": idunid},
        "sinalizacoes": jsonable_encoder([dict(row) for row in rows]),
    }


@router.get("/api/sobrepreco/geografia/municipios/{codigo_ibge}/serie")
def get_sobrepreco_geografico_serie(
    codigo_ibge: str,
    metrica: str = Query("sinalizacoes"),
):
    metric = OVERPRICE_GEOGRAPHY_METRICS.get(metrica)
    municipality = catalogo().municipio(codigo_ibge)
    if metric is None:
        raise HTTPException(status_code=422, detail="Métrica territorial inválida.")
    if not municipality:
        raise HTTPException(status_code=404, detail="Município não encontrado na malha adotada.")
    _, schema = _overprice_active_schema()
    expression = (
        "pivos_amostra_suficiente * 100.0 / NULLIF(pivos_elegiveis, 0)"
        if metrica == "cobertura_amostra" else metric["campo"]
    )
    with get_engine().connect() as connection:
        rows = connection.execute(text(f"""
            SELECT ano, {expression} AS valor,
                   CASE WHEN pivos_elegiveis = 0 THEN 'sem_dados'
                        WHEN pivos_amostra_suficiente = 0 THEN 'amostra_insuficiente'
                        WHEN sinalizacoes > 0 THEN 'com_sinalizacoes'
                        ELSE 'zero_sinalizacoes' END AS situacao
            FROM {schema}.sobrepreco_geografico
            WHERE codigo_ibge = :codigo_ibge ORDER BY ano
        """), {"codigo_ibge": codigo_ibge}).mappings().all()
    return {
        "codigo_ibge": codigo_ibge,
        "nome": municipality.nome,
        "metrica": metrica,
        "definicao_metrica": metric,
        "pontos": calcular_variacoes_serie([dict(row) for row in rows]),
        "avisos": [
            "O valor sinalizado soma empenhos priorizados e não representa dano estimado."
        ],
    }


# ======================================================
# Endpoint FastAPI
# ======================================================
@router.get("/api/sobrepreco")
def api_sobrepreco(
    request: Request,
    ano: int,
    descricao: str,
    max_dist: float = 0.6,  # aumentei o valor padrão
    limite: int = 500,
    lang: str = "pt",
    min_amostra: int | None = None,
    multiplicador_iqr: float | None = None,
):
    min_amostra_efetiva = (
        SOBREPRECO_MIN_AMOSTRA if min_amostra is None else min_amostra
    )
    multiplicador_efetivo = (
        SOBREPRECO_IQR_MULTIPLIER
        if multiplicador_iqr is None
        else multiplicador_iqr
    )

    if not MIN_AMOSTRA_PERMITIDA <= min_amostra_efetiva <= MAX_AMOSTRA_PERMITIDA:
        raise HTTPException(
            status_code=422,
            detail=(
                f"min_amostra deve estar entre {MIN_AMOSTRA_PERMITIDA} e "
                f"{MAX_AMOSTRA_PERMITIDA}."
            ),
        )
    if (
        not math.isfinite(multiplicador_efetivo)
        or not MIN_MULTIPLICADOR_IQR
        <= multiplicador_efetivo
        <= MAX_MULTIPLICADOR_IQR
    ):
        raise HTTPException(
            status_code=422,
            detail=(
                f"multiplicador_iqr deve estar entre {MIN_MULTIPLICADOR_IQR} e "
                f"{MAX_MULTIPLICADOR_IQR}."
            ),
        )

    resumo_total, empenhos_totais = sinalizar_sobrepreco(
        ano=ano,
        descricao=descricao,
        model=request.app.state.model,
        engine=request.app.state.engine,
        max_dist=max_dist,
        limite=limite,
        min_amostra=min_amostra_efetiva,
        multiplicador_iqr=multiplicador_efetivo,
    )

    filtro_llm = None
    empenhos_filtrados: list[dict] = []
    resumo_filtrado = None
    filtro_aplicado = False

    if empenhos_totais:
        empenhos_filtrados, filtro_llm = filtrar_empenhos_com_llm(
            descricao,
            empenhos_totais,
            lang=lang,
        )
        filtro_aplicado = bool(filtro_llm and not filtro_llm.get("erro") and filtro_llm.get("aplicado", True))
        if filtro_aplicado:
            resumo_filtrado = montar_resumo(
                ano,
                descricao,
                empenhos_filtrados,
                min_amostra=min_amostra_efetiva,
                multiplicador_iqr=multiplicador_efetivo,
            )
        else:
            empenhos_filtrados = []

    empenhos_exibidos = empenhos_filtrados if filtro_aplicado else empenhos_totais
    resumo_exibido = resumo_filtrado if filtro_aplicado and resumo_filtrado else resumo_total

    print(f"[DEBUG] Retornando {len(empenhos_exibidos)} resultados filtrados para '{descricao}' ({ano})")

    return {
        "resumo": jsonable_encoder(resumo_exibido),
        "resumo_bruto": jsonable_encoder(resumo_total),
        "resumo_filtrado": jsonable_encoder(resumo_filtrado),
        "empenhos": jsonable_encoder(empenhos_exibidos),
        "empenhos_originais": jsonable_encoder(empenhos_totais),
        "empenhos_filtrados": jsonable_encoder(empenhos_filtrados),
        "filtro_llm": jsonable_encoder(filtro_llm),
        "filtro_aplicado": filtro_aplicado
    }
