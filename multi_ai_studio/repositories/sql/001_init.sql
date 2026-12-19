-- Additive initialization only. Existing rows, tables and volumes are preserved.
CREATE SCHEMA IF NOT EXISTS {schema};

CREATE TABLE IF NOT EXISTS {schema}.schema_migrations (
    version INTEGER PRIMARY KEY,
    applied_at TIMESTAMPTZ NOT NULL DEFAULT CURRENT_TIMESTAMP
);

CREATE TABLE IF NOT EXISTS {schema}.conversations (
    conversation_id TEXT PRIMARY KEY CHECK (btrim(conversation_id) <> ''),
    version BIGINT NOT NULL DEFAULT 0 CHECK (version >= 0),
    created_at TIMESTAMPTZ NOT NULL
);

CREATE TABLE IF NOT EXISTS {schema}.messages (
    conversation_id TEXT NOT NULL REFERENCES {schema}.conversations(conversation_id),
    message_id TEXT NOT NULL,
    ordinal BIGINT NOT NULL CHECK (ordinal > 0),
    turn_version BIGINT NOT NULL CHECK (turn_version > 0),
    role TEXT NOT NULL CHECK (role IN ('system', 'user', 'assistant')),
    content TEXT NOT NULL CHECK (btrim(content) <> ''),
    agent_id TEXT,
    provider_id TEXT,
    model_name TEXT,
    finish_reason TEXT,
    output_token_limit INTEGER CHECK (output_token_limit > 0),
    prompt_tokens BIGINT CHECK (prompt_tokens >= 0),
    completion_tokens BIGINT CHECK (completion_tokens >= 0),
    reasoning_tokens BIGINT CHECK (reasoning_tokens >= 0),
    created_at TIMESTAMPTZ NOT NULL,
    PRIMARY KEY (conversation_id, message_id),
    UNIQUE (conversation_id, ordinal)
);

INSERT INTO {schema}.schema_migrations (version)
VALUES (1) ON CONFLICT (version) DO NOTHING;
