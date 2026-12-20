import React from "react";
import { fireEvent, render, screen } from "@testing-library/react";
import { LanguageProvider, useTranslation } from "./LanguageContext";

const Probe = () => {
  const { language, setLanguage, t } = useTranslation();
  return <>
    <span data-testid="language">{language}</span>
    <span>{t("common.loading")}</span>
    <button onClick={() => setLanguage("en")}>English</button>
  </>;
};

describe("LanguageProvider", () => {
  beforeEach(() => localStorage.clear());

  it("inicia em português quando não existe preferência salva", () => {
    render(<LanguageProvider><Probe /></LanguageProvider>);
    expect(screen.getByTestId("language")).toHaveTextContent("pt");
    expect(document.documentElement.lang).toBe("pt-BR");
    fireEvent.click(screen.getByRole("button", { name: "English" }));
    expect(localStorage.getItem("nemesis_language")).toBe("en");
  });

  it("respeita e persiste uma preferência explícita", () => {
    localStorage.setItem("nemesis_language", "en");
    render(<LanguageProvider><Probe /></LanguageProvider>);
    expect(screen.getByTestId("language")).toHaveTextContent("en");
    expect(document.documentElement.lang).toBe("en");
  });
});
