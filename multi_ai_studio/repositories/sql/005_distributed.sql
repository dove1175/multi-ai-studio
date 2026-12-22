-- Additive distributed execution and opt-in encrypted OAuth state.
CREATE TABLE IF NOT EXISTS {schema}.executions (
 request_id UUID PRIMARY KEY, conversation_id TEXT NOT NULL REFERENCES {schema}.conversations(conversation_id) ON DELETE CASCADE,
 fingerprint TEXT NOT NULL, owner UUID NOT NULL, state TEXT NOT NULL CHECK(state IN ('running','completed','failed','interrupted')),
 lease_until TIMESTAMPTZ NOT NULL, created_at TIMESTAMPTZ NOT NULL DEFAULT clock_timestamp(),
 result_version BIGINT, message_ids JSONB);
CREATE UNIQUE INDEX IF NOT EXISTS executions_one_active_room ON {schema}.executions(conversation_id) WHERE state='running';
CREATE TABLE IF NOT EXISTS {schema}.oauth_state (name TEXT PRIMARY KEY, ciphertext BYTEA NOT NULL);
CREATE TABLE IF NOT EXISTS {schema}.oauth_exchanges (fingerprint TEXT PRIMARY KEY, created_at TIMESTAMPTZ NOT NULL DEFAULT clock_timestamp());
INSERT INTO {schema}.schema_migrations(version) VALUES(5) ON CONFLICT DO NOTHING;
