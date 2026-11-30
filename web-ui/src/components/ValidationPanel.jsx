import { useState } from 'react';
import { submitFeedback } from '../utils/api';

/**
 * 10중 할루시네이션 방지 결과 패널.
 *
 * props:
 *  - validation: { L1, L2, L3, L4, L5, L6, L7, L8?, L9?, L10? } (서버 응답)
 *  - token:      JWT
 *  - query:      사용자 원본 질의
 *  - answer:     답변 전문
 *  - sessionId:  세션 ID
 *  - messageId:  메시지 ID
 *  - sources:    소스 배열
 */
export default function ValidationPanel({ validation, token, query, answer, sessionId, messageId, sources }) {
  const [expanded, setExpanded] = useState(false);
  const [feedbackSent, setFeedbackSent] = useState(null);
  const [feedbackOpen, setFeedbackOpen] = useState(false);
  const [reason, setReason] = useState('');
  const [submitting, setSubmitting] = useState(false);

  if (!validation) return null;

  const { L1, L2, L3, L4, L5, L6, L8, L9, L10 } = validation;

  const send = async (rating) => {
    setSubmitting(true);
    try {
      await submitFeedback(token, {
        query, answer, rating, reason,
        session_id: sessionId,
        message_id: messageId,
        sources,
        validation,
      });
      setFeedbackSent(rating);
      setFeedbackOpen(false);
      setReason('');
    } catch (e) {
      setFeedbackSent(`error: ${e.message}`);
    } finally {
      setSubmitting(false);
    }
  };

  const grade = L5?.grade || 'F';
  const overall = L5?.overall ?? 0;
  const gradeColor = gradeToColor(grade);

  return (
    <div style={styles.wrapper}>
      <button style={styles.header} onClick={() => setExpanded(!expanded)}>
        <span style={{ ...styles.gradeBadge, background: gradeColor.bg, color: gradeColor.fg }}>
          {grade}
        </span>
        <span style={styles.score}>신뢰도 {overall.toFixed(1)}</span>
        <span style={styles.mini}>
          {renderMini('L1', L1?.passed, L1?.source_count)}
          {renderMini('L2', L2?.passed, L2?.mismatched_count)}
          {renderMini('L3', L3?.passed, (L3?.invalid_specs || []).length + (L3?.unknown_acronyms || []).length)}
          {renderMini('L4', L4?.passed, (L4?.violations || []).length)}
          {renderMini('L6', true, L6?.release)}
          {renderMini('L7', feedbackSent === 'good' || feedbackSent === null,
            feedbackSent && !feedbackSent.startsWith('error') ? feedbackSent : null)}
          {L8 && renderMini(
            'L8',
            L8.passed,
            L8.skipped ? 'skip' : (L8.similarity != null ? L8.similarity.toFixed(2) : null),
          )}
          {L9 && renderMini(
            'L9',
            L9.passed,
            L9.total_sentences != null
              ? `${L9.supported_sentences}/${L9.total_sentences}`
              : null,
          )}
          {L10 && L10.total > 0 && renderMini(
            'L10',
            L10.passed,
            `${L10.valid}/${L10.total}`,
          )}
        </span>
        <span style={styles.chevron}>{expanded ? '▲' : '▼'}</span>
      </button>

      {expanded && (
        <div style={styles.body}>
          <Row icon="①" title="L1 · 출처 검증"
               ok={L1?.passed}
               detail={L1?.fallback
                 ? `Fallback 모드 (자체 지식, 소스 ${L1?.source_count || 0}개)`
                 : `RAG 소스 ${L1?.source_count || 0}개 인용`} />

          <Row icon="②" title="L2 · 수치 검증"
               ok={L2?.passed}
               detail={L2?.error
                 ? `검증 오류: ${L2.error}`
                 : `추출 ${L2?.checks_total ?? 0}건, 불일치 ${L2?.mismatched_count ?? 0}건`}
               issues={(L2?.mismatches || []).map(
                 m => `${m.value} ${m.unit}: ${m.issue || '원본과 불일치'}`
               )} />

          <Row icon="③" title="L3 · 3GPP 규격·약어 검증"
               ok={L3?.passed}
               detail={
                 ((L3?.valid_specs?.length ?? 0) === 0 && (L3?.invalid_specs?.length ?? 0) === 0
                   ? '규격 번호 인용 없음'
                   : `규격: 유효 ${L3?.valid_specs?.length ?? 0} / 무효 ${L3?.invalid_specs?.length ?? 0}`)
                 + (
                   (L3?.known_acronyms?.length ?? 0) + (L3?.unknown_acronyms?.length ?? 0) > 0
                     ? ` · 약어: 유효 ${L3?.known_acronyms?.length ?? 0} / 미확인 ${L3?.unknown_acronyms?.length ?? 0}`
                     : ''
                 )
               }
               issues={[
                 ...(L3?.invalid_specs || []).map(s => `존재하지 않는 규격: TS/TR ${s}`),
                 ...(L3?.unknown_acronym_samples || []).map(a => `미확인 약어 "${a.acronym}" — 3GPP 공식 약어 목록에 없음. 맥락: ${a.context}`),
               ]} />

          <Row icon="④" title="L4 · 물리 법칙 검증"
               ok={L4?.passed}
               detail={L4?.checks_total
                 ? `검사 ${L4.checks_total}건, 위배 ${(L4.violations || []).length}건`
                 : 'RF 수치 계산 탐지 없음'}
               issues={(L4?.violations || []).map(v =>
                 `${v.law}: 계산 ${v.calculated} vs 주장 ${v.claimed} — ${v.explanation}`
               )} />

          <Row icon="⑤" title="L5 · 신뢰도 점수"
               ok={overall >= 55}
               detail={`${overall.toFixed(1)} / 100 (${grade}) · ${L5?.explanation || ''}`}
               components={L5?.components} />

          <Row icon="⑥" title="L6 · 3GPP Release"
               ok={L6?.release && L6.release !== 'unknown'}
               detail={
                 L6?.release === 'unknown'
                   ? '릴리즈 정보 확인 불가'
                   : `${L6?.release} ${L6?.explicit ? '(명시)' : '(추정)'} · ${L6?.explanation || ''}`
               } />

          <Row icon="⑦" title="L7 · 피드백 루프"
               ok={feedbackSent === 'good' || feedbackSent === null}
               detail={feedbackSent
                 ? (feedbackSent.startsWith('error')
                   ? `전송 실패: ${feedbackSent}`
                   : `신고 완료 (${feedbackSent})`)
                 : '답변이 잘못되었나요? 신고해 주세요.'} />

          {!feedbackSent && (
            <div style={styles.feedbackBar}>
              <button style={styles.fbGood} onClick={() => send('good')} disabled={submitting}>
                👍 정확함
              </button>
              <button style={styles.fbBad} onClick={() => setFeedbackOpen(!feedbackOpen)} disabled={submitting}>
                🚩 틀린 답변 신고
              </button>
            </div>
          )}

          {feedbackOpen && (
            <div style={styles.reportForm}>
              <textarea
                style={styles.textarea}
                placeholder="무엇이 틀렸나요? (수치 오류, 존재하지 않는 규격, 물리적 오류 등)"
                value={reason}
                onChange={(e) => setReason(e.target.value)}
                rows={3}
              />
              <div style={styles.ratingButtons}>
                <button style={styles.ratingBtn} onClick={() => send('incorrect')} disabled={submitting}>
                  사실 오류
                </button>
                <button style={styles.ratingBtn} onClick={() => send('hallucination')} disabled={submitting}>
                  환각(Hallucination)
                </button>
                <button style={styles.ratingBtn} onClick={() => send('incomplete')} disabled={submitting}>
                  불완전
                </button>
              </div>
            </div>
          )}

          {L8 && (
            <Row icon="⑧" title="L8 · 교차 검증 (2회 생성 일관성)"
                 ok={L8.passed}
                 detail={
                   L8.skipped
                     ? `스킵 (${L8.reason || 'fallback'})`
                     : L8.error
                       ? `검증 오류: ${L8.error}`
                       : `유사도 ${(L8.similarity ?? 0).toFixed(3)} (임계 ${(L8.threshold ?? 0.75).toFixed(2)}) · `
                         + `규격 인용 일치 ${((L8.spec_jaccard ?? 0) * 100).toFixed(0)}% · `
                         + (L8.passed ? '두 응답 의미 일치' : '두 응답 불일치 — 할루시네이션 의심')
                 }
                 issues={[
                   ...((L8.numerical_contradictions || []).map(c =>
                     `수치 모순 [${c.unit}]: 1차 ${(c.first_values || []).join(', ')} vs 2차 ${(c.second_values || []).join(', ')}`
                   )),
                   ...(L8.second_answer_preview && !L8.passed
                     ? [`2차 답변 미리보기: ${L8.second_answer_preview}${L8.second_answer_preview.length >= 200 ? '…' : ''}`]
                     : []),
                 ]} />
          )}

          {L9 && (
            <Row icon="⑨" title="L9 · 문장 단위 RAG 팩트체크"
                 ok={L9.passed}
                 detail={
                   L9.error
                     ? `검증 오류: ${L9.error}`
                     : L9.total_sentences === 0
                       ? '검증 대상 문장 없음 (인사·메타 문장만 존재)'
                       : `사실 주장 ${L9.total_sentences}문장 중 `
                         + `근거 확인 ${L9.supported_sentences}건 `
                         + `(${((L9.supported_ratio ?? 0) * 100).toFixed(0)}%) · `
                         + `메타 ${L9.skipped_meta || 0}건 제외`
                         + ((L9.unverified_sentences?.length || 0) > 0
                             ? ` · 미확인 ${L9.unverified_sentences.length}건`
                             : '')
                 }
                 issues={(L9.unverified_sentences || []).map(s =>
                   `미확인: "${s.text}" (top score ${(s.top_score ?? 0).toFixed(4)}`
                   + (s.top_spec ? `, 근거 후보: ${s.top_spec}` : '')
                   + ')'
                 )} />
          )}

          {L10 && (
            <Row icon="⑩" title="L10 · 외부 3GPP API 검증"
                 ok={L10.passed}
                 detail={
                   L10.error
                     ? `검증 오류: ${L10.error}`
                     : L10.total === 0
                       ? '답변에 검증 가능한 외부 규격 번호 없음'
                       : `3gpp.org 확인 ${L10.valid}/${L10.total}`
                         + ((L10.invalid?.length || 0) > 0
                             ? ` · 미존재 ${L10.invalid.length}건`
                             : '')
                         + ((L10.inconclusive?.length || 0) > 0
                             ? ` · 검증 보류 ${L10.inconclusive.length}건`
                             : '')
                         + ((L10.skipped_due_to_limit || 0) > 0
                             ? ` · 호출 한도 초과 ${L10.skipped_due_to_limit}건 skip`
                             : '')
                 }
                 issues={[
                   ...((L10.invalid || []).map(s => `3gpp.org 에서 미확인: ${s} — 존재하지 않거나 잘못된 번호`)),
                   ...((L10.inconclusive || []).map(s => `검증 보류: ${s} (네트워크/캐시 문제로 확인 불가)`)),
                 ]}
                 links={(L10.checks || [])
                   .filter(c => c.exists && c.url)
                   .map(c => ({ label: `${c.spec_id}${c.cached ? ' (캐시)' : ''}`, href: c.url }))} />
          )}
        </div>
      )}
    </div>
  );
}

function Row({ icon, title, ok, detail, issues, components, links }) {
  return (
    <div style={styles.row}>
      <div style={styles.rowHead}>
        <span style={styles.rowIcon}>{icon}</span>
        <span style={styles.rowTitle}>{title}</span>
        <span style={{
          ...styles.statusDot,
          background: ok ? '#10b981' : '#ef4444',
        }} />
      </div>
      <div style={styles.rowDetail}>{detail}</div>
      {issues && issues.length > 0 && (
        <ul style={styles.issueList}>
          {issues.slice(0, 8).map((m, i) => <li key={i}>{m}</li>)}
        </ul>
      )}
      {links && links.length > 0 && (
        <div style={styles.linkRow}>
          {links.slice(0, 12).map((l, i) => (
            <a key={i} href={l.href} target="_blank" rel="noopener noreferrer"
               style={styles.specLink}>
              {l.label}
            </a>
          ))}
        </div>
      )}
      {components && (
        <div style={styles.componentBar}>
          {Object.entries(components).map(([k, v]) => (
            <div key={k} style={styles.comp}>
              <span style={styles.compLabel}>{k}</span>
              <div style={styles.compBarBg}>
                <div style={{ ...styles.compBarFg, width: `${Math.max(0, Math.min(100, v * 100))}%` }} />
              </div>
              <span style={styles.compValue}>{(v * 100).toFixed(0)}</span>
            </div>
          ))}
        </div>
      )}
    </div>
  );
}

function renderMini(label, ok, extra) {
  return (
    <span style={{
      ...styles.miniPill,
      background: ok ? 'rgba(16,185,129,0.15)' : 'rgba(239,68,68,0.15)',
      color: ok ? '#10b981' : '#ef4444',
    }}>
      {label}{extra != null && extra !== '' ? `·${typeof extra === 'number' ? extra : extra}` : ''}
    </span>
  );
}

function gradeToColor(g) {
  return {
    A: { bg: 'rgba(16,185,129,0.2)',  fg: '#10b981' },
    B: { bg: 'rgba(6,182,212,0.2)',   fg: '#06b6d4' },
    C: { bg: 'rgba(245,158,11,0.2)',  fg: '#f59e0b' },
    D: { bg: 'rgba(239,68,68,0.2)',   fg: '#ef4444' },
    F: { bg: 'rgba(107,114,128,0.2)', fg: '#9ca3af' },
  }[g] || { bg: 'rgba(107,114,128,0.2)', fg: '#9ca3af' };
}

const styles = {
  wrapper: {
    marginLeft: '42px',
    marginBottom: '18px',
    background: 'var(--bg-tertiary)',
    border: '1px solid var(--border)',
    borderRadius: 'var(--radius-sm)',
    overflow: 'hidden',
  },
  header: {
    display: 'flex', alignItems: 'center', gap: '10px',
    padding: '10px 14px',
    background: 'transparent', border: 'none',
    width: '100%', cursor: 'pointer', textAlign: 'left',
    color: 'var(--text-primary)',
  },
  gradeBadge: {
    display: 'inline-flex', alignItems: 'center', justifyContent: 'center',
    width: '28px', height: '28px', borderRadius: '8px',
    fontSize: '14px', fontWeight: '700',
  },
  score: {
    fontSize: '13px', fontWeight: '600',
    color: 'var(--text-primary)',
  },
  mini: {
    display: 'flex', gap: '4px', marginLeft: '4px', flexWrap: 'wrap',
  },
  miniPill: {
    fontSize: '10px', fontWeight: '600',
    padding: '2px 6px', borderRadius: '4px',
  },
  chevron: {
    marginLeft: 'auto', fontSize: '10px', color: 'var(--text-muted)',
  },
  body: {
    padding: '12px 14px',
    borderTop: '1px solid var(--border)',
    display: 'flex', flexDirection: 'column', gap: '10px',
  },
  row: {
    display: 'flex', flexDirection: 'column', gap: '4px',
  },
  rowHead: {
    display: 'flex', alignItems: 'center', gap: '6px',
  },
  rowIcon: {
    fontSize: '13px', color: 'var(--accent)', fontWeight: '700',
  },
  rowTitle: {
    fontSize: '13px', fontWeight: '600', color: 'var(--text-primary)',
  },
  statusDot: {
    width: '8px', height: '8px', borderRadius: '50%', marginLeft: '6px',
  },
  rowDetail: {
    fontSize: '12px', color: 'var(--text-secondary)', marginLeft: '20px',
  },
  issueList: {
    margin: '4px 0 0 30px', padding: 0,
    fontSize: '11px', color: '#ef4444', lineHeight: '1.5',
  },
  linkRow: {
    display: 'flex', flexWrap: 'wrap', gap: '6px',
    marginLeft: '20px', marginTop: '4px',
  },
  specLink: {
    fontSize: '11px',
    padding: '2px 8px',
    background: 'rgba(16,185,129,0.1)',
    color: '#10b981',
    border: '1px solid rgba(16,185,129,0.3)',
    borderRadius: '4px',
    textDecoration: 'none',
  },
  componentBar: {
    display: 'flex', flexDirection: 'column', gap: '3px',
    marginLeft: '20px', marginTop: '4px',
  },
  comp: {
    display: 'flex', alignItems: 'center', gap: '6px',
    fontSize: '10px',
  },
  compLabel: {
    width: '100px', color: 'var(--text-muted)',
  },
  compBarBg: {
    flex: 1, height: '4px', background: 'var(--border)', borderRadius: '2px',
    overflow: 'hidden',
  },
  compBarFg: {
    height: '100%',
    background: 'linear-gradient(90deg, #6366f1, #06b6d4)',
  },
  compValue: {
    width: '24px', textAlign: 'right', color: 'var(--text-secondary)',
  },
  feedbackBar: {
    display: 'flex', gap: '8px', marginTop: '4px',
  },
  fbGood: {
    flex: 1, padding: '6px 10px',
    background: 'rgba(16,185,129,0.1)', color: '#10b981',
    border: '1px solid rgba(16,185,129,0.3)',
    borderRadius: '6px', fontSize: '12px', cursor: 'pointer',
  },
  fbBad: {
    flex: 1, padding: '6px 10px',
    background: 'rgba(239,68,68,0.1)', color: '#ef4444',
    border: '1px solid rgba(239,68,68,0.3)',
    borderRadius: '6px', fontSize: '12px', cursor: 'pointer',
  },
  reportForm: {
    marginTop: '4px', display: 'flex', flexDirection: 'column', gap: '6px',
  },
  textarea: {
    width: '100%', padding: '8px 10px',
    fontSize: '12px', fontFamily: 'inherit',
    background: 'var(--bg-secondary)', color: 'var(--text-primary)',
    border: '1px solid var(--border)', borderRadius: '6px',
    resize: 'vertical',
  },
  ratingButtons: {
    display: 'flex', gap: '6px',
  },
  ratingBtn: {
    flex: 1, padding: '5px 8px',
    fontSize: '11px',
    background: 'var(--bg-secondary)', color: 'var(--text-primary)',
    border: '1px solid var(--border)', borderRadius: '6px', cursor: 'pointer',
  },
};
