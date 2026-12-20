import { useCallback, useEffect, useRef, useState } from 'react';
import { describeError, isAborted } from '../api';
import { chatgptApi, type LoginAttempt } from '../chatgptApi';
import type { ChatGPTCapabilities, ChatGPTConnection } from '../types';

const USAGE_URL = 'https://chatgpt.com/settings/usage';
const EMPTY: ChatGPTConnection = { accounts: [], active_account_id: null, usage_url: USAGE_URL };

function WelcomeDialog({ disabled, onDismiss }: { disabled: boolean; onDismiss: () => void }) {
  const dialog = useRef<HTMLDialogElement>(null);
  useEffect(() => {
    const element = dialog.current;
    if (element && !element.open) {
      if (typeof element.showModal === 'function') element.showModal();
      else element.setAttribute('open', '');
    }
    return () => { if (element?.open && typeof element.close === 'function') element.close(); };
  }, []);
  return (
    <dialog ref={dialog} className="chatgpt-welcome" aria-labelledby="chatgpt-welcome-title"
      onCancel={(event) => { event.preventDefault(); onDismiss(); }}>
      <h2 id="chatgpt-welcome-title">ChatGPT 구독을 사용합니다</h2>
      <p>이 앱에서 선택한 ChatGPT 요청은 연결한 계정의 구독 이용량을 사용합니다.</p>
      <p>사용량과 앱 한도는 <a href={USAGE_URL} target="_blank" rel="noopener noreferrer">ChatGPT 설정</a>에서 관리합니다.
        구독 한도 이후의 크레딧 사용을 끈 뒤 아래 확인 절차를 완료해 주세요.</p>
      <button className="primary" disabled={disabled} onClick={onDismiss}>확인했어요</button>
    </dialog>
  );
}

interface Props {
  onChange: (capabilities: ChatGPTCapabilities) => void;
  disabled: boolean;
  refreshVersion?: number;
}

export function ChatGPTConnectionPanel({ onChange, disabled, refreshVersion = 0 }: Props) {
  const [connection, setConnection] = useState<ChatGPTConnection>(EMPTY);
  const [selection, setSelection] = useState('');
  const [working, setWorking] = useState<string | null>(null);
  const [error, setError] = useState<string | null>(null);
  const [notice, setNotice] = useState<string | null>(null);
  const [attempt, setAttempt] = useState<LoginAttempt | null>(null);
  const [fallbackPath, setFallbackPath] = useState<string | null>(null);
  const [confirmed, setConfirmed] = useState(false);
  const lock = useRef(false);
  const initialized = useRef(false);
  const loadSequence = useRef(0);
  const retry = useRef<{ id: string; accountId: string; expires: number } | null>(null);
  const active = connection.accounts.find((account) => account.account_id === connection.active_account_id);
  const selected = connection.accounts.find((account) => account.account_id === selection);
  const unavailableHost = window.location.hostname !== '127.0.0.1';
  const busy = disabled || working !== null;

  const refresh = useCallback(async (signal?: AbortSignal, chooseActive = false) => {
    const sequence = ++loadSequence.current;
    try {
      const current = await chatgptApi.status(signal);
      let models: ChatGPTCapabilities['models'] = [];
      const currentAccount = current.accounts.find((account) => account.account_id === current.active_account_id);
      const ready = !!currentAccount?.connected && currentAccount.plan_usage_enabled
        && currentAccount.plan_only_confirmed && !currentAccount.usage_blocked;
      let modelError: string | null = null;
      if (ready && currentAccount) {
        try {
          const catalog = await chatgptApi.models(currentAccount.account_id, signal);
          if (catalog.account_id !== currentAccount.account_id) throw new Error('Account changed');
          models = catalog.models;
        } catch (failure) {
          if (isAborted(failure)) throw failure;
          modelError = describeError(failure);
        }
      }
      if (ready && models.length === 0 && !modelError) modelError = '이 계정에서 표시할 수 있는 ChatGPT 모델이 없습니다.';
      if (signal?.aborted || sequence !== loadSequence.current) return null;
      setConnection(current);
      if (!initialized.current || chooseActive) {
        setSelection(current.active_account_id || '');
        initialized.current = true;
      }
      setConfirmed(false);
      setError(modelError);
      onChange({ accountId: current.active_account_id, models, ready: ready && models.length > 0 });
      return current;
    } catch (failure) {
      if (!isAborted(failure) && sequence === loadSequence.current) {
        setError(describeError(failure));
        onChange({ accountId: null, models: [], ready: false });
      }
      return null;
    }
  }, [onChange]);

  useEffect(() => {
    const controller = new AbortController();
    void refresh(controller.signal);
    return () => controller.abort();
  }, [refresh, refreshVersion]);

  useEffect(() => {
    if (!attempt) return;
    const controller = new AbortController();
    let checking = false;
    async function check() {
      if (checking || controller.signal.aborted || !attempt) return;
      if (Date.now() / 1000 >= attempt.expires_at) {
        setError('로그인 대기 시간이 만료됐습니다. 연결을 다시 시작해 주세요.');
        retry.current = null;
        setAttempt(null);
        return;
      }
      checking = true;
      try {
        const state = await chatgptApi.attempt(attempt.attempt_id, controller.signal);
        if (controller.signal.aborted) return;
        if (state.phase === 'completed') {
          const current = await refresh(undefined, true);
          if (current?.active_account_id) {
            retry.current = null;
            setAttempt(null);
            setFallbackPath(null);
            setNotice('연결됐습니다. 구독 이용량 설정을 확인해 주세요.');
          }
        } else if (state.phase === 'failed' || state.phase === 'cancelled') {
          setAttempt(null);
          setFallbackPath(null);
          setError('계정 연결을 완료하지 못했습니다. (' + (state.error_code || state.phase) + ')');
        }
      } catch (failure) {
        if (!isAborted(failure)) {
          setError(describeError(failure));
          retry.current = null;
          setAttempt(null);
        }
      } finally { checking = false; }
    }
    void check();
    const timer = window.setInterval(() => void check(), 2000);
    return () => { controller.abort(); window.clearInterval(timer); };
  }, [attempt, refresh]);

  async function perform(name: string, action: () => Promise<unknown>, chooseActive = false) {
    if (lock.current || disabled) return;
    lock.current = true;
    setWorking(name);
    setError(null);
    setNotice(null);
    try {
      await action();
      await refresh(undefined, chooseActive);
    } catch (failure) { setError(describeError(failure)); }
    finally { lock.current = false; setWorking(null); }
  }

  async function startLogin(consent = false) {
    if (lock.current || disabled || unavailableHost || attempt) return;
    lock.current = true;
    setWorking('login');
    setError(null);
    setNotice(null);
    const popup = window.open('about:blank', '_blank');
    if (popup) popup.opener = null;
    try {
      const retained = retry.current;
      const started = await chatgptApi.start({
        ...(selection ? { account_id: selection } : {}),
        ...(consent ? { consent: true } : {}),
        ...(retained && retained.accountId === selection && retained.expires > Date.now() / 1000
          ? { retry_attempt_id: retained.id } : {}),
      });
      if (!/^\/api\/chatgpt\/auth\/authorize\/[0-9a-f-]{36}$/.test(started.authorize_path)) {
        throw new Error('Invalid local authorization path');
      }
      setAttempt(started);
      retry.current = { id: started.attempt_id, accountId: selection, expires: started.expires_at };
      setFallbackPath(started.authorize_path);
      if (popup && !popup.closed) popup.location.href = new URL(started.authorize_path, window.location.origin).href;
      setNotice('열린 OpenAI 공식 화면에서 직접 로그인하고 동의해 주세요. 이 앱은 로그인 정보를 입력하거나 쿠키를 추출하지 않습니다.');
    } catch (failure) {
      if (popup && !popup.closed) popup.close();
      setError(describeError(failure));
    } finally { lock.current = false; setWorking(null); }
  }

  return (
    <section className="chatgpt-panel" aria-labelledby="chatgpt-title">
      <div className="section-title">
        <h2 id="chatgpt-title">ChatGPT 계정</h2>
        <button className="text-button" disabled={busy} onClick={() =>
          void perform('refresh', async () => undefined)}>계정 상태 새로고침</button>
      </div>
      <p className="muted">공식 Sign in with ChatGPT · 기존 구독 이용량 사용</p>
      <div className="chatgpt-controls">
        <label>저장된 ChatGPT 계정
          <select value={selection} disabled={busy || !!attempt} onChange={(event) => setSelection(event.target.value)}>
            <option value="">다른 계정 / 워크스페이스 연결</option>
            {connection.accounts.map((account) => <option key={account.account_id} value={account.account_id}>
              {account.label}{account.connected ? ' · 연결됨' : ' · 다시 로그인 필요'}
            </option>)}
          </select>
        </label>
        <div className="chatgpt-buttons">
          <button className="chatgpt-sign-in" data-oai-siwc-button="" disabled={busy || !!attempt || unavailableHost}
            onClick={() => void startLogin()}>Continue with ChatGPT</button>
          {selected?.connected && selected.account_id !== active?.account_id &&
            <button className="secondary" disabled={busy || !!attempt}
              onClick={() => void perform('activate', () => chatgptApi.activate(selected.account_id), true)}>선택 계정 사용</button>}
          {active?.connected &&
            <button className="secondary" disabled={busy || !!attempt}
              onClick={() => void perform('disconnect', async () => {
                const result = await chatgptApi.disconnect(active.account_id);
                setNotice(result.message);
                if (!result.remote_revocation_confirmed) setError(result.message);
              })}>계정 연결 해제</button>}
        </div>
      </div>
      {unavailableHost && <p className="setting-note">계정 연결은 127.0.0.1 주소에서 진행해 주세요. 기존 Mock 기능은 그대로 사용할 수 있습니다.</p>}
      {active?.connected && <p className="chatgpt-active">활성 계정: <strong>{active.label}</strong></p>}
      {attempt && <div className="chatgpt-pending" role="status">
        <p>사용자 로그인 대기 중…</p>
        {fallbackPath && <a href={fallbackPath} target="_blank" rel="noopener noreferrer">공식 로그인 화면 열기</a>}
        <button className="text-button" disabled={busy}
          onClick={() => void perform('cancel', async () => {
            await chatgptApi.cancel(attempt.attempt_id);
            setAttempt(null); setFallbackPath(null); retry.current = null;
          })}>로그인 대기 취소</button>
      </div>}
      {active?.connected && !active.plan_usage_enabled && <div className="notice">
        <p>로그인은 확인됐지만 ChatGPT 구독 이용 권한이 없습니다.</p>
        <button className="secondary" disabled={busy || !!attempt || selection !== active.account_id}
          onClick={() => void startLogin(true)}>구독 이용 권한 다시 요청</button>
      </div>}
      {active?.connected && active.plan_usage_enabled && !active.plan_only_confirmed &&
        <div className="plan-confirmation">
          <p><a href={USAGE_URL} target="_blank" rel="noopener noreferrer">ChatGPT 사용량 설정</a>에서
            이 앱의 크레딧 사용을 끄고 구독 한도를 확인해 주세요. 이 설정은 공식 API로 조회·변경할 수 없어 직접 확인해야 합니다.</p>
          <label className="checkbox-label">
            <input type="checkbox" checked={confirmed} disabled={busy} onChange={(event) => setConfirmed(event.target.checked)} />
            이 앱의 크레딧 사용을 끄고 구독 이용량만 사용하도록 설정했습니다.
          </label>
          <button className="secondary" disabled={busy || !confirmed}
            onClick={() => void perform('confirm', () => chatgptApi.confirm(active.account_id))}>구독 이용 설정 확인</button>
        </div>}
      {active?.usage_blocked && <div className="notice">
        <p>ChatGPT 이용 한도로 새 요청을 중지했습니다. <a href={USAGE_URL} target="_blank" rel="noopener noreferrer">사용량 관리</a>에서 확인해 주세요.</p>
        <button className="secondary" disabled={busy}
          onClick={() => void perform('resume', () => chatgptApi.resume(active.account_id))}>한도 확인 후 요청 다시 허용</button>
      </div>}
      {error && <p className="inline-error" role="alert">{error}</p>}
      {notice && <p className="muted" role="status">{notice}</p>}
      <p className="setting-note">별도 API 키 결제·크레딧 구매·자동 충전·유료 API 전환 기능은 제공하지 않습니다.
        구독 요청은 다른 앱과 계정 한도를 공유합니다.</p>
      {active?.connected && active.plan_usage_enabled && active.welcome_required &&
        <WelcomeDialog disabled={busy}
          onDismiss={() => void perform('welcome', () => chatgptApi.welcome(active.account_id))} />}
    </section>
  );
}
