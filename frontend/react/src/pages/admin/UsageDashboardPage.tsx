import React, { useEffect, useMemo, useState } from "react";
import { Activity, AlertTriangle, Clock3, LogIn, Users } from "lucide-react";
import { useTranslation } from "../../context/LanguageContext";
import {
  fetchUsageCatalog,
  fetchUsageEvents,
  fetchUsageOverview,
  UsageEvent,
  UsageOverview,
} from "../../utils/usageAnalyticsApi";

const isoDate = (date: Date) =>
  new Intl.DateTimeFormat("en-CA", {
    timeZone: "America/Sao_Paulo",
    year: "numeric",
    month: "2-digit",
    day: "2-digit",
  }).format(date);

const EVENT_PAGE_SIZE = 50;

export const UsageDashboardPage: React.FC = () => {
  const { t, language } = useTranslation();
  const today = useMemo(() => new Date(), []);
  const initialStart = useMemo(() => {
    const value = new Date(today);
    value.setDate(value.getDate() - 29);
    return isoDate(value);
  }, [today]);
  const [startDate, setStartDate] = useState(initialStart);
  const [endDate, setEndDate] = useState(isoDate(today));
  const [userId, setUserId] = useState("");
  const [feature, setFeature] = useState("");
  const [status, setStatus] = useState("");
  const [features, setFeatures] = useState<string[]>([]);
  const [overview, setOverview] = useState<UsageOverview | null>(null);
  const [events, setEvents] = useState<UsageEvent[]>([]);
  const [totalEvents, setTotalEvents] = useState(0);
  const [eventOffset, setEventOffset] = useState(0);
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState<string | null>(null);

  const load = async (requestedOffset = 0) => {
    setLoading(true);
    setError(null);
    try {
      const filters = {
        startDate,
        endDate,
        userId: userId ? Number(userId) : undefined,
        feature: feature || undefined,
        status: (status || undefined) as "success" | "error" | undefined,
      };
      const [catalog, summary, eventPage] = await Promise.all([
        fetchUsageCatalog(),
        fetchUsageOverview(filters),
        fetchUsageEvents(filters, EVENT_PAGE_SIZE, requestedOffset),
      ]);
      setFeatures(catalog.features);
      setOverview(summary);
      setEvents(eventPage.items);
      setTotalEvents(eventPage.total);
      setEventOffset(eventPage.offset);
    } catch (err: any) {
      setError(err.message || t("usage.error"));
    } finally {
      setLoading(false);
    }
  };

  useEffect(() => {
    load(0);
    // A carga inicial deve ocorrer apenas uma vez; filtros são aplicados pelo botão.
  }, []);

  const featureLabel = (code: string) => t(`usage.features.${code}`, code);
  const formatDateTime = (value: string) =>
    new Intl.DateTimeFormat(language === "pt" ? "pt-BR" : "en-US", {
      dateStyle: "short",
      timeStyle: "medium",
      timeZone: "America/Sao_Paulo",
    }).format(new Date(value));
  const summary = overview?.summary;
  const maxDaily = Math.max(1, ...(overview?.daily.map((item) => item.events) || [1]));

  return (
    <main className="min-h-screen bg-slate-950 px-6 py-12 text-white">
      <div className="mx-auto max-w-7xl space-y-8">
        <header>
          <p className="text-xs font-semibold uppercase tracking-[0.4em] text-cyan-300">{t("usage.badge")}</p>
          <h1 className="mt-2 text-4xl font-semibold">{t("usage.title")}</h1>
          <p className="mt-3 max-w-3xl text-sm text-slate-300">{t("usage.subtitle")}</p>
        </header>

        <section className="grid gap-4 rounded-3xl border border-white/10 bg-white/5 p-5 md:grid-cols-5">
          <label className="text-sm text-slate-300">{t("usage.startDate")}
            <input type="date" value={startDate} onChange={(e) => setStartDate(e.target.value)} className="mt-2 w-full rounded-xl border border-white/10 bg-slate-900 px-3 py-2 text-white" />
          </label>
          <label className="text-sm text-slate-300">{t("usage.endDate")}
            <input type="date" value={endDate} onChange={(e) => setEndDate(e.target.value)} className="mt-2 w-full rounded-xl border border-white/10 bg-slate-900 px-3 py-2 text-white" />
          </label>
          <label className="text-sm text-slate-300">{t("usage.user")}
            <select value={userId} onChange={(e) => setUserId(e.target.value)} className="mt-2 w-full rounded-xl border border-white/10 bg-slate-900 px-3 py-2 text-white">
              <option value="">{t("usage.allUsers")}</option>
              {(overview?.by_user || []).filter((item) => item.user_id).map((item) => <option key={item.user_id!} value={item.user_id!}>{item.username}</option>)}
            </select>
          </label>
          <label className="text-sm text-slate-300">{t("usage.feature")}
            <select value={feature} onChange={(e) => setFeature(e.target.value)} className="mt-2 w-full rounded-xl border border-white/10 bg-slate-900 px-3 py-2 text-white">
              <option value="">{t("usage.allFeatures")}</option>
              {features.map((item) => <option key={item} value={item}>{featureLabel(item)}</option>)}
            </select>
          </label>
          <label className="text-sm text-slate-300">{t("usage.result")}
            <select value={status} onChange={(e) => setStatus(e.target.value)} className="mt-2 w-full rounded-xl border border-white/10 bg-slate-900 px-3 py-2 text-white">
              <option value="">{t("usage.allResults")}</option>
              <option value="success">{t("usage.success")}</option>
              <option value="error">{t("usage.errors")}</option>
            </select>
          </label>
          <button onClick={() => load(0)} className="rounded-full bg-cyan-400 px-5 py-2 text-sm font-semibold text-slate-950 hover:bg-cyan-300 md:col-span-5 md:justify-self-start">{t("usage.apply")}</button>
        </section>

        {error && <div className="rounded-2xl border border-rose-500/40 bg-rose-500/10 p-4 text-rose-200">{error}</div>}
        {loading ? <div className="text-slate-300">{t("common.loading")}</div> : <>
          <section className="grid gap-4 sm:grid-cols-2 lg:grid-cols-5">
            {[
              [Activity, t("usage.events"), summary?.total_events ?? 0],
              [Users, t("usage.activeUsers"), summary?.active_users ?? 0],
              [LogIn, t("usage.logins"), summary?.successful_logins ?? 0],
              [Clock3, t("usage.averageTime"), `${Number(summary?.average_duration_ms || 0).toLocaleString(language === "pt" ? "pt-BR" : "en-US")} ms`],
              [AlertTriangle, t("usage.errorEvents"), summary?.error_events ?? 0],
            ].map(([Icon, label, value]: any) => <div key={label} className="rounded-2xl border border-white/10 bg-white/5 p-5"><Icon className="h-5 w-5 text-cyan-300" /><p className="mt-3 text-xs uppercase tracking-wide text-slate-400">{label}</p><p className="mt-1 text-2xl font-semibold">{value}</p></div>)}
          </section>

          <section className="grid gap-6 lg:grid-cols-2">
            <div className="rounded-3xl border border-white/10 bg-white/5 p-6">
              <h2 className="text-lg font-semibold">{t("usage.dailyActivity")}</h2>
              <div className="mt-5 flex h-52 items-end gap-2 overflow-x-auto">
                {(overview?.daily || []).map((item) => <div key={item.day} className="flex min-w-[34px] flex-1 flex-col items-center justify-end gap-2" title={`${item.day}: ${item.events}`}><span className="text-xs text-slate-300">{item.events}</span><div className="w-full rounded-t bg-cyan-400/80" style={{ height: `${Math.max(4, item.events / maxDaily * 150)}px` }} /><span className="-rotate-45 whitespace-nowrap text-[10px] text-slate-400">{item.day.slice(5)}</span></div>)}
                {!overview?.daily.length && <p className="self-center text-sm text-slate-400">{t("usage.empty")}</p>}
              </div>
            </div>
            <div className="rounded-3xl border border-white/10 bg-white/5 p-6">
              <h2 className="text-lg font-semibold">{t("usage.byFeature")}</h2>
              <div className="mt-4 space-y-3">{(overview?.by_feature || []).map((item) => <div key={item.feature_code} className="flex items-center justify-between rounded-xl bg-slate-900/60 px-4 py-3"><div><p className="font-medium">{featureLabel(item.feature_code)}</p><p className="text-xs text-slate-400">{item.active_users} {t("usage.usersShort")} · {item.errors} {t("usage.errorsShort")}</p></div><strong>{item.events}</strong></div>)}</div>
            </div>
          </section>

          <section className="rounded-3xl border border-white/10 bg-white/5 p-6">
            <h2 className="text-lg font-semibold">{t("usage.recentEvents")}</h2>
            <p className="mt-1 text-sm text-slate-400">{t("usage.showingRange", "", {
              start: totalEvents ? eventOffset + 1 : 0,
              end: Math.min(eventOffset + events.length, totalEvents),
              total: totalEvents,
            })}</p>
            <div className="mt-4 overflow-auto"><table className="w-full min-w-[850px] text-sm"><thead className="text-left text-xs uppercase text-slate-400"><tr><th className="p-3">{t("usage.when")}</th><th className="p-3">{t("usage.user")}</th><th className="p-3">{t("usage.feature")}</th><th className="p-3">{t("usage.action")}</th><th className="p-3">HTTP</th><th className="p-3">{t("usage.duration")}</th></tr></thead><tbody className="divide-y divide-white/10">{events.map((item) => <tr key={item.id}><td className="p-3 text-slate-300">{formatDateTime(item.occurred_at)}</td><td className="p-3">{item.username}</td><td className="p-3">{featureLabel(item.feature_code)}</td><td className="p-3 text-slate-300">{item.action_code}</td><td className={`p-3 ${item.response_status >= 400 ? "text-rose-300" : "text-emerald-300"}`}>{item.response_status}</td><td className="p-3 text-slate-300">{Number(item.duration_ms).toLocaleString()} ms</td></tr>)}</tbody></table></div>
            <div className="mt-5 flex items-center justify-end gap-3">
              <button
                type="button"
                onClick={() => load(Math.max(0, eventOffset - EVENT_PAGE_SIZE))}
                disabled={loading || eventOffset === 0}
                className="rounded-full border border-white/15 px-4 py-2 text-sm disabled:cursor-not-allowed disabled:opacity-40"
              >{t("usage.previous")}</button>
              <button
                type="button"
                onClick={() => load(eventOffset + EVENT_PAGE_SIZE)}
                disabled={loading || eventOffset + events.length >= totalEvents}
                className="rounded-full border border-white/15 px-4 py-2 text-sm disabled:cursor-not-allowed disabled:opacity-40"
              >{t("usage.next")}</button>
            </div>
          </section>

          <p className="text-xs text-slate-500">{t("usage.privacyNote")}</p>
        </>}
      </div>
    </main>
  );
};
