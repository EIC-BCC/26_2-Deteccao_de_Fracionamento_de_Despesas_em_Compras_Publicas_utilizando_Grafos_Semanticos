import { Empenhos3DResponse } from "../pages/visualizacao3D/types";
import { EmpenhoDetalhe } from "../pages/fracionamento/types";
import { getAuthHeaders } from "./auth";
import {
  GeografiaMetadata,
  GruposMunicipioResponse,
  IndicadoresGeograficosResponse,
  MetricaGeografica,
  SerieMunicipioResponse,
} from "../pages/geografia/types";
import {
  GruposVariabilidadeGeograficaResponse,
  MetricaVariabilidadeGeografica,
  SerieVariabilidadeGeograficaResponse,
  VariabilidadeGeograficaMetadata,
  VariabilidadeGeograficaResponse,
} from "../pages/variabilidade/geographyTypes";
import {
  MetricaSobreprecoGeografico,
  SerieSobreprecoGeograficoResponse,
  SinalizacoesSobreprecoGeograficoResponse,
  SobreprecoGeograficoMetadata,
  SobreprecoGeograficoResponse,
} from "../pages/sobrepreco/geographyTypes";

const API_BASE_URL = process.env.REACT_APP_API_BASE_URL || "http://localhost:8000";

async function fetchJson<T>(url: string): Promise<T> {
  const response = await fetch(url, {
    credentials: "include",
    headers: { ...getAuthHeaders() },
  });
  if (!response.ok) {
    let detail = `HTTP ${response.status}`;
    try {
      const body = await response.json();
      detail = body.detail || body.error || detail;
    } catch (_) {
      // Mantém a mensagem HTTP quando a resposta não for JSON.
    }
    throw new Error(detail);
  }
  return response.json();
}

export const fetchGeografiaMetadata = () =>
  fetchJson<GeografiaMetadata>(`${API_BASE_URL}/api/indicadores-geograficos/metadata`);

export const fetchMalhaMunicipal = () =>
  fetchJson<any>(`${API_BASE_URL}/api/indicadores-geograficos/malha`);

export const fetchIndicadoresGeograficos = (
  ano: number,
  metrica: MetricaGeografica,
  filtros: { elemento?: string; credor?: string; idunid?: string; dataInicio?: string; dataFim?: string }
) => {
  const params = new URLSearchParams({ ano: String(ano), metrica });
  if (filtros.elemento) params.set("elemento", filtros.elemento);
  if (filtros.credor) params.set("credor", filtros.credor);
  if (filtros.idunid) params.set("idunid", filtros.idunid);
  if (filtros.dataInicio) params.set("data_inicio", filtros.dataInicio);
  if (filtros.dataFim) params.set("data_fim", filtros.dataFim);
  return fetchJson<IndicadoresGeograficosResponse>(
    `${API_BASE_URL}/api/indicadores-geograficos?${params.toString()}`
  );
};

export const fetchGruposGeograficos = (
  codigoIbge: string,
  ano: number,
  filtros: { elemento?: string; credor?: string; idunid?: string; dataInicio?: string; dataFim?: string }
) => {
  const params = new URLSearchParams({ ano: String(ano), limite: "50" });
  if (filtros.elemento) params.set("elemento", filtros.elemento);
  if (filtros.credor) params.set("credor", filtros.credor);
  if (filtros.idunid) params.set("idunid", filtros.idunid);
  if (filtros.dataInicio) params.set("data_inicio", filtros.dataInicio);
  if (filtros.dataFim) params.set("data_fim", filtros.dataFim);
  return fetchJson<GruposMunicipioResponse>(
    `${API_BASE_URL}/api/indicadores-geograficos/municipios/${codigoIbge}/grupos?${params.toString()}`
  );
};

export const fetchSerieGeografica = (
  codigoIbge: string,
  metrica: MetricaGeografica,
  filtros: { elemento?: string; credor?: string; idunid?: string }
) => {
  const params = new URLSearchParams({ metrica });
  if (filtros.elemento) params.set("elemento", filtros.elemento);
  if (filtros.credor) params.set("credor", filtros.credor);
  if (filtros.idunid) params.set("idunid", filtros.idunid);
  return fetchJson<SerieMunicipioResponse>(
    `${API_BASE_URL}/api/indicadores-geograficos/municipios/${codigoIbge}/serie?${params.toString()}`
  );
};

export const fetchVariabilidadeGeograficaMetadata = () =>
  fetchJson<VariabilidadeGeograficaMetadata>(
    `${API_BASE_URL}/api/variabilidade-semantica/geografia/metadata`
  );

export const fetchMalhaVariabilidade = () =>
  fetchJson<any>(`${API_BASE_URL}/api/variabilidade-semantica/geografia/malha`);

export const fetchVariabilidadeGeografica = (
  ano: number,
  metrica: MetricaVariabilidadeGeografica
) => fetchJson<VariabilidadeGeograficaResponse>(
  `${API_BASE_URL}/api/variabilidade-semantica/geografia?${new URLSearchParams({ ano: String(ano), metrica })}`
);

export const fetchGruposVariabilidadeGeografica = (codigoIbge: string, ano: number) =>
  fetchJson<GruposVariabilidadeGeograficaResponse>(
    `${API_BASE_URL}/api/variabilidade-semantica/geografia/municipios/${codigoIbge}/grupos?ano=${ano}`
  );

export const fetchSerieVariabilidadeGeografica = (
  codigoIbge: string,
  metrica: MetricaVariabilidadeGeografica
) => fetchJson<SerieVariabilidadeGeograficaResponse>(
  `${API_BASE_URL}/api/variabilidade-semantica/geografia/municipios/${codigoIbge}/serie?metrica=${metrica}`
);

export const fetchSobreprecoGeograficoMetadata = () =>
  fetchJson<SobreprecoGeograficoMetadata>(
    `${API_BASE_URL}/api/sobrepreco/geografia/metadata`
  );

export const fetchMalhaSobrepreco = () =>
  fetchJson<any>(`${API_BASE_URL}/api/sobrepreco/geografia/malha`);

export const fetchSobreprecoGeografico = (
  ano: number,
  metrica: MetricaSobreprecoGeografico
) => fetchJson<SobreprecoGeograficoResponse>(
  `${API_BASE_URL}/api/sobrepreco/geografia?${new URLSearchParams({ ano: String(ano), metrica })}`
);

export const fetchSinalizacoesSobreprecoGeografico = (
  codigoIbge: string,
  ano: number
) => fetchJson<SinalizacoesSobreprecoGeograficoResponse>(
  `${API_BASE_URL}/api/sobrepreco/geografia/municipios/${codigoIbge}/sinalizacoes?ano=${ano}`
);

export const fetchSerieSobreprecoGeografico = (
  codigoIbge: string,
  metrica: MetricaSobreprecoGeografico
) => fetchJson<SerieSobreprecoGeograficoResponse>(
  `${API_BASE_URL}/api/sobrepreco/geografia/municipios/${codigoIbge}/serie?metrica=${metrica}`
);

export async function fetchAllEmpenhos3D(
  elemdespesatce: string,
  ente: string,
  unidade: string,
  limit = 500,
  offset = 0,
  signal?: AbortSignal
): Promise<Empenhos3DResponse> {
  const payload = { elemdespesatce, ente, unidade, limit, offset };
  const response = await fetch(`${API_BASE_URL}/api/empenhos-3d`, {
    method: "POST",
    credentials: "include",
    headers: { "Content-Type": "application/json", ...getAuthHeaders(true) },
    body: JSON.stringify(payload),
    signal,
  });
  if (!response.ok) {
    let detail = `HTTP ${response.status}`;
    try {
      const body = await response.json();
      detail = body.detail || detail;
    } catch (_) {
      // Mantém a mensagem HTTP quando o corpo não puder ser interpretado.
    }
    throw new Error(detail);
  }
  return response.json();
}

export type AutoCompleteType = 1 | 2 | 3;
export type AutoCompleteSuggestion = { best_match: string; score: number };
export type UnidadesCatalog = { [ente: string]: [string, string][] };

export function fetchAutoComplete(
  query: string,
  type: 1,
  unidade: string,
  signal?: AbortSignal
): Promise<UnidadesCatalog>;
export function fetchAutoComplete(
  query: string,
  type: 2 | 3,
  unidade: string,
  signal?: AbortSignal
): Promise<AutoCompleteSuggestion[]>;
export async function fetchAutoComplete(
  query: string,
  type: AutoCompleteType,
  unidade: string,
  signal?: AbortSignal
): Promise<UnidadesCatalog | AutoCompleteSuggestion[]> {
  const normalizedLength = query.trim().replace(/\s+/g, " ").length;
  const minimumLength = type === 2 ? 2 : type === 3 ? 3 : 0;
  if (normalizedLength < minimumLength) return [];

  const payload = { consulta: query, tipo: type, unidade };
  const response = await fetch(`${API_BASE_URL}/api/auto-filling`, {
    method: "POST",
    credentials: "include",
    headers: { "Content-Type": "application/json", ...getAuthHeaders(true) },
    body: JSON.stringify(payload),
    signal,
  });

  if (!response.ok) {
    let detail = `HTTP ${response.status}`;
    try {
      const body = await response.json();
      detail = body.detail || detail;
    } catch (_) {
      // Mantém a mensagem HTTP quando o corpo não puder ser interpretado.
    }
    throw new Error(detail);
  }
  return response.json();
}



export const fetchFracionamentos = async (idunid: string, cluster_id: string, ano: string) => {

    try {
      const payload = { idunid: idunid, cluster_id: cluster_id, ano: ano };
      const response = await fetch(`${API_BASE_URL}/api/fracionamentos`, {
        method: "POST",
        credentials: "include",
        headers: { "Content-Type": "application/json", ...getAuthHeaders(true) },
        body: JSON.stringify(payload),
      });

      const data = await response.json();  
      return data;

    } catch (err) {
      console.error("Erro ao buscar tabela .csv:", err);
      return err;
    } 
  };

export interface VariabilidadeSemanticaItem {
  group_key: string | number;
  group_label?: string | null;
  cnpjraiz: string;
  n_empenhos: number;
  semantic_variability: number | null;
  mean_date: string | null;
  total_value: number | null;
}

export interface VariabilidadeEmpenhoItem {
  id: number;
  idempenho: string;
  ente: string | null;
  idorgao: string | number | null;
  unidade: string | null;
  idunid: string | number | null;
  credor: string | null;
  cnpjraiz: string | null;
  elemdespesatce: string | null;
  dtempenho: string | null;
  vlr_empenhado: number | null;
  historico: string | null;
}

export const fetchVariabilidadeSemantica = async (
  groupBy: "ente" | "jurisdicionado",
  minN: number,
  maxN: number,
  limit: number,
  offset: number,
  groupKey?: string,
  cnpjraiz?: string
): Promise<VariabilidadeSemanticaItem[]> => {
  try {
    const params = new URLSearchParams({
      group_by: groupBy,
      min_n: String(minN),
      max_n: String(maxN),
      limit: String(limit),
      offset: String(offset),
    });
    if (groupKey) params.set("group_key", groupKey);
    if (cnpjraiz) params.set("cnpjraiz", cnpjraiz);
    const response = await fetch(`${API_BASE_URL}/api/variabilidade-semantica?${params.toString()}`, {
      credentials: "include",
      headers: { ...getAuthHeaders() },
    });
    if (!response.ok) throw new Error("Erro ao buscar variabilidade semântica.");
    return await response.json();
  } catch (err) {
    console.error("Erro ao buscar variabilidade semântica:", err);
    return [];
  }
};

export const fetchVariabilidadeEmpenhos = async (
  groupBy: "ente" | "jurisdicionado",
  groupKey: string,
  cnpjraiz: string,
  limit: number,
  offset: number,
  orderBy: "dtempenho" | "vlr_empenhado" | "idempenho" = "dtempenho",
  orderDir: "asc" | "desc" = "desc"
): Promise<VariabilidadeEmpenhoItem[]> => {
  try {
    const params = new URLSearchParams({
      group_by: groupBy,
      group_key: groupKey,
      cnpjraiz,
      limit: String(limit),
      offset: String(offset),
      order_by: orderBy,
      order_dir: orderDir,
    });
    const response = await fetch(`${API_BASE_URL}/api/variabilidade-semantica/empenhos?${params.toString()}`, {
      credentials: "include",
      headers: { ...getAuthHeaders() },
    });
    if (!response.ok) throw new Error("Erro ao buscar empenhos do grupo.");
    return await response.json();
  } catch (err) {
    console.error("Erro ao buscar empenhos do grupo:", err);
    return [];
  }
};

  export const fetchEmpenhoDetalhe = async (idempenho: string): Promise<EmpenhoDetalhe | null> => {
    try {
      const response = await fetch(`${API_BASE_URL}/api/empenhos/${idempenho}`, {
        credentials: "include",
        headers: { ...getAuthHeaders() },
      });
      if (!response.ok) throw new Error("Erro ao carregar detalhes do empenho");
      return await response.json();
    } catch (err) {
      console.error("Erro ao buscar detalhe do empenho:", err);
      return null;
    }
  };
