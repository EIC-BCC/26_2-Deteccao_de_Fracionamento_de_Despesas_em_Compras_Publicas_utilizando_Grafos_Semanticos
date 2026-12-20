export type MetricaGeografica =
  | "grupos"
  | "empenhos"
  | "valor"
  | "grupos_por_mil_empenhos"
  | "percentual_valor"
  | "cobertura"
  | "percentual_excluido_natureza";

export interface DefinicaoMetrica {
  rotulo: string;
  unidade: string;
  campo: string;
  campo_numerador: string;
  unidade_numerador: string;
  campo_denominador: string;
  unidade_denominador: string;
  requer_cobertura: boolean;
  escala: { minimo: number; maximo: number };
}

export interface MetodoEscalas {
  nome: string;
  descricao: string;
  anos_referencia: number[];
}

export interface GeografiaMetadata {
  indicadores: string[];
  anos: number[];
  metricas: Record<MetricaGeografica, DefinicaoMetrica>;
  metodo_escalas: MetodoEscalas;
  versao_malha: string;
  municipios_malha: number;
  minimo_empenhos: number;
  fonte_malha: string;
  malha_url: string;
}

export interface MunicipioIndicador {
  codigo_ibge: string;
  nome: string;
  uf: string;
  area_km2: number | null;
  grupos: number;
  empenhos_indiciados: number;
  valor_indiciado: number;
  jurisdicionados: number;
  total_recebidos: number | null;
  total_elegiveis: number | null;
  valor_elegivel: number | null;
  excluidos_natureza: number | null;
  base_natureza: number | null;
  grupos_por_mil_empenhos: number | null;
  percentual_valor_indiciado: number | null;
  percentual_excluido_natureza: number | null;
  suficiencia_dados: boolean;
  situacao: "com_indicios" | "zero_indicios" | "dados_insuficientes" | "sem_dados" | "cobertura_indisponivel";
  valor_metrica: number | null;
  numerador_metrica: number | null;
  denominador_metrica: number | null;
}

export type StatusAtualizacao =
  | "atual"
  | "proximo_do_limite"
  | "defasado"
  | "historico"
  | "indeterminado";

export interface SnapshotIndicador {
  run_id: string | null;
  indicador: "fracionamento" | "variabilidade" | "sobrepreco";
  ano: number;
  periodo_inicio: string | null;
  periodo_fim: string | null;
  data_referencia: string | null;
  modo_fonte: "recorte_historico" | "atualizacao_continua";
  descricao_fonte: string | null;
  periodo_observado_inicio: string | null;
  periodo_observado_fim: string | null;
  data_atualizacao_operacional: string | null;
  extraido_em: string | null;
  processado_em: string | null;
  ativado_em: string | null;
  max_defasagem_dias: number | null;
  politica_versao: string | null;
  idade_dados_dias: number | null;
  atualizacao_prevista_ate: string | null;
  status_atualizacao: StatusAtualizacao;
  registros_fonte: number | null;
  source_sha256: string | null;
  persistido: boolean;
}

export interface IndicadoresGeograficosResponse {
  indicador: "fracionamento";
  metrica: MetricaGeografica;
  definicao_metrica: DefinicaoMetrica;
  metodo_escalas: MetodoEscalas;
  periodo: { ano: number; data_inicio: string; data_fim: string };
  filtros: { elemento: string | null; credor: string | null; idunid: number | null };
  processado_em: string;
  snapshot: SnapshotIndicador;
  versao_malha: string;
  minimo_empenhos: number;
  cobertura_disponivel: boolean;
  avisos: string[];
  entes_nao_mapeados: string[];
  municipios: MunicipioIndicador[];
}

export interface GrupoGeografico {
  cluster_id: string;
  idunid: string;
  elemdespesatce: string;
  empenhos: number;
  valor: number;
  data_inicial: string;
  data_final: string;
  similaridade_minima: number | null;
  similaridade_maxima: number | null;
  credores: string[];
}

export interface GruposMunicipioResponse {
  codigo_ibge: string;
  nome: string;
  ano: number;
  total: number;
  limite: number;
  grupos: GrupoGeografico[];
}

export interface SerieMunicipioResponse {
  codigo_ibge: string;
  nome: string;
  metrica: MetricaGeografica;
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
