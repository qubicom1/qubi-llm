import { useEffect, useState } from 'react';

const ICON_OPTIONS = ['📁', '📡', '📊', '📞', '🛰️', '⚙️', '🔧', '🔬', '🌐', '🚀', '🔋', '⚡', '🛠️', '📶'];
const COLOR_OPTIONS = [
  '#6366f1', '#06b6d4', '#22c55e', '#f59e0b', '#ef4444',
  '#a855f7', '#ec4899', '#14b8a6', '#84cc16', '#0ea5e9',
];

const SPEC_PRESETS = [
  { label: '5G NR PHY', value: 'TS 38.211, TS 38.213, TS 38.214' },
  { label: '5G NR Higher Layer', value: 'TS 38.300, TS 38.331, TS 38.401' },
  { label: 'O-RAN', value: 'O-RAN WG1, O-RAN WG2, O-RAN WG3' },
  { label: '5G Core', value: 'TS 23.501, TS 23.502, TS 29.500' },
  { label: 'LTE', value: 'TS 36.211, TS 36.300, TS 36.331' },
];

export default function ProjectDialog({ initial, onClose, onSubmit, onDelete }) {
  const [name, setName] = useState(initial?.name || '');
  const [description, setDescription] = useState(initial?.description || '');
  const [icon, setIcon] = useState(initial?.icon || '📁');
  const [color, setColor] = useState(initial?.color || '#6366f1');
  const [systemPrompt, setSystemPrompt] = useState(initial?.system_prompt || '');
  const [specFilter, setSpecFilter] = useState(initial?.spec_filter || '');
  const [submitting, setSubmitting] = useState(false);
  const [err, setErr] = useState(null);

  const isEdit = Boolean(initial?.project_id);

  useEffect(() => {
    const onKey = (e) => { if (e.key === 'Escape') onClose?.(); };
    window.addEventListener('keydown', onKey);
    return () => window.removeEventListener('keydown', onKey);
  }, [onClose]);

  const handleSubmit = async (e) => {
    e.preventDefault();
    if (!name.trim()) {
      setErr('프로젝트 이름은 필수입니다');
      return;
    }
    setSubmitting(true);
    setErr(null);
    try {
      await onSubmit?.({
        name: name.trim(),
        description: description.trim(),
        icon,
        color,
        system_prompt: systemPrompt,
        spec_filter: specFilter,
      });
      onClose?.();
    } catch (e2) {
      setErr(e2.message || '저장 실패');
      setSubmitting(false);
    }
  };

  const handleDelete = async (cascade) => {
    if (!isEdit || !onDelete) return;
    const msg = cascade
      ? `"${initial.name}" 프로젝트와 그 안의 모든 대화를 영구 삭제할까요?`
      : `"${initial.name}" 프로젝트를 삭제할까요? (안의 대화는 보존되어 "프로젝트 없음" 으로 이동)`;
    if (!confirm(msg)) return;
    try {
      await onDelete(initial.project_id, { cascade });
      onClose?.();
    } catch (e2) {
      setErr(e2.message || '삭제 실패');
    }
  };

  return (
    <>
      <style>{dialogCSS}</style>
      <div className="proj-dlg-overlay" onClick={onClose}>
        <form className="proj-dlg" onClick={(e) => e.stopPropagation()} onSubmit={handleSubmit}>
          <header className="proj-dlg-header">
            <div className="proj-dlg-title">
              <span className="proj-dlg-icon" style={{ background: color }}>{icon}</span>
              <h3>{isEdit ? '프로젝트 편집' : '새 프로젝트'}</h3>
            </div>
            <button type="button" className="proj-dlg-close" onClick={onClose} aria-label="닫기">×</button>
          </header>

          <div className="proj-dlg-body">
            <label className="proj-field">
              <span className="proj-label">이름 *</span>
              <input
                type="text"
                className="proj-input"
                value={name}
                onChange={(e) => setName(e.target.value)}
                placeholder="예: 5G 규격 분석"
                autoFocus
                maxLength={200}
              />
            </label>

            <label className="proj-field">
              <span className="proj-label">설명</span>
              <input
                type="text"
                className="proj-input"
                value={description}
                onChange={(e) => setDescription(e.target.value)}
                placeholder="프로젝트의 목적이나 범위"
                maxLength={1000}
              />
            </label>

            <div className="proj-field-row">
              <div className="proj-field">
                <span className="proj-label">아이콘</span>
                <div className="proj-picker">
                  {ICON_OPTIONS.map((ic) => (
                    <button
                      key={ic}
                      type="button"
                      className={`proj-icon-opt ${icon === ic ? 'proj-icon-opt--active' : ''}`}
                      onClick={() => setIcon(ic)}
                    >{ic}</button>
                  ))}
                </div>
              </div>
              <div className="proj-field">
                <span className="proj-label">색상</span>
                <div className="proj-picker">
                  {COLOR_OPTIONS.map((c) => (
                    <button
                      key={c}
                      type="button"
                      className={`proj-color-opt ${color === c ? 'proj-color-opt--active' : ''}`}
                      style={{ background: c }}
                      onClick={() => setColor(c)}
                      aria-label={c}
                    />
                  ))}
                </div>
              </div>
            </div>

            <label className="proj-field">
              <span className="proj-label">
                시스템 프롬프트
                <span className="proj-hint">(이 프로젝트의 답변 스타일/전문 분야 지정)</span>
              </span>
              <textarea
                className="proj-textarea"
                value={systemPrompt}
                onChange={(e) => setSystemPrompt(e.target.value)}
                placeholder="예: 5G NR 무선 프로토콜에 한해 답변. PHY/MAC/RLC 절차 상세, 실무 트러블슈팅 관점 강조."
                rows={4}
              />
            </label>

            <label className="proj-field">
              <span className="proj-label">
                참조 규격 필터
                <span className="proj-hint">(쉼표로 구분 — 빈칸이면 전체 규격)</span>
              </span>
              <input
                type="text"
                className="proj-input"
                value={specFilter}
                onChange={(e) => setSpecFilter(e.target.value)}
                placeholder="예: TS 38.300, TS 38.211, O-RAN WG3"
              />
              <div className="proj-presets">
                {SPEC_PRESETS.map((p) => (
                  <button
                    key={p.label}
                    type="button"
                    className="proj-preset"
                    onClick={() => setSpecFilter(p.value)}
                  >{p.label}</button>
                ))}
              </div>
            </label>

            {err && <div className="proj-err">{err}</div>}
          </div>

          <footer className="proj-dlg-footer">
            {isEdit && (
              <div className="proj-dlg-danger">
                <button type="button" className="proj-btn proj-btn--ghost" onClick={() => handleDelete(false)}>
                  프로젝트만 삭제
                </button>
                <button type="button" className="proj-btn proj-btn--danger" onClick={() => handleDelete(true)}>
                  대화까지 삭제
                </button>
              </div>
            )}
            <div className="proj-dlg-actions">
              <button type="button" className="proj-btn proj-btn--ghost" onClick={onClose}>취소</button>
              <button type="submit" className="proj-btn proj-btn--primary" disabled={submitting || !name.trim()}>
                {submitting ? '저장 중...' : (isEdit ? '저장' : '만들기')}
              </button>
            </div>
          </footer>
        </form>
      </div>
    </>
  );
}

const dialogCSS = `
  .proj-dlg-overlay {
    position: fixed; inset: 0;
    background: rgba(0,0,0,0.6);
    display: flex; align-items: center; justify-content: center;
    z-index: 200;
    padding: 16px;
  }
  .proj-dlg {
    background: var(--bg-secondary);
    border: 1px solid var(--border);
    border-radius: 14px;
    width: 100%;
    max-width: 560px;
    max-height: 90vh;
    display: flex; flex-direction: column;
    box-shadow: 0 18px 40px rgba(0,0,0,0.45);
  }
  .proj-dlg-header {
    display: flex; align-items: center; justify-content: space-between;
    padding: 16px 18px;
    border-bottom: 1px solid var(--border);
  }
  .proj-dlg-title { display: flex; align-items: center; gap: 12px; }
  .proj-dlg-icon {
    width: 36px; height: 36px;
    border-radius: 10px;
    display: flex; align-items: center; justify-content: center;
    font-size: 20px; color: #fff;
  }
  .proj-dlg-title h3 { margin: 0; font-size: 16px; font-weight: 600; }
  .proj-dlg-close {
    background: transparent; border: none; color: var(--text-muted);
    font-size: 24px; cursor: pointer; width: 28px; height: 28px;
    border-radius: 6px; line-height: 1;
  }
  .proj-dlg-close:hover { background: var(--bg-hover); color: var(--text-primary); }

  .proj-dlg-body {
    flex: 1; overflow-y: auto;
    padding: 16px 18px;
    display: flex; flex-direction: column; gap: 14px;
  }
  .proj-field { display: flex; flex-direction: column; gap: 6px; }
  .proj-field-row {
    display: grid; grid-template-columns: 1fr 1fr; gap: 14px;
  }
  .proj-label {
    font-size: 12px; font-weight: 600;
    color: var(--text-secondary);
    display: flex; align-items: center; gap: 8px;
  }
  .proj-hint { font-weight: 400; color: var(--text-muted); }
  .proj-input, .proj-textarea {
    background: var(--bg-primary);
    border: 1px solid var(--border);
    border-radius: 8px;
    color: var(--text-primary);
    padding: 9px 11px;
    font-size: 13px;
    outline: none;
    font-family: inherit;
    resize: vertical;
  }
  .proj-input:focus, .proj-textarea:focus {
    border-color: var(--accent);
  }
  .proj-textarea { min-height: 90px; }

  .proj-picker { display: flex; flex-wrap: wrap; gap: 6px; }
  .proj-icon-opt {
    width: 32px; height: 32px;
    background: var(--bg-tertiary);
    border: 1px solid var(--border);
    border-radius: 8px;
    cursor: pointer;
    font-size: 16px;
    display: flex; align-items: center; justify-content: center;
  }
  .proj-icon-opt:hover { background: var(--bg-hover); }
  .proj-icon-opt--active {
    border-color: var(--accent);
    background: var(--accent-dim);
  }
  .proj-color-opt {
    width: 26px; height: 26px;
    border-radius: 50%;
    border: 2px solid transparent;
    cursor: pointer;
  }
  .proj-color-opt--active { border-color: #fff; box-shadow: 0 0 0 2px var(--accent); }

  .proj-presets { display: flex; flex-wrap: wrap; gap: 4px; margin-top: 4px; }
  .proj-preset {
    padding: 3px 8px;
    background: transparent;
    border: 1px solid var(--border);
    border-radius: 999px;
    color: var(--text-muted);
    font-size: 11px;
    cursor: pointer;
  }
  .proj-preset:hover {
    color: var(--accent); border-color: var(--accent);
  }

  .proj-err {
    color: var(--red);
    font-size: 12px;
    padding: 8px 10px;
    background: rgba(239,68,68,0.08);
    border: 1px solid rgba(239,68,68,0.3);
    border-radius: 6px;
  }

  .proj-dlg-footer {
    padding: 12px 18px;
    border-top: 1px solid var(--border);
    display: flex; align-items: center; justify-content: space-between;
    gap: 10px;
  }
  .proj-dlg-danger { display: flex; gap: 6px; }
  .proj-dlg-actions { display: flex; gap: 8px; margin-left: auto; }
  .proj-btn {
    padding: 7px 14px;
    border-radius: 8px;
    font-size: 13px;
    font-weight: 500;
    cursor: pointer;
    border: 1px solid var(--border);
    background: var(--bg-tertiary);
    color: var(--text-primary);
    transition: all 0.15s;
  }
  .proj-btn:disabled { opacity: 0.4; cursor: default; }
  .proj-btn--primary {
    background: linear-gradient(135deg, #6366f1, #4f46e5);
    border-color: transparent;
    color: #fff;
  }
  .proj-btn--primary:not(:disabled):hover { opacity: 0.9; }
  .proj-btn--ghost {
    background: transparent;
    color: var(--text-secondary);
  }
  .proj-btn--ghost:hover { background: var(--bg-tertiary); color: var(--text-primary); }
  .proj-btn--danger {
    background: transparent;
    color: var(--red);
    border-color: var(--red);
  }
  .proj-btn--danger:hover { background: rgba(239,68,68,0.1); }

  @media (max-width: 600px) {
    .proj-field-row { grid-template-columns: 1fr; }
    .proj-dlg-footer { flex-direction: column-reverse; align-items: stretch; }
    .proj-dlg-actions { margin-left: 0; }
    .proj-dlg-danger { justify-content: space-between; }
  }
`;
