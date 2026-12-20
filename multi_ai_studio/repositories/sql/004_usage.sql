-- Additive and repeatable. Usage survives room deletion (provider charges do too).
-- Freeze v3's implicit configuration only for pre-existing rooms. Explicit
-- appointments, participation, ordering and versions are never overwritten.
INSERT INTO {schema}.court_configs (conversation_id, version, config)
SELECT conversation_id, 1, jsonb_build_object(
    'appointments', (SELECT jsonb_agg(jsonb_build_object(
        'office_id', office_id, 'provider_id', 'mock', 'model_name', 'mock-v1',
        'system_prompt', '당신은 ' || name || '입니다. 담당 역할: ' || duty ||
            '. 앞선 논의와 사용자 요구를 반영하고 최종 결정은 국왕인 사용자에게 맡기세요.'))
        FROM (VALUES
            ('yeonguijeong', '영의정', '총괄 기획'), ('jwauijeong', '좌의정', '분석 및 검토'),
            ('uuijeong', '우의정', '대안 제시'), ('ijo', '이조판서', '인사 및 일정 관리'),
            ('hojo', '호조판서', '경제 및 재무 분석'), ('yejo', '예조판서', '교육 및 문서 작성'),
            ('byeongjo', '병조판서', '보안 및 전략'), ('hyeongjo', '형조판서', '규칙 및 리스크 검토'),
            ('gongjo', '공조판서', '개발 및 인프라 구축'), ('sagwan', '사관', '대화 기록 및 요약')
        ) AS offices(office_id, name, duty)),
    'execution_order', jsonb_build_array('yeonguijeong', 'jwauijeong'), 'auto_summary', false)
FROM {schema}.conversations
WHERE NOT EXISTS (SELECT 1 FROM {schema}.schema_migrations WHERE version = 4)
ON CONFLICT (conversation_id) DO NOTHING;

CREATE TABLE IF NOT EXISTS {schema}.usage_calls (
    call_id UUID PRIMARY KEY,
    created_at TIMESTAMPTZ NOT NULL,
    record JSONB NOT NULL
);
CREATE INDEX IF NOT EXISTS usage_calls_created_idx ON {schema}.usage_calls (created_at);
CREATE TABLE IF NOT EXISTS {schema}.usage_blocks (
    account_scope TEXT PRIMARY KEY,
    record JSONB NOT NULL
);
-- Recover only observations already stored in assistant messages. Failed calls
-- and historical OAuth account identity cannot be reconstructed or estimated.
INSERT INTO {schema}.usage_calls (call_id, created_at, record)
SELECT md5(conversation_id || ':' || message_id)::uuid, created_at,
    jsonb_build_object(
        'call_id', md5(conversation_id || ':' || message_id)::uuid::text,
        'conversation_id', conversation_id, 'office_id', COALESCE(agent_id, 'unknown'),
        'provider_id', provider_id, 'model_name', COALESCE(model_name, 'unknown'),
        'account_scope', CASE WHEN provider_id LIKE 'timely%' THEN 'school:timely'
            WHEN provider_id = 'chatgpt' THEN 'personal:chatgpt:historical-unattributed'
            ELSE 'personal:' || provider_id || ':configured' END,
        'outcome', 'legacy_observed', 'prompt_tokens', prompt_tokens,
        'completion_tokens', completion_tokens, 'reasoning_tokens', reasoning_tokens)
FROM {schema}.messages
WHERE role = 'assistant' AND provider_id IS NOT NULL AND provider_id <> 'mock'
    AND NOT EXISTS (SELECT 1 FROM {schema}.schema_migrations WHERE version = 4)
ON CONFLICT (call_id) DO NOTHING;
INSERT INTO {schema}.schema_migrations (version) VALUES (4) ON CONFLICT DO NOTHING;
