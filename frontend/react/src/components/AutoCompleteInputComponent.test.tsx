import { useState } from "react";
import { fireEvent, render, screen } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { AutocompleteInput } from "./AutoCompleteInputComponent";

jest.mock("../context/UnidadesContext", () => ({
  useUnidades: () => ({ unidades: {}, loading: false }),
}));

function Example() {
  const [value, setValue] = useState("aporte");
  const [configured, setConfigured] = useState(false);
  return <>
    <AutocompleteInput label="Elemento" value={value} setValue={setValue}
      handleChange={setValue} type={2} stateKey="elementoDespesa"
      suggestions={[{ best_match: "APORTE PREVIDENCIÁRIO", score: 1 }]}
      setSuggestions={null} configured={configured} setConfigured={setConfigured}
      placeholder="Elemento" enteConfigurado={false} ente="" />
    <button type="button">Consultar</button>
    <output>{configured ? value : "Sem elemento confirmado"}</output>
  </>;
}

test("confirma a sugestão clicada antes de fechar a lista", () => {
  render(<Example />);
  userEvent.click(screen.getByRole("textbox"));
  const option = screen.getByRole("button", { name: "APORTE PREVIDENCIÁRIO" });
  expect(fireEvent.mouseDown(option)).toBe(false);
  userEvent.click(option);
  expect(screen.getByRole("status")).toHaveTextContent("APORTE PREVIDENCIÁRIO");
  expect(screen.queryByRole("list")).not.toBeInTheDocument();
});

test("clicar fora fecha a lista sem confirmar o texto digitado", () => {
  render(<Example />);
  userEvent.click(screen.getByRole("textbox"));
  expect(screen.getByRole("list")).toBeInTheDocument();
  userEvent.click(screen.getByRole("button", { name: "Consultar" }));
  expect(screen.queryByRole("list")).not.toBeInTheDocument();
  expect(screen.getByRole("status")).toHaveTextContent("Sem elemento confirmado");
});
