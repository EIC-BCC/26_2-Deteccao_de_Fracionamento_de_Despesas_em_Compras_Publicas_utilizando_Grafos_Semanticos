# Validação dos indicadores territoriais do NEMESIS

**Status:** proposta para validação pelos auditores

**Versão:** 1.0

**Data:** 27 de setembro de 2026

## 1. Objetivo da validação

Este documento descreve os indicadores territoriais do NEMESIS e registra as
decisões que precisam ser ratificadas pelos auditores antes de seu uso como
instrumento institucional de priorização. O painel reúne três famílias de
indicadores:

1. possível fracionamento de despesas;
2. variabilidade semântica das descrições dos empenhos;
3. valores atípicos em grupos semânticos de referência, chamados no sistema de
   indicadores de sobrepreço.

Os indicadores são sinais para orientar a seleção e a inspeção de casos. Eles
não comprovam irregularidade, intenção, sobrepreço ou dano ao erário. A
conclusão depende da análise dos documentos, do objeto contratado, das
quantidades, das condições comerciais e do contexto administrativo.

Espera-se que a validação produza quatro resultados:

- aprovação ou ajuste das definições e fórmulas;
- aprovação ou ajuste dos parâmetros operacionais;
- definição da linguagem adequada para o painel;
- seleção de amostras e critérios para medir utilidade e falsos positivos.

## 2. Base territorial e regras comuns

A unidade territorial é o município, identificado pelo código IBGE de sete
dígitos. O painel usa a Malha Municipal Digital 2025 do Estado do Rio de
Janeiro, com 92 municípios.

Os entes da base de empenhos são associados aos municípios por normalização do
nome e por uma lista explícita de aliases já verificados. Não se usa
correspondência aproximada silenciosa. Um nome ausente ou ambíguo deve ser
registrado para correção, sem ser atribuído automaticamente a um município.

Cada resultado deve informar:

- exercício ou intervalo analisado;
- período coberto pelos dados considerados;
- data de processamento;
- geração ativa do pipeline e identificação das fontes;
- natureza da fonte e, quando contínua, situação de atualização do resultado;
- numerador, denominador e regra de suficiência, quando aplicáveis.

O conjunto distribuído é identificado como `recorte_historico` e não recebe
classificação de defasagem. Para uma fonte declarada como
`atualizacao_continua`, a política inicial considera a extração ou o
processamento atualizado por 90 dias. As situações exibidas nesse caso são
`atual`, `proximo_do_limite`, `defasado` e `indeterminado`. Esse prazo é
operacional e também precisa de validação.

As cores e escalas do mapa ajudam na comparação visual. Elas não constituem
faixas de gravidade aprovadas. Municípios maiores tendem a apresentar valores
absolutos maiores; por isso, os valores absolutos devem ser lidos junto com as
métricas normalizadas e com a suficiência da cobertura.

## 3. Visão geral dos indicadores

| Família | Indicador | Pergunta respondida | Unidade |
|---|---|---|---|
| Fracionamento | Grupos | Quantos grupos candidatos foram formados? | grupos |
| Fracionamento | Empenhos associados | Quantos empenhos distintos pertencem aos grupos? | empenhos |
| Fracionamento | Valor associado | Qual é a soma dos valores dos empenhos nos grupos? | reais |
| Fracionamento | Grupos por mil empenhos | Qual é a frequência de grupos no universo elegível? | grupos por mil |
| Fracionamento | Percentual do valor associado | Qual parcela do valor elegível pertence aos grupos? | percentual |
| Fracionamento | Cobertura | Quantos empenhos elegíveis foram analisados? | empenhos |
| Fracionamento | Exclusão por natureza | Qual parcela da base abaixo do limite foi excluída pela política de natureza? | percentual |
| Variabilidade | Variabilidade média | Quão diferentes são, em média, as descrições dentro dos grupos analisados? | distância de cosseno |
| Variabilidade | Grupos analisados | Quantos grupos município-fornecedor atenderam aos critérios? | grupos |
| Variabilidade | Cobertura de embeddings | Qual parcela dos empenhos possui representação semântica? | percentual |
| Sobrepreço | Sinalizações | Quantos empenhos superaram o limite estatístico de seu grupo de referência? | empenhos |
| Sobrepreço | Valor sinalizado | Qual é a soma integral dos empenhos sinalizados? | reais |
| Sobrepreço | Percentual sinalizado | Qual parcela dos pivôs com amostra suficiente foi sinalizada? | percentual |
| Sobrepreço | Cobertura da amostra | Qual parcela dos pivôs elegíveis obteve grupo de referência suficiente? | percentual |

## 4. Indicadores de possível fracionamento

### 4.1 Formação dos grupos

Cada empenho é um vértice de um grafo. Dois empenhos são ligados quando
pertencem ao mesmo recorte institucional e elemento da despesa, possuem
similaridade semântica suficiente e foram emitidos dentro da janela temporal.
Os componentes conexos desse grafo formam os grupos candidatos.

Os parâmetros atuais são:

| Parâmetro | Valor atual | Consequência |
|---|---:|---|
| Valor máximo de cada empenho | R$ 8.000 | Só entram empenhos individuais até esse valor. |
| Soma mínima do grupo | maior que R$ 8.000 | O total do grupo deve superar o limite. |
| Similaridade mínima | 0,85 | Define quando duas descrições podem ser ligadas. |
| Janela temporal | 60 dias | Limita a distância entre as datas ligadas. |
| Tamanho mínimo | 3 empenhos | Componentes menores são descartados. |
| Política de natureza | opcional | Pode excluir GNDs e elementos definidos na política. |

Um grupo é um indício de proximidade descritiva e temporal. A formação do
grupo não demonstra que houve divisão indevida de uma contratação.

### 4.2 Métricas

**Grupos** é a quantidade de grupos candidatos distintos do município.

**Empenhos associados** é a quantidade de empenhos distintos pertencentes a
esses grupos.

**Valor associado** é a soma integral dos valores dos empenhos pertencentes aos
grupos. Esse valor não representa dano, economia possível ou parcela irregular.

**Grupos por mil empenhos** reduz o efeito do tamanho do município:

```text
grupos_por_mil = grupos × 1.000 / empenhos_elegíveis
```

**Percentual do valor associado** compara o valor dos grupos com o valor do
universo elegível:

```text
percentual_valor = valor_associado × 100 / valor_elegível
```

**Cobertura** é a quantidade de empenhos elegíveis analisados. O padrão atual
exige ao menos 100 empenhos para considerar a cobertura suficiente.

**Percentual excluído por natureza** mostra o impacto da política opcional:

```text
percentual_excluído = empenhos_excluídos × 100 / base_avaliada_pela_política
```

### 4.3 Situações apresentadas

| Situação | Significado |
|---|---|
| `com_indicios` | Cobertura suficiente e pelo menos um grupo candidato. |
| `zero_indicios` | Cobertura suficiente e nenhum grupo candidato. |
| `dados_insuficientes` | Há dados, mas a cobertura está abaixo do mínimo. |
| `sem_dados` | Nenhum registro foi recebido para o município. |
| `cobertura_indisponivel` | Há grupos, mas o denominador não pôde ser obtido. |

`Sem dados`, `dados insuficientes` e `cobertura indisponível` não devem ser
interpretados como ausência de indícios.

### 4.4 Decisões solicitadas aos auditores

| Tema | Proposta atual | Parecer/ajuste |
|---|---|---|
| Valor individual e soma do grupo | R$ 8.000 | |
| Similaridade mínima | 0,85 | |
| Janela temporal | 60 dias | |
| Tamanho mínimo do grupo | 3 | |
| Universo institucional | mesmo ente, jurisdicionado e elemento | |
| Cobertura mínima | 100 empenhos elegíveis | |
| Política de natureza | ativação explícita; proposta SIGFIS 2026 | |
| Nome “valor associado” | soma integral, sem conotação de dano | |
| Uso da métrica normalizada | grupos por mil e percentual do valor | |

## 5. Indicadores de variabilidade semântica

### 5.1 Formação dos grupos

Os empenhos são agrupados por município e raiz do CNPJ do credor. O cálculo
inclui, por padrão, grupos com no mínimo 5 e no máximo 50 empenhos. Registros
sem município, sem raiz do CNPJ ou sem embedding não participam do cálculo.

Para cada par de empenhos do grupo calcula-se a distância de cosseno entre as
descrições. A variabilidade do grupo é a média dessas distâncias. Valores
maiores indicam descrições mais dispersas; valores menores indicam descrições
mais próximas.

A variabilidade municipal é ponderada pelo número de pares de cada grupo:

```text
variabilidade_municipal =
    soma(variabilidade_do_grupo × número_de_pares_do_grupo)
    / soma(número_de_pares_do_grupo)
```

Assim, cada par tem o mesmo peso, e grupos maiores influenciam mais o resultado
municipal. A distância de cosseno pode, em tese, variar de 0 a 2. A escala
visual atual do painel usa 0 a 1 e ainda não representa níveis de severidade.

### 5.2 Métricas

**Variabilidade média** é a média ponderada das distâncias dos pares
analisados.

**Grupos analisados** é a quantidade de combinações município-fornecedor que
atenderam aos limites de tamanho e possuíam dados semânticos suficientes.

**Cobertura de embeddings** mede a completude semântica da base:

```text
cobertura_embeddings = empenhos_com_embedding × 100 / total_de_empenhos
```

Também são preservados os números de empenhos analisados e de pares calculados,
para que o auditor possa avaliar a sustentação do resultado.

### 5.3 Situações apresentadas

| Situação | Significado |
|---|---|
| `com_resultados` | Há pelo menos um grupo elegível com variabilidade calculada. |
| `sem_grupos_elegiveis` | Há dados, mas nenhum grupo atendeu aos critérios. |
| `sem_dados` | Não há registros territoriais para o recorte. |

Alta variabilidade pode decorrer de atuação diversificada do fornecedor,
descrições genéricas, problemas de qualidade dos dados ou objetos realmente
heterogêneos. Ela não caracteriza irregularidade por si só.

### 5.4 Decisões solicitadas aos auditores

| Tema | Proposta atual | Parecer/ajuste |
|---|---|---|
| Unidade de agrupamento | município + raiz do CNPJ | |
| Tamanho mínimo | 5 empenhos | |
| Tamanho máximo | 50 empenhos | |
| Peso municipal | cada par com o mesmo peso | |
| Alternativa a comparar | cada grupo com o mesmo peso | |
| Interpretação | dispersão descritiva para triagem | |
| Escala visual | 0 a 1, sem faixas de severidade | |
| Cobertura mínima de embeddings | ainda não definida | |

## 6. Indicadores territoriais de sobrepreço

### 6.1 Pivô e grupo de referência

Cada empenho elegível é tratado como um **pivô**. Para ele, o sistema procura
até 200 empenhos de referência que atendam simultaneamente aos seguintes
critérios:

- mesmo exercício;
- mesmo elemento da despesa;
- município diferente do pivô;
- valor positivo;
- embedding disponível;
- distância de cosseno de até 0,30.

O grupo precisa conter ao menos 20 referências, 4 valores distintos e
intervalo interquartil maior que zero. Quando essas condições são satisfeitas,
o limite estatístico é:

```text
IQR = Q3 - Q1
limite = Q3 + 1,5 × IQR
```

O pivô é sinalizado quando seu valor é maior que o limite. O processamento
territorial é local e determinístico; ele não usa o filtro opcional por modelo
de linguagem disponível na consulta interativa de sobrepreço.

### 6.2 Métricas

**Sinalizações** é a quantidade de pivôs cujo valor superou o limite.

**Valor sinalizado** é a soma integral dos valores dos pivôs sinalizados. Não é
estimativa de dano, excesso pago ou economia recuperável. Mesmo a diferença
entre o valor do pivô e o limite é apenas uma medida analítica, pois a base não
contém necessariamente quantidade, unidade, especificação, marca, frete,
local, prazo e outras condições de preço.

**Percentual sinalizado** usa somente pivôs com amostra suficiente:

```text
percentual_sinalizado = sinalizações × 100 / pivôs_com_amostra_suficiente
```

**Cobertura da amostra** informa quanto do universo elegível pôde ser avaliado:

```text
cobertura_amostra =
    pivôs_com_amostra_suficiente × 100 / pivôs_elegíveis
```

### 6.3 Situações apresentadas

| Situação | Significado |
|---|---|
| `com_sinalizacoes` | Há amostras suficientes e ao menos um pivô sinalizado. |
| `zero_sinalizacoes` | Há amostras suficientes e nenhum pivô sinalizado. |
| `amostra_insuficiente` | Existem pivôs elegíveis, mas nenhum obteve referência suficiente. |
| `sem_dados` | Não existem pivôs elegíveis para o recorte. |

### 6.4 Decisões solicitadas aos auditores

| Tema | Proposta atual | Parecer/ajuste |
|---|---|---|
| Comparação territorial | somente referências de outros municípios | |
| Classificação | mesmo elemento da despesa | |
| Distância máxima | 0,30 | |
| Quantidade máxima de referências | 200 | |
| Amostra mínima | 20 referências | |
| Diversidade mínima | 4 valores distintos | |
| Regra estatística | Q3 + 1,5 × IQR | |
| Nome “valor sinalizado” | soma integral, sem conotação de dano | |
| Condições comerciais ausentes | exigir inspeção documental | |
| Uso institucional | priorização de casos | |

## 7. Protocolo proposto de validação

### 7.1 Verificação da base

1. Conferir uma amostra do vínculo entre ente e município.
2. Verificar recortes com nomes ausentes, ambíguos ou corrigidos por alias.
3. Confirmar exercício, intervalo, data de referência e geração dos dados.
4. Conferir numeradores e denominadores de municípios selecionados.

### 7.2 Amostragem analítica

Para cada família, selecionar municípios de portes diferentes e resultados em
faixas baixa, intermediária e alta. Incluir deliberadamente situações sem
dados, com cobertura insuficiente e com resultado zero. Em cada estrato,
inspecionar casos detalhados e registrar:

| Campo | Preenchimento |
|---|---|
| Indicador e exercício | |
| Município | |
| Valor do indicador | |
| Numerador e denominador | |
| Quantidade de casos inspecionados | |
| Sinal útil para priorização? | sim / parcialmente / não |
| Possível falso positivo? | sim / não / inconclusivo |
| Informação ausente para concluir | |
| Justificativa do parecer | |
| Ajuste sugerido | |

### 7.3 Sensibilidade dos parâmetros

Recalcular uma amostra com valores próximos aos parâmetros atuais. O objetivo é
verificar se pequenas alterações mudam excessivamente a seleção ou a ordem dos
municípios. Recomenda-se comparar ao menos:

- fracionamento com mais de um limiar semântico e janela temporal;
- variabilidade com ponderação por pares e por grupos;
- sobrepreço com mais de uma distância máxima e multiplicador do IQR.

### 7.4 Linguagem e interpretação

Os auditores devem revisar títulos, legendas, avisos e nomes das métricas. A
redação deve distinguir claramente:

- sinal de priorização e achado de auditoria;
- valor associado e dano;
- ausência de sinal e ausência de dados;
- posição relativa no mapa e nível de gravidade.

## 8. Medição do custo anual do sobrepreço

O processamento de sobrepreço avalia cada pivô elegível e realiza uma busca
vetorial por referências. Antes de expandir a série histórica, deve-se medir o
custo de um exercício completo em ambiente representativo.

O comando abaixo executa a análise em transação somente leitura e grava o
relatório no diretório da geração, sem substituir os indicadores existentes:

```bash
cd backend
python -m pipeline benchmark-overprice <run_id> --anos 2020
```

Para obter buffers, arquivos temporários e índices efetivamente usados pelo
PostgreSQL, acrescentar `--explain-analyze`. Essa opção realiza uma segunda
passagem completa e deve ser reservada a uma janela controlada.

Registrar, por exercício:

| Medida | Resultado |
|---|---|
| Quantidade de empenhos no exercício | |
| Pivôs elegíveis | |
| Pivôs com amostra suficiente | |
| Sinalizações | |
| Tempo total decorrido | |
| Pivôs processados por segundo | |
| Uso máximo de memória | |
| Uso de CPU | |
| Leituras, arquivos temporários e I/O do PostgreSQL | |
| Quantidade de referências, percentis 50 e 95 | |
| Configuração e tamanho do índice vetorial | |
| Tamanho dos artefatos produzidos | |

O relatório preenche diretamente as contagens, os tempos, os recursos do
cliente, os percentis de referências, os tamanhos das relações e a configuração
dos índices. Métricas do processo servidor, como buffers e I/O temporário,
somente ficam disponíveis quando a execução inclui `--explain-analyze`.

A medição deve incluir grupos pequenos, medianos e grandes de elementos da
despesa, além da execução anual completa. Em uma amostra de pivôs, comparar a
recuperação aproximada do índice com a busca exata para estimar perda de
referências relevantes. Qualquer proposta de amostragem, redução do limite de
referências ou ajuste do índice deve ser avaliada também pelo impacto nos
resultados, não apenas pelo ganho de desempenho.

Os limites aceitáveis de duração, memória e uso do banco devem ser definidos
em conjunto pela equipe técnica e pela operação:

| Critério operacional | Limite aprovado |
|---|---|
| Duração máxima por exercício | |
| Memória máxima | |
| Espaço temporário máximo | |
| Janela permitida de execução | |
| Impacto permitido nas consultas interativas | |
| Perda máxima de recuperação na busca aproximada | |

## 9. Registro da decisão

Para cada família de indicadores, marcar uma opção e registrar as condições:

- [ ] Aprovada para uso em priorização.
- [ ] Aprovada com ajustes ou condições.
- [ ] Requer nova evidência antes da aprovação.
- [ ] Rejeitada na formulação atual.

| Família | Decisão | Condições, ajustes e evidências pendentes |
|---|---|---|
| Fracionamento | | |
| Variabilidade semântica | | |
| Sobrepreço | | |
| Política de atualização dos dados | | |
| Escalas e linguagem do painel | | |

### Responsáveis

| Nome | Função | Unidade | Data | Assinatura/registro |
|---|---|---|---|---|
| | | | | |
| | | | | |
| | | | | |

### Próxima revisão

Os parâmetros e as faixas devem ser revistos quando houver mudança relevante
na fonte, no modelo de embeddings, na política de classificação, no período
analisado ou quando a validação amostral indicar perda de utilidade.
