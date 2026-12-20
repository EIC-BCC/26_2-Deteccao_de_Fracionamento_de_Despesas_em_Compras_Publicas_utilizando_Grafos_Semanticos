# Backup e restauração

O procedimento operacional de backup e restauração foi consolidado na seção
**Backup e restauração** de [DEPLOY.md](DEPLOY.md#12-backup-e-restauração).

Use esse procedimento porque uma recuperação completa exige dois conjuntos
coerentes:

- o dump do PostgreSQL, que contém o plano de controle e os schemas das
  gerações;
- a árvore `backend/data/pipeline/runs`, que contém os artefatos registrados
  pelo pipeline.

Este arquivo permanece apenas para preservar links existentes. Não mantenha
comandos de recuperação concorrentes aqui.
