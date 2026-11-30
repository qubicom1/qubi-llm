// 가벼운 자체 markdown → HTML 렌더러 (KaTeX 의존)
// 지원: 헤더, **bold**, *italic*, ~~취소선~~, `inline`, ```fenced code```,
// 순서/비순서 리스트, 테이블, 인용, 수평선, 링크, 줄바꿈,
// LaTeX 수식 ($..$ 인라인, $$..$$ 블록 — KaTeX 렌더링).

import katex from 'katex';

const escapeHTML = (s = '') =>
  String(s)
    .replace(/&/g, '&amp;')
    .replace(/</g, '&lt;')
    .replace(/>/g, '&gt;')
    .replace(/"/g, '&quot;')
    .replace(/'/g, '&#39;');

// LaTeX 렌더링 placeholder. NUL 바이트로 감싸 escapeHTML/마크다운 처리에 안 잡힘.
// 형식: \x00MATHBLK<idx>\x00 (블록), \x00MATHINL<idx>\x00 (인라인).
const _MATH_PLACEHOLDER_RE = /\x00MATH(BLK|INL)(\d+)\x00/g;

function _renderMath(expr, displayMode) {
  try {
    return katex.renderToString(expr, {
      displayMode,
      throwOnError: false,
      errorColor: '#cc0000',
      output: 'html',
      strict: 'ignore',
    });
  } catch (e) {
    return `<code class="md-math-error">${escapeHTML(`[수식 오류: ${e.message || e}]`)}</code>`;
  }
}

// 진입 시 $$...$$ 블록만 placeholder 로 추출. 인라인 $..$ 은 renderInline 단계에서.
// 코드 블록(```...```) 안의 $$ 는 보호받지 못하지만 코드 블록 자체가 escape-only
// 경로로 처리되므로 수식 변환은 일어나지 않는다 (placeholder 만 무해하게 통과).
function _extractBlockMath(src, mathBuf) {
  return src.replace(/\$\$([\s\S]+?)\$\$/g, (_m, expr) => {
    const idx = mathBuf.length;
    mathBuf.push({ display: true, expr: expr.trim() });
    return `\x00MATHBLK${idx}\x00`;
  });
}

// 한 줄 인라인 변환 (이미 escape 된 텍스트에 적용).
// `mathBuf` 가 넘어오면 인라인 $..$ 도 placeholder 로 추출 (KaTeX 렌더링은 마지막 복원 단계).
function renderInline(text, mathBuf) {
  let out = text;
  // 인라인 LaTeX $..$ — 가장 먼저, escape 안 된 raw 처럼 보이지만 입력은 이미
  // escape 된 상태. `&amp;` `&lt;` 등이 들어 있으면 KaTeX 가 잘못 해석하므로
  // 다시 디코딩한다. placeholder 자체는 NUL byte 라 안전.
  if (mathBuf) {
    out = out.replace(/\$([^\$\n]+?)\$/g, (_m, expr) => {
      const decoded = expr
        .replace(/&amp;/g, '&')
        .replace(/&lt;/g, '<')
        .replace(/&gt;/g, '>')
        .replace(/&quot;/g, '"')
        .replace(/&#39;/g, "'");
      const idx = mathBuf.length;
      mathBuf.push({ display: false, expr: decoded });
      return `\x00MATHINL${idx}\x00`;
    });
  }
  // 코드는 그 다음 — 코드 안에서 다른 패턴 작동 못 하게
  out = out.replace(/`([^`]+)`/g, (_, c) =>
    `<code class="md-inline-code">${c}</code>`,
  );
  // 링크 [text](url)
  out = out.replace(/\[([^\]]+)\]\(([^)\s]+)\)/g, (_, t, u) =>
    `<a href="${u}" target="_blank" rel="noopener noreferrer">${t}</a>`,
  );
  // bold + italic
  out = out.replace(/\*\*\*([^*]+)\*\*\*/g, '<strong><em>$1</em></strong>');
  out = out.replace(/\*\*([^*]+)\*\*/g, '<strong>$1</strong>');
  out = out.replace(/(^|\W)\*([^*\n]+)\*(?=\W|$)/g, '$1<em>$2</em>');
  out = out.replace(/~~([^~]+)~~/g, '<del>$1</del>');
  return out;
}

function renderTable(lines, mathBuf) {
  // lines: ['| h1 | h2 |', '|---|---|', '| a | b |', ...]
  const split = (l) => l.replace(/^\||\|$/g, '').split('|').map((c) => c.trim());
  const headers = split(lines[0]);
  const rows = lines.slice(2).map(split);
  const th = headers.map((h) => `<th>${renderInline(escapeHTML(h), mathBuf)}</th>`).join('');
  const tr = rows.map((r) =>
    `<tr>${r.map((c) => `<td>${renderInline(escapeHTML(c), mathBuf)}</td>`).join('')}</tr>`,
  ).join('');
  return `<div class="md-table-wrap"><table class="md-table"><thead><tr>${th}</tr></thead><tbody>${tr}</tbody></table></div>`;
}

const isTableSep = (l) => /^\s*\|?\s*:?-+:?(\s*\|\s*:?-+:?)+\s*\|?\s*$/.test(l);
const isTableRow = (l) => /^\s*\|.*\|\s*$/.test(l);

export function renderMarkdown(src = '') {
  // 진입 시 $$..$$ 블록 수식을 placeholder 로 추출.
  // 인라인 $..$ 은 renderInline 단계에서 mathBuf 에 추가됨.
  const mathBuf = [];
  const masked = _extractBlockMath(String(src), mathBuf);
  const lines = masked.split('\n');
  const out = [];
  let i = 0;

  // 코드블록 ID 카운터 — 복사 버튼이 노출되도록 unique id 부여
  let codeIdx = 0;

  while (i < lines.length) {
    const line = lines[i];

    // 코드 블록
    const fence = line.match(/^```(\w+)?\s*$/);
    if (fence) {
      const lang = fence[1] || '';
      const buf = [];
      i++;
      while (i < lines.length && !/^```\s*$/.test(lines[i])) {
        buf.push(lines[i]);
        i++;
      }
      i++; // closing fence
      const id = `mdcb-${Date.now()}-${codeIdx++}`;
      const escaped = escapeHTML(buf.join('\n'));
      out.push(
        `<div class="md-code-wrap">` +
          (lang ? `<div class="md-code-head"><span class="md-code-lang">${escapeHTML(lang)}</span>` : `<div class="md-code-head"><span class="md-code-lang"></span>`) +
          `<button type="button" class="md-code-copy" data-copy-target="${id}">복사</button></div>` +
          `<pre class="md-code"><code id="${id}">${escaped}</code></pre>` +
        `</div>`,
      );
      continue;
    }

    // 수평선
    if (/^\s*([-*_])\1\1+\s*$/.test(line)) {
      out.push('<hr class="md-hr" />');
      i++;
      continue;
    }

    // 헤더
    const h = line.match(/^(#{1,6})\s+(.*)$/);
    if (h) {
      const lvl = h[1].length;
      out.push(`<h${lvl} class="md-h${lvl}">${renderInline(escapeHTML(h[2]), mathBuf)}</h${lvl}>`);
      i++;
      continue;
    }

    // 인용
    if (/^>\s?/.test(line)) {
      const buf = [];
      while (i < lines.length && /^>\s?/.test(lines[i])) {
        buf.push(lines[i].replace(/^>\s?/, ''));
        i++;
      }
      out.push(`<blockquote class="md-quote">${renderInline(escapeHTML(buf.join('\n')), mathBuf).replace(/\n/g, '<br/>')}</blockquote>`);
      continue;
    }

    // 테이블
    if (isTableRow(line) && i + 1 < lines.length && isTableSep(lines[i + 1])) {
      const buf = [line, lines[i + 1]];
      i += 2;
      while (i < lines.length && isTableRow(lines[i])) {
        buf.push(lines[i]);
        i++;
      }
      out.push(renderTable(buf, mathBuf));
      continue;
    }

    // 순서 없는 리스트
    if (/^\s*[-*+]\s+/.test(line)) {
      const items = [];
      while (i < lines.length && /^\s*[-*+]\s+/.test(lines[i])) {
        items.push(lines[i].replace(/^\s*[-*+]\s+/, ''));
        i++;
      }
      out.push(`<ul class="md-ul">${items.map((it) => `<li>${renderInline(escapeHTML(it), mathBuf)}</li>`).join('')}</ul>`);
      continue;
    }

    // 순서 있는 리스트
    if (/^\s*\d+\.\s+/.test(line)) {
      const items = [];
      while (i < lines.length && /^\s*\d+\.\s+/.test(lines[i])) {
        items.push(lines[i].replace(/^\s*\d+\.\s+/, ''));
        i++;
      }
      out.push(`<ol class="md-ol">${items.map((it) => `<li>${renderInline(escapeHTML(it), mathBuf)}</li>`).join('')}</ol>`);
      continue;
    }

    // 빈 줄 — 단락 구분
    if (/^\s*$/.test(line)) {
      i++;
      continue;
    }

    // 일반 단락 (연속된 텍스트 줄을 묶음)
    const buf = [line];
    i++;
    while (
      i < lines.length &&
      lines[i] &&
      !/^\s*$/.test(lines[i]) &&
      !/^```/.test(lines[i]) &&
      !/^#{1,6}\s/.test(lines[i]) &&
      !/^\s*[-*+]\s+/.test(lines[i]) &&
      !/^\s*\d+\.\s+/.test(lines[i]) &&
      !/^>\s?/.test(lines[i]) &&
      !(isTableRow(lines[i]) && i + 1 < lines.length && isTableSep(lines[i + 1]))
    ) {
      buf.push(lines[i]);
      i++;
    }
    out.push(`<p class="md-p">${renderInline(escapeHTML(buf.join('\n')), mathBuf).replace(/\n/g, '<br/>')}</p>`);
  }

  // 마지막 단계: math placeholder → KaTeX HTML 복원.
  // 블록(MATHBLK)은 단락 컨테이너로 감싸 inline 텍스트와 줄바꿈 보장.
  const rendered = out.join('\n').replace(_MATH_PLACEHOLDER_RE, (_m, kind, idxStr) => {
    const m = mathBuf[Number(idxStr)];
    if (!m) return '';
    const html = _renderMath(m.expr, m.display);
    if (kind === 'BLK') {
      return `<div class="md-math-block">${html}</div>`;
    }
    return `<span class="md-math-inline">${html}</span>`;
  });
  return rendered;
}

// 코드블록 복사 버튼 위임 핸들러 (한 번만 바인딩)
export function attachCodeCopyHandler() {
  if (typeof window === 'undefined' || window.__qubiCodeCopyAttached) return;
  window.__qubiCodeCopyAttached = true;
  document.addEventListener('click', (e) => {
    const btn = e.target.closest && e.target.closest('.md-code-copy');
    if (!btn) return;
    const id = btn.getAttribute('data-copy-target');
    if (!id) return;
    const codeEl = document.getElementById(id);
    if (!codeEl) return;
    const text = codeEl.innerText;
    navigator.clipboard?.writeText(text).then(
      () => {
        const orig = btn.textContent;
        btn.textContent = '복사됨';
        btn.classList.add('copied');
        setTimeout(() => {
          btn.textContent = orig || '복사';
          btn.classList.remove('copied');
        }, 1200);
      },
      () => {
        btn.textContent = '실패';
        setTimeout(() => { btn.textContent = '복사'; }, 1200);
      },
    );
  });
}
