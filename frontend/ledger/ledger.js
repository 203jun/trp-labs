// 장부 메뉴: 새 장부 추가 · 장부 보기(질문 카드·숫자 표·연결 종목) · 장부 갱신하기(프롬프트 복사) · 갱신본 붙여넣기(합치기).
// 주소: /ledger?id=3#q-12 (장부·질문), /ledger?view=new (새 장부 추가)

import { confirmDelete } from '../common/confirm_delete.js?v=1';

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

const PANELS = ['lg-welcome', 'lg-import', 'lg-view'];
const show = (id) => PANELS.forEach(p => { $(p).hidden = p !== id; });
const KIND_ORDER = ['종목', '섹터', '시황'];

let ledgers = [];      // 목록
let cur = null;        // 보고 있는 장부 {id, …, items}
let kindFilter = '';

// ==================== 목록 ====================
function renderList() {
  const q = $('lg-find').value.trim().toLowerCase();
  const rows = ledgers.filter(l => (!kindFilter || l.kind === kindFilter)
                                   && (!q || l.target.toLowerCase().includes(q)));
  if (!rows.length) {
    $('lg-list').innerHTML = `<div class="lg-empty">${ledgers.length ? '맞는 장부가 없습니다'
      : '아직 장부가 없습니다. + 새 장부 추가로 시작하세요.'}</div>`;
    return;
  }
  const kinds = [...KIND_ORDER, ...new Set(rows.map(r => r.kind).filter(k => !KIND_ORDER.includes(k)))];
  $('lg-list').innerHTML = kinds.map(k => {
    const g = rows.filter(r => r.kind === k);
    if (!g.length) return '';
    return `<div class="lg-group-head">${esc(k)} ${g.length}</div>` + g.map(l => `
      <button type="button" class="lg-item${cur && cur.id === l.id ? ' active' : ''}" data-id="${l.id}">
        <div class="t">${esc(l.target)}</div>
        <div class="u">질문 ${l.items}${l.tracked ? ` · ★ ${l.tracked}` : ''}${l.organized_at ? ` · ${esc(l.organized_at)}` : ''}</div>
      </button>`).join('');
  }).join('');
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
$('lg-kinds').addEventListener('click', (e) => {
  const b = e.target.closest('button');
  if (!b) return;
  kindFilter = b.dataset.kind;
  $('lg-kinds').querySelectorAll('button').forEach(x => x.classList.toggle('on', x === b));
  renderList();
});

// ==================== 새 장부 추가 / 갱신본 붙여넣기 ====================
// target = null 이면 새 장부 추가(처음 만드는 장부만), 장부 객체면 그 장부에 갱신본 합치기
let previewOk = false;
let target = null;
function openImport(ledger = null) {
  target = ledger;
  $('lg-text').value = '';
  resetPreview();
  show('lg-import');
  $('lg-imp-cancel').hidden = !target;
  if (target) {
    $('lg-imp-title').textContent = `갱신본 붙여넣기 — [${target.kind}] ${target.target}`;
    $('lg-imp-sub').textContent = '이 장부에 합칩니다: 새 질문은 추가, 같은 질문(또는 \'구분: 갱신: 예전 질문\')은 갱신, '
      + '붙여 넣지 않은 질문은 그대로. 갱신본에 처음 보는 대상이 함께 있으면 새 장부로 추가되고, 다른 기존 장부는 저장되지 않습니다.';
  } else {
    cur = null; renderList();
    history.replaceState(null, '', '/ledger?view=new');
    $('lg-imp-title').textContent = '새 장부 추가';
    $('lg-imp-sub').textContent = '처음 만드는 장부를 붙여 넣습니다 (여러 개 가능). 이미 있는 장부는 그 장부의 [갱신본 붙여넣기]를 쓰세요.';
  }
  $('lg-text').focus();
}
$('lg-new').addEventListener('click', () => openImport());
$('lg-reimport').addEventListener('click', () => openImport(cur));
$('lg-imp-cancel').addEventListener('click', () => { if (target) openLedger(target.id); });
$('lg-text').addEventListener('input', resetPreview);
const importBody = (dry) => ({ text: $('lg-text').value, dry_run: dry,
                               mode: target ? 'update' : 'new', ledger_id: target ? target.id : null });

function resetPreview() {
  previewOk = false;
  $('lg-save').disabled = true;
  $('lg-preview-out').innerHTML = '';
}

function renderPreview(d) {
  const name = (l) => `${esc(l.target)}${l.codes.length ? ` <span class="lg-sub">(${l.codes.join(', ')} 연결)</span>` : ''}`;
  const result = (l, ok) => l.error ? `<span class="err">${esc(l.error)}</span>`
    : `<span class="new">${ok}</span>${l.warn ? `<div class="over">${esc(l.warn)}</div>` : ''}`;
  if (target) {   // 갱신본: 묶음별(이 장부에 합침 / 새 장부) + 질문별 처리
    const rows = d.ledgers.map(l => {
      const what = l.role === 'merge'
        ? `새 질문 ${l.new} · 갱신 ${l.updated} · 그대로 ${l.kept}`
        : `새 장부 · 질문 ${l.items}`;
      return `<tr><td>${esc(l.kind)}</td><td>${name(l)}</td><td>${what}</td>
        <td>${result(l, l.role === 'merge' ? '이 장부에 합치기' : '새 장부 추가')}</td></tr>`;
    }).join('');
    const merge = d.ledgers.find(l => l.role === 'merge' && l.detail);
    const detail = merge ? `<div class="lg-plan"><b>질문별 처리</b><ul>${merge.detail.map(x => `
      <li class="${x.warn ? 'warn' : ''}"><span class="act ${x.act === '갱신' ? 'up' : 'nw'}">${x.act}</span>
        ${esc(x.q)}${x.to ? `<div class="to">→ 기존 질문: ${esc(x.to)}</div>` : ''}
        ${x.warn ? `<div class="w">${esc(x.warn)}</div>` : ''}</li>`).join('')}</ul></div>` : '';
    $('lg-preview-out').innerHTML = `<table class="lg-prev"><thead><tr><th>종류</th><th>대상</th><th>내용</th>
      <th>저장하면</th></tr></thead><tbody>${rows}</tbody></table>
      ${d.no_base ? `<div class="lg-note">이 장부(${esc(target.target)})에 합칠 묶음이 없습니다 — 다른 대상만 새 장부로 추가됩니다.</div>` : ''}
      ${detail}`;
    return;
  }
  $('lg-preview-out').innerHTML = `<table class="lg-prev"><thead><tr><th>종류</th><th>대상</th><th>질문</th>
    <th>숫자</th><th>★</th><th>저장하면</th></tr></thead><tbody>${d.ledgers.map(l => `<tr>
    <td>${esc(l.kind)}</td><td>${name(l)}</td><td>${l.items}</td><td>${l.numbers}</td><td>${l.tracked}</td>
    <td>${result(l, '새로 만들기')}</td></tr>`).join('')}</tbody></table>`;
}

$('lg-preview').addEventListener('click', async () => {
  resetPreview();
  try {
    const d = await api('/api/ledgers/import', json('POST', importBody(true)));
    renderPreview(d);
    previewOk = !d.ledgers.some(l => l.error);
    $('lg-save').disabled = !previewOk;
  } catch (err) {
    $('lg-preview-out').innerHTML = `<div class="lg-msg">${esc(err.message)}</div>`;
  }
});

$('lg-save').addEventListener('click', async () => {
  if (!previewOk) return;
  $('lg-save').disabled = true;
  try {
    const d = await api('/api/ledgers/import', json('POST', importBody(false)));
    if (!d.saved) { renderPreview(d); return; }
    $('lg-text').value = '';
    resetPreview();
    await loadList();
    openLedger(d.ids[0]);
  } catch (err) {
    $('lg-preview-out').insertAdjacentHTML('beforeend', `<div class="lg-msg">${esc(err.message)}</div>`);
    $('lg-save').disabled = false;
  }
});

// ==================== 장부 보기 ====================
// '설명' 하위 목록(들여쓰기 2칸 = 한 단계) → 중첩 <ul>
function nestedList(text) {
  let html = '', depth = 0;
  for (const raw of (text || '').split('\n')) {
    if (!raw.trim()) continue;
    const indent = Math.floor((raw.length - raw.trimStart().length) / 2) + 1;
    const line = raw.trim();
    const bullet = line.startsWith('- ');
    while (depth < indent) { html += '<ul>'; depth++; }
    while (depth > indent) { html += '</ul>'; depth--; }
    html += `<li${bullet ? '' : ' class="plain"'}>${esc(bullet ? line.slice(2) : line)}</li>`;
  }
  while (depth-- > 0) html += '</ul>';
  return html;
}

const gradeCls = (g) => g === '1급' ? 'g1' : g === '3급' ? 'g3' : g === '계산' ? 'gc' : '';
// 숫자 표는 기본으로 접어 둔다 (클릭하면 펼침). '모두 펼치기'로도 열리지 않는다.
function numbersTable(nums) {
  if (!nums.length) return '';
  return `<details class="lg-f lg-nums-box"><summary>숫자 ${nums.length}</summary><div class="lg-nums-wrap"><table class="lg-nums">
    <thead><tr><th>항목</th><th>값</th><th>기준일</th><th>출처</th><th>등급</th><th>검증</th></tr></thead><tbody>
    ${nums.map(n => `<tr><td>${esc(n.label)}</td><td class="v">${esc(n.value)}</td><td class="nw">${esc(n.as_of)}</td>
      <td>${esc(n.source)}</td><td>${n.grade ? `<span class="lg-g ${gradeCls(n.grade)}">${esc(n.grade)}</span>` : ''}</td>
      <td>${n.verify && n.verify !== '-' ? `<span class="lg-unv">${esc(n.verify)}</span>` : ''}</td></tr>`).join('')}
    </tbody></table></div></details>`;
}

const tracked = (it) => (it.track || '').startsWith('★');
const trackText = (t) => (t || '').replace(/^★\s*/, '').replace(/^\((?:볼 것:\s*)?/, '').replace(/\)$/, '');
const field = (label, text) => text ? `<div class="lg-f"><b>${label}</b>${esc(text)}</div>` : '';

function itemCard(it) {
  const st = it.status || '';
  const stCls = st === '해결' ? 'st-해결' : st.includes('일부') ? 'st-일부' : '';
  const rev = it.revision && it.revision !== '신규' ? it.revision : '';
  const nDetail = (it.detail || '').split('\n').filter(l => l.trim()).length;
  const extra = Object.entries(it.extra || {}).map(([k, v]) => field(esc(k), v)).join('');
  return `<article class="lg-q" id="q-${it.id}">
    <div class="lg-q-head">${it.importance ? `<span class="lg-imp${it.importance === '핵심' ? ' core' : ''}">${esc(it.importance)}</span>` : ''}
      <span>Q. ${esc(it.question)}</span></div>
    <div class="lg-tags">
      ${it.topic ? `<span class="lg-tag">${esc(it.topic)}</span>` : ''}
      ${st ? `<span class="lg-tag ${stCls}">${esc(st)}</span>` : ''}
      ${tracked(it) ? '<span class="lg-tag star" title="추적 중">★</span>' : ''}
      ${rev ? `<span class="lg-tag rev" title="${esc(rev)}">갱신</span>` : ''}
      ${it.q_date ? `<span class="lg-tag">${esc(it.q_date)}</span>` : ''}
    </div>
    ${it.conclusion ? `<div class="lg-concl">${esc(it.conclusion)}</div>` : ''}
    <details>
      <summary>자세히 — 의미${nDetail ? ` · 설명 ${nDetail}줄` : ''}${it.numbers.length ? ` · 숫자 ${it.numbers.length}` : ''}</summary>
      <div class="lg-more">
      ${field('의미', it.meaning)}
      ${tracked(it) ? field('★ 추적 — 볼 것', trackText(it.track)) : ''}
      ${it.detail ? `<div class="lg-f"><b>설명</b>${nestedList(it.detail)}</div>` : ''}
      ${it.unverified && it.unverified.trim() !== '-' ? field('확인 안 됨', it.unverified) : ''}
      ${numbersTable(it.numbers)}
      ${extra}
      ${rev ? field('구분', rev) : ''}
      </div>
    </details>
  </article>`;
}

function renderItems() {
  const topic = $('lg-f-topic').value, core = $('lg-f-core').checked, onlyTrack = $('lg-f-track').checked;
  const rows = cur.items.filter(it => (!topic || it.topic === topic)
    && (!core || it.importance === '핵심') && (!onlyTrack || tracked(it)));
  $('lg-count').textContent = `질문 ${rows.length} / ${cur.items.length}`;
  $('lg-items').innerHTML = rows.map(itemCard).join('') || '<div class="lg-empty">조건에 맞는 질문이 없습니다</div>';
  $('lg-expand').textContent = '모두 펼치기';
}

function renderStocks() {
  $('lg-stock-n').textContent = cur.stocks.length || '';
  $('lg-v-stocks').innerHTML = cur.stocks.map(s => `<span class="lg-chip">
    <a href="/stock?code=${esc(s.code)}" data-tc="${esc(s.code)}" title="종목상세로 이동">${esc(s.name || s.code)}<span class="code">${esc(s.code)}</span></a>
    <button type="button" data-code="${esc(s.code)}" title="연결 끊기">×</button></span>`).join('')
    || '<span class="lg-sub">아직 연결된 종목이 없습니다</span>';
}

async function openLedger(id, qid, keepTab = false) {
  try { cur = await api(`/api/ledgers/${id}`); } catch { return; }
  if (!keepTab) history.replaceState(null, '', `/ledger?id=${id}${qid ? `#q-${qid}` : ''}`);
  show('lg-view');
  renderList();
  $('lg-v-kind').textContent = cur.kind;
  $('lg-v-kind').className = `lg-kind k-${cur.kind}`;
  $('lg-v-title').textContent = cur.target;
  $('lg-v-meta').textContent = [
    cur.authors && `작성 ${cur.authors}`, cur.organized_at && `정리일 ${cur.organized_at}`,
    cur.updated_at && `저장 ${when(cur.updated_at)}${cur.updated_by ? ` (${cur.updated_by})` : ''}`,
    cur.versions && `이전 원문 ${cur.versions}개 보관`].filter(Boolean).join(' · ');
  const topics = [...new Set(cur.items.map(i => i.topic).filter(Boolean))];
  $('lg-f-topic').innerHTML = '<option value="">주제 전체</option>'
    + topics.map(t => `<option>${esc(t)}</option>`).join('');
  $('lg-f-core').checked = $('lg-f-track').checked = false;
  closePick();
  closeHtmlPaste();
  closeCardPaste();
  renderStocks();
  renderItems();
  renderHtmlBadge();
  // 탭: 주소의 tab= → 없으면 카드가 있을 때 카드, 아니면 질문 카드 (질문 주소 #q- 는 질문 카드)
  const want = new URLSearchParams(location.search).get('tab');
  showTab(qid ? 'q' : (['html', 'card', 'q'].includes(want) ? want : (cur.card ? 'card' : 'q')));
  if (qid) {
    const el = document.getElementById(`q-${qid}`);
    if (el) {
      el.querySelector(':scope > details').open = true;
      el.scrollIntoView({ behavior: 'smooth', block: 'start' });
      el.classList.add('flash');
    }
  } else {
    window.scrollTo({ top: 0 });
  }
}

['lg-f-topic', 'lg-f-core', 'lg-f-track'].forEach(id => $(id).addEventListener('change', renderItems));
$('lg-expand').addEventListener('click', () => {
  const all = [...$('lg-items').querySelectorAll('.lg-q > details')];   // 숫자 표(안쪽 details)는 그대로 접힘
  const open = !all.every(d => d.open);
  all.forEach(d => { d.open = open; });
  $('lg-expand').textContent = open ? '모두 접기' : '모두 펼치기';
});

// [장부 갱신하기]: 프롬프트 메뉴의 '갱신 시작'(key=update_start) 본문에 변수를 채워 복사.
// {장부} = 이 장부 마크다운, {이름} = 로그인 아이디, {날짜} = 오늘, 고정값, {종목명}/{종목코드} = 연결 종목이 하나일 때.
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
  // 장부 갱신할 때: 최신 카드의 '장부와 달라진 것'을 붙여 갱신하며 장부에 반영하게 한다
  if (key === 'update_start' && cur.card && cur.card.changes.length) {
    text = `${text.trimEnd()}\n\n최근 카드(기준일 ${cur.card.as_of || '-'})에서 확인한 '장부와 달라진 것'이다.\n`
      + `이번 갱신 때 관련 질문에 반영한다. 형식은 장부 내용 | 지금 자료 | 출처.\n`
      + cur.card.changes.map(c => `- ${c}`).join('\n');
  }
  if (!(await copyText(text))) return false;
  const old = btn.textContent;
  btn.textContent = doneLabel; btn.classList.add('done');
  setTimeout(() => { btn.textContent = old; btn.classList.remove('done'); }, 2500);
  return true;
}

$('lg-update').addEventListener('click', () =>
  copyPrompt('update_start', '갱신 시작', $('lg-update'), '복사됨 → claude.ai 에 붙여 넣기'));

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

// ---------- 탭: 질문 카드 / HTML 자료 ----------
let tab = 'q';
function showTab(t) {
  tab = t;
  $('lg-tabs').querySelectorAll('button').forEach(b => b.classList.toggle('on', b.dataset.tab === t));
  $('lg-tab-q').hidden = t !== 'q';
  $('lg-tab-html').hidden = t !== 'html';
  $('lg-tab-card').hidden = t !== 'card';
  if (cur) history.replaceState(null, '', `/ledger?id=${cur.id}${t !== 'q' ? `&tab=${t}` : ''}`);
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
function cardSection(sec) {
  const rows = sec.rows;
  if (sec.reason) {
    const byKey = (k) => rows.filter(r => r.key === k);
    const other = rows.filter(r => !['왜 보나', '근거', '언제 접나', '다음 확인'].includes(r.key));
    const basis = byKey('근거');
    return `<div class="cd-reason">
      <div class="cd-r-title">${esc(sec.title)}</div>
      ${byKey('왜 보나').map(r => `<div class="cd-why">${esc(r.val)}</div>`).join('')}
      ${basis.length ? `<div class="lg-nums-wrap"><table class="lg-nums cd-basis"><thead><tr><th>근거</th><th>기준일</th><th>출처</th></tr></thead><tbody>
        ${basis.map(r => `<tr><td class="v">${esc(r.cells[0])}</td><td class="nw">${esc(r.cells[1] || '')}</td><td>${esc(r.cells.slice(2).join(' | '))}</td></tr>`).join('')}
      </tbody></table></div>` : ''}
      ${byKey('언제 접나').map(r => `<div class="cd-fold"><b>언제 접나</b>${esc(r.val)}</div>`).join('')}
      ${byKey('다음 확인').map(r => `<div class="cd-next"><span class="cd-date">${esc(r.cells[0])}</span>${esc(r.cells.slice(1).join(' | '))}</div>`).join('')}
      ${other.map(r => `<div class="lg-f"><b>${esc(r.key || '')}</b>${esc(r.val)}</div>`).join('')}
    </div>`;
  }
  const t = sec.title;
  const table = (heads, open) => {
    const body = `<div class="lg-nums-wrap"><table class="lg-nums"><thead><tr>${heads.map(h => `<th>${h}</th>`).join('')}</tr></thead><tbody>
      ${rows.map(r => `<tr>${heads.map((_, i) => {
        const c = i === heads.length - 1 ? r.cells.slice(i).join(' | ') : (r.cells[i] || '');
        return `<td class="${i === 0 ? 'v' : ''}">${esc(c)}</td>`;
      }).join('')}</tr>`).join('')}</tbody></table></div>`;
    return open ? `<div class="cd-sec"><div class="cd-s-title">${esc(t)} <span class="lg-n">${rows.length}</span></div>${body}</div>`
      : `<details class="cd-sec cd-fold-sec"><summary>${esc(t)} <span class="lg-n">${rows.length}</span></summary>${body}</details>`;
  };
  if (t === '리스크' || t === '따로 조심할 것') return table(['무엇이 위험한가', '근거', '출처', '다음 확인'], true);
  if (t === '장부와 달라진 것') return table(['장부 내용', '지금 자료', '출처'], false);
  if (t === '넣지 않은 것') return table(['후보', '뺀 이유'], false);
  if (t === '변경 기록') return table(['날짜', '내용'], false);
  return `<details class="cd-sec cd-fold-sec" open><summary>${esc(t)}</summary><ul class="cd-list">
    ${rows.map(r => `<li>${esc(r.key ? `${r.key}: ${r.val}` : r.val)}</li>`).join('')}</ul></details>`;
}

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
  const h = d.head;
  $('lg-card-body').innerHTML = `
    <div class="cd-head">
      <div class="cd-asof">기준일 ${esc(h.as_of || '-')}${h.code ? ` · ${esc(h.code)}` : ''}</div>
      ${h.oneline ? `<div class="cd-one">${esc(h.oneline)}</div>` : ''}
    </div>
    ${d.sections.map(cardSection).join('')}`;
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
      `'${cur.target}' 장부와 질문 ${cur.items.length}개, 카드·HTML 자료, 이전 원문이 모두 지워집니다.`))) return;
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
  const qid = +(location.hash.match(/^#q-(\d+)$/) || [])[1] || null;
  if (p.get('id')) openLedger(+p.get('id'), qid, true);   // 주소의 &tab=html 유지
  else if (p.get('view') === 'new') openImport();
})();
