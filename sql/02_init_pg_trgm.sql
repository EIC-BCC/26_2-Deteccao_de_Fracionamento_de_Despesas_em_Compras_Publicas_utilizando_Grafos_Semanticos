-- Extensão usada pelos catálogos de preenchimento automático.
CREATE EXTENSION IF NOT EXISTS pg_trgm WITH SCHEMA public;

SELECT 'pg_trgm extension successfully created' AS status;
