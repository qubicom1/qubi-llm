import { useState, useCallback, useRef } from 'react';
import { chatStream, chatSync, regenerateLast } from '../utils/api';

export function useChat(token, onAuthError, onConversationActivity) {
  const [messages, setMessages] = useState([]);
  const [isLoading, setIsLoading] = useState(false);
  const [currentConversationId, setCurrentConversationId] = useState(null);
  const [currentProjectId, setCurrentProjectId] = useState(null);
  const sessionRef = useRef(null);
  const conversationRef = useRef(null);
  const projectRef = useRef(null);
  const abortRef = useRef(null);
  const lastUserPromptRef = useRef(null);

  const buildHistory = (msgs) =>
    msgs.slice(-10).map((m) => ({ role: m.role, content: m.content }));

  const _doSend = useCallback(async (text, { detailed = false, imageId = null, imagePreview = null } = {}) => {
    if (!text.trim() || isLoading) return;
    lastUserPromptRef.current = { text, detailed };

    const userMsg = {
      id: Date.now(),
      role: 'user',
      content: detailed ? `${text} (상세하게 설명해주세요)` : text,
      imagePreview,
    };
    const botMsg = {
      id: Date.now() + 1,
      role: 'assistant',
      content: '',
      sources: [],
      validation: null,
      query: text,
      detailed,
      loading: true,
    };

    setMessages((prev) => [...prev, userMsg, botMsg]);
    setIsLoading(true);

    const history = buildHistory([...messages, userMsg]);
    const controller = new AbortController();
    abortRef.current = controller;

    let streamCompleted = false;
    let streamErrorMessage = null;

    const markError = (msg) => {
      setMessages((prev) => {
        const updated = [...prev];
        const last = updated[updated.length - 1];
        updated[updated.length - 1] = { ...last, content: msg, loading: false, error: true };
        return updated;
      });
    };

    try {
      await chatStream({
        token,
        message: text,
        sessionId: sessionRef.current,
        conversationId: conversationRef.current,
        imageId,
        projectId: projectRef.current,
        history,
        onConversation: (cid) => {
          if (cid && !conversationRef.current) {
            conversationRef.current = cid;
            setCurrentConversationId(cid);
            // 프로젝트 active 상태에서 첫 답변 도착 시 카운트 보정
            if (projectRef.current) {
              onConversationActivity?.(cid, text, { projectId: projectRef.current, isNew: true });
            }
          }
        },
        onRelated: (questions) => {
          setMessages((prev) => {
            const updated = [...prev];
            const last = updated[updated.length - 1];
            updated[updated.length - 1] = { ...last, relatedQuestions: questions };
            return updated;
          });
        },
        onToken: (tokenText) => {
          setMessages((prev) => {
            const updated = [...prev];
            const last = updated[updated.length - 1];
            updated[updated.length - 1] = { ...last, content: last.content + tokenText };
            return updated;
          });
        },
        onSources: (sources) => {
          setMessages((prev) => {
            const updated = [...prev];
            const last = updated[updated.length - 1];
            updated[updated.length - 1] = { ...last, sources };
            return updated;
          });
        },
        onDone: (newSessionId) => {
          streamCompleted = true;
          if (newSessionId) sessionRef.current = newSessionId;
          setMessages((prev) => {
            const updated = [...prev];
            const last = updated[updated.length - 1];
            if (streamErrorMessage) {
              updated[updated.length - 1] = {
                ...last,
                loading: false,
                content: `답변 생성에 실패했습니다. 다시 시도해주세요. (${streamErrorMessage})`,
                error: true,
              };
              return updated;
            }
            const isEmpty = !last.content || !last.content.trim();
            updated[updated.length - 1] = {
              ...last,
              loading: false,
              ...(isEmpty ? {
                content: '답변 생성에 실패했습니다. 다시 시도해주세요.',
                error: true,
              } : {}),
            };
            return updated;
          });
          if (conversationRef.current) {
            onConversationActivity?.(conversationRef.current, text, { projectId: projectRef.current, isNew: false });
          }
        },
        onValidation: (validation) => {
          setMessages((prev) => {
            const updated = [...prev];
            const last = updated[updated.length - 1];
            updated[updated.length - 1] = { ...last, validation };
            return updated;
          });
        },
        onAnswerFinal: (cleanedText) => {
          setMessages((prev) => {
            const updated = [...prev];
            const last = updated[updated.length - 1];
            updated[updated.length - 1] = { ...last, content: cleanedText };
            return updated;
          });
        },
        onError: (errMsg) => {
          streamErrorMessage = errMsg;
        },
        abortSignal: controller.signal,
        detailed,
      });

      if (!streamCompleted) {
        setMessages((prev) => {
          const updated = [...prev];
          const last = updated[updated.length - 1];
          const isEmpty = !last.content || !last.content.trim();
          updated[updated.length - 1] = {
            ...last,
            loading: false,
            ...(isEmpty ? {
              content: streamErrorMessage
                ? `답변 생성에 실패했습니다. 다시 시도해주세요. (${streamErrorMessage})`
                : '답변 생성에 실패했습니다. 다시 시도해주세요. (스트림이 예기치 않게 종료됨)',
              error: true,
            } : {}),
          };
          return updated;
        });
      }
    } catch (e) {
      if (e.message === 'TOKEN_EXPIRED') {
        markError('세션이 만료되었습니다. 다시 로그인해주세요.');
        onAuthError?.();
        return;
      }
      if (e.name === 'AbortError' || controller.signal.aborted) {
        setMessages((prev) => {
          const updated = [...prev];
          const last = updated[updated.length - 1];
          const hasContent = last.content && last.content.trim();
          updated[updated.length - 1] = {
            ...last,
            loading: false,
            content: hasContent
              ? last.content + '\n\n_⏹ 사용자가 중단함_'
              : '⏹ 사용자가 중단했습니다.',
            stopped: true,
          };
          return updated;
        });
        return;
      }
      try {
        const data = await chatSync(token, text, sessionRef.current, history, detailed, conversationRef.current, imageId, projectRef.current);
        if (data.session_id) sessionRef.current = data.session_id;
        setMessages((prev) => {
          const updated = [...prev];
          const answer = data.answer && data.answer.trim()
            ? data.answer
            : '답변 생성에 실패했습니다. 다시 시도해주세요.';
          updated[updated.length - 1] = {
            ...updated[updated.length - 1],
            content: answer,
            sources: data.sources || [],
            validation: data.validation || null,
            relatedQuestions: data.related_questions || [],
            loading: false,
            error: !data.answer || !data.answer.trim(),
          };
          return updated;
        });
      } catch (syncErr) {
        if (syncErr.message === 'TOKEN_EXPIRED') {
          markError('세션이 만료되었습니다. 다시 로그인해주세요.');
          onAuthError?.();
          return;
        }
        markError(`답변 생성에 실패했습니다. 다시 시도해주세요. (${syncErr.message})`);
      }
    } finally {
      abortRef.current = null;
      setIsLoading(false);
    }
  }, [token, messages, isLoading, onAuthError, onConversationActivity]);

  const sendMessage = useCallback((text, opts) => {
    return _doSend(text, opts);
  }, [_doSend]);

  const stopStream = useCallback(() => {
    if (abortRef.current) {
      abortRef.current.abort();
      abortRef.current = null;
    }
  }, []);

  const askDetailed = useCallback((query) => {
    if (!query || !query.trim() || isLoading) return;
    sendMessage(query, { detailed: true });
  }, [sendMessage, isLoading]);

  const clearChat = useCallback((opts = {}) => {
    setMessages([]);
    sessionRef.current = null;
    conversationRef.current = null;
    setCurrentConversationId(null);
    lastUserPromptRef.current = null;
    if ('projectId' in opts) {
      projectRef.current = opts.projectId;
      setCurrentProjectId(opts.projectId);
    }
  }, []);

  const setProject = useCallback((projectId) => {
    projectRef.current = projectId;
    setCurrentProjectId(projectId);
  }, []);

  const loadConversation = useCallback((conv) => {
    if (!conv) return;
    conversationRef.current = conv.conversation_id;
    setCurrentConversationId(conv.conversation_id);
    projectRef.current = conv.project_id || null;
    setCurrentProjectId(conv.project_id || null);
    sessionRef.current = null;
    // assistant 메시지의 query 는 직전 user 메시지의 content 로 매핑
    // (RelatedQuestions / 상세 답변 보기 / 재생성 모두 query 가 필요)
    const raw = conv.messages || [];
    let lastUserText = '';
    const restored = raw.map((m, idx) => {
      if (m.role === 'user') lastUserText = m.content;
      const stashed = (m.validation && m.validation._related_questions) || [];
      // 복원할 때 _related_questions 가 validation 안에 묻혀있으면 분리
      const cleanedValidation = m.validation
        ? Object.fromEntries(Object.entries(m.validation).filter(([k]) => k !== '_related_questions'))
        : null;
      return {
        id: `${conv.conversation_id}-${idx}-${m.message_id || idx}`,
        role: m.role,
        content: m.content,
        sources: m.sources || [],
        validation: cleanedValidation && Object.keys(cleanedValidation).length ? cleanedValidation : null,
        relatedQuestions: stashed,
        query: m.role === 'user' ? m.content : lastUserText,
        loading: false,
      };
    });
    setMessages(restored);
    if (lastUserText) {
      lastUserPromptRef.current = { text: lastUserText, detailed: false };
    }
  }, []);

  const regenerate = useCallback(async () => {
    const last = lastUserPromptRef.current;
    if (!last || !last.text || isLoading) return;
    // 마지막 메시지(assistant)와 그 직전 user 메시지를 UI에서 제거 후 재요청
    setMessages((prev) => {
      const trimmed = [...prev];
      while (trimmed.length && trimmed[trimmed.length - 1].role === 'assistant') trimmed.pop();
      if (trimmed.length && trimmed[trimmed.length - 1].role === 'user') trimmed.pop();
      return trimmed;
    });
    if (conversationRef.current) {
      try {
        await regenerateLast(token, conversationRef.current);
      } catch {
        // 무시 — 서버에 메시지가 없을 수도 있음
      }
    }
    sendMessage(last.text, { detailed: last.detailed });
  }, [token, isLoading, sendMessage]);

  return {
    messages,
    isLoading,
    sendMessage,
    stopStream,
    askDetailed,
    clearChat,
    loadConversation,
    regenerate,
    setProject,
    currentConversationId,
    currentProjectId,
  };
}
