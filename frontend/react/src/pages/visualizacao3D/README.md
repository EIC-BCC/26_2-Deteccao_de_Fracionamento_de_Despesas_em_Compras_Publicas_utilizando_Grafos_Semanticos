# Visualização 3D de Itens de Empenho – NEMESIS

Este módulo apresenta projeções tridimensionais dos históricos de empenho. Cada
ponto representa um elemento da despesa no modo resumido ou um empenho no modo
detalhado.

## Estrutura

Os componentes ficam em `frontend/react/src/pages/visualizacao3D/`. A função de
acesso à API fica em `frontend/react/src/utils/dataFetcher.ts`.

- `Empenho3DCanvas.tsx`: consulta paginada, cena 3D, estados de carregamento,
  vazio e erro.
- `ModalCanvas3D.tsx`: detalhes do ponto selecionado e quantidade carregada.
- `Visualizacao3DPage.tsx`: página que hospeda o canvas.
- `types.ts`: contratos dos pontos e da resposta paginada.

## Comportamento

- navegação por giro, zoom e deslocamento;
- seleção de pontos e painel lateral de detalhes;
- primeira página de 500 pontos e carregamento incremental;
- limite de 5.000 pontos no navegador para controlar o uso de memória e o
  custo de renderização;
- cancelamento de requisições obsoletas quando os filtros mudam;
- mensagens distintas para carregamento, erro e recorte sem projeções.

O backend padroniza as coordenadas com estatísticas calculadas sobre todo o
recorte filtrado. Assim, pontos de páginas diferentes permanecem na mesma
escala espacial.

## Contrato da API

O endpoint `POST /api/empenhos-3d` recebe os filtros e os controles de
paginação:

```json
{
  "ente": "MUNICÍPIO",
  "unidade": "UNIDADE GESTORA",
  "elemdespesatce": "MATERIAL DE CONSUMO",
  "limit": 500,
  "offset": 0
}
```

A resposta contém os pontos da página e os metadados necessários para buscar a
próxima:

```json
{
  "items": [
    {
      "id": "item-123",
      "descricao": "Compra de papel A4",
      "x": 0.1,
      "y": -0.3,
      "z": 0.7,
      "color": "#ff5733"
    }
  ],
  "pagination": {
    "limit": 500,
    "offset": 0,
    "total": 1,
    "has_more": false,
    "next_offset": null
  }
}
```

Um recorte sem projeções retorna `items` vazio e metadados com total zero.
`limit` aceita valores de 1 a 1.000 e `offset` deve ser maior ou igual a zero.

## Execução local

```bash
cd frontend/react
npm install
npm start
```

O backend deve servir `/api/empenhos-3d`, e `REACT_APP_API_BASE_URL` deve
apontar para a API usada pelo frontend.

## Requisitos

- Node.js compatível com a versão definida pelo projeto;
- navegador moderno com WebGL habilitado;
- backend FastAPI e PostgreSQL com as projeções tridimensionais carregadas.
