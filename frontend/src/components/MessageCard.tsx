import type { Message } from '../types';
import { SafeMarkdown } from './SafeMarkdown';

export function formatTime(value: string): string {
  const date = new Date(value);
  return Number.isNaN(date.getTime()) ? value : date.toLocaleString('ko-KR');
}

export function MessageCard({ message }: { message: Message }) {
  const user = message.role === 'user';
  const name = user ? '사용자' : message.office_name || (message.agent_id === 'planner' ? 'Planner'
    : message.agent_id === 'reviewer' ? 'Reviewer' : message.agent_id || 'AI');
  const tokenValue = (value: number | null) => value === null ? '미제공' : value.toLocaleString('ko-KR');
  return (
    <article className={`message-card ${user ? 'user-message' : 'assistant-message'}`} aria-label={`${name} 메시지`}>
      <header className="message-header">
        <strong>{name}</strong>
        <time dateTime={message.created_at}>{formatTime(message.created_at)}</time>
      </header>
      {!user && (
        <p className="model-attribution">
          <span>{message.provider_id || 'Provider 정보 없음'}</span>
          <code>{message.model_name || '모델 정보 없음'}</code>
        </p>
      )}
      {user ? <p className="user-text">{message.content}</p> : <SafeMarkdown content={message.content} />}
      {message.is_truncated && (
        <p className="truncation-warning">
          응답 잘림 · 토큰 한도에 도달했습니다. 서버의 출력 토큰 설정을 확인해 주세요. 자동으로 이어 쓰지 않습니다.
        </p>
      )}
      {!user && (
        <details className="metadata">
          <summary>응답 메타데이터</summary>
          <dl>
            <div><dt>종료 사유</dt><dd>{message.finish_reason || 'unknown'}</dd></div>
            <div><dt>출력 토큰 한도</dt><dd>{tokenValue(message.output_token_limit)}</dd></div>
            <div><dt>입력 토큰</dt><dd>{tokenValue(message.prompt_tokens)}</dd></div>
            <div><dt>출력 토큰</dt><dd>{tokenValue(message.completion_tokens)}</dd></div>
            <div><dt>추론 토큰</dt><dd>{tokenValue(message.reasoning_tokens)}</dd></div>
          </dl>
        </details>
      )}
    </article>
  );
}
