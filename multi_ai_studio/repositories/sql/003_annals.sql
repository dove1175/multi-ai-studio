-- Additive and idempotent. No existing messages or configurations are rewritten.
ALTER TABLE {schema}.conversations ADD COLUMN IF NOT EXISTS title TEXT NOT NULL DEFAULT '';
CREATE TABLE IF NOT EXISTS {schema}.annals (
    conversation_id TEXT NOT NULL REFERENCES {schema}.conversations(conversation_id),
    annal_id TEXT NOT NULL,
    turn_version BIGINT NOT NULL,
    created_at TIMESTAMPTZ NOT NULL,
    record JSONB NOT NULL,
    PRIMARY KEY (conversation_id, annal_id),
    UNIQUE (conversation_id, turn_version)
);
INSERT INTO {schema}.schema_migrations (version) VALUES (3) ON CONFLICT (version) DO NOTHING;
