import { runCourtStream, type MeetingEvent } from '../courtProgress';
import { effectiveOrder } from '../hooks/useCourtRoom';
import { PixelCharacter } from './PixelCharacter';
import { useEffect, useRef, useState } from 'react';
import { describeError, isAborted, request } from '../api';
import { PROVIDERS, type ChatGPTCapabilities, type Provider, type TurnResponse } from '../types';

interface Appointment { office_id: string; provider_id: Provider; model_name: string; system_prompt: string }
interface Court { version: number; appointments: Appointment[]; execution_order: string[]; auto_summary?: boolean }
interface Office { office_id: string; name: string; role: string }
interface Plan { ai_count: number; generation_calls: number; minimum_catalog_calls: number;
  minimum_http_calls: number; catalog_calls_may_paginate: boolean; config_version: number }
const fixed: Partial<Record<Provider, string>> = {
  mock: 'mock-v1', gemini: 'gemini-3.1-flash-lite', groq: 'openai/gpt-oss-120b',
};

export function CourtPanel({ conversationId, disabled, chatgpt, onBusy, onComplete, onProgress }: {
  conversationId: string; disabled: boolean; chatgpt: ChatGPTCapabilities;
  onProgress?: (event: MeetingEvent) => void;
  onBusy: (busy: boolean) => void; onComplete: (result: TurnResponse, prompt: string) => Promise<void>;
}) {
  const [court, setCourt] = useState<Court | null>(null);
  const [offices, setOffices] = useState<Office[]>([]);
  const [plan, setPlan] = useState<Plan | null>(null);
  const [dirty, setDirty] = useState(false);
  const [prompt, setPrompt] = useState('');
  const [error, setError] = useState<string | null>(null);
  const [catalogs, setCatalogs] = useState<Partial<Record<Provider, string[]>>>({});
  const lock = useRef(false);
  const activeStream = useRef<AbortController | null>(null);
  useEffect(() => () => activeStream.current?.abort(), []);
  const path = `/conversations/${encodeURIComponent(conversationId)}/court`;

  useEffect(() => {
    const controller = new AbortController();
    void Promise.all([
      request<Court>(path, { signal: controller.signal }),
      request<{ offices: Office[] }>('/court/offices', { signal: controller.signal }),
      request<Plan>(path + '/plan', { signal: controller.signal }),
    ]).then(([config, catalog, estimate]) => {
      setCourt(config); setOffices(catalog.offices); setPlan(estimate);
    }).catch((failure) => { if (!isAborted(failure)) setError(describeError(failure)); });
    return () => controller.abort();
  }, [path]);

  function edit(next: Court) { setCourt(next); setDirty(true); setPlan(null); }
  function appoint(id: string, patch: Partial<Appointment>) {
    if (court) edit({ ...court, appointments: court.appointments.map((item) =>
      item.office_id === id ? { ...item, ...patch } : item) });
  }
  async function operation(action: () => Promise<void>) {
    if (lock.current) return;
    lock.current = true; onBusy(true); setError(null);
    try { await action(); } catch (failure) { setError(describeError(failure)); }
    finally { lock.current = false; onBusy(false); }
  }
  async function loadModels(provider: Provider) {
    await operation(async () => {
      setCatalogs((current) => ({ ...current, [provider]: [] }));
      if (court) edit({ ...court, appointments: court.appointments.map((item) =>
        item.provider_id === provider ? { ...item, model_name: '' } : item) });
      const result = await request<{ models: { id: string }[] }>(`/providers/${provider}/models`);
      setCatalogs((current) => ({ ...current, [provider]: result.models.map((item) => item.id) }));
    });
  }
  const name = (id: string) => offices.find((office) => office.office_id === id)?.name || id;
  const valid = court && court.execution_order.length > 0 && court.appointments.every((item) =>
    item.model_name.trim() && item.system_prompt.trim());
  const selected = court?.appointments.filter((item) => effectiveOrder(court).includes(item.office_id)) || [];
  const chatgptValid = selected.every((item) => item.provider_id !== 'chatgpt'
    || (chatgpt.ready && chatgpt.models.some((model) => model.slug === item.model_name)));
  const planReady = !!plan && plan.config_version === court?.version && !dirty;

  return <section className="agent-settings court-settings" aria-label="조선 관직 협업">
    <h2>조선 관직 협업</h2>
    <p>왕: 사용자 · 최종 의사결정. 사관 참여 또는 자동 요약 선택 시 마지막에 한 번 실행합니다. 자동 요약은 기본 OFF입니다.</p>
    {error && <p role="alert" className="inline-error">{error} 설정 충돌 시 관직 화면을 다시 열어 복원하세요. 자동 재시도는 하지 않습니다.</p>}
    {!court && !error && <p role="status">관직 설정 불러오는 중…</p>}
    {court && <>
      <fieldset disabled={disabled}>
        <legend>관직 임명 및 역할 프롬프트</legend>
        <label><input type="checkbox" checked={court.auto_summary??false} onChange={(event)=>edit({...court,auto_summary:event.target.checked})}/>회의 종료 시 자동 요약</label>
        {court.appointments.map((item) => <details key={item.office_id}>
          <summary><span className="court-portrait"><PixelCharacter id={item.office_id} scale={1} decorative /></span>{name(item.office_id)} · {offices.find((office) => office.office_id === item.office_id)?.role} · {item.provider_id} / {item.model_name || '미선택'}</summary>
          <label>{name(item.office_id)} Provider
            <select value={item.provider_id} onChange={(event) => {
              const provider = event.target.value as Provider;
              appoint(item.office_id, { provider_id: provider, model_name: fixed[provider] || '' });
            }}>
              {PROVIDERS.map((provider) => <option key={provider.value} value={provider.value}>{provider.label}</option>)}
              <option value="chatgpt" disabled={!chatgpt.ready}>ChatGPT · 구독 계정</option>
            </select>
          </label>
          <label>{name(item.office_id)} 모델
            <select value={item.model_name} disabled={!!fixed[item.provider_id]} onChange={(event) => appoint(item.office_id, { model_name: event.target.value })}>
              <option value="">모델 목록에서 선택</option>
              {Array.from(new Set([item.model_name, ...(item.provider_id === 'chatgpt'
                ? chatgpt.models.map((model) => model.slug) : catalogs[item.provider_id] || [])])).filter(Boolean)
                .map((model) => <option key={model} value={model}>{model}</option>)}
            </select>
          </label>
          {item.provider_id.startsWith('timely') && <button type="button" onClick={() => void loadModels(item.provider_id)}>
            {name(item.office_id)} 공식 모델 목록 조회</button>}
          <label>{name(item.office_id)} 역할 프롬프트
            <textarea maxLength={16000} rows={3} value={item.system_prompt}
              onChange={(event) => appoint(item.office_id, { system_prompt: event.target.value })} />
          </label>
        </details>)}
        <h3>회의 참여 신하</h3>
        {court.appointments.map((item) => <label className="checkbox-label" key={item.office_id}>
          <input type="checkbox" checked={court.execution_order.includes(item.office_id)} onChange={(event) => edit({ ...court,
            execution_order: event.target.checked ? [...court.execution_order, item.office_id]
              : court.execution_order.filter((id) => id !== item.office_id),
          })} />{name(item.office_id)}
        </label>)}
        <ol aria-label="신하 실행 순서">{court.execution_order.map((id, index) => <li key={id}>
          {name(id)}
          {[-1, 1].map((direction) => <button type="button" key={direction}
            aria-label={`${name(id)} ${direction < 0 ? '앞으로' : '뒤로'}`}
            disabled={disabled || index + direction < 0 || index + direction >= court.execution_order.length}
            onClick={() => {
              const order = [...court.execution_order];
              [order[index], order[index + direction]] = [order[index + direction], order[index]];
              edit({ ...court, execution_order: order });
            }}>{direction < 0 ? '↑' : '↓'}</button>)}
        </li>)}</ol>
        <p>선택 AI {effectiveOrder(court).length}개 · 예상 생성 호출 {effectiveOrder(court).length}회 (Mock은 외부 호출 없음)</p>
        <button type="button" disabled={disabled || !valid} onClick={() => void operation(async () => {
          const saved = await request<Court>(path, { method: 'PUT', body: JSON.stringify(court) });
          setCourt(saved); setDirty(false);
          setPlan(await request<Plan>(path + '/plan'));
        })}>관직 설정 저장 및 호출 계획 확인</button>
      </fieldset>
      {plan && planReady && <p role="status">저장된 계획: AI {plan.ai_count}개 · 생성 {plan.generation_calls}회 ·
        원격 HTTP 최소 {plan.minimum_http_calls}회 (모델 목록 최소 {plan.minimum_catalog_calls}회 포함).
        {plan.catalog_calls_may_paginate && ' 목록 페이지 수에 따라 추가 호출이 발생합니다.'} 인증 토큰 갱신·수동 목록 조회는 별도입니다.</p>}
      <p className="setting-note">선택하지 않은 신하는 호출하지 않습니다. 학교 모델은 크레딧이 차감될 수 있습니다. 실패 시 자동 재호출·다른 모델 전환은 없습니다.</p>
      <form className="composer" onSubmit={(event) => {
        event.preventDefault();
        if (!valid || !planReady || !prompt.trim() || !chatgptValid) return;
        void operation(async () => {
          const question = prompt.trim();
          const requestId = crypto.randomUUID();
          const controller = new AbortController(); activeStream.current = controller;
          onProgress?.({ type:'client_connect', request_id:requestId });
          const result = await runCourtStream(path, { prompt:question, config_version:court.version, request_id:requestId,
            ...(selected.some((item) => item.provider_id === 'chatgpt') && chatgpt.accountId
              ? { chatgpt_account_id:chatgpt.accountId } : {}),
          }, (event) => onProgress?.(event), {
            credentials:selected.some((item) => item.provider_id === 'chatgpt') ? 'same-origin' : 'omit',
            signal:controller.signal,
          });
          activeStream.current = null;
          setPrompt(''); await onComplete(result, question);
        });
      }}>
        <label>왕의 질문<textarea value={prompt} maxLength={16000} rows={4} disabled={disabled}
          onChange={(event) => setPrompt(event.target.value)} /></label>
        <button className="primary" disabled={disabled || !valid || !planReady || !prompt.trim() || !chatgptValid}>관직 회의 실행</button>
      </form>
    </>}
  </section>;
}
