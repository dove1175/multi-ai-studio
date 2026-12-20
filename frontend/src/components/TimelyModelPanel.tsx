import type { useTimelyCatalog } from '../hooks/useTimelyCatalog';

export function TimelyModelPanel({ name, catalog, disabled }: {
  name: 'Gemini' | 'Solar'; catalog: ReturnType<typeof useTimelyCatalog>; disabled: boolean;
}) {
  if (!catalog.active) return null;
  return (
    <div className="chatgpt-models">
      <button type="button" className="secondary" disabled={disabled || catalog.loading}
        onClick={() => void catalog.refresh()}>
        {catalog.loading ? `학교 ${name} 모델 조회 중…` : `Timely ${name} 학교 모델 목록 조회`}
      </button>
      {catalog.error && <p className="inline-error" role="alert">{catalog.error}</p>}
      {!catalog.loading && !catalog.error && catalog.models.length === 0
        && <p className="muted">{name} 목록을 직접 조회해 주세요. 사용 가능한 모델이 없으면 학교 관리자에게 문의하세요.</p>}
      {catalog.plannerSelected && <label>Planner Timely {name} 모델
        <select value={catalog.plannerModel} disabled={disabled || catalog.loading}
          onChange={(event) => catalog.setPlannerModel(event.target.value)}>
          <option value="">학교 {name} 모델 목록에서 선택</option>
          {catalog.models.map((model) => <option key={model.id} value={model.id}>{model.id}</option>)}
        </select>
      </label>}
      {catalog.reviewerSelected && <label>Reviewer Timely {name} 모델
        <select value={catalog.reviewerModel} disabled={disabled || catalog.loading}
          onChange={(event) => catalog.setReviewerModel(event.target.value)}>
          <option value="">학교 {name} 모델 목록에서 선택</option>
          {catalog.models.map((model) => <option key={model.id} value={model.id}>{model.id}</option>)}
        </select>
      </label>}
      <p className="setting-note">기존 학교 Timely 키를 백엔드에서만 사용합니다. 스페이스·유저 크레딧이 차감될 수 있으며 무료·무제한을 보장하지 않습니다.
        다른 Provider와 목록·선택은 분리됩니다. 자동 조회·생성·재시도·이어 쓰기는 하지 않습니다.</p>
    </div>
  );
}
