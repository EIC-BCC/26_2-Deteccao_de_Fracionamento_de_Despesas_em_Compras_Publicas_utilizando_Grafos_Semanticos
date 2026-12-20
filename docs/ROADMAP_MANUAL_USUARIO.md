# Roadmap — Atualização do Manual do Usuário do NEMESIS

## Objetivo

Atualizar `docs/manuais/NEMESIS_Manual_do_Usuario.tex` para que as
orientações correspondam à interface e aos fluxos implementados na revisão
`8fb0e0c`. O texto deve descrever somente controles visíveis e comportamentos
disponíveis ao usuário, registrar limitações da versão e evitar imagens
substituídas por marcadores provisórios.

## Plano de execução

### 1. Identificação e navegação

- [x] registrar versão, data e revisão do sistema usada como referência;
- [x] descrever a exibição dos módulos conforme as permissões do usuário;
- [x] documentar perfil, ajuda, idioma, desconexão e acesso negado;
- [x] documentar as operações disponíveis ao administrador.

### 2. Consulta e fracionamentos

- [x] limitar os filtros da consulta semântica aos campos existentes;
- [x] documentar validação, paginação, ordenação e limpeza da consulta;
- [x] limitar a configuração de fracionamentos a município,
  jurisdicionado e ano;
- [x] corrigir as colunas da lista de grupos e os campos do detalhe do empenho;
- [x] manter os gráficos e as advertências que correspondem à interface.

### 3. Sobrepreço e consistência descritiva

- [x] limitar a entrada de sobrepreço a ano e descrição;
- [x] documentar filtro LLM, alternância das listas, filtro textual, ordenação,
  detalhe do empenho e gráficos;
- [x] corrigir os parâmetros da consistência descritiva;
- [x] explicar a composição por dimensão institucional e CNPJ raiz;
- [x] documentar tabela, pesquisa, ordenação e paginação dos empenhos do
  grupo.

### 4. Demais visualizações

- [x] conferir integralmente o Painel Geográfico com a implementação;
- [x] documentar a Projeção 3D e deixar claro que ela não possui atalho na
  tela inicial da revisão de referência;
- [x] atualizar a tabela de escolha de módulos e o fluxo recomendado.

### 5. Revisão editorial e validação

- [x] preservar os pontos de captura com placeholders controlados e registrar
  nome do arquivo, legenda, referência e explicação de cada imagem;
- [x] eliminar afirmações genéricas que possam sugerir controles inexistentes;
- [x] atualizar solução de problemas e glossário;
- [x] compilar o documento duas vezes com `pdflatex`;
- [x] eliminar erros, referências quebradas e avisos evitáveis de compilação;
- [x] revisar visualmente capa, sumário, tabelas e quebras de página.

## Critérios de aceite

- [x] todos os filtros e comandos descritos existem na interface atual;
- [x] todos os módulos expostos na página inicial possuem orientação de uso;
- [x] recursos acessíveis apenas por rota direta estão identificados como tal;
- [x] o texto distingue indício analítico de conclusão de auditoria;
- [x] capturas ainda ausentes aparecem explicitamente como pendentes e não são
  confundidas com telas reais; nenhum segredo é reproduzido;
- [x] o LaTeX compila e o PDF final é legível.

## Pendência para a edição ilustrada

- [ ] substituir os 17 placeholders pelas capturas reais e validadas das telas,
  preservando os nomes de arquivo, legendas, referências e explicações já
  registradas no documento.
