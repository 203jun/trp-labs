// 장부 메뉴: 붙여넣기(미리보기→저장) · 장부 보기(질문 카드·숫자 표·연결 종목) · 추적(★) 모아 보기.
// 주소: /ledger?id=3#q-12 (장부·질문), /ledger?view=track (추적), /ledger?view=new (붙여넣기)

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

const PANELS = ['lg-welcome', 'lg-import', 'lg-track', 'lg-view'];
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
      : '아직 장부가 없습니다. + 붙여넣기로 시작하세요.'}</div>`;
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

// ==================== 붙여넣기 ====================
let previewOk = false;
function openImport() {
  cur = null; renderList();
  show('lg-import');
  history.replaceState(null, '', '/ledger?view=new');
  $('lg-text').focus();
}
$('lg-new').addEventListener('click', () => { $('lg-text').value = ''; resetPreview(); openImport(); });
$('lg-reimport').addEventListener('click', () => { $('lg-text').value = ''; resetPreview(); openImport(); });
$('lg-text').addEventListener('input', resetPreview);

function resetPreview() {
  previewOk = false;
  $('lg-save').disabled = true;
  $('lg-preview-out').innerHTML = '';
}

function renderPreview(d) {
  const rows = d.ledgers.map(l => `<tr>
    <td>${esc(l.kind)}</td><td>${esc(l.target)}${l.codes.length ? ` <span class="lg-sub">(${l.codes.join(', ')} 연결)</span>` : ''}</td>
    <td>${l.items}</td><td>${l.numbers}</td><td>${l.tracked}</td>
    <td>${l.error ? `<span class="err">${esc(l.error)}</span>`
         : l.exists ? '<span class="over">덮어쓰기</span>' : '<span class="new">새로 만들기</span>'}</td></tr>`).join('');
  $('lg-preview-out').innerHTML = `<table class="lg-prev"><thead><tr><th>종류</th><th>대상</th><th>질문</th>
    <th>숫자</th><th>★</th><th>저장하면</th></tr></thead><tbody>${rows}</tbody></table>`;
}

$('lg-preview').addEventListener('click', async () => {
  resetPreview();
  try {
    const d = await api('/api/ledgers/import', json('POST', { text: $('lg-text').value, dry_run: true }));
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
    const d = await api('/api/ledgers/import', json('POST', { text: $('lg-text').value, dry_run: false }));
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
function numbersTable(nums) {
  if (!nums.length) return '';
  return `<div class="lg-f"><b>숫자 ${nums.length}</b><div class="lg-nums-wrap"><table class="lg-nums">
    <thead><tr><th>항목</th><th>값</th><th>기준일</th><th>출처</th><th>등급</th><th>검증</th></tr></thead><tbody>
    ${nums.map(n => `<tr><td>${esc(n.label)}</td><td class="v">${esc(n.value)}</td><td class="nw">${esc(n.as_of)}</td>
      <td>${esc(n.source)}</td><td>${n.grade ? `<span class="lg-g ${gradeCls(n.grade)}">${esc(n.grade)}</span>` : ''}</td>
      <td>${n.verify && n.verify !== '-' ? `<span class="lg-unv">${esc(n.verify)}</span>` : ''}</td></tr>`).join('')}
    </tbody></table></div></div>`;
}

const tracked = (it) => (it.track || '').startsWith('★');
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
      ${tracked(it) ? '<span class="lg-tag star">★ 추적</span>' : ''}
      ${rev ? `<span class="lg-tag rev" title="${esc(rev)}">갱신</span>` : ''}
      ${it.q_date ? `<span class="lg-tag">${esc(it.q_date)}</span>` : ''}
    </div>
    ${it.conclusion ? `<div class="lg-concl">${esc(it.conclusion)}</div>` : ''}
    <details>
      <summary>자세히 — 의미${nDetail ? ` · 설명 ${nDetail}줄` : ''}${it.numbers.length ? ` · 숫자 ${it.numbers.length}` : ''}</summary>
      ${field('의미', it.meaning)}
      ${tracked(it) ? field('추적', it.track) : ''}
      ${it.detail ? `<div class="lg-f"><b>설명</b>${nestedList(it.detail)}</div>` : ''}
      ${numbersTable(it.numbers)}
      ${extra}
      ${rev ? field('구분', rev) : ''}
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
  $('lg-v-stocks').innerHTML = cur.stocks.map(s => `<span class="lg-chip">
    <a href="/stock?code=${esc(s.code)}" title="종목상세">${esc(s.name || s.code)}</a>
    <button type="button" data-code="${esc(s.code)}" title="연결 끊기">×</button></span>`).join('')
    || '<span class="lg-sub">없음</span>';
}

async function openLedger(id, qid) {
  try { cur = await api(`/api/ledgers/${id}`); } catch { return; }
  history.replaceState(null, '', `/ledger?id=${id}${qid ? `#q-${qid}` : ''}`);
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
  renderStocks();
  renderItems();
  if (qid) {
    const el = document.getElementById(`q-${qid}`);
    if (el) {
      el.querySelector('details').open = true;
      el.scrollIntoView({ behavior: 'smooth', block: 'start' });
      el.classList.add('flash');
    }
  } else {
    window.scrollTo({ top: 0 });
  }
}

['lg-f-topic', 'lg-f-core', 'lg-f-track'].forEach(id => $(id).addEventListener('change', renderItems));
$('lg-expand').addEventListener('click', () => {
  const all = [...$('lg-items').querySelectorAll('details')];
  const open = !all.every(d => d.open);
  all.forEach(d => { d.open = open; });
  $('lg-expand').textContent = open ? '모두 접기' : '모두 펼치기';
});

$('lg-copy').addEventListener('click', async () => {
  const { text } = await api(`/api/ledgers/${cur.id}/markdown`);
  try { await navigator.clipboard.writeText(text); }
  catch {   // http 등 clipboard API 가 막힌 환경
    const ta = Object.assign(document.createElement('textarea'), { value: text });
    document.body.appendChild(ta); ta.select(); document.execCommand('copy'); ta.remove();
  }
  const b = $('lg-copy');
  b.textContent = '복사됨'; b.classList.add('done');
  setTimeout(() => { b.textContent = '마크다운 복사'; b.classList.remove('done'); }, 1500);
});

$('lg-del').addEventListener('click', async () => {
  if (!confirm(`'${cur.target}' 장부를 삭제할까요? 질문 ${cur.items.length}개가 함께 지워지고 되돌릴 수 없습니다.`)) return;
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

let searchTimer = null;
$('lg-stock-q').addEventListener('input', () => {
  clearTimeout(searchTimer);
  const q = $('lg-stock-q').value.trim();
  if (!q) { $('lg-stock-dd').hidden = true; return; }
  searchTimer = setTimeout(async () => {
    const rows = await api(`/api/stocks/search?q=${encodeURIComponent(q)}&limit=8`).catch(() => []);
    $('lg-stock-dd').innerHTML = rows.map(r => `<div data-code="${esc(r.code)}" data-name="${esc(r.name)}">
      ${esc(r.name)}<span>${esc(r.code)} ${esc(r.market || '')}</span></div>`).join('')
      || '<div class="lg-sub">결과 없음</div>';
    $('lg-stock-dd').hidden = false;
  }, 200);
});
$('lg-stock-dd').addEventListener('click', async (e) => {
  const d = e.target.closest('div[data-code]');
  if (!d) return;
  await api(`/api/ledgers/${cur.id}/stocks/${d.dataset.code}`, { method: 'PUT' });
  if (!cur.stocks.some(s => s.code === d.dataset.code)) cur.stocks.push({ code: d.dataset.code, name: d.dataset.name });
  $('lg-stock-q').value = ''; $('lg-stock-dd').hidden = true;
  renderStocks(); loadList();
});
document.addEventListener('click', (e) => {
  if (!e.target.closest('.lg-pick')) $('lg-stock-dd').hidden = true;
});

// ==================== 추적 모아 보기 ====================
async function openTrack() {
  cur = null; renderList();
  show('lg-track');
  history.replaceState(null, '', '/ledger?view=track');
  const rows = await api('/api/ledgers/tracking').catch(() => []);
  const see = (t) => t.replace(/^★\s*/, '').replace(/^\((볼 것:\s*)?/, '').replace(/\)$/, '');
  $('lg-track-out').innerHTML = rows.length ? `<table class="lg-tr"><thead><tr><th>장부</th><th>질문</th>
    <th>볼 것</th><th>상태</th></tr></thead><tbody>${rows.map(r => `<tr>
      <td class="who"><span class="lg-kind k-${esc(r.kind)}">${esc(r.kind)}</span> ${esc(r.target)}</td>
      <td class="q">${r.importance === '핵심' ? '<span class="lg-imp core">핵심</span> ' : ''}
        <a href="/ledger?id=${r.ledger_id}#q-${r.id}" data-lid="${r.ledger_id}" data-qid="${r.id}">${esc(r.question)}</a></td>
      <td class="see">${esc(see(r.track || ''))}</td><td class="who">${esc(r.status || '')}</td></tr>`).join('')}
    </tbody></table>` : '<div class="lg-empty">추적(★) 표시된 질문이 없습니다</div>';
}
$('lg-track-btn').addEventListener('click', openTrack);
$('lg-track-out').addEventListener('click', (e) => {
  const a = e.target.closest('a[data-lid]');
  if (!a) return;
  e.preventDefault();
  openLedger(+a.dataset.lid, +a.dataset.qid);
});

// ==================== 시작 ====================
(async () => {
  await loadList();
  const p = new URLSearchParams(location.search);
  const qid = +(location.hash.match(/^#q-(\d+)$/) || [])[1] || null;
  if (p.get('id')) openLedger(+p.get('id'), qid);
  else if (p.get('view') === 'track') openTrack();
  else if (p.get('view') === 'new') openImport();
})();
