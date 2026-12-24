export type Provider = 'mock' | 'gemini' | 'groq' | 'chatgpt' | 'timely' | 'timely_claude' | 'timely_gemini' | 'timely_solar';

export interface Message {
  message_id: string;
  role: string;
  content: string;
  agent_id: string | null;
  office_name?: string | null;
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
  title?: string;
  conversation_id: string;
  version: number;
  created_at: string;
  message_count: number;
}

export interface Conversation {
  title?: string;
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
  planner_model?: string;
  reviewer_model?: string;
  chatgpt_account_id?: string;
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


export interface ChatGPTAccount {
  account_id: string;
  label: string;
  connected: boolean;
  plan_usage_enabled: boolean;
  plan_only_confirmed: boolean;
  welcome_required: boolean;
  usage_blocked: boolean;
}

export interface ChatGPTConnection {
  accounts: ChatGPTAccount[];
  active_account_id: string | null;
  usage_url: string;
}

export interface ChatGPTModel { slug: string; display_name: string }
export interface ChatGPTModelCatalog { account_id: string; models: ChatGPTModel[] }
export interface ChatGPTCapabilities {
  accountId: string | null;
  models: ChatGPTModel[];
  ready: boolean;
  /** Why ChatGPT cannot be used yet, safe to show to the user. */
  reason?: string;
}

export const PROVIDERS: ReadonlyArray<{ value: Provider; label: string }> = [
  { value: 'mock', label: 'Mock · mock-v1' },
  { value: 'gemini', label: 'Gemini · gemini-3.1-flash-lite' },
  { value: 'groq', label: 'GPT-OSS (Groq) · openai/gpt-oss-120b' },
  { value: 'timely', label: 'Timely · 가천대 학교 GPT' },
  { value: 'timely_claude', label: 'Timely · 가천대 학교 Claude' },
  { value: 'timely_gemini', label: 'Timely · 가천대 학교 Gemini' },
  { value: 'timely_solar', label: 'Timely · 가천대 학교 Solar' },
];


export interface ExecutionOutcome {
 status:'completed'|'not_performed'|'needs_review';
 basis:'self_report'|'text_signal'|'unstructured'|'truncated'|'legacy';
 reason:string;
}
