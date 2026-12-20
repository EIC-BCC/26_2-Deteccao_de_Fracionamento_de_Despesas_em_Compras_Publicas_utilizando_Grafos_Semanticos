# Documentação da API NEMESIS

O FastAPI gera o contrato OpenAPI a partir das rotas e dos modelos do backend.
Com a aplicação local em execução, estão disponíveis:

- Swagger UI: `http://localhost:8000/api/docs`;
- ReDoc: `http://localhost:8000/api/redoc`;
- contrato OpenAPI: `http://localhost:8000/api/openapi.json`.

Na composição Docker, o Caddy publica os mesmos recursos sob o prefixo da
aplicação:

- Swagger UI: `http://localhost:8080/nemesis/api/docs`;
- ReDoc: `http://localhost:8080/nemesis/api/redoc`;
- contrato OpenAPI: `http://localhost:8080/nemesis/api/openapi.json`.

## Autenticação na interface interativa

Execute `POST /auth/login` na própria interface. A resposta instala o cookie
de sessão `HttpOnly` no navegador e devolve `csrf_token`. As chamadas `GET`
protegidas passam a usar o cookie automaticamente.

Para uma chamada `POST`, `PUT`, `PATCH` ou `DELETE` protegida, copie o
`csrf_token`, clique em **Authorize** e informe-o em `CsrfHeader`. O navegador
continua responsável pelo cookie. A origem da página também precisa constar em
`CSRF_TRUSTED_ORIGINS`.

## Exportação versionada

O arquivo [openapi.json](api/openapi.json) é uma fotografia determinística do
contrato e permite revisão, comparação entre versões, geração de clientes e
importação em ferramentas externas. Atualize-o a partir de `backend`:

```bash
cd backend
python export_openapi.py
```

Para conferir no CI se o arquivo acompanha o código:

```bash
cd backend
python export_openapi.py --check
```

Nome, versão, descrições, tags, esquemas de segurança e respostas transversais
ficam em `backend/openapi_documentation.py`. Parâmetros e corpos continuam
derivados das assinaturas e dos modelos Pydantic das rotas.

`NEMESIS_API_VERSION` define a versão publicada no contrato; o padrão é
`1.0.0`. `ROOT_PATH` informa o prefixo externo ao FastAPI. O Compose usa
`/nemesis`, necessário para que os links internos do Swagger UI e do ReDoc
apontem para o endereço publicado pelo Caddy.

## Acompanhamento administrativo de uso

As rotas `GET /admin/usage/overview`, `GET /admin/usage/events` e
`GET /admin/usage/catalog` exigem a permissão `admin.usage.read`. Elas oferecem
resumos, séries, agrupamentos e eventos paginados, com filtros por período,
usuário, funcionalidade e resultado. `POST /api/client-events` aceita somente
ações locais enumeradas pelo backend, atualmente a exportação CSV do painel
geográfico, e exige sessão e CSRF.

Esses contratos não recebem textos de consulta, históricos, corpos analíticos,
credenciais ou tokens. Falhas de login são contabilizadas sob a identidade
literal `anonymous`, sem guardar o nome de usuário tentado ou o endereço de
origem. A listagem de eventos usa `limit` e `offset`; a interface administrativa
percorre os resultados em páginas de 50 registros.
