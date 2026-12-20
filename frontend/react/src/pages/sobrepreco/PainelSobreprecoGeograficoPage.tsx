import React, { useEffect, useMemo, useState } from "react";
import Plot from "react-plotly.js";
import { ArrowLeft, Map } from "lucide-react";
import { Link } from "react-router-dom";
import { useTranslation } from "../../context/LanguageContext";
import {
  fetchMalhaSobrepreco,
  fetchSerieSobreprecoGeografico,
  fetchSinalizacoesSobreprecoGeografico,
  fetchSobreprecoGeografico,
  fetchSobreprecoGeograficoMetadata,
} from "../../utils/dataFetcher";
import { formatCurrencyBR, formatIntegerBR, formatNumberBR } from "../../utils/formatters";
import { SnapshotStatus } from "../geografia/SnapshotStatus";
import {
  MetricaSobreprecoGeografico,
  SerieSobreprecoGeograficoResponse,
  SinalizacoesSobreprecoGeograficoResponse,
  SobreprecoGeograficoMetadata,
  SobreprecoGeograficoResponse,
} from "./geographyTypes";

export const PainelSobreprecoGeograficoPage: React.FC = () => {
  const { t } = useTranslation();
  const [metadata, setMetadata] = useState<SobreprecoGeograficoMetadata | null>(null);
  const [malha, setMalha] = useState<any>(null);
  const [ano, setAno] = useState<number | null>(null);
  const [metrica, setMetrica] = useState<MetricaSobreprecoGeografico>("sinalizacoes");
  const [resultado, setResultado] = useState<SobreprecoGeograficoResponse | null>(null);
  const [selecionado, setSelecionado] = useState<string | null>(null);
  const [detalhes, setDetalhes] = useState<SinalizacoesSobreprecoGeograficoResponse | null>(null);
  const [serie, setSerie] = useState<SerieSobreprecoGeograficoResponse | null>(null);
  const [erro, setErro] = useState<string | null>(null);
  const [loading, setLoading] = useState(true);

  useEffect(() => {
    Promise.all([fetchSobreprecoGeograficoMetadata(), fetchMalhaSobrepreco()])
      .then(([meta, geojson]) => {
        setMetadata(meta);
        setMalha(geojson);
        setAno(meta.anos.length ? Math.max(...meta.anos) : null);
      })
      .catch((error) => setErro(error instanceof Error ? error.message : String(error)))
      .finally(() => setLoading(false));
  }, []);

  useEffect(() => {
    if (ano === null) return;
    setLoading(true);
    fetchSobreprecoGeografico(ano, metrica)
      .then((data) => {
        setResultado(data);
        setSelecionado((current) => current && data.municipios.some((item) => item.codigo_ibge === current) ? current : null);
      })
      .catch((error) => setErro(error instanceof Error ? error.message : String(error)))
      .finally(() => setLoading(false));
  }, [ano, metrica]);

  useEffect(() => {
    if (!selecionado || ano === null) {
      setDetalhes(null);
      setSerie(null);
      return;
    }
    Promise.all([
      fetchSinalizacoesSobreprecoGeografico(selecionado, ano),
      fetchSerieSobreprecoGeografico(selecionado, metrica),
    ]).then(([items, history]) => {
      setDetalhes(items);
      setSerie(history);
    }).catch((error) => setErro(error instanceof Error ? error.message : String(error)));
  }, [selecionado, ano, metrica]);

  const ranking = useMemo(() => [...(resultado?.municipios || [])].sort((a, b) =>
    (b.valor_metrica ?? -1) - (a.valor_metrica ?? -1)
  ), [resultado]);

  const traces = useMemo(() => {
    if (!resultado || !malha) return [];
    const rows = resultado.municipios.filter((item) => item.valor_metrica !== null);
    return [{
      type: "choropleth",
      geojson: malha,
      featureidkey: "properties.codigo_ibge",
      locations: rows.map((item) => item.codigo_ibge),
      z: rows.map((item) => item.valor_metrica),
      zmin: resultado.definicao_metrica.escala.minimo,
      zmax: resultado.definicao_metrica.escala.maximo,
      text: rows.map((item) => item.nome),
      customdata: rows.map((item) => [
        formatNumberBR(item.valor_metrica || 0),
        formatIntegerBR(item.sinalizacoes),
        formatIntegerBR(item.pivos_amostra_suficiente),
      ]),
      colorscale: [[0, "#fef3c7"], [0.5, "#f59e0b"], [1, "#7c2d12"]],
      marker: { line: { color: "#0f172a", width: 0.7 } },
      hovertemplate: `<b>%{text}</b><br>%{customdata[0]}<br>${t("overpricing.geography.signals")}: %{customdata[1]}<br>${t("overpricing.geography.sufficient")}: %{customdata[2]}<extra></extra>`,
    } as any];
  }, [resultado, malha, t]);

  const selected = resultado?.municipios.find((item) => item.codigo_ibge === selecionado);

  return <div className="min-h-screen bg-slate-950 px-6 py-12 text-white">
    <div className="mx-auto max-w-7xl space-y-6">
      <header>
        <Link to="/sobrepreco" className="inline-flex items-center gap-2 text-sm text-amber-300"><ArrowLeft className="h-4 w-4" />{t("overpricing.geography.back")}</Link>
        <p className="mt-6 text-xs font-semibold uppercase tracking-[0.35em] text-amber-300">{t("overpricing.badge")}</p>
        <h1 className="mt-2 text-4xl font-semibold">{t("overpricing.geography.title")}</h1>
        <p className="mt-2 max-w-3xl text-slate-300">{t("overpricing.geography.subtitle")}</p>
      </header>

      <section className="flex flex-wrap gap-4 rounded-2xl border border-white/10 bg-white/5 p-5">
        <label className="text-sm text-slate-300">{t("geography.year")}<select value={ano ?? ""} onChange={(e) => setAno(Number(e.target.value))} className="ml-3 rounded-lg bg-slate-800 p-2 text-white">{metadata?.anos.map((value) => <option key={value}>{value}</option>)}</select></label>
        <label className="text-sm text-slate-300">{t("geography.metric")}<select value={metrica} onChange={(e) => setMetrica(e.target.value as MetricaSobreprecoGeografico)} className="ml-3 rounded-lg bg-slate-800 p-2 text-white">{metadata && Object.keys(metadata.metricas).map((key) => <option key={key} value={key}>{t(`overpricing.geography.metrics.${key}`)}</option>)}</select></label>
      </section>

      {erro && <div className="rounded-xl border border-red-400/30 bg-red-400/10 p-4 text-red-100">{erro}</div>}
      {resultado && <SnapshotStatus snapshot={resultado.snapshot} />}

      <section className="grid gap-6 lg:grid-cols-[1.5fr_0.8fr]">
        <div className="min-h-[560px] rounded-2xl border border-white/10 bg-white/5 p-4">
          {loading ? <p className="p-8 text-slate-400">{t("common.loading")}</p> : <Plot data={traces} layout={{ geo: { fitbounds: "locations", visible: false, bgcolor: "rgba(0,0,0,0)" }, paper_bgcolor: "rgba(0,0,0,0)", margin: { l: 0, r: 0, t: 0, b: 0 }, font: { color: "#cbd5e1" }, clickmode: "event+select" } as any} config={{ responsive: true, displaylogo: false }} useResizeHandler style={{ width: "100%", height: "540px" }} onClick={(event) => setSelecionado(String((event.points[0] as any)?.location || ""))} />}
        </div>
        <div className="max-h-[600px] overflow-auto rounded-2xl border border-white/10 bg-white/5 p-4">
          <h2 className="mb-3 flex items-center gap-2 text-lg font-semibold"><Map className="h-5 w-5" />{t("overpricing.geography.ranking")}</h2>
          {ranking.map((item, index) => <button key={item.codigo_ibge} onClick={() => setSelecionado(item.codigo_ibge)} className={`mb-2 flex w-full items-center justify-between rounded-lg p-3 text-left ${selecionado === item.codigo_ibge ? "bg-amber-400/20" : "bg-white/5 hover:bg-white/10"}`}><span><span className="mr-2 text-slate-500">{index + 1}</span>{item.nome}</span><strong>{item.valor_metrica === null ? "—" : metrica === "valor_sinalizado" ? formatCurrencyBR(item.valor_metrica) : formatNumberBR(item.valor_metrica)}</strong></button>)}
        </div>
      </section>

      {selected && <section className="space-y-5 rounded-2xl border border-white/10 bg-white/5 p-6">
        <div><h2 className="text-2xl font-semibold">{selected.nome}</h2><p className="text-sm text-slate-400">{formatIntegerBR(selected.sinalizacoes)} {t("overpricing.geography.signals")} · {formatIntegerBR(selected.pivos_amostra_suficiente)} {t("overpricing.geography.sufficient")}</p></div>
        {serie && <Plot data={[{ x: serie.pontos.map((item) => item.ano), y: serie.pontos.map((item) => item.valor), type: "scatter", mode: "lines+markers", line: { color: "#f59e0b" } }]} layout={{ paper_bgcolor: "rgba(0,0,0,0)", plot_bgcolor: "rgba(0,0,0,0)", font: { color: "#cbd5e1" }, margin: { l: 55, r: 20, t: 20, b: 40 }, xaxis: { dtick: 1 }, yaxis: { gridcolor: "rgba(148,163,184,.15)" } } as any} config={{ responsive: true, displaylogo: false }} useResizeHandler style={{ width: "100%", height: "260px" }} />}
        <div className="grid gap-3 md:grid-cols-2">{detalhes?.sinalizacoes.map((item) => <article key={item.idempenho} className="rounded-xl bg-slate-900/70 p-4"><div className="flex justify-between gap-3"><strong>{item.credor || item.idempenho}</strong><span className="text-amber-200">{formatCurrencyBR(item.valor)}</span></div><p className="mt-2 text-xs text-slate-400">{item.elemdespesatce} · {formatIntegerBR(item.n_referencias)} {t("overpricing.geography.references")}</p><p className="mt-2 text-sm text-slate-300">{t("overpricing.geography.threshold")}: {formatCurrencyBR(item.limiar_iqr)}</p></article>)}</div>
      </section>}

      {resultado && <footer className="rounded-xl border border-white/10 bg-white/5 p-4 text-xs text-slate-400">{t("overpricing.geography.methodNote")}</footer>}
    </div>
  </div>;
};
