-- Initialize required PostgreSQL extensions
-- This file must run before any tables are created

-- Create the pgvector extension for vector similarity operations
CREATE EXTENSION IF NOT EXISTS vector;

-- Create pgcrypto for deterministic SHA-256 fingerprints used by shared caches
CREATE EXTENSION IF NOT EXISTS pgcrypto;

-- Verify the extension is available
SELECT 'pgvector and pgcrypto extensions successfully created' AS status;
