import { SnapshotIndicador } from "../geografia/types";

export type MetricaSobreprecoGeografico =
  | "sinalizacoes"
  | "valor_sinalizado"
  | "percentual_sinalizado"
  | "cobertura_amostra";

export interface SobreprecoGeograficoMetadata {
  indicador: "sobrepreco";
  anos: number[];
  metricas: Record<MetricaSobreprecoGeografico, any>;
  versao_malha: string;
  municipios_malha: number;
  malha_url: string;
  run_id: string | null;
}

export interface MunicipioSobreprecoGeografico {
  codigo_ibge: string;
  nome: string;
  pivos_elegiveis: number;
  pivos_com_referencia: number;
  pivos_amostra_suficiente: number;
  sinalizacoes: number;
  valor_sinalizado: number;
  percentual_sinalizado: number | null;
  cobertura_amostra: number | null;
  situacao: string;
  valor_metrica: number | null;
}

export interface SobreprecoGeograficoResponse {
  indicador: "sobrepreco";
  metrica: MetricaSobreprecoGeografico;
  definicao_metrica: any;
  snapshot: SnapshotIndicador;
  processado_em: string;
  avisos: string[];
  municipios: MunicipioSobreprecoGeografico[];
}

export interface SinalizacaoSobreprecoGeografico {
  idempenho: string;
  ente: string;
  elemdespesatce: string;
  credor: string | null;
  historico: string | null;
  data: string | null;
  valor: number;
  n_referencias: number;
  n_valores_distintos: number;
  mediana: number;
  limiar_iqr: number;
  excesso_sobre_limiar: number;
}

export interface SinalizacoesSobreprecoGeograficoResponse {
  codigo_ibge: string;
  nome: string;
  ano: number;
  sinalizacoes: SinalizacaoSobreprecoGeografico[];
}

export interface SerieSobreprecoGeograficoResponse {
  codigo_ibge: string;
  nome: string;
  metrica: MetricaSobreprecoGeografico;
  pontos: Array<{ ano: number; valor: number | null; situacao: string }>;
  avisos: string[];
}
