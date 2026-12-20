import { Dispatch, SetStateAction, useEffect, useRef, useState } from "react";
import { Suggestion } from './types'
import { AutocompleteInput } from "../../components/AutoCompleteInputComponent";
import { fetchAutoComplete } from "../../utils/dataFetcher";
import { useTranslation } from "../../context/LanguageContext";

interface FiltrosEmpenhoProps {
  ente:string;
  setEnte: Dispatch<SetStateAction<string>>;
  unidade: string;
  setUnidade: Dispatch<SetStateAction<string>>;
  elementoDespesa: string;
  setElementoDespesa: Dispatch<SetStateAction<string>>;
  credor: string;
  setCredor: Dispatch<SetStateAction<string>>;
  enteConfigurado: boolean
  setEnteConfigurado:Dispatch<SetStateAction<boolean>>;
  unidadeConfigurada: boolean;
  setUnidadeConfigurada: Dispatch<SetStateAction<boolean>>;
  elemDespesaConfigurado: boolean;
  setElemDespesaConfigurado: Dispatch<SetStateAction<boolean>>;
  credorConfigurado: boolean;
  setCredorConfigurado: Dispatch<SetStateAction<boolean>>;
}


export default function FiltrosEmpenho({
  ente,
  setEnte,
  unidade,
  setUnidade,
  elementoDespesa,
  setElementoDespesa,
  credor,
  setCredor,
  enteConfigurado,
  setEnteConfigurado,
  unidadeConfigurada,
  setUnidadeConfigurada,
  elemDespesaConfigurado,
  setElemDespesaConfigurado,
  credorConfigurado,
  setCredorConfigurado,

}: FiltrosEmpenhoProps) {

  const [suggestionsElemDespesa, setSuggestionsElemDespesa] = useState<Suggestion[]>([])
  const [suggestionsCredor, setSuggestionsCredor] = useState<Suggestion[]>([])
  const timeouts = useRef<{ [key: string]: number | undefined }>({});
  const requests = useRef<{ [key: string]: AbortController | undefined }>({});
  const { t } = useTranslation();

  useEffect(() => () => {
    Object.values(timeouts.current).forEach((timer) => {
      if (timer !== undefined) window.clearTimeout(timer);
    });
    Object.values(requests.current).forEach((controller) => controller?.abort());
  }, []);


  const handleChange = (value: string, type: number, key: string) => {
    // Update state
    if (key === "ente") {
      setEnte(value);
      setUnidade("");
      setUnidadeConfigurada(false);
    }
    if (key === "unidade") {
      setUnidade(value);
    }
    if (key === "elementoDespesa") {
      setElementoDespesa(value);
      setSuggestionsElemDespesa([]);
    }
    if (key === "credor") {
      setCredor(value);
      setSuggestionsCredor([]);
    }

    if (timeouts.current[key]) {
      clearTimeout(timeouts.current[key]);
    }
    requests.current[key]?.abort();

    // Se o campo foi limpo, zera a sugestão e não busca nada
    if (!value.trim()) {
      if (key === "ente") {
        setUnidade("");
        setEnte("");
        setUnidadeConfigurada(false);
        setEnteConfigurado(false);
      };
      if (key === "unidade"){
        setUnidade("");
        setUnidadeConfigurada(false);
      } 
      if (key === "elementoDespesa") setSuggestionsElemDespesa([]);
      if (key === "credor") setSuggestionsCredor([]);
      return;
    }

    // Set suggestions for elemdespesatce and credor
    if(key === "elementoDespesa" || key === "credor"){
      const minimumLength = key === "credor" ? 3 : 2;
      if (value.trim().replace(/\s+/g, " ").length < minimumLength) return;
      timeouts.current[key] = window.setTimeout(async () => {
        const controller = new AbortController();
        requests.current[key] = controller;
        try {
          const supportedType = type as 2 | 3;
          const results = await fetchAutoComplete(
            value, supportedType, "", controller.signal
          );
          if (controller.signal.aborted) return;
          if (supportedType === 2) {
            setSuggestionsElemDespesa(results);
          } else {
            setSuggestionsCredor(results);
          }
        } catch (error) {
          if (!controller.signal.aborted) {
            console.error("Erro ao buscar sugestões:", error);
          }
        }
      }, 300);
    }
  };

  return (
    <div>

      <AutocompleteInput
        label={t("filters.municipality")}
        value={ente}
        setValue={setEnte}
        handleChange={handleChange}
        type={-1}
        stateKey="ente"
        suggestions={null}
        setSuggestions={null}
        configured={enteConfigurado}
        setConfigured={setEnteConfigurado}
        placeholder={t("filters.municipalityPlaceholder")}
        enteConfigurado={false}
        ente={""}
        tooltip={t("common.tooltip.municipality")}
      />

      <AutocompleteInput
        label={t("filters.jurisdiction")}
        value={unidade}
        setValue={setUnidade}
        handleChange={handleChange}
        type={1}
        stateKey="unidade"
        suggestions={null}
        setSuggestions={null}
        configured={unidadeConfigurada}
        setConfigured={setUnidadeConfigurada}
        placeholder={t("filters.jurisdictionPlaceholder")}
        enteConfigurado={enteConfigurado}
        ente={ente}
        tooltip={t("common.tooltip.jurisdiction")}
      />

      <AutocompleteInput
        label={t("filters.expenseElement")}
        value={elementoDespesa}
        setValue={setElementoDespesa}
        handleChange={handleChange}
        type={2}
        stateKey="elementoDespesa"
        suggestions={suggestionsElemDespesa}
        setSuggestions={setSuggestionsElemDespesa}
        configured={elemDespesaConfigurado}
        setConfigured={setElemDespesaConfigurado}
        placeholder={t("filters.expenseElementPlaceholder")}
        enteConfigurado={false}
        ente={""}
        tooltip={t("common.tooltip.expenseElement")}
      />

      <AutocompleteInput
        label={t("filters.creditor")}
        value={credor}
        setValue={setCredor}
        handleChange={handleChange}
        type={3}
        stateKey="credor"
        suggestions={suggestionsCredor}
        setSuggestions={setSuggestionsCredor}
        configured={credorConfigurado}
        setConfigured={setCredorConfigurado}
        placeholder={t("filters.creditorPlaceholder")}
        enteConfigurado={false}
        ente={""}
        tooltip={t("common.tooltip.creditor")}
      />
      
    </div>
  );
}
