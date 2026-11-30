import { useState } from 'react';

export default function SourcesPanel({ sources }) {
  const [expanded, setExpanded] = useState(false);

  if (!sources || sources.length === 0) return null;

  const shown = expanded ? sources : sources.slice(0, 3);

  return (
    <div style={styles.wrapper}>
      <button style={styles.toggle} onClick={() => setExpanded(!expanded)}>
        <svg width="14" height="14" viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="2">
          <path d="M14 2H6a2 2 0 00-2 2v16a2 2 0 002 2h12a2 2 0 002-2V8z" />
          <polyline points="14 2 14 8 20 8" />
        </svg>
        <span>출처 ({sources.length})</span>
        <svg
          width="12" height="12" viewBox="0 0 24 24" fill="none"
          stroke="currentColor" strokeWidth="2"
          style={{ transform: expanded ? 'rotate(180deg)' : 'none', transition: '0.2s', marginLeft: 'auto' }}
        >
          <polyline points="6 9 12 15 18 9" />
        </svg>
      </button>

      <div style={{ ...styles.list, display: expanded || sources.length <= 3 ? 'flex' : 'none' }}>
        {shown.map((src, i) => (
          <div key={i} style={styles.sourceCard}>
            <div style={styles.specBadge}>
              {src.spec || src.doc_id || 'N/A'}
            </div>
            {src.section && (
              <span style={styles.section}>Section {src.section}</span>
            )}
            {src.title && (
              <p style={styles.sourceTitle}>{src.title}</p>
            )}
            {src.relevance_score != null && (
              <div style={styles.score}>
                <div style={{
                  ...styles.scoreBar,
                  width: `${Math.min(src.relevance_score * 100, 100)}%`,
                }} />
              </div>
            )}
          </div>
        ))}
      </div>

      {!expanded && sources.length > 3 && (
        <button style={styles.showMore} onClick={() => setExpanded(true)}>
          + {sources.length - 3}개 더 보기
        </button>
      )}
    </div>
  );
}

const styles = {
  wrapper: {
    marginLeft: '42px',
    marginBottom: '20px',
  },
  toggle: {
    display: 'flex',
    alignItems: 'center',
    gap: '6px',
    background: 'transparent',
    border: 'none',
    color: 'var(--text-secondary)',
    fontSize: '12px',
    fontWeight: '500',
    cursor: 'pointer',
    padding: '4px 0',
    marginBottom: '8px',
    width: '100%',
  },
  list: {
    display: 'flex',
    flexWrap: 'wrap',
    gap: '8px',
  },
  sourceCard: {
    background: 'var(--bg-tertiary)',
    border: '1px solid var(--border)',
    borderRadius: 'var(--radius-sm)',
    padding: '10px 12px',
    minWidth: '180px',
    maxWidth: '280px',
    flex: '1 1 180px',
  },
  specBadge: {
    display: 'inline-block',
    padding: '2px 8px',
    background: 'var(--cyan-dim)',
    color: 'var(--cyan)',
    borderRadius: '4px',
    fontSize: '11px',
    fontWeight: '600',
    marginBottom: '4px',
  },
  section: {
    display: 'block',
    fontSize: '11px',
    color: 'var(--text-muted)',
    marginBottom: '2px',
  },
  sourceTitle: {
    fontSize: '12px',
    color: 'var(--text-secondary)',
    margin: '4px 0 0',
    lineHeight: '1.4',
    overflow: 'hidden',
    textOverflow: 'ellipsis',
    display: '-webkit-box',
    WebkitLineClamp: 2,
    WebkitBoxOrient: 'vertical',
  },
  score: {
    height: '3px',
    background: 'var(--border)',
    borderRadius: '2px',
    marginTop: '6px',
    overflow: 'hidden',
  },
  scoreBar: {
    height: '100%',
    background: 'linear-gradient(90deg, #6366f1, #06b6d4)',
    borderRadius: '2px',
    transition: 'width 0.3s',
  },
  showMore: {
    background: 'transparent',
    border: 'none',
    color: 'var(--accent)',
    fontSize: '12px',
    cursor: 'pointer',
    padding: '4px 0',
    marginTop: '4px',
  },
};
