# Script: gerar_grupos_fracionamento.py

Este script do **NEMESIS** sinaliza indícios de fracionamento de despesas em notas de empenho. Ele aponta agrupamentos suspeitos (não é conclusão de irregularidade).

---

## Como funciona
1) **Seleção por ano e datas**  
   - Parâmetro `--ano`; busca na tabela `empenhos` apenas no intervalo (`--data_inicio`, `--data_fim`, defaults 01/01–31/12 do ano).
2) **Filtro de valor**  
   - Mantém empenhos abaixo de `--valor_limiar` (default 8000).
3) **Similaridade + janela temporal**  
   - Para cada jurisdicionado (`ente`, `idunid`) e elemento (`elemdespesatce`), liga empenhos parecidos usando distâncias pré-computadas em `empenho_distancias`, filtradas por `--sim_limiar`.  
   - Só conecta pares dentro de `--janela_dias` (default 60) entre as datas dos empenhos.
4) **Clusters suspeitos**  
   - Componentes conexos com pelo menos `--min_cluster` empenhos e soma acima de `--valor_limiar` recebem um `cluster_id` global.

---

## Saída
Gera um `.parquet` (default) com colunas como:
- `cluster_id`, `cluster_size`, `soma_cluster`, `min_sim`, `max_sim`
- `ano`, `ente`, `idunid`, `elemdespesatce`
- `idempenho`, `data`, `valor`, `historico`, `credor`

Grava também na tabela `clusters_fracionamento`, substituindo o ano em uma transação, inclusive quando o resultado é vazio.

---

## Uso típico
```bash
cd backend
python auditoria/gerar_grupos_fracionamento.py \
  --schema pipeline_<run_id> \
  --ano 2019 \
  --valor_limiar 8000 \
  --janela_dias 60 \
  --sim_limiar 0.85 \
  --min_cluster 3
```

O script também aceita `--schema` e `--output-dir`. Essas opções permitem ao
orquestrador ler e gravar em uma geração isolada. Para executar essa integração,
use `python -m pipeline run-groups <run_id>` depois de concluir as distâncias.
Nesse modo, cada ano tem checkpoint explícito, e o Parquet recebe checksum e
contagem em `pipeline_artifacts`.

O backend agora lê diretamente Parquet com o nome `grupo_fracionamento_<ano>.parquet` salvo em `backend/data/fracionamento/`. CSV é opcional (fallback) em `backend/data/fracionamento/grupo_fracionamento_<ano>.csv`, se quiser manter compatibilidade:
```bash
python - <<'PY'
import pandas as pd
df = pd.read_parquet("data/fracionamento/grupo_fracionamento_2019.parquet")
df.to_csv("data/fracionamento/grupo_fracionamento_2019.csv", index=False)
print("Linhas:", len(df))
PY
```
Depois reinicie o backend/redeploy para recarregar o arquivo.

---

## Observações
- Ajuste `--valor_limiar`, `--janela_dias`, `--sim_limiar`, datas e `--min_cluster` conforme norma vigente.
- Depende de credenciais Postgres no ambiente (`POSTGRES_*`) para ler empenhos e distâncias.

## Filtragem por natureza da despesa

A opção `--filtrar_natureza` ativa a política em
`backend/auditoria/politica_natureza_sigfis_2026.json`. A política contém os GNDs
`1`, `2`, `5`, `6` e os elementos relacionados nas páginas 38–40 do manual SIGFIS
2026, atualizado em 06/03/2026. Um empenho é excluído se seu GND **ou** seu elemento
estiver na lista. Essa relação é uma **proposta para validação pelo auditor**:
dispensa de vinculação a contrato não equivale automaticamente à exclusão da análise
de fracionamento. Sem a opção, não há exclusão por natureza.

O código principal é `cod_elem`, com oito dígitos, por exemplo `33903096`: GND `3`,
elemento `30`, subelemento `96`. O campo `elemento` é um identificador composto,
e não um código de dois dígitos. Quando `cod_elem` é inválido (inclusive `NULL`,
`NaN`, infinito ou fração), o script tenta os oito últimos dígitos de `elemento`.
Só aceita códigos com categoria `3` ou `4`, GND `1` a `6` e elemento `01` a `99`.
Essa validação verifica o formato, não a existência de toda combinação em tabela
oficial. Se nenhuma fonte produzir um código válido, o empenho **permanece na
análise** e é contabilizado como sem classificação. Um código principal válido
prevalece sobre o sufixo do identificador.

A exclusão ocorre no SQL, antes da formação dos grupos. Para aproveitar o
índice composto de `empenho_distancias`, as distâncias são consultadas por ano,
ente, unidade e elemento da despesa. A checagem em memória exige que os dois
IDs da aresta pertençam à seleção elegível, impedindo que pares reintroduzam
empenhos excluídos. Embeddings e distâncias existentes podem ser reutilizados.

```bash
cd backend
# Contabilizar exclusões sem gerar grupos ou gravar resultados:
python auditoria/gerar_grupos_fracionamento.py --schema pipeline_<run_id> --ano 2020 \
  --filtrar_natureza --diagnostico

# Comparar a geração, com os mesmos parâmetros, sem sobrescrever resultados:
python auditoria/gerar_grupos_fracionamento.py --schema pipeline_<run_id> --ano 2020 --dry_run
python auditoria/gerar_grupos_fracionamento.py --schema pipeline_<run_id> --ano 2020 --filtrar_natureza --dry_run

# Gerar e substituir os resultados do ano com a política habilitada:
python auditoria/gerar_grupos_fracionamento.py --schema pipeline_<run_id> --ano 2020 --filtrar_natureza

# Usar outra política (códigos devem ser strings; elementos com dois dígitos):
python auditoria/gerar_grupos_fracionamento.py --ano 2020 \
  --schema pipeline_<run_id> \
  --filtrar_natureza --politica_natureza /caminho/politica.json
```

O diagnóstico JSON registra parâmetros, política e SHA-256 do arquivo, totais
antes/depois, exclusões por GND e elemento, recuperações, casos sem classificação
e detalhamento por código. A contagem atribui primeiro exclusões ao GND e depois
ao elemento, evitando duplicidade. Ao gerar grupos, registra também clusters e
linhas de resultado. O relatório fica nos metadados `nemesis_relatorio` do Parquet:

```python
import json
import pyarrow.parquet as pq
relatorio = json.loads(pq.read_metadata(
    'data/fracionamento/grupo_fracionamento_2020.parquet'
).metadata[b'nemesis_relatorio'])
```

Uma execução com gravação substitui o ano no PostgreSQL **mesmo quando não há
grupos**, removendo resultados antigos. O Parquet vazio preserva colunas e tipos.
DELETE e INSERT usam a mesma transação: falha na inserção desfaz a remoção. O
Parquet é preparado em arquivo temporário antes da transação e publicado por troca
atômica após o commit. Banco e arquivo não compartilham transação; se a publicação
do arquivo falhar após o commit, será necessário repetir a execução. Execuções para
o mesmo ano devem ser feitas sequencialmente. Intervalos parciais também substituem
todo o resultado do ano: use `--dry_run` para comparações parciais.

Validação automatizada:

```bash
cd backend
python -m unittest discover -s tests -p test_filtro_natureza.py -v
# Inclui SQL real em tabela temporária, sem modificar as tabelas permanentes:
NEMESIS_TEST_POSTGRES=1 python -m unittest discover -s tests -p test_filtro_natureza.py -v
```

### Validação da implementação

Em 26/09/2026, os resultados completos de 2018 a 2021 foram regenerados no
PostgreSQL local com `--filtrar_natureza`. A consulta por elemento eliminou o
timeout observado anteriormente em Três Rios sem exigir um novo índice sobre a
tabela de distâncias.

| Ano | Candidatos antes | Elegíveis depois | Excluídos | Linhas nos grupos | Grupos |
|---:|---:|---:|---:|---:|---:|
| 2018 | 249.399 | 143.025 | 106.374 | 89.617 | 3.580 |
| 2019 | 262.398 | 151.792 | 110.606 | 99.051 | 3.734 |
| 2020 | 231.221 | 132.162 | 99.059 | 88.155 | 3.514 |
| 2021 | 167.556 | 98.431 | 69.125 | 67.271 | 2.626 |

Para cada ano, a validação confirmou a igualdade de linhas e grupos entre o
Parquet e `clusters_fracionamento`, o SHA-256 esperado da política e zero
resultados com GND ou elemento excluído. Os testes unitários do filtro e dos
indicadores geográficos também passaram.
