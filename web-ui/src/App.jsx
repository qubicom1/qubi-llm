import { useCallback, useState } from 'react';
import { useAuth } from './hooks/useAuth';
import { useChat } from './hooks/useChat';
import { useConversations } from './hooks/useConversations';
import { useProjects } from './hooks/useProjects';
import LoginPage from './components/LoginPage';
import ChatPage from './components/ChatPage';
import { listProjectConversations } from './utils/api';

export default function App() {
  const { token, user, loading: authLoading, error: authError, login, logout } = useAuth();

  const handleAuthError = useCallback(() => { logout(); }, [logout]);

  // 모든 대화 (사이드바 unfiled 영역 + 검색)
  const conv = useConversations(token, handleAuthError);
  // 프로젝트
  const proj = useProjects(token, handleAuthError);

  // 사이드바 — 어떤 프로젝트가 펼쳐져 있는지
  const [expandedProjectIds, setExpandedProjectIds] = useState(new Set());
  const [projectConversations, setProjectConversations] = useState({});

  const toggleProject = useCallback(async (projectId) => {
    if (!token) return;
    setExpandedProjectIds((prev) => {
      const next = new Set(prev);
      if (next.has(projectId)) next.delete(projectId);
      else next.add(projectId);
      return next;
    });
    // 펼치는 시점에 lazy load
    setProjectConversations((prev) => {
      if (prev[projectId]) return prev; // 이미 캐시
      return { ...prev, [projectId]: { items: [], loading: true } };
    });
    try {
      const data = await listProjectConversations(token, projectId);
      setProjectConversations((prev) => ({
        ...prev,
        [projectId]: { items: data.conversations || [], loading: false },
      }));
    } catch (e) {
      if (e.message === 'TOKEN_EXPIRED') return handleAuthError();
      setProjectConversations((prev) => ({
        ...prev,
        [projectId]: { items: [], loading: false },
      }));
    }
  }, [token, handleAuthError]);

  const refreshProjectConversations = useCallback(async (projectId) => {
    if (!token || !projectId) return;
    try {
      const data = await listProjectConversations(token, projectId);
      setProjectConversations((prev) => ({
        ...prev,
        [projectId]: { items: data.conversations || [], loading: false },
      }));
    } catch (e) {
      if (e.message === 'TOKEN_EXPIRED') handleAuthError();
    }
  }, [token, handleAuthError]);

  const handleConversationActivity = useCallback((conversationId, firstMessage, info = {}) => {
    const summary = {
      conversation_id: conversationId,
      title: firstMessage?.split('\n')[0]?.slice(0, 60) || '새 대화',
      created_at: Date.now() / 1000,
      updated_at: Date.now() / 1000,
      message_count: info.isNew ? 2 : undefined,
      project_id: info.projectId || null,
    };
    if (info.projectId) {
      // 프로젝트 안 대화 — 해당 프로젝트의 대화 캐시 갱신
      setProjectConversations((prev) => {
        const cur = prev[info.projectId] || { items: [], loading: false };
        const others = cur.items.filter((c) => c.conversation_id !== conversationId);
        return {
          ...prev,
          [info.projectId]: {
            items: [{ ...summary }, ...others],
            loading: false,
          },
        };
      });
      if (info.isNew) {
        proj.adjustConversationCount(info.projectId, +1);
        // 펼쳐있지 않으면 자동 펼침
        setExpandedProjectIds((prev) => {
          if (prev.has(info.projectId)) return prev;
          const next = new Set(prev);
          next.add(info.projectId);
          return next;
        });
      }
      // 백그라운드 정확 동기화
      refreshProjectConversations(info.projectId);
    } else {
      // unfiled
      const existing = conv.conversations.find((c) => c.conversation_id === conversationId);
      if (existing) {
        conv.upsertLocal({ ...existing, updated_at: Date.now() / 1000 });
      } else {
        conv.upsertLocal(summary);
        conv.refresh();
      }
    }
  }, [conv, proj, refreshProjectConversations]);

  const {
    messages,
    isLoading,
    sendMessage,
    stopStream,
    askDetailed,
    clearChat,
    loadConversation,
    regenerate,
    currentConversationId,
    currentProjectId,
  } = useChat(token, handleAuthError, handleConversationActivity);

  // 사이드바에서 대화 선택 → 메시지 로드 + 해당 프로젝트 자동 펼침
  const handleSelectConversation = useCallback(async (c) => {
    try {
      const detail = await conv.load(c.conversation_id);
      if (detail) {
        loadConversation(detail);
        if (detail.project_id) {
          setExpandedProjectIds((prev) => {
            if (prev.has(detail.project_id)) return prev;
            const next = new Set(prev);
            next.add(detail.project_id);
            return next;
          });
        }
      }
    } catch (e) {
      console.error('대화 로드 실패', e);
    }
  }, [conv, loadConversation]);

  const handleDeleteConversation = useCallback(async (id) => {
    // 해당 conversation 이 어느 project 에 있었는지 추적해서 카운트 조정
    let owningProject = null;
    for (const [pid, data] of Object.entries(projectConversations)) {
      if (data.items.some((c) => c.conversation_id === id)) {
        owningProject = pid;
        break;
      }
    }
    try {
      await conv.remove(id);
      if (owningProject) {
        setProjectConversations((prev) => {
          const cur = prev[owningProject] || { items: [], loading: false };
          return {
            ...prev,
            [owningProject]: {
              ...cur,
              items: cur.items.filter((c) => c.conversation_id !== id),
            },
          };
        });
        proj.adjustConversationCount(owningProject, -1);
      }
      if (id === currentConversationId) clearChat();
    } catch (e) {
      console.error('대화 삭제 실패', e);
    }
  }, [conv, proj, clearChat, currentConversationId, projectConversations]);

  const handleRenameConversation = useCallback(async (id, title) => {
    try {
      await conv.rename(id, title);
      // 프로젝트 캐시에서도 제목 갱신
      setProjectConversations((prev) => {
        const next = { ...prev };
        for (const pid of Object.keys(next)) {
          next[pid] = {
            ...next[pid],
            items: next[pid].items.map((c) =>
              c.conversation_id === id ? { ...c, title } : c,
            ),
          };
        }
        return next;
      });
    } catch (e) {
      console.error('이름 변경 실패', e);
    }
  }, [conv]);

  const handleNewChatInProject = useCallback((project) => {
    clearChat({ projectId: project.project_id });
  }, [clearChat]);

  const handleClearChat = useCallback(() => {
    // 일반 새 대화 — 프로젝트 컨텍스트 해제
    clearChat({ projectId: null });
  }, [clearChat]);

  const handleCreateProject = useCallback(async (payload) => {
    const created = await proj.create(payload);
    // 새 프로젝트는 자동으로 펼쳐서 보이게
    setExpandedProjectIds((prev) => {
      const next = new Set(prev);
      next.add(created.project_id);
      return next;
    });
    setProjectConversations((prev) => ({
      ...prev,
      [created.project_id]: { items: [], loading: false },
    }));
    return created;
  }, [proj]);

  const handleUpdateProject = useCallback(async (id, payload) => {
    return proj.update(id, payload);
  }, [proj]);

  const handleDeleteProject = useCallback(async (id, opts) => {
    await proj.remove(id, opts);
    setExpandedProjectIds((prev) => {
      const next = new Set(prev);
      next.delete(id);
      return next;
    });
    setProjectConversations((prev) => {
      const next = { ...prev };
      delete next[id];
      return next;
    });
    // unfiled 목록 새로고침 (cascade=false 인 경우 거기로 옮겨졌을 것)
    if (!opts?.cascade) conv.refresh();
    // 현재 대화가 삭제된 프로젝트 안이면 클리어
    if (currentProjectId === id) clearChat({ projectId: null });
  }, [proj, conv, clearChat, currentProjectId]);

  if (!token) {
    return <LoginPage onLogin={login} loading={authLoading} error={authError} />;
  }

  return (
    <ChatPage
      messages={messages}
      isLoading={isLoading}
      onSend={sendMessage}
      onStop={stopStream}
      onAskDetailed={askDetailed}
      onClear={handleClearChat}
      onLogout={logout}
      onRegenerate={regenerate}
      user={user}
      token={token}
      currentConversationId={currentConversationId}
      currentProjectId={currentProjectId}
      // Projects
      projects={proj.projects}
      projectsLoading={proj.loading}
      expandedProjectIds={expandedProjectIds}
      onToggleProject={toggleProject}
      projectConversations={projectConversations}
      onCreateProject={handleCreateProject}
      onUpdateProject={handleUpdateProject}
      onDeleteProject={handleDeleteProject}
      onNewChatInProject={handleNewChatInProject}
      // Unfiled conversations
      unfiledConversations={conv.conversations.filter((c) => !c.project_id)}
      unfiledLoading={conv.loading}
      // Conversation actions
      onSelectConversation={handleSelectConversation}
      onDeleteConversation={handleDeleteConversation}
      onRenameConversation={handleRenameConversation}
    />
  );
}
