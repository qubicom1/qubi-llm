import { useCallback, useEffect, useState } from 'react';
import {
  listConversations,
  getConversation,
  deleteConversation as apiDelete,
  renameConversation as apiRename,
  createConversation as apiCreate,
} from '../utils/api';

export function useConversations(token, onAuthError) {
  const [conversations, setConversations] = useState([]);
  const [loading, setLoading] = useState(false);
  const [error, setError] = useState(null);

  const refresh = useCallback(async () => {
    if (!token) return;
    setLoading(true);
    setError(null);
    try {
      const data = await listConversations(token);
      setConversations(data.conversations || []);
    } catch (e) {
      if (e.message === 'TOKEN_EXPIRED') {
        onAuthError?.();
        return;
      }
      setError(e.message);
    } finally {
      setLoading(false);
    }
  }, [token, onAuthError]);

  const load = useCallback(async (id) => {
    if (!token || !id) return null;
    try {
      return await getConversation(token, id);
    } catch (e) {
      if (e.message === 'TOKEN_EXPIRED') onAuthError?.();
      throw e;
    }
  }, [token, onAuthError]);

  const remove = useCallback(async (id) => {
    if (!token || !id) return;
    try {
      await apiDelete(token, id);
      setConversations((prev) => prev.filter((c) => c.conversation_id !== id));
    } catch (e) {
      if (e.message === 'TOKEN_EXPIRED') onAuthError?.();
      throw e;
    }
  }, [token, onAuthError]);

  const rename = useCallback(async (id, title) => {
    if (!token || !id) return;
    try {
      const updated = await apiRename(token, id, title);
      setConversations((prev) => prev.map((c) =>
        c.conversation_id === id ? { ...c, title: updated.title } : c,
      ));
    } catch (e) {
      if (e.message === 'TOKEN_EXPIRED') onAuthError?.();
      throw e;
    }
  }, [token, onAuthError]);

  const createEmpty = useCallback(async (title) => {
    if (!token) return null;
    try {
      const c = await apiCreate(token, title || null);
      setConversations((prev) => [c, ...prev.filter((p) => p.conversation_id !== c.conversation_id)]);
      return c;
    } catch (e) {
      if (e.message === 'TOKEN_EXPIRED') onAuthError?.();
      throw e;
    }
  }, [token, onAuthError]);

  // 새 대화 추가/제목 갱신용 — useChat 에서 호출
  const upsertLocal = useCallback((conv) => {
    setConversations((prev) => {
      const others = prev.filter((c) => c.conversation_id !== conv.conversation_id);
      return [conv, ...others];
    });
  }, []);

  useEffect(() => {
    if (!token) return undefined;
    let cancelled = false;
    (async () => {
      try {
        const data = await listConversations(token);
        if (cancelled) return;
        setConversations(data.conversations || []);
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

  return { conversations, loading, error, refresh, load, remove, rename, createEmpty, upsertLocal };
}
