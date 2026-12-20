import { fireEvent, render, screen, waitFor } from "@testing-library/react";
import { ConsultasEmpenhos } from "./ConsultaEmpenhosPage";

jest.mock("../../utils/auth", () => ({ getAuthHeaders: () => ({}) }));
jest.mock("./CardItem", () => () => null);
jest.mock("./SelectPageBar", () => () => null);
jest.mock("./FiltrosEmpenho", () => (props: any) => (
  <>
  <button type="button" onClick={() => {
    props.setCredor("Credor selecionado");
    props.setCredorConfigurado(true);
    props.setElementoDespesa("texto ainda digitado");
  }}>Selecionar credor</button>
  <button type="button" onClick={() => props.setElementoDespesa(" aporte ")}>Digitar elemento</button>
  </>
));

beforeEach(() => { global.fetch = jest.fn(); });
afterEach(() => { jest.restoreAllMocks(); });

test("habilita a consulta com apenas um elemento digitado", async () => {
  (global.fetch as jest.Mock).mockResolvedValue({ ok: true, json: async () => [] });
  render(<ConsultasEmpenhos />);
  fireEvent.click(screen.getByText("Digitar elemento"));
  expect(screen.getByText("query.submit")).toBeEnabled();
  fireEvent.click(screen.getByText("query.submit"));
  await waitFor(() => expect(global.fetch).toHaveBeenCalledTimes(1));
  expect(JSON.parse((global.fetch as jest.Mock).mock.calls[0][1].body)).toEqual({
    ente: "", unidade: "", elementoDespesa: "aporte", credor: "", historico: "",
  });
});

test("consulta também o elemento digitado sem selecionar sugestão", async () => {
  (global.fetch as jest.Mock).mockResolvedValue({ ok: true, json: async () => [
    { document: "Compra", metadata: {}, distance: null },
  ] });
  render(<ConsultasEmpenhos />);
  fireEvent.click(screen.getByText("Selecionar credor"));
  fireEvent.click(screen.getByText("query.submit"));
  await waitFor(() => expect(screen.getByText("1 query.results")).toBeInTheDocument());
  expect(JSON.parse((global.fetch as jest.Mock).mock.calls[0][1].body)).toEqual({
    ente: "", unidade: "", elementoDespesa: "texto ainda digitado", credor: "Credor selecionado", historico: "",
  });
});

test("exibe falha da API separadamente de uma busca vazia", async () => {
  (global.fetch as jest.Mock).mockResolvedValue({ ok: false, json: async () => ({ detail: "Sessão expirada" }) });
  jest.spyOn(console, "error").mockImplementation(() => {});
  render(<ConsultasEmpenhos />);
  fireEvent.click(screen.getByText("Selecionar credor"));
  fireEvent.click(screen.getByText("query.submit"));
  expect(await screen.findByRole("alert")).toHaveTextContent("Sessão expirada");
  expect(screen.queryByText("query.noResults")).not.toBeInTheDocument();
});
