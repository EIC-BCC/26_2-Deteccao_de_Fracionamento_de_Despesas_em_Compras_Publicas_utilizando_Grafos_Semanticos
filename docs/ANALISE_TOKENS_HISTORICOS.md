# Comprimento dos históricos em tokens

`backend/analisar_tokens_historicos.py` lê **todos os empenhos atuais**, incluindo
os que já têm embeddings, e mede quantos históricos excedem os limites informados.
Usa o tokenizer do modelo escolhido, sem carregar seus pesos, gerar embeddings ou
alterar o PostgreSQL. A consulta usa cursor em lotes e snapshot somente leitura.

## Pré-requisitos

- Ambiente Python do backend ativado, com `transformers`, `sqlalchemy`,
  `psycopg2-binary`, `python-dotenv` e `pyyaml` disponíveis.
- PostgreSQL acessível pelas variáveis `POSTGRES_HOST`, `POSTGRES_PORT`,
  `POSTGRES_USER`, `POSTGRES_PASSWORD` e `POSTGRES_DB` de `backend/.env` ou do ambiente.
- Permissão de leitura no schema da geração ativa, com os campos `ano` e
  `historico` em `empenhos`.
- Tokenizer disponível no Hugging Face, em um diretório local ou no cache.

Não depende de embeddings já gerados, de `pgvector`, do arquivo de projeção 3D
nem da tabela de metadados dos embeddings.

## Execução

```bash
cd backend
# Modelo do YAML, com comparação de limites numa única leitura:
python analisar_tokens_historicos.py --schema pipeline_<run_id> \
  --limites-tokens 128 256 512 \
  --output data/relatorios/tokens_historicos.json

# Outro tokenizer, somente alguns anos e prefixo incluído na contagem:
python analisar_tokens_historicos.py --schema pipeline_<run_id> \
  --model intfloat/multilingual-e5-small \
  --model-revision COMMIT_SHA_DE_40_CARACTERES \
  --limites-tokens 128 512 --anos 2020 2021 --prefix 'query: '

# Sem acesso ao Hugging Face; exige tokenizer já disponível no cache/local:
python analisar_tokens_historicos.py --schema pipeline_<run_id> \
  --limite-tokens 128 --local-files-only
```

Sem `--model`, usa `embedding_model` e `embedding_model_revision` de
`backend/config.yaml`. Modelos remotos informados pela CLI também exigem
`--model-revision`. O `.env` é resolvido
em relação ao script. O caminho de `--output` é relativo ao diretório de execução;
sem essa opção, o resultado aparece apenas no terminal. `--batch-size` controla o
tamanho do lote (padrão 1024). A primeira execução pode baixar somente os arquivos
do tokenizer se não estiverem no cache.

### Parâmetros

| Parâmetro | Padrão | Comportamento |
| --- | --- | --- |
| `--model` | `embedding_model` no YAML | Identificador Hugging Face ou diretório local do modelo/tokenizer. |
| `--model-revision` | `embedding_model_revision` no YAML | Commit SHA completo do modelo remoto. |
| `--schema` | Obrigatório | Schema versionado `pipeline_<run_id>` que será analisado. |
| `--limites-tokens` | `128` | Um ou mais limites inteiros positivos; valores repetidos são removidos e ordenados. |
| `--limite-tokens`, `--max-tokens` | — | Aliases de `--limites-tokens`, também aceitam vários limites. |
| `--anos` | Todos | Restringe a leitura aos anos informados, por exemplo `--anos 2020 2021`. |
| `--batch-size` | `1024` | Quantidade de históricos por lote; controla o uso de memória. |
| `--prefix` | Texto vazio | Prefixo literal acrescentado antes da tokenização, incluindo espaços quando informados. |
| `--lowercase` | Desativado | Converte o texto preparado para minúsculas. |
| `--local-files-only` | Desativado | Impede downloads e exige arquivos já disponíveis localmente. |
| `--output` | Sem arquivo | Caminho do relatório JSON agregado; cria os diretórios necessários. |
| `--help` | — | Exibe a ajuda e encerra sem consultar o banco. |

Também é possível executar a partir da raiz:

```bash
python backend/analisar_tokens_historicos.py --schema pipeline_<run_id> \
  --limite-tokens 128 \
  --output backend/data/relatorios/tokens_historicos.json
```

## Como interpretar os resultados

Um histórico é classificado como sujeito a truncamento se **tokens > limite**.
Igualdade não conta como truncamento. A tokenização inclui tokens especiais como
CLS e SEP, sem padding ou truncamento. Portanto, um limite de 128 tokens não
significa 128 palavras nem necessariamente 128 tokens de conteúdo. Limites menores
que a quantidade de tokens especiais são rejeitados.

O denominador principal é o número de empenhos, e não de textos distintos:
históricos repetidos contam para cada empenho. `NULL` é tratado como texto vazio;
a quantidade de vazios inclui NULL e textos compostos apenas por espaços. O JSON
reporta também o percentual calculado somente sobre históricos não vazios, totais
por ano, média, máximo e percentis 50/90/95/99 (posição pelo método nearest rank).
Se não houver registros, percentuais e estatísticas sem denominador são `null`.
O relatório contém somente estatísticas agregadas, sem conteúdo dos históricos.

A preparação aplica o prefixo literal e remove espaços nas extremidades, como a
tokenização textual padrão de SentenceTransformer. `--lowercase` permite reproduzir
pipelines que convertem o texto para minúsculas antes da tokenização. Prefixos ou
outras transformações do pipeline real devem ser considerados ao comparar modelos.
A medição não detecta automaticamente prompts personalizados.

O campo `limite_declarado_tokenizer` registra o limite informado pelo tokenizer
quando disponível, mas **não define o limite do encoder SentenceTransformer**.
No MiniLM atual, o encoder normalmente usa 128 tokens mesmo que o tokenizer
informe 512. Os limites medidos são hipóteses explicitamente fornecidas na CLI;
medir 512 não altera o encoder nem comprova que determinado modelo aceita esse
comprimento. Compare cada modelo usando seu próprio tokenizer.

## Saída no terminal e relatório JSON

O terminal mostra o total de históricos, a quantidade de vazios e uma linha para
cada limite com quantidade e percentual de históricos sujeitos a truncamento.
Mensagens de progresso aparecem em `stderr` a cada aproximadamente 50 mil registros.
O relatório JSON é gravado somente ao concluir a análise.

Trecho do relatório obtido na base local:

```json
{
  "modelo": "sentence-transformers/paraphrase-multilingual-MiniLM-L12-v2",
  "tokens_especiais": 2,
  "geral": {
    "total_historicos": 1416574,
    "historicos_vazios": 6,
    "maximo_tokens": 120,
    "limites": [
      {
        "limite_tokens": 128,
        "historicos_truncados": 0,
        "percentual_truncado": 0.0
      }
    ]
  }
}
```

O arquivo completo contém:

| Campo | Significado |
| --- | --- |
| `geral` | Estatísticas de todos os empenhos selecionados. |
| `por_ano` | Mesmas estatísticas separadas por ano; `ano: null` identifica registros sem ano. |
| `historicos_nulos` | Quantidade de valores SQL NULL. |
| `historicos_vazios` | NULL somados a strings vazias ou com apenas espaços. |
| `historicos_nao_vazios` | Denominador usado no percentual de históricos não vazios. |
| `media_tokens`, `maximo_tokens`, `percentis` | Distribuição do comprimento das entradas tokenizadas. |
| `limites` | Contagens e percentuais para cada limite, sobre o total e sobre os não vazios. |
| `modelo`, `origem_modelo`, `tokenizer_class` | Tokenizer utilizado e origem da escolha (CLI ou YAML). |
| `tokens_especiais`, `prefixo`, `lowercase` | Preparação usada na contagem. |
| `anos_solicitados`, `batch_size`, `criado_em` | Escopo, tamanho dos lotes e data UTC do relatório. |
| `limite_declarado_tokenizer`, `criterio` | Limite declarado pelo tokenizer e regra aplicada à medição. |

Os nomes das estatísticas são campos dentro de `geral` ou dos itens de `por_ano`;
os metadados da execução ficam no nível principal do JSON.

## Problemas comuns

- **Conexão ao banco:** confira as variáveis `POSTGRES_*`. Quando o script roda
  fora do Docker e o PostgreSQL está na própria máquina, um `.env` configurado com
  `host.docker.internal` pode precisar de um endereço local. Por exemplo:

  ```bash
  POSTGRES_HOST=127.0.0.1 python analisar_tokens_historicos.py \
    --schema pipeline_<run_id> --limite-tokens 128
  ```

- **Tokenizer não encontrado com `--local-files-only`:** informe um diretório
  local válido ou execute sem essa opção para permitir obter os arquivos do tokenizer.
- **Limite inválido:** use inteiros positivos que comportem os tokens especiais.
- **Nenhum registro:** revise o filtro `--anos`; o relatório terá total zero e
  percentuais `null`, mostrados como `N/A` no terminal.

## Testes


```bash
cd backend
python -m unittest discover -s tests -p test_analisar_tokens_historicos.py -v
NEMESIS_TEST_LOCAL_TOKENIZER=1 NEMESIS_TEST_POSTGRES=1 \
  python -m unittest discover -s tests -p test_analisar_tokens_historicos.py -v
```

A integração PostgreSQL cria somente uma tabela temporária. O teste com tokenizer
real requer o MiniLM já disponível no cache e não baixa arquivos.

## Resultado na base local em 15/09/2026

A análise integral com o tokenizer do MiniLM configurado no YAML, sem prefixo e
sem conversão adicional para minúsculas, contou 1.416.574 históricos (6 vazios,
nenhum NULL). O máximo foi 120 tokens, incluindo os dois tokens especiais; a média
foi 47,94. Os percentis 50/90/95/99 foram 43/83/86/91 tokens. Nenhum histórico
atualmente armazenado excedeu 128, 256 ou 512 tokens: **0%** em cada limite.
Esses resultados se referem aos textos presentes no banco e a esse tokenizer;
não permitem concluir se houve cortes no texto antes de sua importação.
