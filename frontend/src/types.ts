export type Provider = 'mock' | 'gemini' | 'groq';

export interface Message {
  message_id: string;
  role: string;
  content: string;
  agent_id: string | null;
  provider_id: string | null;
  model_name: string | null;
  created_at: string;
  finish_reason: string | null;
  output_token_limit: number | null;
  prompt_tokens: number | null;
  completion_tokens: number | null;
  reasoning_tokens: number | null;
  is_truncated: boolean;
}

export interface ConversationSummary {
  conversation_id: string;
  version: number;
  created_at: string;
  message_count: number;
}

export interface Conversation {
  conversation_id: string;
  version: number;
  created_at: string;
  messages: Message[];
}

export interface ConversationPage {
  items: ConversationSummary[];
  limit: number;
  offset: number;
}

export interface TurnRequest {
  prompt: string;
  planner_provider: Provider;
  reviewer_provider: Provider;
  mode: 'collaboration';
}

export interface TurnResponse {
  conversation_id: string;
  version: number;
  messages: Message[];
  warnings: string[];
}

export interface Health {
  status: 'ok';
  storage: 'memory' | 'postgres';
}

export const PROVIDERS: ReadonlyArray<{ value: Provider; label: string }> = [
  { value: 'mock', label: 'Mock · mock-v1' },
  { value: 'gemini', label: 'Gemini · gemini-3.1-flash-lite' },
  { value: 'groq', label: 'GPT-OSS (Groq) · openai/gpt-oss-120b' },
];
