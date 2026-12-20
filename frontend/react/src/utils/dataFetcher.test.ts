import { fetchAllEmpenhos3D } from "./dataFetcher";

const mockResponse = (body: unknown, ok = true, status = 200) => ({
  ok,
  status,
  json: async () => body,
}) as Response;

describe("paginação da projeção 3D", () => {
  beforeEach(() => {
    global.fetch = jest.fn();
  });

  afterEach(() => {
    jest.restoreAllMocks();
  });

  test("envia limite e deslocamento e preserva o envelope", async () => {
    const expected = {
      items: [],
      pagination: {
        limit: 100,
        offset: 200,
        total: 250,
        has_more: false,
        next_offset: null,
      },
    };
    (global.fetch as jest.Mock).mockResolvedValue(mockResponse(expected));

    const result = await fetchAllEmpenhos3D(
      "ELEMENTO", "ENTE", "UNIDADE", 100, 200
    );

    expect(result).toEqual(expected);
    const options = (global.fetch as jest.Mock).mock.calls[0][1];
    expect(JSON.parse(options.body)).toEqual({
      elemdespesatce: "ELEMENTO",
      ente: "ENTE",
      unidade: "UNIDADE",
      limit: 100,
      offset: 200,
    });
  });

  test("propaga erro da API em vez de convertê-lo em recorte vazio", async () => {
    (global.fetch as jest.Mock).mockResolvedValue(
      mockResponse({ detail: "Falha ao consultar projeções" }, false, 500)
    );

    await expect(fetchAllEmpenhos3D("", "ENTE", "UNIDADE")).rejects.toThrow(
      "Falha ao consultar projeções"
    );
  });
});
