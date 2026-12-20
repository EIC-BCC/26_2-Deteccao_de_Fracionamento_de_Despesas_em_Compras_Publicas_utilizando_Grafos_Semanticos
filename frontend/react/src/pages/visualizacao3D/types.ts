export interface Empenho3DItem {
  id: string;
  descricao: string;
  elemdespesatce: string;
  credor?: string;
  dt_empenho?: string;
  vlr_empenho?: string;
  x: number;
  y: number;
  z: number;
  var_x: number;
  var_y: number;
  var_z: number;
  color?: string;

}

export interface Empenhos3DPagination {
  limit: number;
  offset: number;
  total: number;
  has_more: boolean;
  next_offset: number | null;
}

export interface Empenhos3DResponse {
  items: Empenho3DItem[];
  pagination: Empenhos3DPagination;
}
