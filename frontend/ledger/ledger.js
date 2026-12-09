// 장부 메뉴: 장부 = 종목마다 하나, 스터디(claude.ai '장부 마감'→'저장')로만 만든다.
// 장부 본문(마크다운)을 현황·이슈 카드로 그려 보여 준다(renderLedger) — 형식이 조금 달라도
// 알아본 부분만 상자로 그리고 나머지는 일반 글(mdHtml)로, 이슈를 못 찾으면 전체를 일반 글로 보여 준다.
// 연결 종목·이전 판·카드·HTML 자료. 주소: /ledger?id=3#issue-2 (장부·이슈)

import { confirmDelete } from '../common/confirm_delete.js?v=1';
import { cardHtml } from '../common/card_view.js?v=1';

const $ = (id) => document.getElementById(id);
const esc = (s) => String(s ?? '').replace(/[&<>"']/g, c =>
  ({ '&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;', "'": '&#39;' }[c]));
const when = (iso) => !iso ? '' : new Date(iso).toLocaleString('sv-SE',
  { timeZone: 'Asia/Seoul', year: 'numeric', month: '2-digit', day: '2-digit', hour: '2-digit', minute: '2-digit' });
const api = async (url, opt) => {
  const r = await fetch(url, opt);
  const d = await r.json().catch(() => ({}));
  if (!r.ok) throw new Error(d.detail || `오류 ${r.status}`);
  return d;
};
const json = (method, body) => ({ method, headers: { 'Content-Type': 'application/json' },
                                  body: JSON.stringify(body) });

const PANELS = ['lg-welcome', 'lg-view'];
const show = (id) => PANELS.forEach(p => { $(p).hidden = p !== id; });

let ledgers = [];      // 목록
let cur = null;        // 보고 있는 장부 {id, target, raw, stocks, versions, html, card, …}

// ==================== 목록 ====================
function renderList() {
  const q = $('lg-find').value.trim().toLowerCase();
  const rows = ledgers.filter(l => !q || l.target.toLowerCase().includes(q) || l.codes.some(c => c.includes(q)));
  if (!rows.length) {
    $('lg-list').innerHTML = `<div class="lg-empty">${ledgers.length ? '맞는 장부가 없습니다'
      : '아직 장부가 없습니다. 종목상세의 [스터디]로 시작하세요.'}</div>`;
    return;
  }
  $('lg-list').innerHTML = rows.map(l => `
    <button type="button" class="lg-item${cur && cur.id === l.id ? ' active' : ''}" data-id="${l.id}">
      <div class="t"${l.codes[0] ? ` data-tc="${esc(l.codes[0])}"` : ''}>${esc(l.target)}</div>
      <div class="u">이슈 ${l.items}${l.organized_at ? ` · ${esc(l.organized_at)}` : ''}${l.updated_by ? ` · ${esc(l.updated_by)}` : ''}${l.has_card ? ' · <span class="lg-has-card">카드</span>' : ''}</div>
    </button>`).join('');
}

async function loadList() {
  ledgers = await api('/api/ledgers').catch(() => []);
  renderList();
}

$('lg-list').addEventListener('click', (e) => {
  const b = e.target.closest('.lg-item');
  if (b) openLedger(+b.dataset.id);
});
$('lg-find').addEventListener('input', renderList);

// ==================== 마크다운 → HTML (일반 글) ====================
// AI 가 쓴 글이라 HTML 은 모두 이스케이프하고, <details><summary> 접기만 되살린다.
const inline = (t) => esc(t)
  .replace(/\*\*(.+?)\*\*/g, '<b>$1</b>')
  .replace(/`([^`]+)`/g, '<code>$1</code>')
  .replace(/(https?:\/\/[^\s<]+[^\s<.,)])/g, '<a href="$1" target="_blank" rel="noopener noreferrer">$1</a>');

function mdHtml(md) {
  const out = [];
  const list = [];        // 열린 목록 [{depth, tag}]
  let para = [];
  const flushPara = () => { if (para.length) { out.push(`<p>${para.join('<br>')}</p>`); para = []; } };
  const closeLists = (depth = -1) => {
    while (list.length && list[list.length - 1].depth > depth) out.push(`</li></${list.pop().tag}>`);
  };
  for (const raw of (md || '').replace(/\r\n/g, '\n').split('\n')) {
    const line = raw.replace(/\s+$/, '');
    const det = line.trim().match(/^<details>\s*<summary>(.*?)<\/summary>(.*)$/i);
    if (det) {
      flushPara(); closeLists();
      out.push(`<details class="lg-md-det"><summary>${inline(det[1])}</summary>`);
      const body = det[2].replace(/<\/details>\s*$/i, '');
      if (body.trim()) out.push(`<p>${inline(body)}</p>`);
      if (/<\/details>\s*$/i.test(det[2])) out.push('</details>');
      continue;
    }
    if (/^\s*<\/details>\s*$/i.test(line)) { flushPara(); closeLists(); out.push('</details>'); continue; }
    if (!line.trim()) { flushPara(); continue; }
    const h = line.match(/^(#{1,4})\s+(.*)$/);
    if (h) { flushPara(); closeLists(); const n = Math.min(h[1].length + 2, 6);
             out.push(`<h${n} class="lg-md-h">${inline(h[2])}</h${n}>`); continue; }
    if (/^\s*(---|\*\*\*)\s*$/.test(line)) { flushPara(); closeLists(); out.push('<hr>'); continue; }
    const li = line.match(/^(\s*)(?:([-*])|(\d+)[.)])\s+(.*)$/);
    if (li) {
      flushPara();
      const depth = li[1].length, tag = li[2] ? 'ul' : 'ol';
      const top = list[list.length - 1];
      if (!top || depth > top.depth) {
        out.push(`<${tag}${tag === 'ol' ? ` start="${li[3]}"` : ''}><li>`); list.push({ depth, tag });
      } else {
        closeLists(depth);
        const t = list[list.length - 1];
        if (t && t.depth === depth && t.tag === tag) out.push('</li><li>');
        else { closeLists(depth - 1); out.push(`<${tag}><li>`); list.push({ depth, tag }); }
      }
      out.push(inline(li[4]));
      continue;
    }
    if (list.length && /^\s+/.test(line)) { out.push(`<br>${inline(line.trim())}`); continue; }
    closeLists(); para.push(inline(line.trim()));
  }
  flushPara(); closeLists();
  return out.join('');
}

// ==================== 장부 본문 → 현황·이슈 카드 ====================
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

function renderLedger(md) {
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

function renderItems() {
  const r = renderLedger(cur.raw);
  $('lg-items').innerHTML = r.html;
  $('lg-count').textContent = r.issues ? `이슈 ${r.issues}` : '';
  $('lg-expand').hidden = !r.issues;
  $('lg-expand').textContent = '문답 모두 펼치기';
}

function openIssue(no, smooth = true) {
  const el = document.getElementById(`issue-${no}`);
  if (!el) return;
  const d = el.querySelector('.lg-qa-box');
  if (d) d.open = true;
  el.scrollIntoView({ behavior: smooth ? 'smooth' : 'auto', block: 'start' });
  el.classList.remove('flash'); void el.offsetWidth; el.classList.add('flash');
}
$('lg-items').addEventListener('click', (e) => {
  const a = e.target.closest('a[data-issue]');
  if (!a) return;
  e.preventDefault();
  history.replaceState(null, '', `${location.pathname}${location.search}#issue-${a.dataset.issue}`);
  openIssue(a.dataset.issue);
});
$('lg-expand').addEventListener('click', () => {
  const all = [...$('lg-items').querySelectorAll('.lg-qa-box')];
  const open = !all.every(d => d.open);
  all.forEach(d => { d.open = open; });
  $('lg-expand').textContent = open ? '문답 모두 접기' : '문답 모두 펼치기';
});

// ---------- 판 (최신 / 이전 판) ----------
function renderVersions() {
  const vs = cur.versions || [];
  const sel = $('lg-ver');
  sel.hidden = !vs.length;
  sel.innerHTML = `<option value="">최신 · ${esc(when(cur.updated_at))}${cur.updated_by ? ` (${esc(cur.updated_by)})` : ''}</option>`
    + vs.map((v, i) => `<option value="${v.id}">이전 ${vs.length - i}판 · ${esc(when(v.saved_at))}${v.saved_by ? ` (${esc(v.saved_by)})` : ''}</option>`).join('');
  sel.value = cur.viewing || '';
  $('lg-old-note').hidden = !cur.viewing;
  $('lg-old-note').textContent = cur.viewing ? '이전 판을 보고 있습니다. 최신 장부는 위 목록에서 [최신]을 고르세요.' : '';
}
$('lg-ver').addEventListener('change', async (e) => {
  const v = e.target.value;
  try {
    const d = await api(`/api/ledgers/${cur.id}${v ? `?v=${v}` : ''}`);
    cur.raw = d.raw; cur.viewing = d.viewing || null;
    renderVersions(); renderItems();
  } catch (err) { alert(err.message); }
});

function renderStocks() {
  $('lg-stock-n').textContent = cur.stocks.length || '';
  $('lg-v-stocks').innerHTML = cur.stocks.map(s => `<span class="lg-chip">
    <a href="/stock?code=${esc(s.code)}" data-tc="${esc(s.code)}" title="종목상세로 이동">${esc(s.name || s.code)}<span class="code">${esc(s.code)}</span></a>
    <button type="button" data-code="${esc(s.code)}" title="연결 끊기">×</button></span>`).join('')
    || '<span class="lg-sub">아직 연결된 종목이 없습니다</span>';
}

async function openLedger(id, keepUrl = false) {
  try { cur = await api(`/api/ledgers/${id}`); } catch { return; }
  if (!keepUrl) history.replaceState(null, '', `/ledger?id=${id}`);
  show('lg-view');
  renderList();
  const code = cur.stocks[0] && cur.stocks[0].code;
  $('lg-v-title').innerHTML = `<span${code ? ` data-tc="${esc(code)}"` : ''}>${esc(cur.target)}</span>`;
  $('lg-v-meta').textContent = [
    cur.updated_at && `마지막 저장 ${when(cur.updated_at)}${cur.updated_by ? ` (${cur.updated_by})` : ''}`,
    cur.versions.length && `이전 판 ${cur.versions.length}개`].filter(Boolean).join(' · ');
  closePick();
  closeHtmlPaste();
  closeCardPaste();
  renderStocks();
  renderVersions();
  renderItems();
  renderHtmlBadge();
  const want = new URLSearchParams(location.search).get('tab');
  const issue = (location.hash.match(/^#issue-(\d+)$/) || [])[1];
  showTab(issue ? 'q' : (['html', 'card', 'q'].includes(want) ? want : 'q'));
  if (issue) openIssue(issue, false); else window.scrollTo({ top: 0 });
}

// [HTML 만들기]·[카드 만들기]: 프롬프트 본문에 이 장부의 변수를 채워 복사.
// {장부} = 이 장부 마크다운, {이름} = 로그인 아이디, {날짜} = 오늘, 고정값, {종목명}/{종목코드} = 연결 종목.
// 본문에 장부 자리가 없으면 맨 끝에 장부를 붙인다. 그 밖의 변수는 {이름} 그대로 남는다.
let me = '';
fetch('/api/me').then(r => r.ok ? r.json() : null).then(d => { me = (d && d.user && d.user.username) || ''; })
  .catch(() => {});

async function copyText(text) {
  try { await navigator.clipboard.writeText(text); return true; }
  catch {   // http 등 clipboard API 가 막힌 환경
    const ta = Object.assign(document.createElement('textarea'), { value: text });
    document.body.appendChild(ta); ta.select();
    const ok = document.execCommand('copy'); ta.remove(); return ok;
  }
}

// 프롬프트(key) 본문에 이 장부의 변수를 채워 복사. 장부 자리가 없으면 맨 끝에 장부를 붙인다.
async function copyPrompt(key, title, btn, doneLabel) {
  let prompt, vars, md, briefs = '';
  try {
    [prompt, vars, { text: md }] = await Promise.all([
      api(`/api/prompts/${key}`), api('/api/prompt-vars'), api(`/api/ledgers/${cur.id}/markdown`)]);
    // {리포트공시목록} 같은 briefs 변수가 본문에 있을 때만 가져온다
    const used = new Set([...(prompt.body || '').matchAll(/\{([^{}\n]{1,20})\}/g)].map(m => m[1]));
    if (vars.some(v => v.source === 'briefs' && used.has(v.name)))
      briefs = (await api(`/api/ledgers/${cur.id}/briefs`)).text;
  } catch (err) { alert(err.message); return false; }
  if (!(prompt.body || '').trim()) {
    alert(`프롬프트 메뉴의 '${title}' 본문이 비어 있습니다. 먼저 작성해 주세요.`);
    return false;
  }
  const src = Object.fromEntries(vars.map(v => [v.name, v]));
  // 종목명·종목코드: 연결 종목 전부 (여러 개면 쉼표, 없으면 -)
  const names = cur.stocks.map(s => s.name || s.code).join(', ') || '-';
  const codes = cur.stocks.map(s => s.code).join(', ') || '-';
  const val = (v) => ({
    login: me, today: new Date().toLocaleDateString('sv-SE', { timeZone: 'Asia/Seoul' }),
    fixed: v.value || '', ledger: md, briefs, stock_name: names, stock_code: codes,
  })[v.source];
  let hasLedger = false;
  let text = prompt.body.replace(/\{([^{}\n]{1,20})\}/g, (m, k) => {
    const v = src[k];
    if (!v) return m;
    if (v.source === 'ledger') hasLedger = true;
    const x = val(v);
    return x ? x : m;
  });
  if (!hasLedger) text = `${text.trimEnd()}\n\n${md}`;
  if (!(await copyText(text))) return false;
  const old = btn.textContent;
  btn.textContent = doneLabel; btn.classList.add('done');
  setTimeout(() => { btn.textContent = old; btn.classList.remove('done'); }, 2500);
  return true;
}


// [카드 만들기]: 프롬프트 '카드'에 장부·리포트공시목록을 채워 복사
$('lg-card-copy').addEventListener('click', async () => {
  if (await copyPrompt('card', '카드', $('lg-card-copy'), '복사됨 → claude.ai 에 붙여 넣기')) {
    showTab('card');
    openCardPaste();
  }
});

// [HTML 만들기]: 프롬프트 'HTML 자료'를 채워 복사하고, 결과를 붙여 넣을 수 있게 HTML 탭을 연다
$('lg-html-copy').addEventListener('click', async () => {
  if (await copyPrompt('html', 'HTML 자료', $('lg-html-copy'), '복사됨 → claude.ai 에 붙여 넣기')) {
    showTab('html');
    openHtmlPaste();
  }
});

// ---------- 탭: 장부 / 카드 / HTML 자료 ----------
let tab = 'q';
function showTab(t) {
  tab = t;
  $('lg-tabs').querySelectorAll('button').forEach(b => b.classList.toggle('on', b.dataset.tab === t));
  $('lg-tab-q').hidden = t !== 'q';
  $('lg-tab-html').hidden = t !== 'html';
  $('lg-tab-card').hidden = t !== 'card';
  if (cur) history.replaceState(null, '', `/ledger?id=${cur.id}${t !== 'q' ? `&tab=${t}` : (location.hash.startsWith('#issue-') ? location.hash : '')}`);
  if (t === 'html') renderHtml();
  if (t === 'card') renderCard();
}
$('lg-tabs').addEventListener('click', (e) => {
  const b = e.target.closest('button[data-tab]');
  if (b) showTab(b.dataset.tab);
});

// ---------- HTML 자료 ----------
const htmlUrl = (v) => `/api/ledgers/${cur.id}/html${v ? `?v=${v}` : ''}`;

function renderHtmlBadge() {
  $('lg-html-badge').textContent = cur.html ? '●' : '';
  $('lg-card-badge').textContent = cur.card ? '●' : '';
}

async function renderHtml(v = null) {
  const h = cur.html;
  $('lg-html-empty').hidden = !!h;
  $('lg-html-bar').hidden = !h;
  $('lg-html-wrap').hidden = !h;
  if (!h) { openHtmlPaste(); return; }
  $('lg-html-info').textContent = `저장 ${when(h.saved_at)}${h.saved_by ? ` (${h.saved_by})` : ''}`
    + ` · ${Math.round(h.size / 1024)}KB`;
  const url = htmlUrl(v);
  $('lg-html-frame').src = `${url}${url.includes('?') ? '&' : '?'}t=${Date.now()}`;
  const sel = $('lg-html-ver');
  sel.hidden = h.versions < 2;
  if (h.versions >= 2 && !v) {
    const vs = await api(`/api/ledgers/${cur.id}/html/versions`).catch(() => []);
    sel.innerHTML = vs.map((x, i) => `<option value="${i ? x.id : ''}">${i ? '이전 판' : '최신'} · ${when(x.saved_at)}</option>`).join('');
  }
}
$('lg-html-ver').addEventListener('change', (e) => renderHtml(e.target.value || null));

function openHtmlPaste() {
  $('lg-html-paste').hidden = false;
  $('lg-html-cancel').hidden = !cur.html;
  $('lg-html-msg').textContent = '';
  $('lg-html-text').focus();
}
function closeHtmlPaste() {
  $('lg-html-paste').hidden = true;
  $('lg-html-text').value = '';
}
$('lg-html-cancel').addEventListener('click', closeHtmlPaste);
$('lg-html-save').addEventListener('click', async () => {
  const btn = $('lg-html-save');
  btn.disabled = true;
  try {
    const r = await api(`/api/ledgers/${cur.id}/html`, json('PUT', { html: $('lg-html-text').value }));
    cur.html = r.html;
    closeHtmlPaste();
    renderHtmlBadge();
    renderHtml();
  } catch (err) {
    $('lg-html-msg').textContent = err.message;
  } finally { btn.disabled = false; }
});

// ---------- 카드 (프롬프트 '카드' 결과) ----------
async function renderCard(v = null) {
  const c = cur.card;
  $('lg-card-empty').hidden = !!c;
  $('lg-card-bar').hidden = !c;
  if (!c) { $('lg-card-body').innerHTML = ''; openCardPaste(); return; }
  let d;
  try { d = await api(`/api/ledgers/${cur.id}/card${v ? `?v=${v}` : ''}`); }
  catch (err) { $('lg-card-body').innerHTML = `<div class="lg-msg">${esc(err.message)}</div>`; return; }
  $('lg-card-info').textContent = `저장 ${when(d.saved_at)}${d.saved_by ? ` (${d.saved_by})` : ''}`;
  const sel = $('lg-card-ver');
  sel.hidden = d.versions.length < 2;
  if (!v) sel.innerHTML = d.versions.map((x, i) =>
    `<option value="${i ? x.id : ''}">${i ? '이전 판' : '최신'} · 기준일 ${esc(x.as_of || '-')} · ${when(x.saved_at)}</option>`).join('');
  $('lg-card-body').innerHTML = cardHtml(d);
}
$('lg-card-ver').addEventListener('change', (e) => renderCard(e.target.value || null));

function openCardPaste() {
  $('lg-card-paste').hidden = false;
  $('lg-card-new').hidden = true;
  $('lg-card-cancel').hidden = !cur.card;
  $('lg-card-msg').textContent = '';
  $('lg-card-text').focus();
}
function closeCardPaste() {
  $('lg-card-paste').hidden = true;
  $('lg-card-new').hidden = false;
  $('lg-card-text').value = '';
}
$('lg-card-new').addEventListener('click', openCardPaste);
$('lg-card-cancel').addEventListener('click', closeCardPaste);
$('lg-card-save').addEventListener('click', async () => {
  const btn = $('lg-card-save');
  btn.disabled = true;
  try {
    const r = await api(`/api/ledgers/${cur.id}/card`, json('PUT', { text: $('lg-card-text').value }));
    cur.card = r.card;
    closeCardPaste();
    renderHtmlBadge();
    renderCard();
  } catch (err) {
    $('lg-card-msg').textContent = err.message;
  } finally { btn.disabled = false; }
});

$('lg-del').addEventListener('click', async () => {
  if (!(await confirmDelete('장부 삭제',
      `'${cur.target}' 장부와 이전 판 ${cur.versions.length}개, 카드·HTML 자료가 모두 지워집니다.`))) return;
  await api(`/api/ledgers/${cur.id}`, { method: 'DELETE' });
  cur = null;
  history.replaceState(null, '', '/ledger');
  show('lg-welcome');
  loadList();
});

// ---------- 연결 종목 ----------
$('lg-v-stocks').addEventListener('click', async (e) => {
  const b = e.target.closest('button[data-code]');
  if (!b) return;
  await api(`/api/ledgers/${cur.id}/stocks/${b.dataset.code}`, { method: 'DELETE' });
  cur.stocks = cur.stocks.filter(s => s.code !== b.dataset.code);
  renderStocks(); loadList();
});

// [+ 종목 추가] → 검색칸 열기. 결과 클릭(또는 Enter = 첫 결과)으로 연결, Esc·닫기로 닫음
function openPick() {
  $('lg-pick').hidden = false;
  $('lg-stock-add').hidden = true;
  $('lg-stock-q').focus();
}
function closePick() {
  $('lg-pick').hidden = true;
  $('lg-stock-add').hidden = false;
  $('lg-stock-q').value = '';
  $('lg-stock-dd').hidden = true;
}
$('lg-stock-add').addEventListener('click', openPick);
$('lg-stock-close').addEventListener('click', closePick);

let searchTimer = null;
$('lg-stock-q').addEventListener('input', () => {
  clearTimeout(searchTimer);
  const q = $('lg-stock-q').value.trim();
  if (!q) { $('lg-stock-dd').hidden = true; return; }
  searchTimer = setTimeout(async () => {
    const rows = await api(`/api/stocks/search?q=${encodeURIComponent(q)}&limit=8`).catch(() => []);
    if ($('lg-stock-q').value.trim() !== q) return;   // 그 사이 더 입력했으면 버림
    const linked = new Set(cur.stocks.map(s => s.code));
    $('lg-stock-dd').innerHTML = rows.map(r => `<div data-code="${esc(r.code)}" data-name="${esc(r.name)}"
      class="${linked.has(r.code) ? 'linked' : ''}">${esc(r.name)}<span>${esc(r.code)} ${esc(r.market || '')}</span></div>`).join('')
      || '<div class="lg-sub">검색 결과가 없습니다</div>';
    $('lg-stock-dd').hidden = false;
  }, 200);
});
$('lg-stock-q').addEventListener('keydown', (e) => {
  if (e.key === 'Escape') closePick();
  if (e.key === 'Enter') {
    e.preventDefault();
    const first = $('lg-stock-dd').querySelector('div[data-code]:not(.linked)');
    if (first && !$('lg-stock-dd').hidden) addStock(first);
  }
});
async function addStock(d) {
  await api(`/api/ledgers/${cur.id}/stocks/${d.dataset.code}`, { method: 'PUT' });
  if (!cur.stocks.some(s => s.code === d.dataset.code)) cur.stocks.push({ code: d.dataset.code, name: d.dataset.name });
  closePick();
  renderStocks(); loadList();
}
$('lg-stock-dd').addEventListener('click', (e) => {
  const d = e.target.closest('div[data-code]');
  if (d && !d.classList.contains('linked')) addStock(d);
});
document.addEventListener('click', (e) => {
  if (!e.target.closest('.lg-stocks')) $('lg-stock-dd').hidden = true;
});

// ==================== 시작 ====================
(async () => {
  await loadList();
  const p = new URLSearchParams(location.search);
  if (p.get('id')) openLedger(+p.get('id'), true);   // 주소의 &tab=·#issue- 유지
})();
