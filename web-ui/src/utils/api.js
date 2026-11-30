const API_BASE = '/api/v1';

export async function login(username, password) {
  const res = await fetch(`${API_BASE}/auth/token`, {
    method: 'POST',
    headers: { 'Content-Type': 'application/json' },
    body: JSON.stringify({ username, password }),
  });
  if (!res.ok) {
    const err = await res.json().catch(() => ({}));
    throw new Error(err.detail || '로그인 실패');
  }
  return res.json();
}

export async function chatStream({
  token,
  message,
  sessionId,
  history,
  onToken,
  onSources,
  onDone,
  onValidation,
  onAnswerFinal,
  onConversation,
  onRelated,
  onError,
  abortSignal,
  detailed = false,
  conversationId = null,
  imageId = null,
  projectId = null,
}) {
  const res = await fetch(`${API_BASE}/chat`, {
    method: 'POST',
    headers: {
      'Content-Type': 'application/json',
      'Authorization': `Bearer ${token}`,
    },
    body: JSON.stringify({
      message,
      session_id: sessionId,
      history,
      stream: true,
      max_tokens: detailed ? 4096 : 2048,
      temperature: 0.3,
      top_k: 5,
      detailed,
      conversation_id: conversationId,
      image_id: imageId,
      project_id: projectId,
    }),
    signal: abortSignal,
  });

  if (!res.ok) {
    if (res.status === 401) throw new Error('TOKEN_EXPIRED');
    const err = await res.json().catch(() => ({}));
    throw new Error(err.detail || `서버 오류 (${res.status})`);
  }

  const reader = res.body.getReader();
  const decoder = new TextDecoder();
  let buffer = '';

  while (true) {
    const { done, value } = await reader.read();
    if (done) break;

    buffer += decoder.decode(value, { stream: true });
    const lines = buffer.split('\n');
    buffer = lines.pop() || '';

    for (const line of lines) {
      if (!line.startsWith('data: ')) continue;
      const data = line.slice(6).trim();
      if (data === '[DONE]') {
        onDone();
        return;
      }
      try {
        const parsed = JSON.parse(data);
        if (parsed.type === 'token') {
          onToken(parsed.data.text);
        } else if (parsed.type === 'sources') {
          onSources(parsed.data);
        } else if (parsed.type === 'answer_final') {
          onAnswerFinal?.(parsed.data?.text || '');
        } else if (parsed.type === 'validation') {
          onValidation?.(parsed.data);
        } else if (parsed.type === 'error') {
          onError?.(parsed.data?.message || '알 수 없는 오류');
        } else if (parsed.type === 'conversation') {
          onConversation?.(parsed.data?.conversation_id);
        } else if (parsed.type === 'related') {
          onRelated?.(parsed.data?.questions || []);
        } else if (parsed.type === 'done') {
          onDone(parsed.data?.session_id);
        }
      } catch {
        // ignore JSON parse errors mid-stream
      }
    }
  }
  onDone();
}

export async function chatSync(token, message, sessionId, history, detailed = false, conversationId = null, imageId = null, projectId = null) {
  const res = await fetch(`${API_BASE}/chat`, {
    method: 'POST',
    headers: {
      'Content-Type': 'application/json',
      'Authorization': `Bearer ${token}`,
    },
    body: JSON.stringify({
      message,
      session_id: sessionId,
      history,
      stream: false,
      max_tokens: detailed ? 4096 : 2048,
      temperature: 0.3,
      top_k: 5,
      detailed,
      conversation_id: conversationId,
      image_id: imageId,
      project_id: projectId,
    }),
  });

  if (!res.ok) {
    if (res.status === 401) throw new Error('TOKEN_EXPIRED');
    const err = await res.json().catch(() => ({}));
    throw new Error(err.detail || `서버 오류 (${res.status})`);
  }
  return res.json();
}

// ===== Conversations =====
async function authedFetch(token, path, opts = {}) {
  const headers = {
    'Authorization': `Bearer ${token}`,
    ...(opts.body && !(opts.body instanceof FormData) ? { 'Content-Type': 'application/json' } : {}),
    ...(opts.headers || {}),
  };
  const res = await fetch(`${API_BASE}${path}`, { ...opts, headers });
  if (!res.ok) {
    if (res.status === 401) throw new Error('TOKEN_EXPIRED');
    const err = await res.json().catch(() => ({}));
    throw new Error(err.detail || `요청 실패 (${res.status})`);
  }
  // 204 또는 빈 응답 처리
  const ct = res.headers.get('content-type') || '';
  return ct.includes('application/json') ? res.json() : res.text();
}

export const listConversations = (token, { unfiled = false } = {}) =>
  authedFetch(token, `/conversations${unfiled ? '?unfiled=true' : ''}`);
export const moveConversation = (token, id, projectId) =>
  authedFetch(token, `/conversations/${id}/move`, {
    method: 'POST',
    body: JSON.stringify({ project_id: projectId }),
  });

export const listProjects = (token) => authedFetch(token, '/projects');
export const getProject = (token, id) => authedFetch(token, `/projects/${id}`);
export const listProjectConversations = (token, id) =>
  authedFetch(token, `/projects/${id}/conversations`);
export const createProject = (token, payload) =>
  authedFetch(token, '/projects', { method: 'POST', body: JSON.stringify(payload) });
export const updateProject = (token, id, payload) =>
  authedFetch(token, `/projects/${id}`, { method: 'PATCH', body: JSON.stringify(payload) });
export const deleteProject = (token, id, { cascade = false } = {}) =>
  authedFetch(token, `/projects/${id}${cascade ? '?cascade=true' : ''}`, { method: 'DELETE' });
export const getConversation = (token, id) => authedFetch(token, `/conversations/${id}`);
export const createConversation = (token, title, projectId = null) =>
  authedFetch(token, '/conversations', {
    method: 'POST',
    body: JSON.stringify({ title, project_id: projectId }),
  });
export const renameConversation = (token, id, title) =>
  authedFetch(token, `/conversations/${id}`, { method: 'PATCH', body: JSON.stringify({ title }) });
export const deleteConversation = (token, id) =>
  authedFetch(token, `/conversations/${id}`, { method: 'DELETE' });
export const regenerateLast = (token, id) =>
  authedFetch(token, `/conversations/${id}/regenerate`, { method: 'POST' });

export async function fetchRelatedQuestions(token, question, answer, n = 3) {
  return authedFetch(token, '/related-questions', {
    method: 'POST',
    body: JSON.stringify({ question, answer, n }),
  });
}

export async function uploadImage(token, file) {
  const fd = new FormData();
  fd.append('file', file);
  return authedFetch(token, '/images/upload', { method: 'POST', body: fd });
}

export async function healthCheck() {
  const res = await fetch(`${API_BASE}/health`);
  return res.json();
}

// ===== Admin dashboard endpoints =====
async function adminGET(token, path) {
  const res = await fetch(`${API_BASE}/admin/${path}`, {
    headers: { 'Authorization': `Bearer ${token}` },
  });
  if (!res.ok) {
    if (res.status === 401) throw new Error('TOKEN_EXPIRED');
    throw new Error(`admin ${path} failed (${res.status})`);
  }
  return res.json();
}
export const adminStats = (token) => adminGET(token, 'stats');
export const adminTrends = (token, days = 14) => adminGET(token, `trends?days=${days}`);
export const adminCategories = (token) => adminGET(token, 'categories');
export const adminLowConf = (token, limit = 30) => adminGET(token, `low-confidence?limit=${limit}`);
export const adminGaps = (token) => adminGET(token, 'gaps');
export const adminRootCauses = (token, days = 30) => adminGET(token, `root-causes?days=${days}`);
export const adminWeeklyReport = (token) => adminGET(token, 'weekly-report');
export const adminEnricherState = (token) => adminGET(token, 'enricher-state');

export async function submitFeedback(token, payload) {
  const res = await fetch(`${API_BASE}/feedback`, {
    method: 'POST',
    headers: {
      'Content-Type': 'application/json',
      'Authorization': `Bearer ${token}`,
    },
    body: JSON.stringify(payload),
  });
  if (!res.ok) {
    if (res.status === 401) throw new Error('TOKEN_EXPIRED');
    const err = await res.json().catch(() => ({}));
    throw new Error(err.detail || `피드백 전송 실패 (${res.status})`);
  }
  return res.json();
}
