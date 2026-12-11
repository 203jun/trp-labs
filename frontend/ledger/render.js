// 장부 본문(마크다운, 형식 3) → 현황·이슈 카드 HTML. 장부 화면(ledger.js)과 종목상세 장부 패널(stock/ledger_panel.js) 공용.
// 형식이 조금 달라도 알아본 부분만 상자로, 나머지는 일반 글(mdHtml)로. 이슈를 못 찾으면 전체를 일반 글로.
import { mdHtml, inline } from '../common/md.js?v=2';

const esc = (s) => String(s ?? '').replace(/[&<>"']/g, c =>
  ({ '&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;', "'": '&#39;' }[c]));

const dedent = (lines, n = 2) => lines.map(l => l.replace(new RegExp(`^ {1,${n}}`), ''));
const RE_ISSUE = /^이슈\s*(\d+)\s*[.:)]?\s*(.*)$/;
const RE_Q = /^[-*]\s*\*\*Q\.?\*\*\s*(.*)$/;
const RE_SUM = /^\*\*요약\s*[:：]?\s*\*\*\s*[:：]?\s*(.*)$/;
const RE_DATES = /^\((처음[^)]*)\)$/;

// '## ' 단위로 자르고, 이슈 안에 끼어든 '### 업데이트 내역' 같은 소제목은 따로 뗀다
function splitSections(md) {
  const secs = [];
  let s = { level: 0, title: '', lines: [] };
  for (const line of md.replace(/\r\n/g, '\n').split('\n')) {
    const h2 = line.match(/^##\s+(.*)$/);
    const h3 = line.match(/^###\s+(.*)$/);
    if (h2) { secs.push(s); s = { level: 2, title: h2[1].trim(), lines: [] }; continue; }
    if (h3) { secs.push(s); s = { level: 3, title: h3[1].trim(), lines: [] }; continue; }
    s.lines.push(line);
  }
  secs.push(s);
  return secs.filter(x => x.title || x.lines.some(l => l.trim()));
}

// 현황: '- 확인된 것:' / '- 남은 질문:' 묶음을 두 칸으로
function statusHtml(lines) {
  const groups = [];
  let g = null;
  for (const l of lines) {
    const m = l.match(/^[-*]\s*(확인된 것|남은 질문)\s*[:：]\s*(.*)$/);
    if (m) { g = { name: m[1], lines: m[2].trim() ? [`- ${m[2].trim()}`] : [] }; groups.push(g); continue; }
    if (g) g.lines.push(l); else if (l.trim()) return `<div class="lg-md">${mdHtml(lines.join('\n'))}</div>`;
  }
  if (!groups.length) return `<div class="lg-md">${mdHtml(lines.join('\n'))}</div>`;
  return `<div class="lg-status-grid">${groups.map(x => `
    <div class="lg-status-col ${x.name === '남은 질문' ? 'open' : 'known'}">
      <div class="lg-status-label">${esc(x.name)}</div>
      <div class="lg-md">${mdHtml(dedent(x.lines).join('\n'))}</div>
    </div>`).join('')}</div>`;
}

function issueHtml(no, title, lines) {
  let dates = '', summary = [], pre = [], qs = [], q = null, inSum = false;
  for (const l of lines) {
    const t = l.trim();
    let m;
    if (!q && !dates && (m = t.match(RE_DATES))) { dates = m[1]; continue; }
    if ((m = l.match(RE_Q))) { q = { q: m[1], a: [] }; qs.push(q); inSum = false; continue; }
    if (q) { q.a.push(l); continue; }
    if ((m = t.match(RE_SUM))) { summary.push(m[1]); inSum = true; continue; }
    if (inSum && t) { summary.push(t); continue; }
    inSum = false;
    pre.push(l);
  }
  const qa = qs.map(x => `
    <div class="lg-qa">
      <div class="lg-qa-q"><span class="lg-qa-badge">Q</span><span>${inline(x.q)}</span></div>
      <div class="lg-qa-a lg-md">${mdHtml(dedent(x.a).join('\n'))}</div>
    </div>`).join('');
  return `<article class="lg-issue" id="issue-${no}">
    <div class="lg-issue-head">
      <span class="lg-issue-no">${esc(no)}</span>
      <h4>${inline(title)}</h4>
    </div>
    ${dates ? `<div class="lg-issue-dates">${esc(dates)}</div>` : ''}
    ${summary.length ? `<div class="lg-issue-sum"><span>요약</span><div>${inline(summary.join(' '))}</div></div>` : ''}
    ${pre.some(l => l.trim()) ? `<div class="lg-md">${mdHtml(pre.join('\n'))}</div>` : ''}
    ${qs.length ? `<details class="lg-qa-box"><summary>문답 ${qs.length}개</summary>${qa}</details>` : ''}
  </article>`;
}

export function renderLedger(md) {
  const secs = splitSections(md || '');
  const issues = secs.filter(s => s.level === 2 && RE_ISSUE.test(s.title));
  if (!issues.length) return { html: `<div class="lg-md">${mdHtml(md)}</div>`, issues: 0 };   // 형식을 못 알아봄
  const out = [];
  let meta = [];
  for (const s of secs) {
    const m = s.level === 2 && s.title.match(RE_ISSUE);
    if (m) { out.push(issueHtml(m[1], m[2] || `이슈 ${m[1]}`, s.lines)); continue; }
    if (s.level === 2 && s.title === '장부') {         // 머리: '- 종목:', '- 업데이트:'
      meta = s.lines.filter(l => /^[-*]\s*[^:]{1,10}:/.test(l.trim()))
        .map(l => l.trim().replace(/^[-*]\s*/, ''));
      const rest = s.lines.filter(l => !/^[-*]\s*[^:]{1,10}:/.test(l.trim()) && !/^\s*---\s*$/.test(l));
      if (rest.some(l => l.trim())) out.push(`<div class="lg-md">${mdHtml(rest.join('\n'))}</div>`);
      continue;
    }
    const body = s.lines.filter(l => !/^\s*---\s*$/.test(l));
    if (s.title === '현황') {
      out.push(`<section class="lg-status"><h4>현황</h4>${statusHtml(body)}</section>`);
      out.push(`<div class="lg-toc"><b>이슈 ${issues.length}</b>${issues.map(i => {
        const [, no, t] = i.title.match(RE_ISSUE);
        return `<a href="#issue-${no}" data-issue="${esc(no)}" title="${esc(t)}"><span class="n">${esc(no)}</span><span class="t">${inline(t)}</span></a>`;
      }).join('')}</div>`);
      continue;
    }
    if (!s.title && !body.some(l => l.trim())) continue;
    const cls = s.title === '업데이트 내역' ? 'lg-extra log' : 'lg-extra';
    out.push(`<section class="${cls}">${s.title ? `<h4>${inline(s.title)}</h4>` : ''}<div class="lg-md">${mdHtml(body.join('\n'))}</div></section>`);
  }
  const head = meta.length ? `<div class="lg-meta">${meta.map(x => `<span>${inline(x)}</span>`).join('')}</div>` : '';
  return { html: head + out.join(''), issues: issues.length };
}

