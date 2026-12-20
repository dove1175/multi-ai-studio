import { useCallback, useEffect, useRef, useState, type FormEvent } from 'react';
import { api, describeError, isAborted } from './api';
import { MessageCard, formatTime } from './components/MessageCard';
import { ChatGPTConnectionPanel } from './components/ChatGPTConnectionPanel';
import { TimelyModelPanel } from './components/TimelyModelPanel';
import { CourtPanel } from './components/CourtPanel';
import { PalaceScene } from './components/PalaceScene';
import { PixelCharacter } from './components/PixelCharacter';
import { useTimelyCatalog } from './hooks/useTimelyCatalog';
import { PROVIDERS, type Conversation, type ConversationSummary, type Health, type Message, type Provider, type ChatGPTCapabilities } from './types';

function rememberConversation(id: string) {
  const url = new URL(window.location.href);
  url.searchParams.set('conversation', id);
  window.history.replaceState(null, '', url);
}

function localQuestion(content: string): Message {
  return {
    message_id: 'pending-user-' + crypto.randomUUID(), role: 'user', content,
    created_at: new Date().toISOString(), agent_id: null, provider_id: null,
    model_name: null, finish_reason: null, output_token_limit: null,
    prompt_tokens: null, completion_tokens: null, reasoning_tokens: null, is_truncated: false,
  };
}

export default function App() {
  const [rooms, setRooms] = useState<ConversationSummary[]>([]);
  const [nextOffset, setNextOffset] = useState(0);
  const [hasMore, setHasMore] = useState(false);
  const [listLoading, setListLoading] = useState(false);
  const [listError, setListError] = useState<string | null>(null);
  const [conversation, setConversation] = useState<Conversation | null>(null);
  const [loadingConversation, setLoadingConversation] = useState(false);
  const [pending, setPending] = useState<'create' | 'send' | null>(null);
  const [health, setHealth] = useState<Health | null>(null);
  const [healthError, setHealthError] = useState(false);
  const [prompt, setPrompt] = useState('');
  const [courtMode, setCourtMode] = useState(false);
  const [courtBusy, setCourtBusy] = useState(false);
  // Explicit choices override server defaults. A fresh page always starts with Mock.
  const [planner, setPlanner] = useState<Provider>('mock');
  const [reviewer, setReviewer] = useState<Provider>('mock');
  const [chatgpt, setChatgpt] = useState<ChatGPTCapabilities>({ accountId: null, models: [], ready: false });
  const [plannerModel, setPlannerModel] = useState('');
  const [reviewerModel, setReviewerModel] = useState('');
  const [authRefresh, setAuthRefresh] = useState(0);
  const schoolGemini = useTimelyCatalog(api.timelyGeminiModels, planner === 'timely_gemini', reviewer === 'timely_gemini');
  const schoolSolar = useTimelyCatalog(api.timelySolarModels, planner === 'timely_solar', reviewer === 'timely_solar');
  const [timelyModels, setTimelyModels] = useState<{ id: string }[]>([]);
  const [timelyLoading, setTimelyLoading] = useState(false);
  const [timelyError, setTimelyError] = useState<string | null>(null);
  const [plannerTimelyModel, setPlannerTimelyModel] = useState('');
  const [reviewerTimelyModel, setReviewerTimelyModel] = useState('');
  const timelyLock = useRef(false);
  const usesTimely = planner === 'timely' || reviewer === 'timely';
  const timelySelectionValid = !usesTimely || (!timelyLoading
    && (planner !== 'timely' || timelyModels.some((model) => model.id === plannerTimelyModel))
    && (reviewer !== 'timely' || timelyModels.some((model) => model.id === reviewerTimelyModel)));
  const [claudeModels, setClaudeModels] = useState<{ id: string }[]>([]);
  const [claudeLoading, setClaudeLoading] = useState(false);
  const [claudeError, setClaudeError] = useState<string | null>(null);
  const [plannerClaudeModel, setPlannerClaudeModel] = useState('');
  const [reviewerClaudeModel, setReviewerClaudeModel] = useState('');
  const claudeLock = useRef(false);
  const usesClaude = planner === 'timely_claude' || reviewer === 'timely_claude';
  const claudeSelectionValid = !usesClaude || (!claudeLoading
    && (planner !== 'timely_claude' || claudeModels.some((model) => model.id === plannerClaudeModel))
    && (reviewer !== 'timely_claude' || claudeModels.some((model) => model.id === reviewerClaudeModel)));

  async function refreshClaudeModels() {
    if (claudeLock.current) return;
    claudeLock.current = true;
    setClaudeLoading(true);
    setClaudeError(null);
    setClaudeModels([]);
    setPlannerClaudeModel('');
    setReviewerClaudeModel('');
    try {
      const catalog = await api.timelyClaudeModels();
      setClaudeModels(catalog.models);
    } catch (failure) {
      setClaudeError(describeError(failure));
    } finally {
      setClaudeLoading(false);
      claudeLock.current = false;
    }
  }

  async function refreshTimelyModels() {
    if (timelyLock.current) return;
    timelyLock.current = true;
    setTimelyLoading(true);
    setTimelyError(null);
    // A failed refresh must not leave an old catalog usable.
    setTimelyModels([]);
    setPlannerTimelyModel('');
    setReviewerTimelyModel('');
    try {
      const catalog = await api.timelyModels();
      setTimelyModels(catalog.models);
    } catch (failure) {
      setTimelyError(describeError(failure));
    } finally {
      setTimelyLoading(false);
      timelyLock.current = false;
    }
  }
  const previousChatGPTAccount = useRef<string | null>(null);
  const onChatGPTChange = useCallback((next: ChatGPTCapabilities) => {
    const changedAccount = previousChatGPTAccount.current !== next.accountId;
    previousChatGPTAccount.current = next.accountId;
    setChatgpt(next);
    setPlannerModel((current) => !changedAccount && next.models.some((model) => model.slug === current) ? current : '');
    setReviewerModel((current) => !changedAccount && next.models.some((model) => model.slug === current) ? current : '');
  }, []);
  const usesChatGPT = planner === 'chatgpt' || reviewer === 'chatgpt';
  const chatgptSelectionValid = !usesChatGPT || (chatgpt.ready && !!chatgpt.accountId
    && (planner !== 'chatgpt' || chatgpt.models.some((model) => model.slug === plannerModel))
    && (reviewer !== 'chatgpt' || chatgpt.models.some((model) => model.slug === reviewerModel)));
  const [error, setError] = useState<string | null>(null);
  const [notice, setNotice] = useState<string | null>(null);
  const lock = useRef(false);
  const listRequest = useRef(0);
  const busy = pending !== null || loadingConversation || courtBusy;

  async function refreshList(offset = 0, signal?: AbortSignal) {
    const requestId = ++listRequest.current;
    setListLoading(true);
    setListError(null);
    try {
      const page = await api.list(offset, signal);
      if (requestId !== listRequest.current) return;
      setRooms((previous) => {
        const combined = offset === 0 ? page.items : [...previous, ...page.items];
        return combined.filter((room, index, all) =>
          all.findIndex((other) => other.conversation_id === room.conversation_id) === index);
      });
      setNextOffset(offset + page.items.length);
      setHasMore(page.items.length === page.limit);
    } catch (failure) {
      if (!isAborted(failure) && requestId === listRequest.current) setListError(describeError(failure));
    } finally {
      if (requestId === listRequest.current) setListLoading(false);
    }
  }

  async function checkHealth(signal?: AbortSignal) {
    try {
      setHealth(await api.health(signal));
      setHealthError(false);
    } catch (failure) {
      if (!isAborted(failure)) { setHealth(null); setHealthError(true); }
    }
  }

  async function openConversation(id: string, signal?: AbortSignal) {
    if (lock.current) return;
    lock.current = true;
    setLoadingConversation(true);
    setError(null);
    setNotice(null);
    try {
      const room = await api.get(id, signal);
      setConversation(room);
      rememberConversation(room.conversation_id);
      if (conversation?.conversation_id !== id) setPrompt('');
    } catch (failure) {
      if (!isAborted(failure)) setError(describeError(failure));
    } finally {
      setLoadingConversation(false);
      lock.current = false;
    }
  }

  useEffect(() => {
    const controller = new AbortController();
    void checkHealth(controller.signal);
    void refreshList(0, controller.signal);
    const id = new URLSearchParams(window.location.search).get('conversation');
    if (id) {
      // Skip StrictMode's first aborted setup before acquiring the operation lock.
      void Promise.resolve().then(() => {
        if (!controller.signal.aborted) void openConversation(id, controller.signal);
      });
    }
    return () => controller.abort();
  }, []);

  async function createConversation() {
    if (lock.current) return;
    lock.current = true;
    setPending('create');
    setError(null);
    setNotice(null);
    try {
      const room = await api.create();
      setConversation(room);
      setPrompt('');
      rememberConversation(room.conversation_id);
      await refreshList();
    } catch (failure) {
      setError(describeError(failure));
    } finally {
      setPending(null);
      lock.current = false;
    }
  }

  async function sendQuestion(event: FormEvent<HTMLFormElement>) {
    event.preventDefault();
    if (lock.current || !conversation || !prompt.trim() || !chatgptSelectionValid || !timelySelectionValid
      || !claudeSelectionValid || !schoolGemini.valid || !schoolSolar.valid) return;
    lock.current = true;
    setPending('send');
    setError(null);
    setNotice(null);
    const question = prompt.trim();
    const current = conversation;
    try {
      const result = await api.run(current.conversation_id, {
        prompt: question, mode: 'collaboration',
        planner_provider: planner, reviewer_provider: reviewer,
        ...(planner === 'chatgpt' ? { planner_model: plannerModel } : {}),
        ...(reviewer === 'chatgpt' ? { reviewer_model: reviewerModel } : {}),
        ...(planner === 'timely' ? { planner_model: plannerTimelyModel } : {}),
        ...(reviewer === 'timely' ? { reviewer_model: reviewerTimelyModel } : {}),
        ...(planner === 'timely_claude' ? { planner_model: plannerClaudeModel } : {}),
        ...(reviewer === 'timely_claude' ? { reviewer_model: reviewerClaudeModel } : {}),
        ...(planner === 'timely_gemini' ? { planner_model: schoolGemini.plannerModel } : {}),
        ...(reviewer === 'timely_gemini' ? { reviewer_model: schoolGemini.reviewerModel } : {}),
        ...(planner === 'timely_solar' ? { planner_model: schoolSolar.plannerModel } : {}),
        ...(reviewer === 'timely_solar' ? { reviewer_model: schoolSolar.reviewerModel } : {}),
        ...(usesChatGPT && chatgpt.accountId ? { chatgpt_account_id: chatgpt.accountId } : {}),
      });
      setPrompt('');
      setNotice(result.warnings.length ? result.warnings.join(' ') : null);
      // Keep returned answers visible even if the following canonical read fails.
      setConversation({
        ...current, version: result.version,
        messages: [...current.messages, localQuestion(question), ...result.messages],
      });
      try {
        setConversation(await api.get(current.conversation_id));
      } catch {
        setError('응답은 저장됐지만 최신 기록 조회에 실패했습니다. 기록 새로고침으로 확인해 주세요. (history_refresh_failed)');
      }
      await refreshList();
    } catch (failure) {
      setError(describeError(failure));
      if (usesChatGPT) setAuthRefresh((value) => value + 1);
    } finally {
      setPending(null);
      lock.current = false;
    }
  }

  return (
    <div className="studio">
      <header className="app-header">
        <div><p className="eyebrow">MULTI AI STUDIO</p><h1>AI 협업 스튜디오</h1></div>
        <div className={`connection ${healthError ? 'disconnected' : ''}`} role="status">
          <span className="connection-dot" />
          {health ? `백엔드 연결됨 · ${health.storage === 'postgres' ? 'PostgreSQL' : '메모리'}`
            : healthError ? '백엔드 연결 확인 필요' : '백엔드 확인 중…'}
        </div>
      </header>
      <PalaceScene />
      <div className="workspace">
        <aside className="sidebar" aria-label="대화방">
          <div className="section-title"><h2>대화방</h2><span>{rooms.length}개 불러옴</span></div>
          <button className="primary full-width" onClick={() => void createConversation()} disabled={busy}>
            {pending === 'create' ? '대화방 만드는 중…' : '새 대화방 만들기'}
          </button>
          <button className="text-button" disabled={listLoading || busy} onClick={() => {
            void refreshList(); void checkHealth();
          }}>목록 새로고침</button>
          {listLoading && <p className="muted" role="status">목록 불러오는 중…</p>}
          {listError && <p className="inline-error" role="alert">{listError}</p>}
          {!rooms.length && !listLoading && !listError && <p className="muted">아직 대화방이 없습니다.</p>}
          <nav className="room-list" aria-label="저장된 대화 목록">
            {rooms.map((room) => (
              <button key={room.conversation_id}
                className={conversation?.conversation_id === room.conversation_id ? 'room active' : 'room'}
                aria-current={conversation?.conversation_id === room.conversation_id ? 'page' : undefined}
                disabled={busy} onClick={() => void openConversation(room.conversation_id)}>
                <strong>대화 {room.conversation_id.slice(0, 8)}</strong>
                <span>{formatTime(room.created_at)}</span>
                <span>메시지 {room.message_count}개 · 버전 {room.version}</span>
              </button>
            ))}
          </nav>
          {hasMore && <button className="secondary full-width" disabled={listLoading || busy}
            onClick={() => void refreshList(nextOffset)}>이전 대화 더 불러오기</button>}
          <p className="sidebar-note">PostgreSQL에서는 다시 실행해도 대화가 유지됩니다. 메모리 모드는 서버 종료 시 초기화됩니다.</p>
        </aside>

        <main className="main-panel">
          <ChatGPTConnectionPanel onChange={onChatGPTChange} disabled={busy} refreshVersion={authRefresh} />
          <label className="checkbox-label"><input type="checkbox" checked={courtMode} disabled={busy}
            onChange={(event) => setCourtMode(event.target.checked)} />조선 관직 협업 사용</label>
          {courtMode && !conversation && <p className="muted">대화방을 만들거나 선택하면 관직 설정을 복원합니다.</p>}
          {courtMode && conversation && <CourtPanel key={conversation.conversation_id}
            conversationId={conversation.conversation_id} disabled={busy} chatgpt={chatgpt} onBusy={setCourtBusy}
            onComplete={async (result, question) => {
              setConversation({ ...conversation, version: result.version,
                messages: [...conversation.messages, localQuestion(question), ...result.messages] });
              setNotice(result.warnings.join(' ') || null);
              try { setConversation(await api.get(conversation.conversation_id)); }
              catch { setNotice('답변은 저장되었습니다. 기록 새로고침으로 확인하세요.'); }
              await refreshList();
            }} />}
          {!courtMode && <>
          <section className="agent-settings" aria-labelledby="agent-title">
            <div><h2 id="agent-title">협업 모델</h2><p className="muted">Planner의 계획과 대화 문맥을 Reviewer가 이어받습니다.</p></div>
            <div className="model-selectors">
              <label>Planner 모델
                <select value={planner} disabled={busy} onChange={(event) => setPlanner(event.target.value as Provider)}>
                  {PROVIDERS.map((provider) => <option key={provider.value} value={provider.value}>{provider.label}</option>)}
                  <option value="chatgpt" disabled={!chatgpt.ready}>ChatGPT · 구독 계정{chatgpt.ready ? "" : " (연결/설정 필요)"}</option>
                </select>
              </label>
              <span className="flow-arrow" aria-hidden="true">→</span>
              <label>Reviewer 모델
                <select value={reviewer} disabled={busy} onChange={(event) => setReviewer(event.target.value as Provider)}>
                  {PROVIDERS.map((provider) => <option key={provider.value} value={provider.value}>{provider.label}</option>)}
                  <option value="chatgpt" disabled={!chatgpt.ready}>ChatGPT · 구독 계정{chatgpt.ready ? "" : " (연결/설정 필요)"}</option>
                </select>
              </label>
            </div>
            {(planner === 'chatgpt' || reviewer === 'chatgpt') && <div className="chatgpt-models">
              {planner === 'chatgpt' && <label>Planner ChatGPT 모델
                <select value={plannerModel} disabled={busy || !chatgpt.ready}
                  onChange={(event) => setPlannerModel(event.target.value)}>
                  <option value="">공식 모델 목록에서 선택</option>
                  {chatgpt.models.map((model) => <option key={model.slug} value={model.slug}>{model.display_name}</option>)}
                </select>
              </label>}
              {reviewer === 'chatgpt' && <label>Reviewer ChatGPT 모델
                <select value={reviewerModel} disabled={busy || !chatgpt.ready}
                  onChange={(event) => setReviewerModel(event.target.value)}>
                  <option value="">공식 모델 목록에서 선택</option>
                  {chatgpt.models.map((model) => <option key={model.slug} value={model.slug}>{model.display_name}</option>)}
                </select>
              </label>}
              <p className="setting-note">ChatGPT 구독 이용량 사용 · <a href="https://chatgpt.com/settings/usage"
                target="_blank" rel="noopener noreferrer">사용량 관리</a>.
                요청마다 필요한 이전 문맥을 전달하며, 완료되지 않은 스트림은 저장하지 않습니다.</p>
              {!chatgptSelectionValid && <p className="inline-error">계정 연결·구독 설정과 각 ChatGPT 모델 선택을 확인해 주세요.</p>}
            </div>}
            {usesTimely && <div className="chatgpt-models">
              <button type="button" className="secondary" disabled={busy || timelyLoading}
                onClick={() => void refreshTimelyModels()}>
                {timelyLoading ? '학교 모델 조회 중…' : 'Timely 학교 모델 목록 조회'}
              </button>
              {timelyError && <p className="inline-error" role="alert">{timelyError}</p>}
              {!timelyLoading && !timelyError && timelyModels.length === 0
                && <p className="muted">목록을 직접 조회해 주세요. 사용 가능한 모델이 없으면 학교 관리자에게 문의하세요.</p>}
              {planner === 'timely' && <label>Planner Timely 모델
                <select value={plannerTimelyModel} disabled={busy || timelyLoading}
                  onChange={(event) => setPlannerTimelyModel(event.target.value)}>
                  <option value="">학교 모델 목록에서 선택</option>
                  {timelyModels.map((model) => <option key={model.id} value={model.id}>{model.id}</option>)}
                </select>
              </label>}
              {reviewer === 'timely' && <label>Reviewer Timely 모델
                <select value={reviewerTimelyModel} disabled={busy || timelyLoading}
                  onChange={(event) => setReviewerTimelyModel(event.target.value)}>
                  <option value="">학교 모델 목록에서 선택</option>
                  {timelyModels.map((model) => <option key={model.id} value={model.id}>{model.id}</option>)}
                </select>
              </label>}
              <p className="setting-note">학교 키에 연결된 스페이스·유저 크레딧이 차감됩니다. 사용 전 학교 관리자의 권한·한도 정책을 확인하세요. 무료·무제한을 보장하지 않습니다.
                목록 조회는 생성을 실행하지 않으며 모델을 자동 선택하지 않습니다. API 키는 백엔드에서만 사용합니다.</p>
            </div>}
            {usesClaude && <div className="chatgpt-models">
              <button type="button" className="secondary" disabled={busy || claudeLoading}
                onClick={() => void refreshClaudeModels()}>
                {claudeLoading ? '학교 Claude 모델 조회 중…' : 'Timely Claude 학교 모델 목록 조회'}
              </button>
              {claudeError && <p className="inline-error" role="alert">{claudeError}</p>}
              {!claudeLoading && !claudeError && claudeModels.length === 0
                && <p className="muted">Claude 목록을 직접 조회해 주세요. 사용 가능한 모델이 없으면 학교 관리자에게 문의하세요.</p>}
              {planner === 'timely_claude' && <label>Planner Timely Claude 모델
                <select value={plannerClaudeModel} disabled={busy || claudeLoading}
                  onChange={(event) => setPlannerClaudeModel(event.target.value)}>
                  <option value="">학교 Claude 모델 목록에서 선택</option>
                  {claudeModels.map((model) => <option key={model.id} value={model.id}>{model.id}</option>)}
                </select>
              </label>}
              {reviewer === 'timely_claude' && <label>Reviewer Timely Claude 모델
                <select value={reviewerClaudeModel} disabled={busy || claudeLoading}
                  onChange={(event) => setReviewerClaudeModel(event.target.value)}>
                  <option value="">학교 Claude 모델 목록에서 선택</option>
                  {claudeModels.map((model) => <option key={model.id} value={model.id}>{model.id}</option>)}
                </select>
              </label>}
              <p className="setting-note">GPT와 같은 학교 Timely 키를 백엔드에서만 사용합니다. 스페이스·유저 크레딧이 차감될 수 있으므로 학교 관리자의 권한·한도 정책을 확인하세요.
                목록과 선택은 GPT와 분리되며 자동 생성·자동 재시도·자동 이어 쓰기는 하지 않습니다.</p>
            </div>}
            <TimelyModelPanel name="Gemini" catalog={schoolGemini} disabled={busy} />
            <TimelyModelPanel name="Solar" catalog={schoolSolar} disabled={busy} />
            <p className="setting-note">기본값은 Mock입니다. 선택한 모델은 다음 질문부터 적용됩니다. 직접 연결 Gemini·GPT-OSS와 학교 Timely의 키는 백엔드 설정을 사용합니다.</p>
          </section>
          </>}
          <section className="conversation-panel" aria-labelledby="conversation-title" aria-busy={busy}>
            <div className="conversation-heading">
              <div>
                <h2 id="conversation-title">{conversation ? '대화 기록' : '대화를 시작해 보세요'}</h2>
                {conversation && <p className="conversation-id">ID: {conversation.conversation_id} · 버전 {conversation.version}</p>}
              </div>
              {conversation && <button className="secondary" disabled={busy}
                onClick={() => void openConversation(conversation.conversation_id)}>기록 새로고침</button>}
            </div>
            {error && <div className="error-panel" role="alert">
              <strong>요청을 확인해 주세요</strong><p>{error}</p>
              <p>자동 재요청은 하지 않습니다. 전송 오류가 났다면 기록을 새로고침해 저장 여부를 확인한 후 다시 실행해 주세요.</p>
            </div>}
            {notice && <p className="notice" role="status">{notice}</p>}
            {loadingConversation && <p className="loading-state" role="status">대화 기록 불러오는 중…</p>}
            {!conversation && !loadingConversation && <div className="empty-state">
              <div className="empty-mark" aria-hidden="true"><PixelCharacter id="king" scale={1} decorative /></div>
              <h3>두 모델과 함께 계획하고 검토하기</h3>
              <p>새 대화방을 만들거나 왼쪽 목록에서 기존 대화를 선택하세요.<br />Mock으로 API 키 없이 전체 흐름을 확인할 수 있습니다.</p>
            </div>}
            {conversation && !conversation.messages.length && <p className="empty-state">{courtMode
              ? '왕의 질문을 입력하면 선택한 신하만 지정한 순서대로 답합니다.'
              : '첫 질문을 입력하면 Planner와 Reviewer가 순서대로 답합니다.'}</p>}
            <div className="messages" aria-label="질문과 AI 답변">
              {conversation?.messages.map((message) => <MessageCard key={message.message_id} message={message} />)}
            </div>
            {pending === 'send' && <p className="loading-state" role="status">Planner → Reviewer 협업 실행 중… 응답을 기다려 주세요.</p>}
            {!courtMode && <form className="composer" onSubmit={(event) => void sendQuestion(event)}>
              <label htmlFor="prompt">질문</label>
              <textarea id="prompt" value={prompt} maxLength={16000} rows={4} disabled={!conversation || busy}
                onChange={(event) => setPrompt(event.target.value)}
                placeholder="예: 클라우드 포트폴리오 구축 계획을 제안하고 검토해 줘" aria-describedby="prompt-help" />
              <div className="composer-footer">
                <p id="prompt-help">{prompt.length.toLocaleString('ko-KR')} / 16,000자 · 현재 대화의 이전 문맥을 함께 전달합니다.</p>
                <button className="primary" type="submit" disabled={!conversation || busy || !prompt.trim() || !chatgptSelectionValid
                  || !timelySelectionValid || !claudeSelectionValid || !schoolGemini.valid || !schoolSolar.valid}>
                  {pending === 'send' ? '답변 생성 중…' : '협업 실행'}
                </button>
              </div>
            </form>}
          </section>
        </main>
      </div>
    </div>
  );
}
