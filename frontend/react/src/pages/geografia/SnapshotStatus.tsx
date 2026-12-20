import React from "react";
import { AlertTriangle, Info } from "lucide-react";
import { useTranslation } from "../../context/LanguageContext";
import { SnapshotIndicador } from "./types";

const formatDate = (value: string, language: string) =>
  new Date(`${value.slice(0, 10)}T00:00:00`).toLocaleDateString(
    language === "pt" ? "pt-BR" : "en-US",
  );

export const SnapshotStatus: React.FC<{ snapshot: SnapshotIndicador }> = ({ snapshot }) => {
  const { language, t } = useTranslation();
  if (snapshot.status_atualizacao === "atual") return null;

  if (snapshot.status_atualizacao === "historico") {
    const inicio = snapshot.periodo_observado_inicio;
    const fim = snapshot.periodo_observado_fim;
    return (
      <div className="flex items-start gap-3 rounded-xl border border-sky-300/20 bg-sky-300/10 p-4 text-sm text-sky-100" role="status">
        <Info className="mt-0.5 h-4 w-4 shrink-0" />
        <div>
          <p className="font-semibold">{t("geography.freshness.historico")}</p>
          {snapshot.descricao_fonte && <p className="mt-1 text-xs opacity-90">{snapshot.descricao_fonte}</p>}
          {inicio && fim && <p className="mt-1 text-xs opacity-90">{t("geography.observedPeriod", undefined, {
            start: formatDate(inicio, language), end: formatDate(fim, language),
          })}</p>}
          {(!inicio || !fim) && snapshot.data_referencia && (
            <p className="mt-1 text-xs opacity-90">{t("geography.lastCommitmentDate", undefined, {
              date: formatDate(snapshot.data_referencia, language),
            })}</p>
          )}
          <p className="mt-1 text-xs opacity-90">{t("geography.historicalNoSchedule")}</p>
        </div>
      </div>
    );
  }

  const severe = snapshot.status_atualizacao === "defasado";
  return (
    <div className={`flex items-start gap-3 rounded-xl border p-4 text-sm ${severe ? "border-red-300/30 bg-red-400/10 text-red-100" : "border-amber-300/20 bg-amber-300/10 text-amber-100"}`} role="status">
      <AlertTriangle className="mt-0.5 h-4 w-4 shrink-0" />
      <div>
        <p className="font-semibold">{t(`geography.freshness.${snapshot.status_atualizacao}`)}</p>
        <p className="mt-1 text-xs opacity-90">
          {snapshot.data_atualizacao_operacional
            ? t("geography.operationalUpdate", undefined, { date: formatDate(snapshot.data_atualizacao_operacional, language) })
            : t("geography.operationalUpdateUnavailable")}
          {snapshot.atualizacao_prevista_ate && ` ${t("geography.expectedUpdate", undefined, { date: formatDate(snapshot.atualizacao_prevista_ate, language) })}`}
        </p>
      </div>
    </div>
  );
};
