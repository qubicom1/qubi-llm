import { useState } from 'react';

function formatRelative(ts) {
  if (!ts) return '';
  const diff = Date.now() / 1000 - ts;
  if (diff < 60) return '방금 전';
  if (diff < 3600) return `${Math.floor(diff / 60)}분 전`;
  if (diff < 86400) return `${Math.floor(diff / 3600)}시간 전`;
  if (diff < 86400 * 7) return `${Math.floor(diff / 86400)}일 전`;
  return new Date(ts * 1000).toLocaleDateString();
}

export default function ConversationSidebar({
  conversations,
  loading,
  currentId,
  onSelect,
  onDelete,
  onRename,
}) {
  const [renamingId, setRenamingId] = useState(null);
  const [renameValue, setRenameValue] = useState('');

  const handleRenameStart = (conv) => {
    setRenamingId(conv.conversation_id);
    setRenameValue(conv.title);
  };

  const handleRenameCommit = (id) => {
    const next = renameValue.trim();
    if (next) onRename?.(id, next);
    setRenamingId(null);
  };

  return (
    <nav className="conv-list" aria-label="이전 대화">
      <div className="conv-list-title">최근 대화</div>
      {loading && <div className="conv-empty">불러오는 중...</div>}
      {!loading && conversations.length === 0 && (
        <div className="conv-empty">대화 기록이 비어있습니다</div>
      )}
      {conversations.map((c) => {
        const isCurrent = c.conversation_id === currentId;
        const isRenaming = renamingId === c.conversation_id;
        return (
          <div
            key={c.conversation_id}
            className={`conv-item ${isCurrent ? 'conv-item--active' : ''}`}
            onClick={() => !isRenaming && onSelect?.(c)}
          >
            {isRenaming ? (
              <input
                className="conv-rename-input"
                autoFocus
                value={renameValue}
                onChange={(e) => setRenameValue(e.target.value)}
                onClick={(e) => e.stopPropagation()}
                onKeyDown={(e) => {
                  if (e.key === 'Enter') handleRenameCommit(c.conversation_id);
                  if (e.key === 'Escape') setRenamingId(null);
                }}
                onBlur={() => handleRenameCommit(c.conversation_id)}
              />
            ) : (
              <div className="conv-item-body">
                <div className="conv-item-title" title={c.title}>{c.title}</div>
                <div className="conv-item-meta">
                  <span>{formatRelative(c.updated_at)}</span>
                  {c.message_count ? <span>· {c.message_count}개 메시지</span> : null}
                </div>
              </div>
            )}
            {!isRenaming && (
              <div className="conv-item-actions" onClick={(e) => e.stopPropagation()}>
                <button
                  type="button"
                  className="conv-icon-btn"
                  title="제목 변경"
                  onClick={() => handleRenameStart(c)}
                >
                  <svg width="14" height="14" viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="2" strokeLinecap="round" strokeLinejoin="round"><path d="M12 20h9"/><path d="M16.5 3.5a2.121 2.121 0 0 1 3 3L7 19l-4 1 1-4 12.5-12.5z"/></svg>
                </button>
                <button
                  type="button"
                  className="conv-icon-btn conv-icon-btn--danger"
                  title="대화 삭제"
                  onClick={() => {
                    if (confirm(`"${c.title}" 대화를 삭제할까요?`)) onDelete?.(c.conversation_id);
                  }}
                >
                  <svg width="14" height="14" viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="2" strokeLinecap="round" strokeLinejoin="round"><path d="M3 6h18"/><path d="M8 6V4a2 2 0 0 1 2-2h4a2 2 0 0 1 2 2v2"/><path d="M19 6l-1 14a2 2 0 0 1-2 2H8a2 2 0 0 1-2-2L5 6"/></svg>
                </button>
              </div>
            )}
          </div>
        );
      })}
    </nav>
  );
}
