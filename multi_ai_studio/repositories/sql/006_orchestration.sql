-- Additive HITL workflow state; no existing conversation/config rewrite.
CREATE TABLE IF NOT EXISTS {schema}.workflows (
 workflow_id UUID PRIMARY KEY, conversation_id TEXT NOT NULL REFERENCES {schema}.conversations(conversation_id) ON DELETE CASCADE,
 version BIGINT NOT NULL DEFAULT 0, record JSONB NOT NULL, created_at TIMESTAMPTZ NOT NULL DEFAULT clock_timestamp());
ALTER TABLE {schema}.executions ADD COLUMN IF NOT EXISTS workflow_id UUID REFERENCES {schema}.workflows(workflow_id) ON DELETE SET NULL;
ALTER TABLE {schema}.executions ADD COLUMN IF NOT EXISTS observations JSONB NOT NULL DEFAULT '[]';
CREATE INDEX IF NOT EXISTS workflows_room_idx ON {schema}.workflows(conversation_id,created_at DESC);
CREATE INDEX IF NOT EXISTS executions_workflow_idx ON {schema}.executions(workflow_id);
INSERT INTO {schema}.schema_migrations(version) VALUES(6) ON CONFLICT DO NOTHING;
