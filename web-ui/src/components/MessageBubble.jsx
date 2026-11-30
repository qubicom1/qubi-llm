import { useEffect, useState } from 'react';
import { renderMarkdown, attachCodeCopyHandler } from '../utils/markdown';

attachCodeCopyHandler();

export default function MessageBubble({ message, onCopy, onRegenerate, canRegenerate, isLoading, onAskRelated }) {
  const isUser = message.role === 'user';
  const [copied, setCopied] = useState(false);

  useEffect(() => {
    if (!copied) return;
    const t = setTimeout(() => setCopied(false), 1500);
    return () => clearTimeout(t);
  }, [copied]);

  const handleCopy = async () => {
    try {
      await navigator.clipboard.writeText(message.content || '');
      setCopied(true);
      onCopy?.();
    } catch {
      setCopied(false);
    }
  };

  const html = !message.loading || (message.content && message.content.length)
    ? renderMarkdown(message.content || '')
    : '';

  return (
    <div className={`bubble-row ${isUser ? 'bubble-row--user' : 'bubble-row--bot'}`}>
      {!isUser && <div className="bubble-avatar bubble-avatar--bot">Q</div>}
      <div className={`bubble ${isUser ? 'bubble--user' : 'bubble--bot'} ${message.error ? 'bubble--error' : ''}`}>
        {isUser && message.imagePreview && (
          <div className="bubble-image">
            <img src={message.imagePreview} alt="첨부 이미지" />
          </div>
        )}
        {message.loading && !message.content ? (
          <div className="typing">
            <span className="dot" />
            <span className="dot" style={{ animationDelay: '0.2s' }} />
            <span className="dot" style={{ animationDelay: '0.4s' }} />
          </div>
        ) : (
          <div
            className={`md ${isUser ? 'md--user' : 'md--bot'}`}
            dangerouslySetInnerHTML={{ __html: html }}
          />
        )}
        {message.loading && message.content && <span className="cursor">|</span>}

        {!isUser && !message.loading && !message.error && message.relatedQuestions?.length > 0 && (
          <div className="related-inline">
            <div className="related-inline-title">
              <svg width="13" height="13" viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="2" strokeLinecap="round" strokeLinejoin="round"><circle cx="12" cy="12" r="10"/><path d="M9.09 9a3 3 0 0 1 5.83 1c0 2-3 3-3 3"/><line x1="12" y1="17" x2="12.01" y2="17"/></svg>
              <span>이런 것도 궁금하지 않으세요?</span>
            </div>
            <div className="related-inline-list">
              {message.relatedQuestions.slice(0, 3).map((q, i) => (
                <button
                  key={i}
                  type="button"
                  className="related-inline-item"
                  onClick={() => onAskRelated?.(q)}
                >
                  <span className="related-inline-arrow">→</span>
                  <span className="related-inline-text">{q}</span>
                </button>
              ))}
            </div>
          </div>
        )}

        {!isUser && !message.loading && message.content && !message.error && (
          <div className="bubble-actions">
            <button
              type="button"
              className="bubble-action-btn"
              onClick={handleCopy}
              title="답변 복사"
            >
              {copied ? (
                <>
                  <svg width="14" height="14" viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="2.4" strokeLinecap="round" strokeLinejoin="round"><path d="M5 12l5 5 9-11"/></svg>
                  <span>복사됨</span>
                </>
              ) : (
                <>
                  <svg width="14" height="14" viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="2" strokeLinecap="round" strokeLinejoin="round"><rect x="9" y="9" width="13" height="13" rx="2"/><path d="M5 15V5a2 2 0 0 1 2-2h10"/></svg>
                  <span>복사</span>
                </>
              )}
            </button>
            {canRegenerate && (
              <button
                type="button"
                className="bubble-action-btn"
                onClick={onRegenerate}
                disabled={isLoading}
                title="답변 재생성"
              >
                <svg width="14" height="14" viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="2" strokeLinecap="round" strokeLinejoin="round"><path d="M3 12a9 9 0 0 1 15.5-6.3L21 8"/><path d="M21 3v5h-5"/><path d="M21 12a9 9 0 0 1-15.5 6.3L3 16"/><path d="M3 21v-5h5"/></svg>
                <span>재생성</span>
              </button>
            )}
          </div>
        )}
      </div>
      {isUser && <div className="bubble-avatar bubble-avatar--user">U</div>}
    </div>
  );
}
