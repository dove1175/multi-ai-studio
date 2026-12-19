import type { Conversation, ConversationSummary, Message } from '../types';

export const ROOM_ID = '11111111-1111-4111-8111-111111111111';
export const CREATED_AT = '2026-01-01T00:00:00Z';

export function message(overrides: Partial<Message> = {}): Message {
  return {
    message_id: 'answer-1', role: 'assistant', content: '**계획**을 제안합니다.',
    agent_id: 'planner', provider_id: 'mock', model_name: 'mock-v1',
    created_at: CREATED_AT, finish_reason: 'stop', output_token_limit: null,
    prompt_tokens: null, completion_tokens: null, reasoning_tokens: null,
    is_truncated: false, ...overrides,
  };
}

export function room(messages: Message[] = []): Conversation {
  return { conversation_id: ROOM_ID, created_at: CREATED_AT, version: messages.length ? 1 : 0, messages };
}

export function summary(id = ROOM_ID): ConversationSummary {
  return { conversation_id: id, created_at: CREATED_AT, version: 0, message_count: 0 };
}
