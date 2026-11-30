import { useCallback, useEffect, useState } from 'react';
import {
  listProjects as apiList,
  createProject as apiCreate,
  updateProject as apiUpdate,
  deleteProject as apiDelete,
  listProjectConversations as apiListConvs,
} from '../utils/api';

export function useProjects(token, onAuthError) {
  const [projects, setProjects] = useState([]);
  const [loading, setLoading] = useState(false);
  const [error, setError] = useState(null);

  const refresh = useCallback(async () => {
    if (!token) return;
    setLoading(true);
    try {
      const data = await apiList(token);
      setProjects(data.projects || []);
      setError(null);
    } catch (e) {
      if (e.message === 'TOKEN_EXPIRED') return onAuthError?.();
      setError(e.message);
    } finally {
      setLoading(false);
    }
  }, [token, onAuthError]);

  useEffect(() => {
    if (!token) return undefined;
    let cancelled = false;
    (async () => {
      try {
        const data = await apiList(token);
        if (!cancelled) {
          setProjects(data.projects || []);
          setError(null);
        }
      } catch (e) {
        if (cancelled) return;
        if (e.message === 'TOKEN_EXPIRED') {
          onAuthError?.();
          return;
        }
        setError(e.message);
      } finally {
        if (!cancelled) setLoading(false);
      }
    })();
    return () => { cancelled = true; };
  }, [token, onAuthError]);

  const create = useCallback(async (payload) => {
    const p = await apiCreate(token, payload);
    setProjects((prev) => [p, ...prev]);
    return p;
  }, [token]);

  const update = useCallback(async (id, payload) => {
    const p = await apiUpdate(token, id, payload);
    setProjects((prev) => prev.map((x) => (x.project_id === id ? p : x)));
    return p;
  }, [token]);

  const remove = useCallback(async (id, { cascade = false } = {}) => {
    await apiDelete(token, id, { cascade });
    setProjects((prev) => prev.filter((x) => x.project_id !== id));
  }, [token]);

  const listConversations = useCallback(async (id) => {
    const data = await apiListConvs(token, id);
    return data.conversations || [];
  }, [token]);

  // 외부에서 카운트 보정 (대화 추가/이동 후)
  const adjustConversationCount = useCallback((projectId, delta) => {
    if (!projectId) return;
    setProjects((prev) =>
      prev.map((p) =>
        p.project_id === projectId
          ? { ...p, conversation_count: Math.max(0, (p.conversation_count || 0) + delta) }
          : p,
      ),
    );
  }, []);

  return {
    projects,
    loading,
    error,
    refresh,
    create,
    update,
    remove,
    listConversations,
    adjustConversationCount,
  };
}
