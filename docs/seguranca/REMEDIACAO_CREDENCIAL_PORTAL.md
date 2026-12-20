# Remediação da credencial do Portal da Transparência

Este procedimento trata a credencial que esteve versionada em
`backend/get_empenhos_from_api.py`. O valor comprometido não deve ser copiado
para tickets, mensagens, comandos documentados ou relatórios.

## Estado da correção

- [x] O script deixou de conter uma credencial literal.
- [x] A configuração passou para `PORTAL_TRANSPARENCIA_API_KEY`.
- [x] Testes impedem chamadas sem configuração e verificam que erros não
  exponham a chave.
- [x] O repositório possui verificação local de credenciais literais.
- [x] Uma reescrita foi simulada e validada em um espelho local isolado.
- [x] O responsável pela credencial confirmou sua revogação ou rotação.
- [x] Todas as referências Git compartilhadas foram reescritas e verificadas.
- [ ] Colaboradores descartaram clones e branches baseados no histórico antigo.

## Evidência da simulação local

Em 28 de setembro de 2026, uma cópia espelho local foi reescrita com
`git-filter-repo`, sem alterar o repositório de trabalho nem publicar
referências. A validação produziu os seguintes resultados:

- 162 commits foram mapeados pela reescrita;
- 21 referências locais de branches e tags foram processadas no espelho;
- 898 blobs alcançáveis foram examinados pela busca exata;
- nenhuma ocorrência da credencial comprometida permaneceu nesses blobs;
- `git fsck --full --no-dangling` terminou sem erros;
- a árvore da ponta de `feature/seguranca-autenticacao` permaneceu idêntica à
  árvore anterior, embora o identificador do commit tenha mudado de
  `22e8a068626edb17477205e13d3a42cd92a68d20` para
  `ca8062610c9806142b985a8456bcd771e5d7cac4` no espelho.

Essa evidência confirmou o procedimento antes da janela de manutenção.

## Evidência da execução

Em 28 de setembro de 2026, após a confirmação da revogação ou rotação, a
reescrita definitiva foi executada a partir de um novo espelho do GitHub. O
processo:

- reescreveu 163 commits e 21 branches consideradas no clone local;
- publicou atomicamente 12 branches existentes e a nova branch
  `feature/seguranca-autenticacao`, com proteção pelo hash anterior de cada
  referência;
- verificou que as 13 pontas remotas correspondem ao espelho saneado;
- examinou 898 blobs alcançáveis e encontrou zero ocorrências exatas da
  credencial;
- removeu uma referência temporária local que ainda alcançava o conteúdo
  antigo;
- expirou os reflogs, executou a coleta de lixo e confirmou que o commit
  contaminado não existe mais no clone de trabalho;
- preservou a árvore de arquivos da branch de segurança durante a troca dos
  identificadores dos commits.

Ainda é necessário confirmar que colaboradores descartaram clones e branches
baseados no histórico anterior. Forks, caches do provedor, artefatos de CI e
pull requests também devem ser conferidos conforme o procedimento
institucional.

## Contenção

1. Revogar ou rotacionar a credencial no serviço emissor.
2. Registrar no sistema institucional de incidentes apenas o identificador da
   credencial, a data e o responsável pela rotação.
3. Distribuir a nova credencial pelo mecanismo institucional de segredos.
4. Confirmar que a credencial anterior não autentica mais antes de alterar o
   histórico Git.

## Uso após a rotação

Defina a nova chave somente no ambiente local ou no cofre de segredos da
plataforma:

```bash
export PORTAL_TRANSPARENCIA_API_KEY='<chave-rotacionada>'
python backend/get_empenhos_from_api.py 16/08/2025 \
  --limite 100 --output-dir backend/data/importacoes
```

Arquivos `.env` estão ignorados pelo Git. A variável não deve receber valor em
`deploy/env.example`, README, testes ou configurações versionadas.

## Preparação da limpeza do histórico

A limpeza altera identificadores de commits e exige uma janela sem pushes.
Antes de executá-la:

1. confirmar a rotação da chave;
2. listar branches, tags, pull requests, forks e clones compartilhados;
3. avisar os colaboradores de que um novo clone será necessário;
4. proteger temporariamente o remoto contra novos pushes;
5. escolher um operador autorizado para reescrever todas as referências.

Use uma substituição exata com `git filter-repo` em um clone espelho. O arquivo
de substituição deve ficar fora do repositório, ter permissões restritas e ser
destruído ao final. Não informe o valor comprometido diretamente na linha de
comando, pois ele pode aparecer no histórico do shell ou na lista de processos.

Depois da reescrita, o operador deve publicar de forma coordenada todas as
branches e tags afetadas, remover referências antigas conforme a política do
provedor e solicitar novos clones. Pull requests, caches de CI, artefatos e
forks devem ser verificados separadamente.

## Verificação

Execute no histórico reescrito uma ferramenta institucional de detecção de
segredos e uma busca exata pelo valor comprometido, sem imprimir esse valor. A
remediação termina somente quando:

- a chave anterior está revogada;
- nenhuma referência compartilhada alcança o objeto contaminado;
- caches, artefatos e forks foram tratados;
- os testes e `python backend/scripts/check_secrets.py` passam;
- a equipe confirmou a troca ou o descarte dos clones antigos.
