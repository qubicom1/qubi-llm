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

function ConversationItem({ conv, active, onSelect, onDelete, onRename }) {
  const [renaming, setRenaming] = useState(false);
  const [val, setVal] = useState(conv.title);

  const startRename = () => { setVal(conv.title); setRenaming(true); };
  const commit = () => {
    const next = val.trim();
    if (next && next !== conv.title) onRename?.(conv.conversation_id, next);
    setRenaming(false);
  };

  return (
    <div
      className={`conv-item ${active ? 'conv-item--active' : ''}`}
      onClick={() => !renaming && onSelect?.(conv)}
    >
      {renaming ? (
        <input
          className="conv-rename-input"
          autoFocus
          value={val}
          onChange={(e) => setVal(e.target.value)}
          onClick={(e) => e.stopPropagation()}
          onBlur={commit}
          onKeyDown={(e) => {
            if (e.key === 'Enter') commit();
            if (e.key === 'Escape') setRenaming(false);
          }}
        />
      ) : (
        <div className="conv-item-body">
          <div className="conv-item-title" title={conv.title}>{conv.title}</div>
          <div className="conv-item-meta">
            <span>{formatRelative(conv.updated_at)}</span>
            {conv.message_count ? <span>· {conv.message_count}</span> : null}
          </div>
        </div>
      )}
      {!renaming && (
        <div className="conv-item-actions" onClick={(e) => e.stopPropagation()}>
          <button
            type="button" className="conv-icon-btn" title="이름 변경"
            onClick={startRename}
          >
            <svg width="13" height="13" viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="2" strokeLinecap="round" strokeLinejoin="round"><path d="M12 20h9"/><path d="M16.5 3.5a2.121 2.121 0 0 1 3 3L7 19l-4 1 1-4 12.5-12.5z"/></svg>
          </button>
          <button
            type="button" className="conv-icon-btn conv-icon-btn--danger" title="삭제"
            onClick={() => {
              if (confirm(`"${conv.title}" 대화를 삭제할까요?`)) onDelete?.(conv.conversation_id);
            }}
          >
            <svg width="13" height="13" viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="2" strokeLinecap="round" strokeLinejoin="round"><path d="M3 6h18"/><path d="M8 6V4a2 2 0 0 1 2-2h4a2 2 0 0 1 2 2v2"/><path d="M19 6l-1 14a2 2 0 0 1-2 2H8a2 2 0 0 1-2-2L5 6"/></svg>
          </button>
        </div>
      )}
    </div>
  );
}

function ProjectFolder({
  project, expanded, onToggle, onEdit, onNewChat, isCurrent,
  conversations, conversationsLoading, currentConversationId,
  onSelectConv, onDeleteConv, onRenameConv,
}) {
  return (
    <div className={`proj-folder ${isCurrent ? 'proj-folder--current' : ''}`}>
      <div
        className="proj-folder-head"
        onClick={onToggle}
        title={project.description || project.name}
      >
        <span className="proj-chevron" data-open={expanded}>
          <svg width="10" height="10" viewBox="0 0 10 10"><path d="M3 1l4 4-4 4" stroke="currentColor" strokeWidth="1.6" fill="none" strokeLinecap="round" strokeLinejoin="round"/></svg>
        </span>
        <span className="proj-folder-icon" style={{ background: project.color }}>{project.icon}</span>
        <span className="proj-folder-name" title={project.name}>{project.name}</span>
        {project.conversation_count > 0 && (
          <span className="proj-folder-count">{project.conversation_count}</span>
        )}
        <div className="proj-folder-actions" onClick={(e) => e.stopPropagation()}>
          <button
            type="button" className="conv-icon-btn" title="이 프로젝트에서 새 대화"
            onClick={() => onNewChat?.(project)}
          >
            <svg width="13" height="13" viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="2.4" strokeLinecap="round"><line x1="12" y1="5" x2="12" y2="19"/><line x1="5" y1="12" x2="19" y2="12"/></svg>
          </button>
          <button
            type="button" className="conv-icon-btn" title="프로젝트 편집"
            onClick={() => onEdit?.(project)}
          >
            <svg width="13" height="13" viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="2" strokeLinecap="round" strokeLinejoin="round"><circle cx="12" cy="12" r="3"/><path d="M19.4 15a1.65 1.65 0 0 0 .33 1.82l.06.06a2 2 0 0 1 0 2.83 2 2 0 0 1-2.83 0l-.06-.06a1.65 1.65 0 0 0-1.82-.33 1.65 1.65 0 0 0-1 1.51V21a2 2 0 0 1-4 0v-.09A1.65 1.65 0 0 0 9 19.4a1.65 1.65 0 0 0-1.82.33l-.06.06a2 2 0 0 1-2.83 0 2 2 0 0 1 0-2.83l.06-.06a1.65 1.65 0 0 0 .33-1.82 1.65 1.65 0 0 0-1.51-1H3a2 2 0 0 1 0-4h.09A1.65 1.65 0 0 0 4.6 9a1.65 1.65 0 0 0-.33-1.82l-.06-.06a2 2 0 0 1 0-2.83 2 2 0 0 1 2.83 0l.06.06a1.65 1.65 0 0 0 1.82.33H9a1.65 1.65 0 0 0 1-1.51V3a2 2 0 0 1 4 0v.09a1.65 1.65 0 0 0 1 1.51 1.65 1.65 0 0 0 1.82-.33l.06-.06a2 2 0 0 1 2.83 0 2 2 0 0 1 0 2.83l-.06.06a1.65 1.65 0 0 0-.33 1.82V9a1.65 1.65 0 0 0 1.51 1H21a2 2 0 0 1 0 4h-.09a1.65 1.65 0 0 0-1.51 1z"/></svg>
          </button>
        </div>
      </div>
      {expanded && (
        <div className="proj-folder-body">
          {conversationsLoading ? (
            <div className="conv-empty">불러오는 중...</div>
          ) : conversations.length === 0 ? (
            <div className="conv-empty">아직 대화 없음</div>
          ) : conversations.map((c) => (
            <ConversationItem
              key={c.conversation_id}
              conv={c}
              active={c.conversation_id === currentConversationId}
              onSelect={onSelectConv}
              onDelete={onDeleteConv}
              onRename={onRenameConv}
            />
          ))}
        </div>
      )}
    </div>
  );
}

export default function ProjectsSidebar({
  projects,
  projectsLoading,
  expandedProjectIds,
  onToggleProject,
  projectConversations, // { [projectId]: { items, loading } }
  unfiledConversations,
  unfiledLoading,
  currentConversationId,
  currentProjectId,
  onSelectConv,
  onDeleteConv,
  onRenameConv,
  onCreateProject,
  onEditProject,
  onNewChatInProject,
}) {
  return (
    <div className="proj-list">
      <div className="proj-list-header">
        <span className="proj-list-title">프로젝트</span>
        <button
          type="button"
          className="proj-add-btn"
          onClick={onCreateProject}
          title="새 프로젝트"
        >
          <svg width="13" height="13" viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="2.4" strokeLinecap="round"><line x1="12" y1="5" x2="12" y2="19"/><line x1="5" y1="12" x2="19" y2="12"/></svg>
        </button>
      </div>
      {projectsLoading && projects.length === 0 ? (
        <div className="conv-empty">불러오는 중...</div>
      ) : projects.length === 0 ? (
        <div className="conv-empty proj-empty-hint">
          프로젝트로 대화를 분류해보세요.
          <button type="button" className="proj-empty-create" onClick={onCreateProject}>
            + 첫 프로젝트 만들기
          </button>
        </div>
      ) : projects.map((p) => {
        const expanded = expandedProjectIds.has(p.project_id);
        const data = projectConversations[p.project_id] || { items: [], loading: false };
        const isCurrent = currentProjectId === p.project_id;
        return (
          <ProjectFolder
            key={p.project_id}
            project={p}
            expanded={expanded}
            isCurrent={isCurrent}
            conversations={data.items}
            conversationsLoading={data.loading}
            currentConversationId={currentConversationId}
            onToggle={() => onToggleProject?.(p.project_id)}
            onEdit={onEditProject}
            onNewChat={onNewChatInProject}
            onSelectConv={onSelectConv}
            onDeleteConv={onDeleteConv}
            onRenameConv={onRenameConv}
          />
        );
      })}

      <div className="proj-list-divider" />

      <div className="proj-list-header">
        <span className="proj-list-title">기타 (프로젝트 없음)</span>
      </div>
      {unfiledLoading && unfiledConversations.length === 0 ? (
        <div className="conv-empty">불러오는 중...</div>
      ) : unfiledConversations.length === 0 ? (
        <div className="conv-empty">대화 기록이 비어있습니다</div>
      ) : unfiledConversations.map((c) => (
        <ConversationItem
          key={c.conversation_id}
          conv={c}
          active={c.conversation_id === currentConversationId}
          onSelect={onSelectConv}
          onDelete={onDeleteConv}
          onRename={onRenameConv}
        />
      ))}
    </div>
  );
}
