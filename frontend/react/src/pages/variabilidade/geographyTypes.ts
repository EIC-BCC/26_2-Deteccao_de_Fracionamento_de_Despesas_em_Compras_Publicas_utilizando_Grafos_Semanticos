import { DefinicaoMetrica, SnapshotIndicador, StatusAtualizacao } from "../geografia/types";

export type MetricaVariabilidadeGeografica =
  | "variabilidade_media"
  | "grupos_analisados"
  | "cobertura_embeddings";

export interface VariabilidadeGeograficaMetadata {
  indicador: "variabilidade";
  anos: number[];
  metricas: Record<MetricaVariabilidadeGeografica, DefinicaoMetrica>;
  versao_malha: string;
  municipios_malha: number;
  malha_url: string;
  run_id: string | null;
}

export interface MunicipioVariabilidade {
  codigo_ibge: string;
  nome: string;
  uf: string;
  area_km2: number | null;
  grupos_analisados: number;
  empenhos_analisados: number;
  pares_analisados: number;
  variabilidade_media: number | null;
  total_empenhos: number;
  total_com_embedding: number;
  cobertura_embeddings: number | null;
  situacao: "com_resultados" | "sem_grupos_elegiveis" | "sem_dados";
  valor_metrica: number | null;
  numerador_metrica: number | null;
  denominador_metrica: number | null;
}

export interface VariabilidadeGeograficaResponse {
  indicador: "variabilidade";
  metrica: MetricaVariabilidadeGeografica;
  definicao_metrica: DefinicaoMetrica;
  periodo: { ano: number; data_inicio: string; data_fim: string };
  snapshot: SnapshotIndicador & { indicador: "variabilidade"; status_atualizacao: StatusAtualizacao };
  processado_em: string;
  versao_malha: string;
  avisos: string[];
  municipios: MunicipioVariabilidade[];
}

export interface GrupoVariabilidadeGeografica {
  ente: string;
  cnpjraiz: string;
  n_empenhos: number;
  pares: number;
  variabilidade: number;
  data_media: string | null;
  data_referencia: string | null;
  valor_total: number | null;
}

export interface GruposVariabilidadeGeograficaResponse {
  codigo_ibge: string;
  nome: string;
  ano: number;
  grupos: GrupoVariabilidadeGeografica[];
}

export interface SerieVariabilidadeGeograficaResponse {
  codigo_ibge: string;
  nome: string;
  metrica: MetricaVariabilidadeGeografica;
  definicao_metrica: DefinicaoMetrica;
  pontos: Array<{
    ano: number;
    valor: number | null;
    situacao: string;
    ano_referencia: number | null;
    variacao_absoluta: number | null;
    variacao_percentual: number | null;
  }>;
  avisos: string[];
}
