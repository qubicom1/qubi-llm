import { useEffect, useRef, useState } from 'react';
import { fetchRelatedQuestions } from '../utils/api';

export default function RelatedQuestions({ token, question, answer, onAsk }) {
  const [items, setItems] = useState([]);
  const [loading, setLoading] = useState(false);
  const [errored, setErrored] = useState(false);
  const [elapsed, setElapsed] = useState(0);
  const requestedRef = useRef(false);

  useEffect(() => {
    if (!token || !question || !answer) return;
    if (requestedRef.current) return;
    requestedRef.current = true;
    let cancelled = false;
    setLoading(true);
    const startedAt = Date.now();
    const tick = setInterval(() => {
      if (!cancelled) setElapsed(Math.round((Date.now() - startedAt) / 1000));
    }, 500);
    fetchRelatedQuestions(token, question, answer, 3)
      .then((data) => {
        if (cancelled) return;
        setItems((data?.questions || []).slice(0, 3));
      })
      .catch(() => {
        if (cancelled) return;
        setErrored(true);
      })
      .finally(() => {
        if (cancelled) return;
        setLoading(false);
        clearInterval(tick);
      });
    return () => { cancelled = true; clearInterval(tick); };
  }, [token, question, answer]);

  if (loading) {
    return (
      <div className="related related--loading">
        <div className="related-title">
          <span className="related-spinner" />
          <span>이런 것도 궁금하지 않으세요?</span>
        </div>
        <div className="related-loading">
          연관 질문 3개 생성 중… {elapsed > 0 ? `(${elapsed}s)` : ''}
        </div>
      </div>
    );
  }
  if (errored || !items.length) return null;

  return (
    <div className="related">
      <div className="related-title">
        <svg width="14" height="14" viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="2" strokeLinecap="round" strokeLinejoin="round"><circle cx="12" cy="12" r="10"/><path d="M9.09 9a3 3 0 0 1 5.83 1c0 2-3 3-3 3"/><line x1="12" y1="17" x2="12.01" y2="17"/></svg>
        <span>이런 것도 궁금하지 않으세요?</span>
      </div>
      <div className="related-list">
        {items.map((q, i) => (
          <button
            key={i}
            type="button"
            className="related-item"
            onClick={() => onAsk?.(q)}
          >
            <span className="related-arrow">→</span>
            <span className="related-text">{q}</span>
          </button>
        ))}
      </div>
    </div>
  );
}
