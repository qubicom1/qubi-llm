import { useEffect, useState } from 'react';
import {
  adminStats, adminTrends, adminCategories, adminLowConf, adminGaps,
  adminRootCauses, adminWeeklyReport, adminEnricherState,
} from '../utils/api';

export default function AdminDashboard({ token, onClose }) {
  const [stats, setStats] = useState(null);
  const [trends, setTrends] = useState(null);
  const [categories, setCategories] = useState(null);
  const [lowConf, setLowConf] = useState(null);
  const [gaps, setGaps] = useState(null);
  const [rootCauses, setRootCauses] = useState(null);
  const [weekly, setWeekly] = useState(null);
  const [enricherState, setEnricherState] = useState(null);
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState(null);
  const [trendDays, setTrendDays] = useState(14);

  useEffect(() => {
    (async () => {
      try {
        setLoading(true);
        const [s, t, c, l, g, rc, wr, es] = await Promise.all([
          adminStats(token),
          adminTrends(token, trendDays),
          adminCategories(token),
          adminLowConf(token, 30),
          adminGaps(token),
          adminRootCauses(token, 30).catch(() => null),
          adminWeeklyReport(token).catch(() => null),
          adminEnricherState(token).catch(() => null),
        ]);
        setStats(s); setTrends(t); setCategories(c); setLowConf(l); setGaps(g);
        setRootCauses(rc); setWeekly(wr); setEnricherState(es);
      } catch (e) {
        setError(e.message);
      } finally {
        setLoading(false);
      }
    })();
  }, [token, trendDays]);

  if (loading) return <div style={styles.loading}>대시보드 로딩 중…</div>;
  if (error) return <div style={styles.error}>오류: {error}</div>;

  return (
    <div style={styles.panel}>
      <div style={styles.header}>
        <h2 style={styles.title}>Qubi-LLM 품질 대시보드</h2>
        <button style={styles.closeBtn} onClick={onClose}>닫기</button>
      </div>

      {/* 요약 카드 */}
      <div style={styles.cards}>
        <Card label="30일 평균 신뢰도"
              value={stats?.avg_conf != null ? `${stats.avg_conf.toFixed(1)}점` : '—'}
              subtitle={`샘플 ${stats?.total || 0}건`}
              highlight={stats?.avg_conf >= 80} />
        <Card label="등급 분포 (A+B)"
              value={(() => {
                const g = stats?.grade_distribution || {};
                const total = Object.values(g).reduce((a,b)=>a+b, 0) || 1;
                const high = (g.A || 0) + (g.B || 0);
                return `${((high/total)*100).toFixed(1)}%`;
              })()}
              subtitle={`A=${stats?.grade_distribution?.A || 0} · B=${stats?.grade_distribution?.B || 0}`} />
        <Card label="저신뢰 (C+D+F)"
              value={(() => {
                const g = stats?.grade_distribution || {};
                return (g.C || 0) + (g.D || 0) + (g.F || 0);
              })()}
              subtitle={`Fallback ${stats?.fallback_count || 0}건`} />
      </div>

      {/* 일일 추이 */}
      <Section
        title={`일일 신뢰도 추이 (최근 ${trendDays}일)`}
        right={
          <div style={styles.toggle}>
            {[7, 14, 30].map(d => (
              <button
                key={d}
                onClick={() => setTrendDays(d)}
                style={{
                  ...styles.toggleBtn,
                  ...(d === trendDays ? styles.toggleBtnActive : {}),
                }}
              >{d}일</button>
            ))}
          </div>
        }
      >
        <TrendChart daily={trends?.daily || []} />
      </Section>

      {/* Root-cause 분포 */}
      <Section title="저신뢰 원인 분포 (30일)">
        <RootCausePanel rootCauses={rootCauses} />
      </Section>

      {/* 카테고리별 */}
      <Section title="카테고리별 평균 (30일)">
        <CategoryTable rows={categories?.categories || []} />
      </Section>

      {/* 갭 분석 */}
      <Section title="갭 분석 — 누락 / 미확인">
        <GapPanel gaps={gaps} />
      </Section>

      {/* Enricher 상태 */}
      <Section title="Auto Enricher 재시도 상태">
        <EnricherPanel state={enricherState} />
      </Section>

      {/* 최근 저신뢰 답변 */}
      <Section title="최근 저신뢰 답변 (30건)">
        <LowConfList items={lowConf?.items || []} />
      </Section>

      {/* 주간 리포트 */}
      <Section title="주간 리포트 (매주 월 08:00 자동 생성)">
        <WeeklyReportPanel weekly={weekly} />
      </Section>
    </div>
  );
}

function Card({ label, value, subtitle, highlight }) {
  return (
    <div style={{
      ...styles.card,
      borderColor: highlight ? 'rgba(16,185,129,0.35)' : 'var(--border)',
    }}>
      <div style={styles.cardLabel}>{label}</div>
      <div style={{ ...styles.cardValue, color: highlight ? '#10b981' : 'var(--text-primary)' }}>
        {value}
      </div>
      {subtitle && <div style={styles.cardSub}>{subtitle}</div>}
    </div>
  );
}

function Section({ title, right, children }) {
  return (
    <div style={styles.section}>
      <div style={styles.sectionHeader}>
        <h3 style={styles.sectionTitle}>{title}</h3>
        {right}
      </div>
      {children}
    </div>
  );
}

function RootCausePanel({ rootCauses }) {
  if (!rootCauses || !rootCauses.overall) {
    return <div style={styles.empty}>root-cause 데이터 없음</div>;
  }
  const overall = rootCauses.overall || [];
  if (!overall.length) {
    return <div style={styles.empty}>저신뢰 답변 없음 — 모두 A/B</div>;
  }
  const total = overall.reduce((a, r) => a + (r.count || 0), 0) || 1;
  const labels = {
    fallback: '🔎 소스 부족 (fallback)',
    number_mismatch: '🔢 수치 불일치',
    invalid_spec: '📘 잘못된 규격 번호',
    unknown_acronym: '🔤 미확인 약어',
    low_confidence: '⚠️ 일반 저신뢰',
    unknown: '❓ 분류 불가',
  };
  return (
    <div>
      <div style={styles.rcBar}>
        {overall.map((r, i) => {
          const pct = (r.count / total) * 100;
          const colors = ['#ef4444', '#f59e0b', '#a78bfa', '#06b6d4', '#9ca3af', '#6b7280'];
          const c = colors[i % colors.length];
          return (
            <div
              key={r.cause}
              style={{ ...styles.rcSeg, background: c, flex: r.count }}
              title={`${labels[r.cause] || r.cause}: ${r.count} (${pct.toFixed(1)}%)`}
            >
              {pct >= 10 ? `${pct.toFixed(0)}%` : ''}
            </div>
          );
        })}
      </div>
      <table style={styles.table}>
        <thead>
          <tr>
            <th style={styles.th}>원인</th>
            <th style={styles.th}>건수</th>
            <th style={styles.th}>비율</th>
            <th style={styles.th}>평균 L5</th>
          </tr>
        </thead>
        <tbody>
          {overall.map(r => (
            <tr key={r.cause}>
              <td style={styles.td}>{labels[r.cause] || r.cause}</td>
              <td style={styles.td}>{r.count}</td>
              <td style={styles.td}>{((r.count / total) * 100).toFixed(1)}%</td>
              <td style={styles.td}>{(r.avg_conf || 0).toFixed(1)}</td>
            </tr>
          ))}
        </tbody>
      </table>
    </div>
  );
}

function EnricherPanel({ state }) {
  if (!state) return <div style={styles.empty}>상태 없음</div>;
  const failed = state.failed_specs || [];
  const history = state.success_history || [];
  const lastRun = state.last_run_ts
    ? new Date(state.last_run_ts * 1000).toLocaleString('ko-KR')
    : '—';
  return (
    <div>
      <div style={styles.kvRow}><b>마지막 실행:</b> {lastRun}</div>
      <div style={styles.kvRow}>
        <b>재시도 대기 spec:</b>{' '}
        {failed.length ? failed.map((s, i) => (
          <span key={i} style={{ ...styles.gapPill, background: 'rgba(239,68,68,0.15)' }}>{s}</span>
        )) : <span style={styles.empty}>없음 (모두 성공)</span>}
      </div>
      <div style={styles.kvRow}>
        <b>최근 성공 이력:</b>{' '}
        {history.length ? (
          <div style={{ fontSize: 11, marginTop: 4 }}>
            {history.slice(-5).reverse().map((h, i) => {
              const when = new Date((h.ts || 0) * 1000).toLocaleString('ko-KR');
              return (
                <div key={i}>
                  {when} — {h.indexed_chunks || 0} 청크 · specs: {(h.succeeded || []).join(', ') || '—'}
                </div>
              );
            })}
          </div>
        ) : <span style={styles.empty}>없음</span>}
      </div>
    </div>
  );
}

function WeeklyReportPanel({ weekly }) {
  if (!weekly) return <div style={styles.empty}>리포트 로드 실패</div>;
  if (!weekly.exists) {
    return (
      <div style={styles.empty}>
        {weekly.message || '리포트 없음'} (매주 월 08:00 자동 생성)
      </div>
    );
  }
  const when = weekly.generated_at
    ? new Date(weekly.generated_at * 1000).toLocaleString('ko-KR')
    : '—';
  return (
    <div>
      <div style={{ ...styles.kvRow, marginBottom: 8 }}>
        <b>생성:</b> {when} · <b>크기:</b> {weekly.size_bytes} bytes
      </div>
      <pre style={styles.markdown}>{weekly.content || ''}</pre>
    </div>
  );
}

function TrendChart({ daily }) {
  if (!daily.length) return <div style={styles.empty}>데이터 없음 (아직 수집된 Q/A가 없음)</div>;
  const maxConf = Math.max(100, ...daily.map(d => d.avg_conf || 0));
  return (
    <div>
      <div style={styles.chart}>
        {daily.map((d, i) => {
          const h = ((d.avg_conf || 0) / maxConf) * 100;
          const grade = (d.avg_conf || 0) >= 85 ? 'A' :
                        (d.avg_conf || 0) >= 70 ? 'B' :
                        (d.avg_conf || 0) >= 55 ? 'C' :
                        (d.avg_conf || 0) >= 40 ? 'D' : 'F';
          const gradeColor = gradeToColor(grade);
          return (
            <div key={i} style={styles.chartCol} title={`${d.day}: ${(d.avg_conf||0).toFixed(1)}점 · ${d.count}건`}>
              <div style={styles.barWrap}>
                <div style={{
                  ...styles.bar,
                  height: `${h}%`,
                  background: gradeColor.fg,
                }}>
                  <span style={styles.barValue}>{(d.avg_conf||0).toFixed(0)}</span>
                </div>
              </div>
              <div style={styles.barLabel}>{(d.day || '').slice(5)}</div>
              <div style={styles.barSub}>{d.count}</div>
            </div>
          );
        })}
      </div>
    </div>
  );
}

function CategoryTable({ rows }) {
  if (!rows.length) return <div style={styles.empty}>데이터 없음</div>;
  return (
    <div style={{ overflowX: 'auto' }}>
      <table style={styles.table}>
        <thead>
          <tr>
            <th style={styles.th}>카테고리</th>
            <th style={styles.th}>평균</th>
            <th style={styles.th}>샘플</th>
            <th style={styles.th}>저신뢰</th>
            <th style={styles.th}>저등급 비율</th>
          </tr>
        </thead>
        <tbody>
          {rows.map((r, i) => {
            const avg = r.avg_conf || 0;
            const pct = r.count ? (r.low_count / r.count * 100).toFixed(0) : 0;
            const grade = avg >= 85 ? 'A' : avg >= 70 ? 'B' : avg >= 55 ? 'C' : avg >= 40 ? 'D' : 'F';
            const c = gradeToColor(grade);
            return (
              <tr key={i}>
                <td style={styles.td}>{r.category}</td>
                <td style={{ ...styles.td, color: c.fg, fontWeight: 600 }}>
                  {avg.toFixed(1)} ({grade})
                </td>
                <td style={styles.td}>{r.count}</td>
                <td style={styles.td}>{r.low_count}</td>
                <td style={styles.td}>{pct}%</td>
              </tr>
            );
          })}
        </tbody>
      </table>
    </div>
  );
}

function GapPanel({ gaps }) {
  if (!gaps) return <div style={styles.empty}>갭 데이터 없음</div>;
  return (
    <div style={styles.gapRows}>
      <div>
        <div style={styles.gapHead}>누락 규격 (크롤 대상)</div>
        <div style={styles.gapList}>
          {(gaps.missing_specs || []).length
            ? gaps.missing_specs.map((s, i) => <span key={i} style={styles.gapPill}>TS/TR {s}</span>)
            : <span style={styles.empty}>없음</span>}
        </div>
      </div>
      <div>
        <div style={styles.gapHead}>미확인 약어 (학습 대상)</div>
        <div style={styles.gapList}>
          {(gaps.unknown_acronyms || []).length
            ? gaps.unknown_acronyms.map((a, i) => <span key={i} style={styles.gapPill}>{a}</span>)
            : <span style={styles.empty}>없음</span>}
        </div>
      </div>
      <div>
        <div style={styles.gapHead}>약한 카테고리</div>
        <div style={styles.gapList}>
          {(gaps.weak_categories || []).length
            ? gaps.weak_categories.map((c, i) => <span key={i} style={styles.gapPill}>{c}</span>)
            : <span style={styles.empty}>없음</span>}
        </div>
      </div>
    </div>
  );
}

function LowConfList({ items }) {
  if (!items.length) return <div style={styles.empty}>최근 저신뢰 답변 없음</div>;
  return (
    <div style={styles.lowConfList}>
      {items.map((it, i) => {
        const c = gradeToColor(it.l5_grade);
        const when = new Date((it.timestamp || 0) * 1000).toLocaleString('ko-KR');
        return (
          <div key={i} style={styles.lowConfRow}>
            <span style={{ ...styles.lowGrade, background: c.bg, color: c.fg }}>{it.l5_grade}</span>
            <span style={styles.lowScore}>{(it.l5_overall || 0).toFixed(0)}</span>
            <span style={styles.lowCat}>{it.category}</span>
            <span style={styles.lowQuery}>{(it.query || '').slice(0, 80)}</span>
            <span style={styles.lowWhen}>{when}</span>
          </div>
        );
      })}
    </div>
  );
}

function gradeToColor(g) {
  return {
    A: { bg: 'rgba(16,185,129,0.2)', fg: '#10b981' },
    B: { bg: 'rgba(6,182,212,0.2)',  fg: '#06b6d4' },
    C: { bg: 'rgba(245,158,11,0.2)', fg: '#f59e0b' },
    D: { bg: 'rgba(239,68,68,0.2)',  fg: '#ef4444' },
    F: { bg: 'rgba(107,114,128,0.2)',fg: '#9ca3af' },
  }[g] || { bg: 'rgba(107,114,128,0.2)', fg: '#9ca3af' };
}

const styles = {
  panel: {
    position: 'fixed', inset: 0, zIndex: 100,
    background: 'var(--bg-primary)', color: 'var(--text-primary)',
    overflowY: 'auto', padding: '20px 28px',
  },
  header: {
    display: 'flex', alignItems: 'center', justifyContent: 'space-between',
    marginBottom: 16, borderBottom: '1px solid var(--border)', paddingBottom: 10,
  },
  title: { margin: 0, fontSize: 20 },
  closeBtn: {
    padding: '6px 14px', background: 'var(--bg-tertiary)',
    border: '1px solid var(--border)', borderRadius: 6, color: 'var(--text-primary)',
    cursor: 'pointer',
  },
  loading: { padding: 40, color: 'var(--text-secondary)' },
  error: { padding: 40, color: '#ef4444' },
  cards: {
    display: 'grid', gridTemplateColumns: 'repeat(auto-fit, minmax(200px, 1fr))',
    gap: 12, marginBottom: 20,
  },
  card: {
    background: 'var(--bg-secondary)', border: '1px solid var(--border)',
    borderRadius: 'var(--radius-sm)', padding: '14px 16px',
  },
  cardLabel: { fontSize: 12, color: 'var(--text-muted)', marginBottom: 6 },
  cardValue: { fontSize: 24, fontWeight: 700 },
  cardSub: { fontSize: 11, color: 'var(--text-muted)', marginTop: 4 },
  section: {
    marginBottom: 20, background: 'var(--bg-secondary)',
    border: '1px solid var(--border)', borderRadius: 'var(--radius-sm)', padding: 14,
  },
  sectionHeader: {
    display: 'flex', justifyContent: 'space-between', alignItems: 'center',
    marginBottom: 10,
  },
  sectionTitle: { margin: 0, fontSize: 14, color: 'var(--text-primary)' },
  toggle: { display: 'flex', gap: 4 },
  toggleBtn: {
    padding: '4px 10px', fontSize: 11, borderRadius: 6,
    background: 'var(--bg-tertiary)', border: '1px solid var(--border)',
    color: 'var(--text-muted)', cursor: 'pointer',
  },
  toggleBtnActive: {
    background: 'var(--accent)', color: '#fff', borderColor: 'var(--accent)',
  },
  rcBar: {
    display: 'flex', height: 24, borderRadius: 4, overflow: 'hidden',
    marginBottom: 10, border: '1px solid var(--border)',
  },
  rcSeg: {
    display: 'flex', alignItems: 'center', justifyContent: 'center',
    fontSize: 10, fontWeight: 700, color: '#fff', minWidth: 2,
  },
  kvRow: { marginBottom: 8, fontSize: 12 },
  markdown: {
    background: 'var(--bg-tertiary)', padding: 12, borderRadius: 6,
    fontSize: 11, color: 'var(--text-secondary)', whiteSpace: 'pre-wrap',
    maxHeight: 400, overflowY: 'auto', border: '1px solid var(--border)',
    fontFamily: 'inherit',
  },
  empty: { color: 'var(--text-muted)', fontSize: 12, padding: 8 },
  chart: {
    display: 'flex', gap: 6, alignItems: 'flex-end', height: 140,
    padding: '8px 0', borderBottom: '1px solid var(--border)',
  },
  chartCol: {
    flex: 1, minWidth: 30, display: 'flex', flexDirection: 'column',
    alignItems: 'center', gap: 2,
  },
  barWrap: { width: '100%', height: '100%', display: 'flex', alignItems: 'flex-end' },
  bar: {
    width: '100%', borderRadius: '4px 4px 0 0', minHeight: 4,
    display: 'flex', alignItems: 'flex-start', justifyContent: 'center',
  },
  barValue: { fontSize: 9, color: '#fff', marginTop: 2, fontWeight: 600 },
  barLabel: { fontSize: 10, color: 'var(--text-muted)' },
  barSub: { fontSize: 9, color: 'var(--text-muted)' },
  table: { width: '100%', borderCollapse: 'collapse', fontSize: 12 },
  th: {
    textAlign: 'left', padding: '6px 8px', fontSize: 11,
    color: 'var(--text-muted)', borderBottom: '1px solid var(--border)',
  },
  td: { padding: '6px 8px', borderBottom: '1px solid var(--border)' },
  gapRows: { display: 'flex', flexDirection: 'column', gap: 12 },
  gapHead: { fontSize: 12, color: 'var(--text-muted)', marginBottom: 6 },
  gapList: { display: 'flex', flexWrap: 'wrap', gap: 6 },
  gapPill: {
    fontSize: 11, padding: '3px 8px', background: 'var(--bg-tertiary)',
    border: '1px solid var(--border)', borderRadius: 999,
  },
  lowConfList: { display: 'flex', flexDirection: 'column', gap: 4, fontSize: 12 },
  lowConfRow: {
    display: 'flex', alignItems: 'center', gap: 10,
    padding: '6px 8px', background: 'var(--bg-tertiary)',
    borderRadius: 'var(--radius-sm)',
  },
  lowGrade: {
    fontWeight: 700, padding: '2px 8px', borderRadius: 4, fontSize: 11,
    minWidth: 24, textAlign: 'center',
  },
  lowScore: { fontWeight: 600, minWidth: 30 },
  lowCat: { color: 'var(--accent)', minWidth: 80, fontSize: 11 },
  lowQuery: { flex: 1, color: 'var(--text-secondary)' },
  lowWhen: { color: 'var(--text-muted)', fontSize: 10 },
};
