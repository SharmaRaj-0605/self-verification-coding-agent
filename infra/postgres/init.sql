CREATE EXTENSION IF NOT EXISTS vector;
CREATE SCHEMA IF NOT EXISTS api; CREATE SCHEMA IF NOT EXISTS agent;
CREATE SCHEMA IF NOT EXISTS indexing; CREATE SCHEMA IF NOT EXISTS evaluation;
CREATE TABLE IF NOT EXISTS api.projects (id TEXT PRIMARY KEY, name TEXT, source TEXT, path TEXT, created_at TIMESTAMPTZ DEFAULT now());
CREATE TABLE IF NOT EXISTS agent.tasks (id TEXT PRIMARY KEY, project_id TEXT, prompt TEXT, status TEXT, attempts INT DEFAULT 0,
  events JSONB DEFAULT '[]', patch TEXT, verification JSONB DEFAULT '{}', risky BOOLEAN DEFAULT false, created_at TIMESTAMPTZ DEFAULT now());
CREATE TABLE IF NOT EXISTS agent.memories (id BIGSERIAL PRIMARY KEY, project_id TEXT, kind TEXT, text TEXT,
  pinned BOOLEAN DEFAULT false, confidence REAL DEFAULT 0.8, created_at TIMESTAMPTZ DEFAULT now());
CREATE TABLE IF NOT EXISTS indexing.chunks (id BIGSERIAL PRIMARY KEY, project_id TEXT, path TEXT, symbols JSONB,
  preview TEXT, embedding vector(256), sha256 TEXT, UNIQUE (project_id, path));
CREATE INDEX IF NOT EXISTS chunks_project_idx ON indexing.chunks (project_id);
CREATE TABLE IF NOT EXISTS evaluation.runs (id BIGSERIAL PRIMARY KEY, benchmark TEXT, metrics JSONB, created_at TIMESTAMPTZ DEFAULT now());
