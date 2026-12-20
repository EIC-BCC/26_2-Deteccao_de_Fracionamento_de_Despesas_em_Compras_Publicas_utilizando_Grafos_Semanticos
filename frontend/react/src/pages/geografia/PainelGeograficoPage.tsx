import React, { FormEvent, useEffect, useMemo, useState } from "react";
import Plot from "react-plotly.js";
import { AlertTriangle, Download, ExternalLink, Map, Minus, Search, TrendingDown, TrendingUp } from "lucide-react";
import { Link } from "react-router-dom";
import { useTranslation } from "../../context/LanguageContext";
import { SnapshotStatus } from "./SnapshotStatus";
import {
  fetchGeografiaMetadata,
  fetchGruposGeograficos,
  fetchIndicadoresGeograficos,
  fetchMalhaMunicipal,
  fetchSerieGeografica,
} from "../../utils/dataFetcher";
import { formatCurrencyBR, formatIntegerBR, formatNumberBR } from "../../utils/formatters";
import { trackClientUsage } from "../../utils/usageAnalyticsApi";
import {
  GeografiaMetadata,
  GruposMunicipioResponse,
  IndicadoresGeograficosResponse,
  MetricaGeografica,
  MunicipioIndicador,
  SerieMunicipioResponse,
} from "./types";

type Filtros = {
  elemento: string;
  credor: string;
  idunid: string;
  dataInicio: string;
  dataFim: string;
};

const FILTROS_VAZIOS: Filtros = { elemento: "", credor: "", idunid: "", dataInicio: "", dataFim: "" };

function formatarMetrica(valor: number | null, metrica: MetricaGeografica): string {
  if (valor === null || valor === undefined) return "—";
  if (metrica === "valor") return formatCurrencyBR(valor);
  if (metrica === "percentual_valor" || metrica === "percentual_excluido_natureza") {
    return `${formatNumberBR(valor)}%`;
  }
  if (metrica === "grupos_por_mil_empenhos") return formatNumberBR(valor);
  return formatIntegerBR(valor);
}

function formatarComUnidade(valor: number | null, unidade: string): string {
  if (valor === null || valor === undefined) return "—";
  if (unidade === "BRL") return formatCurrencyBR(valor);
  if (unidade === "%") return `${formatNumberBR(valor)}%`;
  return `${formatIntegerBR(valor)} ${unidade}`;
}

function escaparCsv(valor: unknown): string {
  const texto = String(valor ?? "");
  return `"${texto.replace(/"/g, '""')}"`;
}

export const PainelGeograficoPage: React.FC = () => {
  const { language, t } = useTranslation();
  const [metadata, setMetadata] = useState<GeografiaMetadata | null>(null);
  const [malha, setMalha] = useState<any>(null);
  const [ano, setAno] = useState<number | null>(null);
  const [metrica, setMetrica] = useState<MetricaGeografica>("grupos");
  const [filtrosEdicao, setFiltrosEdicao] = useState<Filtros>(FILTROS_VAZIOS);
  const [filtros, setFiltros] = useState<Filtros>(FILTROS_VAZIOS);
  const [resultado, setResultado] = useState<IndicadoresGeograficosResponse | null>(null);
  const [selecionado, setSelecionado] = useState<string | null>(null);
  const [grupos, setGrupos] = useState<GruposMunicipioResponse | null>(null);
  const [serie, setSerie] = useState<SerieMunicipioResponse | null>(null);
  const [loading, setLoading] = useState(true);
  const [loadingDetalhe, setLoadingDetalhe] = useState(false);
  const [erro, setErro] = useState<string | null>(null);

  useEffect(() => {
    Promise.all([fetchGeografiaMetadata(), fetchMalhaMunicipal()])
      .then(([meta, geojson]) => {
        setMetadata(meta);
        setMalha(geojson);
        setAno(meta.anos.length ? Math.max(...meta.anos) : null);
      })
      .catch((err) => setErro(err instanceof Error ? err.message : t("geography.loadError")))
      .finally(() => setLoading(false));
  }, [t]);

  useEffect(() => {
    if (ano === null) return;
    let ativo = true;
    setLoading(true);
    setErro(null);
    fetchIndicadoresGeograficos(ano, metrica, filtros)
      .then((dados) => {
        if (!ativo) return;
        setResultado(dados);
        setSelecionado((atual) =>
          atual && dados.municipios.some((m) => m.codigo_ibge === atual) ? atual : null
        );
      })
      .catch((err) => ativo && setErro(err instanceof Error ? err.message : t("geography.loadError")))
      .finally(() => ativo && setLoading(false));
    return () => { ativo = false; };
  }, [ano, metrica, filtros, t]);

  useEffect(() => {
    if (!selecionado || ano === null) {
      setGrupos(null);
      setSerie(null);
      return;
    }
    let ativo = true;
    setLoadingDetalhe(true);
    Promise.all([
      fetchGruposGeograficos(selecionado, ano, filtros),
      fetchSerieGeografica(selecionado, metrica, filtros),
    ])
      .then(([lista, historico]) => {
        if (!ativo) return;
        setGrupos(lista);
        setSerie(historico);
      })
      .catch((err) => ativo && setErro(err instanceof Error ? err.message : t("geography.detailError")))
      .finally(() => ativo && setLoadingDetalhe(false));
    return () => { ativo = false; };
  }, [selecionado, ano, metrica, filtros, t]);

  const ranking = useMemo(() => {
    if (!resultado) return [];
    return [...resultado.municipios].sort((a, b) => {
      if (a.valor_metrica === null) return 1;
      if (b.valor_metrica === null) return -1;
      return b.valor_metrica - a.valor_metrica || a.nome.localeCompare(b.nome, "pt-BR");
    });
  }, [resultado]);

  const municipioSelecionado = useMemo(
    () => resultado?.municipios.find((m) => m.codigo_ibge === selecionado) || null,
    [resultado, selecionado]
  );

  const comparacaoAnual = useMemo(() => {
    if (!serie || ano === null) return null;
    const ponto = serie.pontos.find((item) => item.ano === ano);
    if (!ponto || ponto.valor === null || ponto.ano_referencia === null || ponto.variacao_absoluta === null) {
      return null;
    }
    const direcao = ponto.variacao_absoluta > 0 ? "aumento" : ponto.variacao_absoluta < 0 ? "reducao" : "estavel";
    return {
      ...ponto,
      ano_referencia: ponto.ano_referencia,
      variacao_absoluta: ponto.variacao_absoluta,
      direcao,
    };
  }, [serie, ano]);

  const resumo = useMemo(() => {
    const municipios = resultado?.municipios || [];
    return {
      municipiosComIndicios: municipios.filter((item) => item.grupos > 0).length,
      grupos: municipios.reduce((total, item) => total + item.grupos, 0),
      valor: municipios.reduce((total, item) => total + item.valor_indiciado, 0),
    };
  }, [resultado]);

  const dadosMapa = useMemo(() => {
    if (!resultado || !malha) return [];
    const definicao = resultado.definicao_metrica;
    const processadoEm = new Date(resultado.processado_em).toLocaleString(
      language === "pt" ? "pt-BR" : "en-US"
    );
    const comValor = resultado.municipios.filter((item) => item.valor_metrica !== null);
    const semValor = resultado.municipios.filter((item) => item.valor_metrica === null);
    const tracePrincipal: any = {
      type: "choropleth",
      geojson: malha,
      featureidkey: "properties.codigo_ibge",
      locations: comValor.map((item) => item.codigo_ibge),
      z: comValor.map((item) => item.valor_metrica),
      zauto: false,
      zmin: definicao.escala.minimo,
      zmax: definicao.escala.maximo,
      text: comValor.map((item) => item.nome),
      customdata: comValor.map((item) => [
        formatarMetrica(item.valor_metrica, metrica),
        formatarComUnidade(item.numerador_metrica, definicao.unidade_numerador),
        formatarComUnidade(item.denominador_metrica, definicao.unidade_denominador),
        processadoEm,
        t(`geography.status.${item.situacao}`),
      ]),
      colorscale: [
        [0, "#fef3c7"],
        [0.25, "#fbbf24"],
        [0.5, "#f97316"],
        [0.75, "#dc2626"],
        [1, "#881337"],
      ],
      marker: { line: { color: "#0f172a", width: 0.7 } },
      colorbar: { title: resultado.definicao_metrica.unidade, thickness: 14, tickfont: { color: "#cbd5e1" }, titlefont: { color: "#cbd5e1" } },
      hovertemplate:
        "<b>%{text}</b><br>" +
        `${t(`geography.metrics.${metrica}`)}: %{customdata[0]}<br>` +
        `${t("geography.numerator")}: %{customdata[1]}<br>` +
        `${t("geography.denominator")}: %{customdata[2]}<br>` +
        `${t("geography.statusLabel")}: %{customdata[4]}<br>` +
        `${t("geography.processedAt")}: %{customdata[3]}<extra></extra>`,
    };
    if (!semValor.length) return [tracePrincipal];
    const traceSemDados: any = {
      type: "choropleth",
      geojson: malha,
      featureidkey: "properties.codigo_ibge",
      locations: semValor.map((item) => item.codigo_ibge),
      z: semValor.map(() => 0),
      text: semValor.map((item) => item.nome),
      customdata: semValor.map((item) => [t(`geography.status.${item.situacao}`), processadoEm]),
      colorscale: [[0, "#334155"], [1, "#334155"]],
      showscale: false,
      marker: { line: { color: "#0f172a", width: 0.7 } },
      hovertemplate:
        `<b>%{text}</b><br>${t("geography.noComparableData")}<br>` +
        `${t("geography.statusLabel")}: %{customdata[0]}<br>` +
        `${t("geography.processedAt")}: %{customdata[1]}<extra></extra>`,
    };
    return [tracePrincipal, traceSemDados];
  }, [resultado, malha, metrica, language, t]);

  const quantidadeSaturada = useMemo(() => {
    if (!resultado) return 0;
    return resultado.municipios.filter(
      (item) => item.valor_metrica !== null && item.valor_metrica > resultado.definicao_metrica.escala.maximo
    ).length;
  }, [resultado]);

  const aplicarFiltros = (event: FormEvent) => {
    event.preventDefault();
    setSelecionado(null);
    setFiltros({ ...filtrosEdicao });
  };

  const limparFiltros = () => {
    setFiltrosEdicao(FILTROS_VAZIOS);
    setFiltros(FILTROS_VAZIOS);
    setSelecionado(null);
  };

  const exportarRanking = () => {
    if (!resultado) return;
    const cabecalho = [
      "codigo_ibge", "municipio", "metrica", "valor_metrica", "grupos",
      "empenhos_indiciados", "valor_indiciado", "total_recebidos", "total_elegiveis", "situacao",
    ];
    const linhas = ranking.map((item) => [
      item.codigo_ibge, item.nome, resultado.metrica, item.valor_metrica, item.grupos,
      item.empenhos_indiciados, item.valor_indiciado, item.total_recebidos, item.total_elegiveis, item.situacao,
    ]);
    const csv = [cabecalho, ...linhas].map((linha) => linha.map(escaparCsv).join(";")).join("\n");
    const url = URL.createObjectURL(new Blob(["\uFEFF", csv], { type: "text/csv;charset=utf-8" }));
    const link = document.createElement("a");
    link.href = url;
    link.download = `nemesis_indicadores_geograficos_${resultado.periodo.ano}_${resultado.metrica}.csv`;
    link.click();
    URL.revokeObjectURL(url);
    void trackClientUsage("fracionamento_geografico.exportar_csv").catch(() => undefined);
  };

  const statusLabel = (item: MunicipioIndicador) => t(`geography.status.${item.situacao}`);
  const optionStyle = { color: "#0f172a", backgroundColor: "#e2e8f0" };

  return (
    <div className="min-h-screen bg-slate-950 px-4 py-10 text-white sm:px-8">
      <div className="mx-auto max-w-7xl space-y-6">
        <header className="flex flex-wrap items-end justify-between gap-4">
          <div>
            <p className="text-xs font-semibold uppercase tracking-[0.35em] text-sky-300">{t("geography.badge")}</p>
            <h1 className="mt-2 text-4xl font-semibold">{t("geography.title")}</h1>
            <p className="mt-2 max-w-3xl text-sm text-slate-300">{t("geography.subtitle")}</p>
          </div>
          {metadata && <span className="rounded-full border border-white/10 bg-white/5 px-4 py-2 text-xs text-slate-300">{metadata.versao_malha}</span>}
        </header>

        <form onSubmit={aplicarFiltros} className="grid gap-4 rounded-2xl border border-white/10 bg-white/5 p-5 lg:grid-cols-6">
          <label className="text-sm text-slate-300">
            {t("geography.year")}
            <select value={ano ?? ""} onChange={(e) => { setAno(Number(e.target.value)); setFiltrosEdicao((atual) => ({ ...atual, dataInicio: "", dataFim: "" })); setFiltros((atual) => ({ ...atual, dataInicio: "", dataFim: "" })); }} className="mt-2 w-full rounded-xl border border-white/10 bg-slate-900 p-3 text-white">
              {(metadata?.anos || []).map((item) => <option key={item} value={item} style={optionStyle}>{item}</option>)}
            </select>
          </label>
          <label className="text-sm text-slate-300 lg:col-span-2">
            {t("geography.metric")}
            <select value={metrica} onChange={(e) => setMetrica(e.target.value as MetricaGeografica)} className="mt-2 w-full rounded-xl border border-white/10 bg-slate-900 p-3 text-white">
              {metadata && (Object.entries(metadata.metricas) as Array<[MetricaGeografica, any]>).map(([codigo]) => (
                <option key={codigo} value={codigo} style={optionStyle}>{t(`geography.metrics.${codigo}`)}</option>
              ))}
            </select>
          </label>
          <label className="text-sm text-slate-300">
            {t("geography.jurisdictionId")}
            <input inputMode="numeric" value={filtrosEdicao.idunid} onChange={(e) => setFiltrosEdicao({ ...filtrosEdicao, idunid: e.target.value.replace(/\D/g, "") })} placeholder={t("geography.jurisdictionIdPlaceholder")} className="mt-2 w-full rounded-xl border border-white/10 bg-slate-900 p-3 text-white placeholder:text-slate-500" />
          </label>
          <label className="text-sm text-slate-300">
            {t("geography.element")}
            <input value={filtrosEdicao.elemento} onChange={(e) => setFiltrosEdicao({ ...filtrosEdicao, elemento: e.target.value })} placeholder={t("geography.elementPlaceholder")} className="mt-2 w-full rounded-xl border border-white/10 bg-slate-900 p-3 text-white placeholder:text-slate-500" />
          </label>
          <label className="text-sm text-slate-300 lg:col-span-2">
            {t("geography.supplier")}
            <input value={filtrosEdicao.credor} onChange={(e) => setFiltrosEdicao({ ...filtrosEdicao, credor: e.target.value })} placeholder={t("geography.supplierPlaceholder")} className="mt-2 w-full rounded-xl border border-white/10 bg-slate-900 p-3 text-white placeholder:text-slate-500" />
          </label>
          <label className="text-sm text-slate-300">
            {t("geography.startDate")}
            <input type="date" min={ano ? `${ano}-01-01` : undefined} max={ano ? `${ano}-12-31` : undefined} value={filtrosEdicao.dataInicio} onChange={(e) => setFiltrosEdicao({ ...filtrosEdicao, dataInicio: e.target.value })} className="mt-2 w-full rounded-xl border border-white/10 bg-slate-900 p-3 text-white" />
          </label>
          <label className="text-sm text-slate-300">
            {t("geography.endDate")}
            <input type="date" min={ano ? `${ano}-01-01` : undefined} max={ano ? `${ano}-12-31` : undefined} value={filtrosEdicao.dataFim} onChange={(e) => setFiltrosEdicao({ ...filtrosEdicao, dataFim: e.target.value })} className="mt-2 w-full rounded-xl border border-white/10 bg-slate-900 p-3 text-white" />
          </label>
          <div className="flex items-end gap-2 lg:col-span-4">
            <button type="submit" className="flex items-center gap-2 rounded-full bg-sky-400 px-5 py-3 text-sm font-semibold text-slate-950 hover:bg-sky-300"><Search className="h-4 w-4" />{t("geography.apply")}</button>
            <button type="button" onClick={limparFiltros} className="rounded-full border border-white/20 px-5 py-3 text-sm font-semibold hover:border-white/40">{t("geography.clear")}</button>
          </div>
        </form>

        {erro && <div className="rounded-xl border border-red-400/30 bg-red-400/10 p-4 text-sm text-red-200">{erro}</div>}
        {resultado?.avisos.map((aviso) => (
          <div key={aviso} className="flex items-start gap-3 rounded-xl border border-amber-300/20 bg-amber-300/10 p-4 text-sm text-amber-100"><AlertTriangle className="mt-0.5 h-4 w-4 shrink-0" />{aviso}</div>
        ))}
        {resultado && <SnapshotStatus snapshot={resultado.snapshot} />}

        <section className="grid gap-4 sm:grid-cols-3">
          <div className="rounded-2xl border border-white/10 bg-white/5 p-5"><p className="text-xs uppercase tracking-wide text-slate-400">{t("geography.municipalitiesWithFindings")}</p><p className="mt-2 text-3xl font-semibold">{formatIntegerBR(resumo.municipiosComIndicios)}</p></div>
          <div className="rounded-2xl border border-white/10 bg-white/5 p-5"><p className="text-xs uppercase tracking-wide text-slate-400">{t("geography.totalGroups")}</p><p className="mt-2 text-3xl font-semibold">{formatIntegerBR(resumo.grupos)}</p></div>
          <div className="rounded-2xl border border-white/10 bg-white/5 p-5"><p className="text-xs uppercase tracking-wide text-slate-400">{t("geography.associatedValue")}</p><p className="mt-2 text-3xl font-semibold text-amber-200">{formatCurrencyBR(resumo.valor)}</p></div>
        </section>

        <section className="grid gap-6 xl:grid-cols-[1.6fr_0.9fr]">
          <div className="overflow-hidden rounded-2xl border border-white/10 bg-slate-900/70 p-3 shadow-xl">
            <div className="flex flex-wrap items-start justify-between gap-2 px-3 pt-2">
              <div>
                <h2 className="flex items-center gap-2 text-lg font-semibold"><Map className="h-5 w-5 text-sky-300" />{t("geography.mapTitle")}</h2>
                {resultado && (
                  <p className="mt-1 text-xs text-slate-400">
                    {t("geography.fixedScale", undefined, {
                      minimum: formatarMetrica(resultado.definicao_metrica.escala.minimo, metrica),
                      maximum: formatarMetrica(resultado.definicao_metrica.escala.maximo, metrica),
                    })}
                    {quantidadeSaturada > 0 && ` ${t("geography.saturatedValues", undefined, { count: quantidadeSaturada })}`}
                  </p>
                )}
              </div>
              {loading && <span className="text-xs text-slate-400">{t("common.loading")}</span>}
            </div>
            {malha && resultado && (
              <Plot
                data={dadosMapa as any}
                layout={{
                  autosize: true,
                  height: 610,
                  margin: { l: 0, r: 0, t: 10, b: 0 },
                  paper_bgcolor: "rgba(0,0,0,0)",
                  plot_bgcolor: "rgba(0,0,0,0)",
                  geo: { fitbounds: "locations", visible: false, bgcolor: "rgba(0,0,0,0)" },
                  font: { color: "#e2e8f0" },
                  clickmode: "event+select",
                } as any}
                config={{ responsive: true, displaylogo: false, locale: "pt-BR" }}
                useResizeHandler
                style={{ width: "100%", height: "610px" }}
                onClick={(event: any) => setSelecionado(String(event.points?.[0]?.location || ""))}
              />
            )}
          </div>

          <div className="rounded-2xl border border-white/10 bg-white/5 p-5">
            <div className="flex items-center justify-between gap-3"><div><p className="text-xs uppercase tracking-wide text-slate-400">{t("geography.ranking")}</p><h2 className="text-xl font-semibold">{resultado ? t(`geography.metrics.${resultado.metrica}`) : "—"}</h2></div><button onClick={exportarRanking} disabled={!resultado} className="flex items-center gap-2 rounded-full border border-white/20 px-3 py-2 text-xs font-semibold hover:border-white/40 disabled:opacity-40"><Download className="h-4 w-4" />CSV</button></div>
            <div className="mt-4 max-h-[560px] overflow-auto">
              <table className="w-full text-sm">
                <thead className="sticky top-0 bg-slate-900 text-xs uppercase text-slate-400"><tr><th className="px-2 py-3 text-left">#</th><th className="px-2 py-3 text-left">{t("geography.municipality")}</th><th className="px-2 py-3 text-right">{t("geography.value")}</th></tr></thead>
                <tbody>{ranking.map((item, index) => <tr key={item.codigo_ibge} onClick={() => setSelecionado(item.codigo_ibge)} className={`cursor-pointer border-t border-white/5 hover:bg-white/10 ${selecionado === item.codigo_ibge ? "bg-sky-400/10" : ""}`}><td className="px-2 py-3 text-slate-500">{index + 1}</td><td className="px-2 py-3"><p className="font-medium text-white">{item.nome}</p><p className="text-xs text-slate-500">{statusLabel(item)}</p></td><td className="px-2 py-3 text-right font-semibold">{formatarMetrica(item.valor_metrica, metrica)}</td></tr>)}</tbody>
              </table>
            </div>
          </div>
        </section>

        {municipioSelecionado && (
          <section className="space-y-5 rounded-2xl border border-sky-300/20 bg-sky-300/5 p-5">
            <div className="flex flex-wrap items-start justify-between gap-4"><div><p className="text-xs uppercase tracking-wide text-sky-200">{t("geography.selectedMunicipality")}</p><h2 className="text-2xl font-semibold">{municipioSelecionado.nome}</h2><p className="mt-1 text-sm text-slate-400">IBGE {municipioSelecionado.codigo_ibge} · {statusLabel(municipioSelecionado)}</p></div><button onClick={() => setSelecionado(null)} className="rounded-full border border-white/20 px-4 py-2 text-sm">{t("common.close")}</button></div>
            <div className="grid gap-3 sm:grid-cols-2 lg:grid-cols-5">
              {[
                [t("geography.groups"), formatIntegerBR(municipioSelecionado.grupos)],
                [t("geography.commitments"), formatIntegerBR(municipioSelecionado.empenhos_indiciados)],
                [t("geography.associatedValue"), formatCurrencyBR(municipioSelecionado.valor_indiciado)],
                [t("geography.received"), municipioSelecionado.total_recebidos === null ? "—" : formatIntegerBR(municipioSelecionado.total_recebidos)],
                [t("geography.eligible"), municipioSelecionado.total_elegiveis === null ? "—" : formatIntegerBR(municipioSelecionado.total_elegiveis)],
              ].map(([rotulo, valor]) => <div key={rotulo} className="rounded-xl bg-slate-900/70 p-4"><p className="text-xs text-slate-400">{rotulo}</p><p className="mt-1 text-lg font-semibold">{valor}</p></div>)}
            </div>

            {comparacaoAnual && (
              <div className="flex flex-wrap items-center gap-4 rounded-xl border border-white/10 bg-slate-900/70 p-4">
                <div className={`flex h-10 w-10 items-center justify-center rounded-full ${comparacaoAnual.direcao === "aumento" ? "bg-amber-400/15 text-amber-300" : comparacaoAnual.direcao === "reducao" ? "bg-sky-400/15 text-sky-300" : "bg-slate-400/15 text-slate-300"}`}>
                  {comparacaoAnual.direcao === "aumento" ? <TrendingUp aria-hidden="true" /> : comparacaoAnual.direcao === "reducao" ? <TrendingDown aria-hidden="true" /> : <Minus aria-hidden="true" />}
                </div>
                <div>
                  <p className="text-xs uppercase tracking-wide text-slate-400">{t("geography.comparisonWith", undefined, { year: comparacaoAnual.ano_referencia })}</p>
                  <p className="mt-1 font-semibold">
                    {t(`geography.${comparacaoAnual.direcao}`)}: {formatarMetrica(Math.abs(comparacaoAnual.variacao_absoluta), metrica)}
                    {comparacaoAnual.variacao_percentual !== null && ` (${formatNumberBR(Math.abs(comparacaoAnual.variacao_percentual))}%)`}
                  </p>
                </div>
              </div>
            )}

            {serie && serie.pontos.some((p) => p.valor !== null) && (
              <div className="rounded-xl bg-slate-900/70 p-3">
                <h3 className="px-2 pt-2 text-sm font-semibold">{t("geography.timeSeries")}</h3>
                <Plot data={[{ type: "scatter", mode: "lines+markers", x: serie.pontos.map((p) => p.ano), y: serie.pontos.map((p) => p.valor), line: { color: "#38bdf8", width: 3 }, marker: { size: 8 } } as any]} layout={{ autosize: true, height: 260, margin: { l: 55, r: 20, t: 20, b: 40 }, paper_bgcolor: "rgba(0,0,0,0)", plot_bgcolor: "rgba(15,23,42,.4)", font: { color: "#cbd5e1" }, xaxis: { dtick: 1, gridcolor: "rgba(148,163,184,.15)" }, yaxis: { gridcolor: "rgba(148,163,184,.15)" } } as any} config={{ responsive: true, displaylogo: false }} useResizeHandler style={{ width: "100%", height: "260px" }} />
              </div>
            )}

            <div>
              <div className="flex items-end justify-between gap-3"><div><h3 className="text-lg font-semibold">{t("geography.priorityGroups")}</h3><p className="text-sm text-slate-400">{grupos ? t("geography.groupsShown", undefined, { shown: grupos.grupos.length, total: grupos.total }) : t("common.loading")}</p></div></div>
              {loadingDetalhe && <p className="mt-4 text-sm text-slate-400">{t("common.loading")}</p>}
              <div className="mt-3 grid gap-3 lg:grid-cols-2">
                {grupos?.grupos.map((grupo) => {
                  const params = new URLSearchParams({ ente: municipioSelecionado.nome, idunid: grupo.idunid, ano: String(ano), cluster_id: grupo.cluster_id });
                  return <div key={`${grupo.idunid}-${grupo.cluster_id}`} className="rounded-xl border border-white/10 bg-slate-900/70 p-4"><div className="flex items-start justify-between gap-3"><div><p className="text-xs uppercase text-slate-400">{t("geography.group")} {grupo.cluster_id}</p><p className="mt-1 font-semibold">{grupo.elemdespesatce}</p></div><p className="font-semibold text-amber-200">{formatCurrencyBR(grupo.valor)}</p></div><p className="mt-2 text-xs text-slate-400">{formatIntegerBR(grupo.empenhos)} {t("geography.commitmentsLower")} · idunid {grupo.idunid}</p><p className="mt-2 line-clamp-2 text-xs text-slate-300">{grupo.credores.join(" · ") || "—"}</p><Link to={`/tabela_fracionamento?${params.toString()}`} className="mt-3 inline-flex items-center gap-2 text-sm font-semibold text-sky-300 hover:text-sky-200">{t("geography.openGroup")}<ExternalLink className="h-4 w-4" /></Link></div>;
                })}
              </div>
            </div>
          </section>
        )}

        <footer className="rounded-xl border border-white/10 bg-white/5 p-4 text-xs leading-relaxed text-slate-400">
          {t("geography.disclaimer")}{resultado && ` ${t("geography.processedAt")}: ${new Date(resultado.processado_em).toLocaleString(language === "pt" ? "pt-BR" : "en-US")}. ${resultado.snapshot.data_referencia ? t("geography.referenceDate", undefined, { date: new Date(`${resultado.snapshot.data_referencia}T00:00:00`).toLocaleDateString(language === "pt" ? "pt-BR" : "en-US") }) : t("geography.referenceDateUnavailable")}`}
        </footer>
      </div>
    </div>
  );
};
