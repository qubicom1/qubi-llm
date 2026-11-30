import { useEffect, useRef, useState } from 'react';
import MessageBubble from './MessageBubble';
import SourcesPanel from './SourcesPanel';
import ValidationPanel from './ValidationPanel';
import AdminDashboard from './AdminDashboard';
import ProjectsSidebar from './ProjectsSidebar';
import ProjectDialog from './ProjectDialog';
import { uploadImage } from '../utils/api';

const EXAMPLE_PROMPTS = [
  '5G NR에서 SSB의 구조와 빔 스위핑 과정을 설명해주세요',
  'O-RAN Near-RT RIC과 Non-RT RIC의 차이점은?',
  'Network Slicing에서 S-NSSAI 구성과 슬라이스 선택 과정',
  '5G NR RACH 4-step 절차를 설명해주세요',
];

export default function ChatPage({
  messages,
  isLoading,
  onSend,
  onStop,
  onAskDetailed,
  onClear,
  onLogout,
  user,
  token,
  onRegenerate,
  currentConversationId,
  currentProjectId,
  // Projects
  projects,
  projectsLoading,
  expandedProjectIds,
  onToggleProject,
  projectConversations,
  onCreateProject,
  onUpdateProject,
  onDeleteProject,
  onNewChatInProject,
  // Unfiled conversations
  unfiledConversations,
  unfiledLoading,
  // Conversation actions
  onSelectConversation,
  onDeleteConversation,
  onRenameConversation,
}) {
  const [input, setInput] = useState('');
  const [sidebarOpen, setSidebarOpen] = useState(false);
  const [adminOpen, setAdminOpen] = useState(false);
  const [editingProject, setEditingProject] = useState(null); // null|undefined=closed, {} for new, project obj for edit
  const [pendingImage, setPendingImage] = useState(null); // { id, preview, filename, description }
  const [imageError, setImageError] = useState(null);
  const [isUploading, setIsUploading] = useState(false);
  const [isDragging, setIsDragging] = useState(false);
  const messagesEndRef = useRef(null);
  const textareaRef = useRef(null);
  const fileInputRef = useRef(null);
  const dropZoneRef = useRef(null);

  useEffect(() => {
    messagesEndRef.current?.scrollIntoView({ behavior: 'smooth' });
  }, [messages]);

  // Auto-resize textarea
  useEffect(() => {
    const el = textareaRef.current;
    if (el) {
      el.style.height = 'auto';
      el.style.height = Math.min(el.scrollHeight, 240) + 'px';
    }
  }, [input]);

  const handleUploadFile = async (file) => {
    if (!file) return;
    if (!file.type.startsWith('image/')) {
      setImageError('이미지 파일만 업로드 가능합니다.');
      return;
    }
    setImageError(null);
    setIsUploading(true);
    try {
      const data = await uploadImage(token, file);
      const previewUrl = URL.createObjectURL(file);
      setPendingImage({
        id: data.image_id,
        preview: previewUrl,
        filename: data.filename,
        description: data.description,
        width: data.width,
        height: data.height,
      });
    } catch (e) {
      setImageError(e.message || '업로드 실패');
    } finally {
      setIsUploading(false);
    }
  };

  const handleSubmit = (e) => {
    e.preventDefault();
    if (isLoading) {
      onStop?.();
      return;
    }
    if (!input.trim() && !pendingImage) return;

    const text = input.trim() || (pendingImage ? '첨부한 이미지를 분석하고 설명해주세요.' : '');
    onSend(text, {
      imageId: pendingImage?.id || null,
      imagePreview: pendingImage?.preview || null,
    });
    setInput('');
    setPendingImage(null);
  };

  const handleKeyDown = (e) => {
    if (e.key === 'Enter' && !e.shiftKey && !e.isComposing) {
      e.preventDefault();
      if (isLoading) return;
      handleSubmit(e);
    }
  };

  // 드래그앤드롭 — 입력 영역 전체에 적용
  useEffect(() => {
    const node = dropZoneRef.current;
    if (!node) return;
    const onEnter = (e) => { e.preventDefault(); setIsDragging(true); };
    const onOver = (e) => { e.preventDefault(); setIsDragging(true); };
    const onLeave = (e) => {
      if (e.currentTarget === e.target) setIsDragging(false);
    };
    const onDrop = (e) => {
      e.preventDefault();
      setIsDragging(false);
      const f = e.dataTransfer?.files?.[0];
      if (f) handleUploadFile(f);
    };
    node.addEventListener('dragenter', onEnter);
    node.addEventListener('dragover', onOver);
    node.addEventListener('dragleave', onLeave);
    node.addEventListener('drop', onDrop);
    return () => {
      node.removeEventListener('dragenter', onEnter);
      node.removeEventListener('dragover', onOver);
      node.removeEventListener('dragleave', onLeave);
      node.removeEventListener('drop', onDrop);
    };
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [token]);

  const handleAskRelated = (q) => {
    if (!q) return;
    onSend(q);
  };

  const isEmpty = messages.length === 0;
  const lastAssistantIndex = (() => {
    for (let i = messages.length - 1; i >= 0; i--) {
      if (messages[i].role === 'assistant') return i;
    }
    return -1;
  })();

  return (
    <>
      <style>{responsiveCSS}</style>
      <div className="chat-layout">
        {sidebarOpen && (
          <div className="sidebar-overlay" onClick={() => setSidebarOpen(false)} />
        )}

        <aside className={`sidebar ${sidebarOpen ? 'sidebar--open' : ''}`}>
          <div className="sidebar-header">
            <div className="logo-row">
              <div className="logo-icon">Q</div>
              <span className="logo-text">Qubi-LLM</span>
            </div>
            <button
              className="new-chat-btn"
              onClick={() => { onClear(); setSidebarOpen(false); }}
            >
              <svg width="14" height="14" viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="2" strokeLinecap="round" strokeLinejoin="round"><line x1="12" y1="5" x2="12" y2="19"/><line x1="5" y1="12" x2="19" y2="12"/></svg>
              <span>새 대화</span>
            </button>
            <button
              className="admin-btn"
              onClick={() => { setAdminOpen(true); setSidebarOpen(false); }}
            >
              📊 품질 대시보드
            </button>
          </div>
          <ProjectsSidebar
            projects={projects}
            projectsLoading={projectsLoading}
            expandedProjectIds={expandedProjectIds}
            onToggleProject={onToggleProject}
            projectConversations={projectConversations}
            unfiledConversations={unfiledConversations}
            unfiledLoading={unfiledLoading}
            currentConversationId={currentConversationId}
            currentProjectId={currentProjectId}
            onSelectConv={(c) => { onSelectConversation?.(c); setSidebarOpen(false); }}
            onDeleteConv={onDeleteConversation}
            onRenameConv={onRenameConversation}
            onCreateProject={() => setEditingProject({})}
            onEditProject={(p) => setEditingProject(p)}
            onNewChatInProject={(p) => { onNewChatInProject?.(p); setSidebarOpen(false); }}
          />
          <div className="sidebar-footer">
            <div className="user-info">
              <div className="user-avatar">{user?.username?.[0]?.toUpperCase() || 'U'}</div>
              <span className="user-name">{user?.username || 'User'}</span>
            </div>
            <button className="logout-btn" onClick={onLogout}>Logout</button>
          </div>
        </aside>

        {adminOpen && (
          <AdminDashboard token={token} onClose={() => setAdminOpen(false)} />
        )}

        {editingProject !== null && (
          <ProjectDialog
            initial={editingProject?.project_id ? editingProject : null}
            onClose={() => setEditingProject(null)}
            onSubmit={async (payload) => {
              if (editingProject?.project_id) {
                await onUpdateProject?.(editingProject.project_id, payload);
              } else {
                await onCreateProject?.(payload);
              }
            }}
            onDelete={onDeleteProject}
          />
        )}

        <main className="chat-main">
          <header className="topbar">
            <button className="menu-btn" onClick={() => setSidebarOpen(true)}>
              <svg width="20" height="20" viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="2"><path d="M3 12h18M3 6h18M3 18h18" /></svg>
            </button>
            <span className="topbar-title">Qubi-LLM</span>
            <div style={{ width: 36 }} />
          </header>

          {currentProjectId && (() => {
            const cur = projects.find((p) => p.project_id === currentProjectId);
            if (!cur) return null;
            return (
              <div className="proj-context-bar">
                <span className="proj-context-icon" style={{ background: cur.color }}>{cur.icon}</span>
                <span className="proj-context-name">{cur.name}</span>
                {cur.spec_filter && (
                  <span className="proj-context-meta" title={cur.spec_filter}>
                    📚 {cur.spec_filter.length > 40 ? cur.spec_filter.slice(0, 40) + '…' : cur.spec_filter}
                  </span>
                )}
                <button
                  type="button"
                  className="proj-context-edit"
                  onClick={() => setEditingProject(cur)}
                  title="프로젝트 설정"
                >설정</button>
              </div>
            );
          })()}
          <div className="messages-area">
            {isEmpty ? (
              <div className="welcome">
                <div className="welcome-logo">Q</div>
                <h2 className="welcome-title">Qubi-LLM</h2>
                <p className="welcome-sub">Telecom AI Assistant</p>
                <p className="welcome-desc">
                  3GPP, O-RAN, IETF, ITU-R 규격 기반 RAG로 정확한 답변을 제공합니다.
                </p>
                <div className="examples-grid">
                  {EXAMPLE_PROMPTS.map((text, i) => (
                    <button key={i} className="example-btn" onClick={() => onSend(text)}>
                      {text}
                    </button>
                  ))}
                </div>
              </div>
            ) : (
              <div className="messages-list">
                {messages.map((msg, idx) => (
                  <div key={msg.id}>
                    <MessageBubble
                      message={msg}
                      onRegenerate={onRegenerate}
                      canRegenerate={msg.role === 'assistant' && idx === lastAssistantIndex && !msg.loading}
                      isLoading={isLoading}
                      onAskRelated={handleAskRelated}
                    />
                    {msg.role === 'assistant' && !msg.loading && !msg.error && !msg.stopped
                      && !msg.detailed && msg.query && (msg.content?.trim().length > 0) && (
                      <div className="detailed-row">
                        <button
                          className="detailed-btn"
                          onClick={() => onAskDetailed?.(msg.query)}
                          disabled={isLoading}
                          title="같은 질문을 상세 모드로 다시 질의"
                        >
                          <svg width="12" height="12" viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="2"><circle cx="12" cy="12" r="10" /><line x1="12" y1="8" x2="12" y2="12" /><line x1="12" y1="16" x2="12.01" y2="16" /></svg>
                          <span>상세 답변 보기</span>
                        </button>
                      </div>
                    )}
                    {msg.role === 'assistant' && msg.sources?.length > 0 && (
                      <SourcesPanel sources={msg.sources} />
                    )}
                    {msg.role === 'assistant' && msg.validation && !msg.loading && (
                      <ValidationPanel
                        validation={msg.validation}
                        token={token}
                        query={msg.query || ''}
                        answer={msg.content || ''}
                        sessionId={msg.session_id}
                        messageId={String(msg.id)}
                        sources={msg.sources || []}
                      />
                    )}
                  </div>
                ))}
                <div ref={messagesEndRef} />
              </div>
            )}
          </div>

          <div className="input-area" ref={dropZoneRef}>
            {isDragging && (
              <div className="drop-overlay">
                <div className="drop-overlay-inner">
                  <svg width="40" height="40" viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="2" strokeLinecap="round" strokeLinejoin="round"><path d="M21 15v4a2 2 0 0 1-2 2H5a2 2 0 0 1-2-2v-4"/><polyline points="17 8 12 3 7 8"/><line x1="12" y1="3" x2="12" y2="15"/></svg>
                  <span>여기에 이미지를 드롭하세요</span>
                </div>
              </div>
            )}
            <form onSubmit={handleSubmit} className="input-form">
              {pendingImage && (
                <div className="attachment-row">
                  <div className="attachment-thumb">
                    <img src={pendingImage.preview} alt="첨부 미리보기" />
                  </div>
                  <div className="attachment-meta">
                    <div className="attachment-name">{pendingImage.filename}</div>
                    <div className="attachment-desc" title={pendingImage.description}>
                      {pendingImage.width}×{pendingImage.height}px · {pendingImage.description?.split('|')[0] || ''}
                    </div>
                  </div>
                  <button
                    type="button"
                    className="attachment-remove"
                    onClick={() => {
                      if (pendingImage.preview) URL.revokeObjectURL(pendingImage.preview);
                      setPendingImage(null);
                    }}
                    title="첨부 제거"
                  >×</button>
                </div>
              )}
              {imageError && (
                <div className="image-error">{imageError}</div>
              )}
              <div className="input-wrapper">
                <button
                  type="button"
                  className="attach-btn"
                  onClick={() => fileInputRef.current?.click()}
                  disabled={isUploading || isLoading}
                  title="이미지 첨부"
                >
                  {isUploading ? (
                    <span className="upload-spinner" />
                  ) : (
                    <svg width="18" height="18" viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="2" strokeLinecap="round" strokeLinejoin="round"><path d="M21.44 11.05l-9.19 9.19a6 6 0 1 1-8.49-8.49l9.19-9.19a4 4 0 0 1 5.66 5.66l-9.2 9.19a2 2 0 0 1-2.83-2.83l8.49-8.48"/></svg>
                  )}
                </button>
                <input
                  ref={fileInputRef}
                  type="file"
                  accept="image/*"
                  style={{ display: 'none' }}
                  onChange={(e) => {
                    const f = e.target.files?.[0];
                    if (f) handleUploadFile(f);
                    e.target.value = '';
                  }}
                />
                <textarea
                  ref={textareaRef}
                  className="chat-textarea"
                  value={input}
                  onChange={(e) => setInput(e.target.value)}
                  onKeyDown={handleKeyDown}
                  placeholder="통신 기술에 대해 질문하세요... (Shift+Enter: 줄바꿈)"
                  rows={1}
                  disabled={isLoading}
                />
                {isLoading ? (
                  <button
                    type="button"
                    className="send-btn stop-btn"
                    onClick={onStop}
                    aria-label="중지"
                    title="생성 중단"
                  >
                    <svg width="18" height="18" viewBox="0 0 24 24" fill="currentColor" stroke="currentColor" strokeWidth="2" strokeLinejoin="round"><rect x="6" y="6" width="12" height="12" rx="2" /></svg>
                  </button>
                ) : (
                  <button
                    type="submit"
                    className="send-btn"
                    disabled={!input.trim() && !pendingImage}
                    aria-label="전송"
                  >
                    <svg width="18" height="18" viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="2" strokeLinecap="round" strokeLinejoin="round"><path d="M22 2L11 13M22 2l-7 20-4-9-9-4z" /></svg>
                  </button>
                )}
              </div>
            </form>
            <p className="disclaimer">
              Qubi-LLM은 3GPP/O-RAN/IETF/ITU-R 규격 기반으로 답변합니다. 중요한 결정은 원문을 확인하세요.
            </p>
          </div>
        </main>
      </div>
    </>
  );
}

const responsiveCSS = `
  .chat-layout {
    display: flex;
    height: 100%;
    overflow: hidden;
  }
  .sidebar-overlay {
    position: fixed;
    inset: 0;
    background: rgba(0,0,0,0.5);
    z-index: 40;
  }
  .sidebar {
    width: 280px;
    min-width: 280px;
    background: var(--bg-secondary);
    border-right: 1px solid var(--border);
    display: flex;
    flex-direction: column;
    z-index: 50;
    overflow: hidden;
  }
  .sidebar-header {
    padding: 16px;
    border-bottom: 1px solid var(--border);
  }
  .logo-row {
    display: flex;
    align-items: center;
    gap: 10px;
    margin-bottom: 16px;
  }
  .logo-icon {
    width: 32px; height: 32px;
    background: linear-gradient(135deg, #6366f1, #06b6d4);
    border-radius: 8px;
    display: flex; align-items: center; justify-content: center;
    font-size: 16px; font-weight: 700; color: #fff;
  }
  .logo-text {
    font-size: 16px; font-weight: 600;
    background: linear-gradient(135deg, #6366f1, #06b6d4);
    -webkit-background-clip: text;
    -webkit-text-fill-color: transparent;
  }
  .new-chat-btn {
    width: 100%;
    padding: 10px 12px;
    background: var(--bg-tertiary);
    border: 1px solid var(--border);
    border-radius: var(--radius-sm);
    color: var(--text-primary);
    font-size: 13px;
    font-weight: 500;
    cursor: pointer;
    transition: background 0.2s;
    display: flex; align-items: center; justify-content: center; gap: 6px;
  }
  .new-chat-btn:hover { background: var(--bg-hover); border-color: var(--accent); }
  .admin-btn {
    width: 100%; margin-top: 8px; padding: 9px 12px;
    background: transparent; color: var(--text-secondary);
    border: 1px dashed var(--border); border-radius: var(--radius-sm);
    font-size: 12px; cursor: pointer; text-align: left;
  }
  .admin-btn:hover { background: var(--bg-tertiary); color: var(--accent); border-style: solid; }

  /* Project list */
  .proj-list {
    flex: 1;
    overflow-y: auto;
    padding: 6px 8px 16px;
    display: flex; flex-direction: column;
  }
  .proj-list-header {
    display: flex; align-items: center; justify-content: space-between;
    padding: 10px 8px 4px;
  }
  .proj-list-title {
    font-size: 11px;
    font-weight: 600;
    text-transform: uppercase;
    letter-spacing: 0.5px;
    color: var(--text-muted);
  }
  .proj-add-btn {
    width: 22px; height: 22px;
    background: transparent;
    border: 1px solid var(--border);
    border-radius: 6px;
    color: var(--text-muted);
    cursor: pointer;
    display: flex; align-items: center; justify-content: center;
  }
  .proj-add-btn:hover { color: var(--accent); border-color: var(--accent); background: var(--accent-dim); }
  .proj-list-divider {
    height: 1px; margin: 12px 4px;
    background: var(--border);
  }
  .proj-empty-hint {
    padding: 12px 8px !important;
    text-align: center;
  }
  .proj-empty-create {
    display: block; margin: 8px auto 0;
    padding: 6px 12px;
    background: transparent;
    color: var(--accent);
    border: 1px dashed var(--accent);
    border-radius: 6px;
    cursor: pointer; font-size: 12px;
  }
  .proj-empty-create:hover { background: var(--accent-dim); }

  .proj-folder { margin-bottom: 2px; }
  .proj-folder-head {
    display: flex; align-items: center; gap: 6px;
    padding: 7px 8px;
    border-radius: 6px;
    cursor: pointer;
    user-select: none;
  }
  .proj-folder-head:hover { background: var(--bg-tertiary); }
  .proj-folder-head:hover .proj-folder-actions { opacity: 1; }
  .proj-folder--current > .proj-folder-head { background: var(--accent-dim); }
  .proj-chevron {
    color: var(--text-muted);
    display: inline-flex;
    transition: transform 0.15s;
    width: 12px;
  }
  .proj-chevron[data-open="true"] { transform: rotate(90deg); }
  .proj-folder-icon {
    width: 22px; height: 22px;
    border-radius: 6px;
    display: flex; align-items: center; justify-content: center;
    font-size: 13px; color: #fff;
    flex-shrink: 0;
  }
  .proj-folder-name {
    flex: 1; min-width: 0;
    font-size: 13px; font-weight: 500;
    color: var(--text-primary);
    white-space: nowrap; overflow: hidden; text-overflow: ellipsis;
  }
  .proj-folder-count {
    font-size: 10px;
    color: var(--text-muted);
    padding: 1px 6px;
    border-radius: 999px;
    background: var(--bg-tertiary);
  }
  .proj-folder-actions {
    display: flex; gap: 2px;
    opacity: 0;
    transition: opacity 0.15s;
  }
  .proj-folder-body {
    padding: 2px 0 6px 22px;
  }
  .proj-folder-body .conv-empty {
    padding: 6px 10px;
    font-size: 11px;
  }

  /* Project context bar (top of chat) */
  .proj-context-bar {
    display: flex; align-items: center; gap: 10px;
    padding: 8px 16px;
    background: var(--bg-secondary);
    border-bottom: 1px solid var(--border);
    flex-shrink: 0;
  }
  .proj-context-icon {
    width: 22px; height: 22px;
    border-radius: 6px;
    display: flex; align-items: center; justify-content: center;
    font-size: 12px; color: #fff;
  }
  .proj-context-name { font-size: 13px; font-weight: 600; color: var(--text-primary); }
  .proj-context-meta {
    font-size: 11px; color: var(--text-muted);
    padding: 2px 8px;
    background: var(--bg-tertiary);
    border-radius: 999px;
    max-width: 360px;
    white-space: nowrap; overflow: hidden; text-overflow: ellipsis;
  }
  .proj-context-edit {
    margin-left: auto;
    padding: 3px 10px;
    background: transparent;
    border: 1px solid var(--border);
    border-radius: 999px;
    color: var(--text-secondary);
    font-size: 11px; cursor: pointer;
  }
  .proj-context-edit:hover { color: var(--accent); border-color: var(--accent); }

  /* Conversation list (legacy class names — used by ProjectsSidebar too) */
  .conv-list {
    flex: 1;
    overflow-y: auto;
    padding: 8px 8px 16px;
  }
  .conv-list-title {
    padding: 10px 8px 6px;
    font-size: 11px;
    font-weight: 600;
    text-transform: uppercase;
    letter-spacing: 0.5px;
    color: var(--text-muted);
  }
  .conv-empty {
    padding: 12px;
    color: var(--text-muted);
    font-size: 12px;
    text-align: center;
  }
  .conv-item {
    position: relative;
    display: flex;
    align-items: center;
    padding: 8px 10px;
    margin-bottom: 2px;
    border-radius: var(--radius-sm);
    cursor: pointer;
    transition: background 0.15s;
    border: 1px solid transparent;
  }
  .conv-item:hover { background: var(--bg-tertiary); }
  .conv-item:hover .conv-item-actions { opacity: 1; }
  .conv-item--active {
    background: var(--accent-dim);
    border-color: var(--accent);
  }
  .conv-item-body {
    flex: 1;
    min-width: 0;
  }
  .conv-item-title {
    font-size: 13px;
    color: var(--text-primary);
    white-space: nowrap;
    overflow: hidden;
    text-overflow: ellipsis;
    line-height: 1.4;
  }
  .conv-item-meta {
    margin-top: 3px;
    font-size: 11px;
    color: var(--text-muted);
    display: flex;
    gap: 6px;
  }
  .conv-item-actions {
    display: flex;
    gap: 2px;
    opacity: 0;
    transition: opacity 0.15s;
  }
  .conv-icon-btn {
    background: transparent;
    border: none;
    color: var(--text-muted);
    width: 26px; height: 26px;
    border-radius: 6px;
    cursor: pointer;
    display: flex; align-items: center; justify-content: center;
  }
  .conv-icon-btn:hover { color: var(--text-primary); background: var(--bg-hover); }
  .conv-icon-btn--danger:hover { color: var(--red); }
  .conv-rename-input {
    flex: 1;
    padding: 6px 8px;
    background: var(--bg-primary);
    border: 1px solid var(--accent);
    border-radius: var(--radius-sm);
    color: var(--text-primary);
    font-size: 13px;
    outline: none;
  }

  .sidebar-footer {
    padding: 14px 16px;
    border-top: 1px solid var(--border);
    display: flex;
    align-items: center;
    justify-content: space-between;
  }
  .user-info { display: flex; align-items: center; gap: 8px; }
  .user-avatar {
    width: 28px; height: 28px;
    background: var(--accent-dim);
    color: var(--accent);
    border-radius: 50%;
    display: flex; align-items: center; justify-content: center;
    font-size: 12px; font-weight: 600;
  }
  .user-name { font-size: 13px; color: var(--text-secondary); }
  .logout-btn {
    padding: 4px 10px;
    background: transparent;
    border: 1px solid var(--border);
    border-radius: var(--radius-sm);
    color: var(--text-muted);
    font-size: 12px;
    cursor: pointer;
  }
  .logout-btn:hover { color: var(--red); border-color: var(--red); }

  /* Main */
  .chat-main {
    flex: 1;
    display: flex;
    flex-direction: column;
    overflow: hidden;
    min-width: 0;
    position: relative;
  }
  .topbar {
    display: none;
    align-items: center;
    justify-content: space-between;
    padding: 12px 16px;
    border-bottom: 1px solid var(--border);
    background: var(--bg-secondary);
  }
  .menu-btn {
    background: transparent;
    border: none;
    color: var(--text-secondary);
    cursor: pointer;
    padding: 4px;
  }
  .topbar-title {
    font-size: 15px; font-weight: 600;
    color: var(--text-primary);
  }

  /* Messages */
  .messages-area {
    flex: 1;
    overflow-y: auto;
    padding: 0 16px;
  }
  .welcome {
    display: flex;
    flex-direction: column;
    align-items: center;
    justify-content: center;
    height: 100%;
    max-width: 640px;
    margin: 0 auto;
    text-align: center;
    padding: 20px;
  }
  .welcome-logo {
    width: 72px; height: 72px;
    background: linear-gradient(135deg, #6366f1, #06b6d4);
    border-radius: 20px;
    display: flex; align-items: center; justify-content: center;
    font-size: 36px; font-weight: 700; color: #fff;
    margin-bottom: 16px;
  }
  .welcome-title { font-size: 28px; font-weight: 700; margin: 0 0 4px; }
  .welcome-sub { font-size: 15px; color: var(--text-secondary); margin: 0 0 8px; }
  .welcome-desc { font-size: 13px; color: var(--text-muted); margin: 0 0 32px; line-height: 1.6; }
  .examples-grid { display: grid; grid-template-columns: repeat(2, 1fr); gap: 10px; width: 100%; }
  .example-btn {
    padding: 14px 16px;
    background: var(--bg-secondary);
    border: 1px solid var(--border);
    border-radius: var(--radius);
    color: var(--text-secondary);
    font-size: 13px;
    text-align: left;
    cursor: pointer;
    line-height: 1.5;
    transition: all 0.2s;
  }
  .example-btn:hover {
    border-color: var(--accent);
    color: var(--text-primary);
    background: var(--accent-dim);
  }
  .messages-list {
    max-width: 800px;
    margin: 0 auto;
    padding: 24px 0;
  }

  /* Bubble layout (overrides MessageBubble inline styles) */
  .bubble-row {
    display: flex;
    align-items: flex-start;
    gap: 10px;
    margin-bottom: 18px;
  }
  .bubble-row--user { justify-content: flex-end; }
  .bubble-row--bot { justify-content: flex-start; }
  .bubble-avatar {
    width: 32px; height: 32px;
    border-radius: 10px;
    display: flex; align-items: center; justify-content: center;
    font-size: 14px; font-weight: 700;
    flex-shrink: 0;
  }
  .bubble-avatar--bot {
    background: linear-gradient(135deg, #6366f1, #06b6d4);
    color: #fff;
  }
  .bubble-avatar--user {
    background: var(--accent-dim);
    color: var(--accent);
    border-radius: 50%;
    font-size: 13px; font-weight: 600;
  }
  .bubble {
    max-width: 80%;
    padding: 12px 16px;
    border-radius: var(--radius);
    font-size: 14px;
    line-height: 1.7;
    word-break: break-word;
    position: relative;
  }
  .bubble--user {
    background: var(--user-bubble);
    border-bottom-right-radius: 4px;
  }
  .bubble--bot {
    background: var(--bg-secondary);
    border: 1px solid var(--border);
    border-bottom-left-radius: 4px;
    width: 100%;
    max-width: 100%;
  }
  .bubble--error { border-color: rgba(239,68,68,0.3); color: #ef4444; }

  .bubble-image img {
    max-width: 320px;
    max-height: 240px;
    border-radius: 8px;
    display: block;
    margin-bottom: 8px;
  }

  .related-inline {
    margin-top: 14px;
    padding-top: 12px;
    border-top: 1px solid var(--border);
  }
  .related-inline-title {
    display: flex; align-items: center; gap: 6px;
    font-size: 12px; font-weight: 600;
    color: var(--cyan);
    margin-bottom: 6px;
  }
  .related-inline-list { display: flex; flex-direction: column; gap: 3px; }
  .related-inline-item {
    display: flex; align-items: flex-start; gap: 8px;
    padding: 7px 10px;
    background: transparent;
    border: 1px solid transparent;
    border-radius: 6px;
    color: var(--text-secondary);
    font-size: 13px;
    text-align: left;
    cursor: pointer;
    transition: all 0.15s;
    line-height: 1.45;
  }
  .related-inline-item:hover {
    background: var(--bg-tertiary);
    border-color: var(--cyan);
    color: var(--text-primary);
  }
  .related-inline-arrow { color: var(--cyan); flex-shrink: 0; font-weight: 600; }
  .related-inline-text { flex: 1; }

  .bubble-actions {
    display: flex;
    gap: 6px;
    margin-top: 12px;
    padding-top: 10px;
    border-top: 1px solid var(--border);
  }
  .bubble-action-btn {
    display: inline-flex; align-items: center; gap: 5px;
    padding: 5px 10px;
    background: transparent;
    border: 1px solid var(--border);
    border-radius: var(--radius-sm);
    color: var(--text-secondary);
    font-size: 12px;
    cursor: pointer;
    transition: all 0.15s;
  }
  .bubble-action-btn:hover:not(:disabled) {
    color: var(--accent);
    border-color: var(--accent);
    background: var(--accent-dim);
  }
  .bubble-action-btn:disabled { opacity: 0.4; cursor: default; }

  .typing { display: flex; gap: 4px; padding: 4px 0; }
  .typing .dot {
    width: 6px; height: 6px;
    border-radius: 50%;
    background: var(--accent);
    animation: typingDot 1.2s infinite;
    display: inline-block;
  }
  @keyframes typingDot {
    0%, 60%, 100% { opacity: 0.3; transform: translateY(0); }
    30% { opacity: 1; transform: translateY(-4px); }
  }
  .cursor {
    animation: blink 0.8s infinite;
    color: var(--accent);
    font-weight: 300;
  }
  @keyframes blink {
    0%, 100% { opacity: 1; }
    50% { opacity: 0; }
  }

  /* Markdown styles */
  .md p, .md ul, .md ol, .md blockquote, .md pre, .md table, .md hr { margin: 0 0 10px; }
  .md > *:last-child { margin-bottom: 0; }
  .md .md-h1, .md .md-h2, .md .md-h3, .md .md-h4, .md .md-h5, .md .md-h6 {
    margin: 14px 0 8px;
    font-weight: 600;
    line-height: 1.3;
    color: var(--text-primary);
  }
  .md .md-h1 { font-size: 1.4em; border-bottom: 1px solid var(--border); padding-bottom: 6px; }
  .md .md-h2 { font-size: 1.25em; }
  .md .md-h3 { font-size: 1.1em; }
  .md .md-h4 { font-size: 1em; }
  .md--user .md-h1, .md--user .md-h2, .md--user .md-h3 { color: var(--text-primary); }
  .md .md-ul, .md .md-ol { padding-left: 22px; }
  .md .md-ul li, .md .md-ol li { margin: 3px 0; }
  .md a { color: var(--accent); text-decoration: underline; }
  .md strong { color: var(--text-primary); font-weight: 600; }
  .md em { font-style: italic; }
  .md del { color: var(--text-muted); }
  .md .md-quote {
    border-left: 3px solid var(--accent);
    padding: 6px 12px;
    color: var(--text-secondary);
    background: var(--bg-tertiary);
    border-radius: 0 6px 6px 0;
  }
  .md .md-hr { border: none; border-top: 1px solid var(--border); margin: 14px 0; }
  .md .md-inline-code {
    background: rgba(99,102,241,0.16);
    color: #c7d2fe;
    padding: 2px 6px;
    border-radius: 4px;
    font-family: 'SF Mono', Menlo, Consolas, monospace;
    font-size: 0.92em;
  }
  .md .md-code-wrap {
    background: #0b0b14;
    border: 1px solid var(--border);
    border-radius: 8px;
    overflow: hidden;
    margin: 10px 0;
  }
  .md .md-code-head {
    display: flex;
    justify-content: space-between;
    align-items: center;
    padding: 4px 10px;
    background: rgba(255,255,255,0.04);
    border-bottom: 1px solid var(--border);
    font-size: 11px;
  }
  .md .md-code-lang { color: var(--text-muted); text-transform: uppercase; letter-spacing: 0.5px; }
  .md .md-code-copy {
    background: transparent;
    border: 1px solid var(--border);
    border-radius: 4px;
    color: var(--text-secondary);
    font-size: 11px;
    padding: 2px 8px;
    cursor: pointer;
  }
  .md .md-code-copy:hover { color: var(--accent); border-color: var(--accent); }
  .md .md-code-copy.copied { color: var(--green); border-color: var(--green); }
  .md .md-code {
    margin: 0;
    padding: 12px 14px;
    overflow-x: auto;
    font-family: 'SF Mono', Menlo, Consolas, monospace;
    font-size: 12.5px;
    line-height: 1.55;
    color: #e5e5f5;
  }
  .md .md-table-wrap {
    overflow-x: auto;
    border: 1px solid var(--border);
    border-radius: 8px;
    margin: 10px 0;
  }
  .md .md-table {
    border-collapse: collapse;
    width: 100%;
    font-size: 13px;
  }
  .md .md-table th, .md .md-table td {
    padding: 8px 12px;
    border-bottom: 1px solid var(--border);
    border-right: 1px solid var(--border);
    text-align: left;
  }
  .md .md-table th:last-child, .md .md-table td:last-child { border-right: none; }
  .md .md-table tbody tr:last-child td { border-bottom: none; }
  .md .md-table th {
    background: var(--bg-tertiary);
    font-weight: 600;
    color: var(--text-primary);
  }

  /* LaTeX 수식 — KaTeX 컨테이너 */
  .md .md-math-block {
    margin: 10px 0;
    overflow-x: auto;
    overflow-y: hidden;
    padding: 8px 4px;
    text-align: center;
  }
  .md .md-math-block .katex-display { margin: 0; }
  .md .md-math-inline { display: inline; }
  .md .md-math-inline .katex { font-size: 1.02em; }
  .md--user .md-math-block .katex,
  .md--user .md-math-inline .katex { color: inherit; }
  .md .md-math-error {
    background: rgba(204, 0, 0, 0.08);
    color: #cc0000;
    font-size: 0.92em;
  }

  /* Related questions */
  .related {
    max-width: 800px;
    margin: -8px auto 22px 42px;
    padding: 12px 14px;
    background: var(--bg-secondary);
    border: 1px solid var(--border);
    border-left: 3px solid var(--cyan);
    border-radius: 8px;
  }
  .related--loading { opacity: 0.7; }
  .related-title {
    display: flex; align-items: center; gap: 6px;
    font-size: 12px; font-weight: 600;
    color: var(--cyan);
    margin-bottom: 8px;
    text-transform: none;
  }
  .related-loading { font-size: 11px; color: var(--text-muted); margin-top: 4px; }
  .related-spinner {
    display: inline-block;
    width: 12px; height: 12px;
    border: 2px solid var(--border);
    border-top-color: var(--cyan);
    border-radius: 50%;
    animation: spin 0.7s linear infinite;
  }
  .related-list { display: flex; flex-direction: column; gap: 4px; }
  .related-item {
    display: flex; align-items: flex-start; gap: 8px;
    padding: 8px 10px;
    background: transparent;
    border: 1px solid transparent;
    border-radius: 6px;
    color: var(--text-secondary);
    font-size: 13px;
    text-align: left;
    cursor: pointer;
    transition: all 0.15s;
    line-height: 1.45;
  }
  .related-item:hover {
    background: var(--bg-tertiary);
    border-color: var(--cyan);
    color: var(--text-primary);
  }
  .related-arrow { color: var(--cyan); flex-shrink: 0; }
  .related-text { flex: 1; }

  /* Input */
  .input-area {
    padding: 16px 16px 12px;
    border-top: 1px solid var(--border);
    background: var(--bg-primary);
    position: relative;
  }
  .drop-overlay {
    position: absolute;
    inset: 0;
    background: rgba(99, 102, 241, 0.12);
    border: 2px dashed var(--accent);
    border-radius: 12px;
    display: flex;
    align-items: center;
    justify-content: center;
    pointer-events: none;
    z-index: 5;
    margin: 8px;
  }
  .drop-overlay-inner {
    display: flex;
    flex-direction: column;
    align-items: center;
    gap: 6px;
    color: var(--accent);
    font-size: 14px;
    font-weight: 500;
  }
  .input-form {
    max-width: 800px;
    margin: 0 auto;
  }
  .attachment-row {
    display: flex;
    align-items: center;
    gap: 10px;
    padding: 8px 10px;
    margin-bottom: 8px;
    background: var(--bg-secondary);
    border: 1px solid var(--border);
    border-radius: var(--radius);
  }
  .attachment-thumb img {
    width: 44px; height: 44px;
    object-fit: cover;
    border-radius: 6px;
    display: block;
  }
  .attachment-meta { flex: 1; min-width: 0; }
  .attachment-name {
    font-size: 13px;
    color: var(--text-primary);
    white-space: nowrap;
    overflow: hidden;
    text-overflow: ellipsis;
  }
  .attachment-desc {
    font-size: 11px;
    color: var(--text-muted);
    white-space: nowrap;
    overflow: hidden;
    text-overflow: ellipsis;
  }
  .attachment-remove {
    background: transparent;
    border: none;
    color: var(--text-muted);
    font-size: 18px;
    width: 26px; height: 26px;
    border-radius: 50%;
    cursor: pointer;
  }
  .attachment-remove:hover { background: var(--bg-hover); color: var(--red); }
  .image-error {
    color: var(--red);
    font-size: 12px;
    margin-bottom: 6px;
  }

  .input-wrapper {
    display: flex;
    align-items: flex-end;
    gap: 6px;
    background: var(--bg-secondary);
    border: 1px solid var(--border);
    border-radius: var(--radius);
    padding: 6px 8px 6px 8px;
    transition: border-color 0.2s;
  }
  .input-wrapper:focus-within { border-color: var(--accent); }
  .attach-btn {
    width: 36px; height: 36px;
    background: transparent;
    border: none;
    border-radius: var(--radius-sm);
    color: var(--text-secondary);
    cursor: pointer;
    display: flex; align-items: center; justify-content: center;
    flex-shrink: 0;
  }
  .attach-btn:hover:not(:disabled) {
    background: var(--bg-hover);
    color: var(--accent);
  }
  .attach-btn:disabled { opacity: 0.4; cursor: default; }
  .upload-spinner {
    width: 16px; height: 16px;
    border: 2px solid var(--border);
    border-top-color: var(--accent);
    border-radius: 50%;
    animation: spin 0.7s linear infinite;
  }
  @keyframes spin { to { transform: rotate(360deg); } }

  .chat-textarea {
    flex: 1;
    background: transparent;
    border: none;
    color: var(--text-primary);
    font-size: 14px;
    line-height: 1.5;
    resize: none;
    outline: none;
    max-height: 240px;
    padding: 8px 4px;
  }
  .chat-textarea::placeholder { color: var(--text-muted); }
  .send-btn {
    width: 36px; height: 36px;
    background: linear-gradient(135deg, #6366f1, #4f46e5);
    border: none;
    border-radius: var(--radius-sm);
    color: #fff;
    cursor: pointer;
    display: flex; align-items: center; justify-content: center;
    flex-shrink: 0;
    transition: opacity 0.2s;
  }
  .send-btn:disabled { opacity: 0.4; cursor: default; }
  .send-btn:not(:disabled):hover { opacity: 0.85; }
  .stop-btn {
    background: linear-gradient(135deg, #ef4444, #b91c1c) !important;
    animation: stop-pulse 1.4s ease-in-out infinite;
  }
  @keyframes stop-pulse {
    0%, 100% { box-shadow: 0 0 0 0 rgba(239,68,68,0.55); }
    50%      { box-shadow: 0 0 0 6px rgba(239,68,68,0); }
  }
  .detailed-row { margin: -6px 0 14px 42px; }
  .detailed-btn {
    display: inline-flex; align-items: center; gap: 6px;
    padding: 6px 12px;
    background: var(--bg-tertiary);
    color: var(--accent);
    border: 1px solid var(--border);
    border-radius: 999px;
    font-size: 12px; font-weight: 500;
    cursor: pointer;
    transition: background 0.15s, border-color 0.15s;
  }
  .detailed-btn:hover:not(:disabled) {
    background: var(--accent-dim);
    border-color: var(--accent);
  }
  .detailed-btn:disabled { opacity: 0.4; cursor: default; }
  .disclaimer {
    text-align: center;
    font-size: 11px;
    color: var(--text-muted);
    max-width: 800px;
    margin: 8px auto 0;
  }

  /* Mobile responsive */
  @media (max-width: 768px) {
    .sidebar {
      position: fixed;
      left: 0; top: 0; bottom: 0;
      transform: translateX(-100%);
      transition: transform 0.3s ease;
    }
    .sidebar.sidebar--open { transform: translateX(0); }
    .topbar { display: flex !important; }
    .examples-grid { grid-template-columns: 1fr; }
    .welcome-title { font-size: 22px; }
    .welcome-logo { width: 56px; height: 56px; font-size: 28px; border-radius: 14px; }
    .bubble--bot { width: auto; max-width: 90%; }
    .related { margin-left: 16px; margin-right: 16px; }
  }
`;
