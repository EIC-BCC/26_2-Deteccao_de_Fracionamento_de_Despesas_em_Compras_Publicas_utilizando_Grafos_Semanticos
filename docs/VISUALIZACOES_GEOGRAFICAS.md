# Painel geográfico de indícios

O painel compara os resultados de fracionamento entre os municípios do Estado
do Rio de Janeiro. Ele combina a malha municipal do IBGE, os Parquets de grupos
de fracionamento e, quando disponível, a base PostgreSQL de empenhos.

Os indicadores apoiam a priorização da auditoria. Eles não confirmam uma
irregularidade nem estimam automaticamente dano ao erário.

## Funcionalidades

- mapa coroplético com 92 municípios da malha do IBGE;
- métricas absolutas e normalizadas;
- ranking sincronizado com a seleção do mapa;
- filtros por ano, período, jurisdicionado, elemento da despesa e fornecedor;
- camada de cobertura e indicação de amostra insuficiente;
- exportação do ranking em CSV;
- série anual do município selecionado;
- listagem dos grupos prioritários;
- navegação direta para os empenhos de um grupo.

A tela está disponível em `/nemesis/indicadores-geograficos` e usa a permissão
existente `fracionamento.read`.

## Métricas

| Código | Definição |
|---|---|
| `grupos` | Grupos distintos com indícios de fracionamento |
| `empenhos` | Empenhos distintos pertencentes aos grupos |
| `valor` | Soma dos valores dos empenhos pertencentes aos grupos |
| `grupos_por_mil_empenhos` | Grupos para cada mil empenhos elegíveis |
| `percentual_valor` | Valor associado aos grupos dividido pelo valor elegível |
| `cobertura` | Quantidade de empenhos elegíveis analisados |
| `percentual_excluido_natureza` | Percentual excluído pela política de natureza entre os empenhos abaixo do limiar |

As métricas normalizadas dependem do PostgreSQL. Se ele não puder ser
consultado, a API mantém os valores absolutos e devolve um aviso explícito.

O volume mínimo usado para considerar uma amostra suficiente é configurado por
`INDICADORES_MIN_EMPENHOS`. O valor padrão é 100. A insuficiência da amostra não
remove o município; ela altera sua classificação de cobertura.

### Comparabilidade temporal

O mapa usa limites fixos por métrica. Assim, uma mesma cor conserva o mesmo
significado ao alternar entre 2018 e 2021. Os limites superiores correspondem
ao percentil 98 dos valores municipais positivos desses quatro anos,
arredondado para facilitar a leitura:

| Métrica | Limite superior da escala |
|---|---:|
| Grupos | 110 |
| Empenhos associados | 5.500 |
| Valor associado | R$ 11.000.000 |
| Grupos por mil empenhos | 65 |
| Percentual do valor associado | 90% |
| Cobertura | 7.000 empenhos |
| Percentual excluído por natureza | 80% |

Valores superiores permanecem no resultado e usam a cor máxima. O painel
informa quantos municípios estão saturados. Os limites devem ser recalculados
quando novos períodos forem incorporados; eles não representam, por si só,
faixas de severidade aprovadas pelos auditores.

O tooltip apresenta o valor da métrica, seu numerador, seu denominador, a
suficiência dos dados e a data de processamento. Ao selecionar um município, o
painel compara o ano escolhido com o último ano anterior que possua dado e
mostra a variação absoluta e percentual junto à série histórica.

## Fonte geográfica e correspondências

O artefato publicado está em
`backend/data/geografia/municipios_rj_2025.geojson`. Ele contém a Malha
Municipal Digital 2025 do IBGE simplificada para uso no navegador.

O código de sete dígitos do IBGE é a chave geográfica canônica. A associação
com `empenhos.ente` usa normalização determinística de acentos, caixa e
pontuação. Divergências de nomenclatura ficam registradas explicitamente em
`backend/data/geografia/aliases_entes_rj.json`.

O relatório `backend/data/geografia/relatorio_mapeamento.json` registra as
correspondências observadas nos Parquets atuais. Os quatro arquivos, de 2018 a
2021, possuem 91 entes distintos e todos foram associados. O município do Rio
de Janeiro permanece na malha com estado “sem dados”.

Consulte `backend/data/geografia/FONTE.md` para URL, sistemas de referência e
hashes dos artefatos.

## Preparação de outra versão da malha

O script requer GDAL/`ogr2ogr`. A partir do diretório `backend`, execute:

```bash
python scripts/preparar_malha_municipal.py \
  /caminho/RJ_Municipios_2025.shp \
  --output data/geografia/municipios_rj_2025.geojson \
  --versao 2025 \
  --uf RJ \
  --tolerancia 0.002 \
  --aliases data/geografia/aliases_entes_rj.json \
  --resultados-dir data/fracionamento \
  --relatorio data/geografia/relatorio_mapeamento.json
```

O script:

1. reprojeta a malha para EPSG:4326;
2. simplifica as geometrias;
3. padroniza os atributos `codigo_ibge`, `nome`, `uf` e `area_km2`;
4. valida códigos duplicados ou inválidos;
5. audita as correspondências dos entes presentes nos resultados.

Após trocar a malha, atualize a versão e os hashes em `FONTE.md` e ajuste
`VERSAO_MALHA` em `backend/routes/indicadores_geograficos.py`.

## API

Todos os endpoints exigem `fracionamento.read`.

```text
GET /api/indicadores-geograficos/metadata
GET /api/indicadores-geograficos/malha
GET /api/indicadores-geograficos?ano=2021&metrica=grupos
GET /api/indicadores-geograficos/municipios/{codigo_ibge}/grupos?ano=2021
GET /api/indicadores-geograficos/municipios/{codigo_ibge}/serie?metrica=grupos
```

Filtros aceitos pelo endpoint principal e pela listagem de grupos:

- `elemento`: correspondência exata, ignorando caixa;
- `credor`: busca textual parcial, ignorando caixa;
- `idunid`: identificador exato do jurisdicionado;
- `data_inicio` e `data_fim`: datas contidas no ano selecionado.

O endpoint principal retorna todos os municípios da malha. Cada registro
distingue `com_indicios`, `zero_indicios`, `dados_insuficientes`, `sem_dados` e
`cobertura_indisponivel`.

### Referência e atualização dos dados

Cada nova geração registra em `indicador_snapshots` o período processado, a
primeira e a última data de empenho observadas, o horário de processamento, o
checksum da entrada, a natureza da fonte e a versão da política operacional.
O pipeline aceita:

```text
--geography-freshness-days 90
--geography-freshness-policy geografia-frescor-v1
--geography-source-mode recorte_historico
--geography-source-description "Recorte histórico fornecido pelo TCE-RJ para validação"
```

A resposta da API inclui o bloco `snapshot`. Em `recorte_historico`, o painel
informa a proveniência e o período coberto, sem classificar o conjunto como
defasado. Em `atualizacao_continua`, o estado é calculado como `atual`,
`proximo_do_limite`, `defasado` ou `indeterminado` a partir de `extraido_em`
ou, na ausência desse metadado, de `processado_em`. A data do último empenho e
a modificação do Parquet não são usadas como data de atualização operacional.
Gerações antigas sem modo explícito são tratadas, por padrão, como recortes
históricos.

## Variabilidade semântica territorial

O pipeline consolida anualmente os grupos formados por município e raiz do
CNPJ do fornecedor. Somente grupos com quantidade de empenhos entre
`--variability-min-group` e `--variability-max-group`, por padrão 5 e 50,
participam do cálculo. A métrica municipal é a média das distâncias de cosseno
ponderada pela quantidade de pares de cada grupo; portanto, cada comparação de
embeddings recebe o mesmo peso.

As tabelas `variabilidade_geografica` e
`variabilidade_geografica_grupos` armazenam, respectivamente, o resumo
municipal e os grupos que o explicam. O resumo registra empenhos e pares
analisados, total recebido, total com embedding, cobertura percentual, data de
referência e versão do método. A validação do pipeline concilia a quantidade
de grupos das duas tabelas e exige checkpoint e snapshot para cada ano.

O painel protegido por `variabilidade.read` está disponível em
`/nemesis/variabilidade-semantica/geografia`. Ele oferece as métricas de
variabilidade média, grupos analisados e cobertura de embeddings, além de
ranking, série anual e detalhamento dos grupos por município. As escalas são
referências técnicas para visualização e não representam faixas de severidade.

## Sobrepreço territorial

O processamento anual considera como pivô cada empenho com valor positivo e
embedding. Para cada pivô, procura até 200 referências semanticamente próximas
do mesmo elemento da despesa em outros municípios. A regra IQR só sinaliza o
pivô quando há ao menos 20 referências, quatro valores distintos e dispersão
positiva. Esses parâmetros são versionados no manifesto.

`sobrepreco_geografico` armazena pivôs elegíveis, pivôs com amostra suficiente,
quantidade e valor integral dos empenhos sinalizados. A tabela
`sobrepreco_geografico_sinalizacoes` preserva o empenho, as estatísticas do
grupo de referência e o limiar usado. A validação concilia contagem e valor
entre as duas tabelas.

O painel `/nemesis/sobrepreco/geografia`, protegido por `sobrepreco.read`,
oferece quantidade de sinalizações, valor sinalizado, percentual entre pivôs
com amostra suficiente e cobertura da amostra. O detalhamento aceita filtros
de elemento, credor e jurisdicionado. O valor sinalizado é a soma integral dos
empenhos priorizados; não representa dano, economia potencial nem valor de
sobrepreço comprovado.

## Resultados com filtragem por natureza

Em 26/09/2026, os resultados de 2018 a 2021 foram regenerados com
`--filtrar_natureza` e os parâmetros padrão do gerador. Todos os Parquets
contêm o metadado `nemesis_relatorio`, incluindo o diagnóstico da seleção e o
SHA-256 da política `sigfis-2026-proposta-v1`.

| Ano | Candidatos antes | Elegíveis depois | Excluídos por natureza | Linhas nos grupos | Grupos |
|---:|---:|---:|---:|---:|---:|
| 2018 | 249.399 | 143.025 | 106.374 | 89.617 | 3.580 |
| 2019 | 262.398 | 151.792 | 110.606 | 99.051 | 3.734 |
| 2020 | 231.221 | 132.162 | 99.059 | 88.155 | 3.514 |
| 2021 | 167.556 | 98.431 | 69.125 | 67.271 | 2.626 |

A validação conciliou, para cada ano, a quantidade de linhas e grupos do
Parquet com a tabela `clusters_fracionamento`. A associação dos resultados com
`empenhos` encontrou zero registros pertencentes aos GNDs ou elementos
excluídos. A consulta real da API calculou `grupos_por_mil_empenhos` para 91
municípios, sem avisos de cobertura e sem valores `NaN`; o município do Rio de
Janeiro continua representado como sem dados.

O painel lê do metadado a política, o período e o limiar usados no resultado e
aplica a mesma configuração ao denominador das métricas normalizadas.
