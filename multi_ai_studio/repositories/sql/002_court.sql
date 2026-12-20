-- Additive, idempotent migration: legacy messages retain NULL office names.
ALTER TABLE {schema}.messages ADD COLUMN IF NOT EXISTS office_name TEXT;

CREATE TABLE IF NOT EXISTS {schema}.court_configs (
    conversation_id TEXT PRIMARY KEY REFERENCES {schema}.conversations(conversation_id),
    version BIGINT NOT NULL CHECK (version > 0),
    config JSONB NOT NULL
);

INSERT INTO {schema}.schema_migrations (version)
VALUES (2) ON CONFLICT (version) DO NOTHING;
