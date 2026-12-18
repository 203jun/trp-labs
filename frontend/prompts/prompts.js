// 프롬프트 (설정 → 프롬프트 탭): 공부·장부용 프롬프트 5개 저장(두 사람 공용) · 복사 · 이전 버전.
// 본문의 {종목명} {종목코드} {날짜} 는 복사할 때 채운다(종목은 검색으로 선택). 그 밖의 {이름} 은 직접 입력.
import { confirmDelete } from '../common/confirm_delete.js?v=1';

const listEl = document.getElementById('pr-list');
const editor = document.getElementById('pr-editor');
const titleEl = document.getElementById('pr-title');
const usageEl = document.getElementById('pr-usage');
const tagsEl = document.getElementById('pr-tags');
// 상태 = 태그 하나 (작성 중 / 테스트 중 / 완료). 예전 자유 입력값은 가까운 태그로 읽는다.
const TAGS = ['작성 중', '테스트 중', '완료'];
const TAG_CLS = { '작성 중': 't-draft', '테스트 중': 't-test', '완료': 't-done' };
const normTag = (s) => {
  s = (s || '').trim();
  if (!s || TAGS.includes(s)) return s;
  if (/시험 중|테스트/.test(s)) return '테스트 중';
  if (/시험 완료/.test(s) || s === '완료') return '완료';
  return '작성 중';   // 초안, 작성 완료, 작성 완료·시험 전 …
};
const statusEl = { value: '' };   // 지금 고른 태그 (서버 값은 cur.status)
function renderTags() {
  tagsEl.innerHTML = TAGS.map(t => `<button type="button" class="pr-tag ${TAG_CLS[t]}${statusEl.value === t ? ' on' : ''}"
    data-tag="${t}" aria-pressed="${statusEl.value === t}">#${t}</button>`).join('');
}
tagsEl.addEventListener('click', (e) => {
  const b = e.target.closest('.pr-tag');
  if (!b) return;
  statusEl.value = statusEl.value === b.dataset.tag ? '' : b.dataset.tag;
  renderTags();
  updateMeta();
});
const bodyEl = document.getElementById('pr-body');
const metaEl = document.getElementById('pr-meta');
const saveBtn = document.getElementById('pr-save');
const copyBtn = document.getElementById('pr-copy');
const fillEl = document.getElementById('pr-fill');
const vcountEl = document.getElementById('pr-vcount');
const vlistEl = document.getElementById('pr-vlist');
const vpreview = document.getElementById('pr-vpreview');
const vinfoEl = document.getElementById('pr-vinfo');
const vbodyEl = document.getElementById('pr-vbody');
const restoreBtn = document.getElementById('pr-restore');

// 묶음 (prompts.kind):
//   study  = 장부 생성: 종목상세 [스터디] → claude.ai 가 MCP 로 '시작'을 받아 감 → 질문 → "장부 마감"('끝') → "저장"
//   result = 읽기·카드: 장부 화면 [HTML 만들기]·[카드 만들기]가 {장부} 등을 채워 복사
//   profile = 기업정보: 종목상세 '종목 요약'의 섹션 [만들기] → claude.ai 가 MCP 로 '공통 + 섹션'을 받아 감
const KINDS = {
  study: { title: '장부 생성', sub: '시작 → 질문 → 장부 마감',
           how: '① 종목상세 [스터디] → claude.ai 가 열리고 TRP Labs 커넥터(MCP)로 이 \'시작\'을 받아 감({카드}·{카드이후변동}·{장부}는 그 종목 것으로 채움) → ② 질문 → ③ "장부 마감" 입력 → claude.ai 가 \'끝\'을 받아 장부 전체를 다시 씀 → ④ "저장" → 이 종목 장부에 새 판으로 저장(종목상세 장부 패널·설정 → 장부 목록). (여기서 [복사]하면 종목을 골라 채워 직접 붙여 넣을 수도 있음)' },
  result: { title: '읽기', sub: 'HTML 자료',
            how: '① 장부 화면 [HTML 만들기] → claude.ai 가 열리고 TRP Labs 커넥터(MCP)로 이 프롬프트를 받아 감({장부}·{기업정보} 채움) → ② 의도·목차 정하기 → 작성 → ③ "저장" → 그 장부의 [HTML 자료] 탭에 새 판으로.' },
  card: { title: '카드', sub: '카드 만들기 · 매일 점검',
          how: '카드 만들기: ① 장부 화면·종목상세 [카드 만들기] → claude.ai 가 열리고 TRP Labs 커넥터(MCP)로 이 프롬프트를 받아 감({장부}·{기업정보}·{리포트공시목록}·{가격위치}·{카드}·{카드이후변동}은 그 종목 것으로 채움) → ② 초안 → 장부 밖 대조 → 자체 점검 → 매매 기준은 사람이 정함 → ③ "저장" → 칸별로 나눠 저장(장부 [카드] 탭, 종목상세 핵심사항). 매일 점검: 관심 종목의 카드와 그날 데이터를 비교 — 돌리는 방법은 나중에 정함.' },
  profile: { title: '기업정보', sub: '공통 + 섹션 7개',
             how: '① 종목상세 \'종목 요약\' 카드의 기업정보 섹션 → [만들기] → claude.ai 가 열리고 TRP Labs 커넥터(MCP)로 \'공통\' + 그 섹션 지시를 합쳐 받아 감 → ② 작성된 내용 확인·다듬기 → ③ "저장" → 그 종목 기업정보에 새 판으로. 원칙·출력 형식은 \'공통\'에, 섹션마다 다룰 내용은 각 섹션에 씁니다.' },
};
const kindOf = (p) => (KINDS[p.kind] ? p.kind : 'study');
let prompts = [];
let cur = null;        // 현재 프롬프트 {key, body, status, ...} (서버에 저장된 값)
let viewing = null;    // 미리보기 중인 이전 버전

const esc = (s) => String(s ?? '').replace(/[&<>"']/g, c =>
  ({ '&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;', "'": '&#39;' }[c]));
const when = (iso) => !iso ? '' : new Date(iso).toLocaleString('sv-SE',
  { timeZone: 'Asia/Seoul', year: 'numeric', month: '2-digit', day: '2-digit', hour: '2-digit', minute: '2-digit' });
const dirty = () => cur && (bodyEl.value !== cur.body || statusEl.value !== normTag(cur.status));

// ---------- 목록 ----------
function renderList() {
  const item = (p) => `
    <button type="button" class="pr-item${cur && cur.key === p.key ? ' active' : ''}" data-key="${p.key}">
      <div class="t"><span class="no">${p.no}</span>${esc(p.title)}</div>
      <div class="u">${esc(p.usage)}</div>
      ${!p.length ? '<span class="s empty">비어 있음</span>'
        : normTag(p.status) ? `<span class="s ${TAG_CLS[normTag(p.status)]}">#${normTag(p.status)}</span>` : ''}
    </button>`;
  listEl.innerHTML = Object.entries(KINDS).map(([k, g]) => {
    const rows = prompts.filter(p => kindOf(p) === k);
    if (!rows.length) return '';
    return `<div class="pr-group pr-group-${k}"><div class="pr-group-head">${g.title}
      <span>${g.sub}</span></div>${rows.map(item).join('')}</div>`;
  }).join('');
}

async function loadList() {
  const r = await fetch('/api/prompts');
  prompts = r.ok ? await r.json() : [];
  renderList();
}

listEl.addEventListener('click', (e) => {
  const b = e.target.closest('.pr-item');
  if (!b || (cur && cur.key === b.dataset.key)) return;
  if (dirty() && !confirm('저장하지 않은 변경이 있습니다. 버리고 이동할까요?')) return;
  open(b.dataset.key);
});

// ---------- 편집 ----------
async function open(key) {
  const r = await fetch(`/api/prompts/${key}`);
  if (!r.ok) return;
  cur = await r.json();
  history.replaceState(null, '', `/prompts?k=${key}`);
  editor.hidden = false;
  titleEl.textContent = `${cur.no}. ${cur.title}`;
  usageEl.textContent = cur.usage || '';
  const kind = KINDS[kindOf(cur)];
  const howEl = document.getElementById('pr-how');
  howEl.textContent = kind.how;
  howEl.className = `pr-how pr-how-${kindOf(cur)}`;
  statusEl.value = normTag(cur.status);
  renderTags();
  bodyEl.value = cur.body || '';
  fillEl.hidden = true;
  renderVersions();
  updateMeta();
  renderList();
}

function updateMeta() {
  const d = dirty();
  saveBtn.disabled = !d;
  const toks = placeholders(bodyEl.value);
  const used = toks.filter(t => varMap[t]), unknown = toks.filter(t => !varMap[t]);
  metaEl.innerHTML =
    `<span>${bodyEl.value.length.toLocaleString()}자</span>` +
    (used.length ? `<span>변수: ${used.map(t => `{${esc(t)}}`).join(' ')}</span>` : '') +
    (unknown.length ? `<span class="dirty" title="변수 설정에 없는 이름은 바뀌지 않고 그대로 복사됩니다">등록 안 된 자리: ${unknown.map(t => `{${esc(t)}}`).join(' ')}</span>` : '') +
    (cur.updated_at ? `<span>마지막 저장 ${when(cur.updated_at)} · ${esc(cur.updated_by || '-')}</span>` : '') +
    (d ? '<span class="dirty">저장 안 됨</span>' : '');
}
bodyEl.addEventListener('input', updateMeta);

async function save() {
  if (!dirty()) return;
  saveBtn.disabled = true;
  const r = await fetch(`/api/prompts/${cur.key}`, {
    method: 'PUT', headers: { 'Content-Type': 'application/json' },
    body: JSON.stringify({ body: bodyEl.value, status: statusEl.value }) });
  if (!r.ok) { alert('저장하지 못했습니다.'); updateMeta(); return; }
  await open(cur.key);
  await loadList();
  flash(saveBtn, '저장됨');
}
saveBtn.addEventListener('click', save);
// Cmd/Ctrl+S 로 저장
document.addEventListener('keydown', (e) => {
  if ((e.metaKey || e.ctrlKey) && e.key === 's' && cur) { e.preventDefault(); save(); }
});
window.addEventListener('beforeunload', (e) => { if (dirty()) { e.preventDefault(); e.returnValue = ''; } });

function flash(btn, text) {
  const old = btn.textContent;
  btn.textContent = text; btn.classList.add('done');
  setTimeout(() => { btn.textContent = old; btn.classList.remove('done'); }, 1500);
}

// ---------- 변수 · 복사 ----------
// 본문의 {이름} 중 '변수 설정'에 등록된 것만 복사할 때 바뀐다. 등록 안 된 {…} 는 그대로.
const SOURCES = {
  login: '로그인 아이디', today: '오늘 날짜', stock_name: '종목명 (종목 검색)',
  stock_code: '종목코드 (종목 검색)', ledger: '장부 (장부 선택, 종목으로 채우면 그 종목 장부)',
  card: '카드 (종목 → 그 종목 장부의 최신 카드)', card_changes: '카드 이후 변동 (종목 → 서버 계산)',
  briefs: '리포트·공시 목록 (장부 선택 → 연결 종목 최근 30일)', ask: '복사할 때 입력', fixed: '고정값',
  profile: '기업정보 (MCP 에서 채움 — 섹션별 최신 판, 없으면 "없음")',
  price_pos: '가격·수급 위치 (MCP 에서 채움 — 현재가·고저 대비·수급·공매도·밸류·컨센서스·목표가)',
  daily_data: '오늘 데이터 (매일 점검 — 최근 10거래일 주가·거래대금·수급·공매도, 지난 점검 이후 리포트·공시, 카드 일정)',
  daily_history: '최근 점검 기록 (매일 점검 — 지난 7번의 판정·한 줄·다음에 볼 것)',
  levels: '가격대 후보 (MCP 에서 채움 — TRP 서버 계산 구간·겹친 근거·과거 20일 지킴 %, 먼저 볼 구간만)',
};
let vars = [], varMap = {};
let me = '';
fetch('/api/me').then(r => r.ok ? r.json() : null).then(d => { me = (d && d.user && d.user.username) || ''; })
  .catch(() => {});

function placeholders(text) {
  const out = [];
  for (const m of text.matchAll(/\{([^{}\n]{1,20})\}/g)) if (!out.includes(m[1])) out.push(m[1]);
  return out;
}

async function loadVars() {
  const r = await fetch('/api/prompt-vars');
  vars = r.ok ? await r.json() : [];
  varMap = Object.fromEntries(vars.map(v => [v.name, v]));
  renderVars();
  if (cur) updateMeta();
}

async function copyText(text) {
  try { await navigator.clipboard.writeText(text); return true; }
  catch {
    const ta = document.createElement('textarea');
    ta.value = text; document.body.appendChild(ta); ta.select();
    const ok = document.execCommand('copy'); ta.remove(); return ok;
  }
}

// vals: 변수 이름 → 값. 값이 비면 {이름} 그대로 둔다.
const fill = (text, vals) => text.replace(/\{([^{}\n]{1,20})\}/g, (m, k) => (varMap[k] && vals[k] ? vals[k] : m));
const today = () => new Date().toLocaleDateString('sv-SE', { timeZone: 'Asia/Seoul' });

copyBtn.addEventListener('click', async () => {
  const used = placeholders(bodyEl.value).filter(t => varMap[t]);
  // 입력이 필요한 변수(종목·입력·날짜)가 없으면 바로 복사 (로그인 아이디·고정값은 자동)
  const needInput = used.filter(t => ['stock_name', 'stock_code', 'ledger', 'briefs', 'card', 'card_changes', 'ask', 'today'].includes(varMap[t].source));
  if (!needInput.length) {
    if (await copyText(fill(bodyEl.value, autoVals(used)))) flash(copyBtn, '복사됨');
    return;
  }
  showFill(used);
});

function autoVals(used) {
  const v = {};
  for (const t of used) {
    const src = varMap[t].source;
    if (src === 'login') v[t] = me;
    else if (src === 'fixed') v[t] = varMap[t].value || '';
  }
  return v;
}

const STOCK_SRC = ['stock_name', 'stock_code', 'card', 'card_changes'];
function showFill(used) {
  const srcOf = (t) => varMap[t].source;
  // 종목으로 채우는 변수가 있으면 {장부}도 그 종목 장부로 채운다 (장부 생성 프롬프트). 아니면 장부를 고른다.
  const needStock = used.some(t => STOCK_SRC.includes(srcOf(t)));
  const needLedger = used.some(t => srcOf(t) === 'briefs' || (srcOf(t) === 'ledger' && !needStock));
  fillEl.innerHTML =
    (needLedger ? `<label>장부 <select id="fill-ledger"><option value="">불러오는 중…</option></select></label>` : '') +
    (needStock ? `<label class="stock-pick">종목 <input type="text" id="fill-stock" placeholder="종목명 검색" autocomplete="off">
       <div class="stock-dd" id="fill-dd" hidden></div></label>` : '') +
    used.filter(t => srcOf(t) === 'today').map(t =>
      `<label>${esc(t)} <input type="text" data-tok="${esc(t)}" value="${today()}"></label>`).join('') +
    used.filter(t => srcOf(t) === 'ask').map(t =>
      `<label>${esc(t)} <input type="text" data-tok="${esc(t)}"></label>`).join('') +
    `<button type="button" class="pr-btn primary" id="fill-go">채워서 복사</button>
     <button type="button" class="pr-btn" id="fill-cancel">닫기</button>
     <div class="note">로그인 아이디·고정값 변수는 자동으로 채워집니다. 비워 둔 자리는 {이름} 그대로 복사됩니다.</div>`;
  fillEl.hidden = false;
  fillEl.dataset.code = ''; fillEl.dataset.name = '';
  if (needLedger) loadLedgerOptions();
  const first = fillEl.querySelector('input');
  if (first) first.focus();
}

fillEl.addEventListener('input', async (e) => {
  if (e.target.id !== 'fill-stock') return;
  fillEl.dataset.code = ''; fillEl.dataset.name = '';
  const q = e.target.value.trim(), dd = document.getElementById('fill-dd');
  if (!q) { dd.hidden = true; return; }
  const r = await fetch(`/api/stocks/search?q=${encodeURIComponent(q)}&limit=8`);
  const items = r.ok ? await r.json() : [];
  dd.innerHTML = items.map(s => `<div data-code="${s.code}" data-name="${esc(s.name)}">${esc(s.name)} <span style="color:var(--muted)">${s.code}</span></div>`).join('');
  dd.hidden = !items.length;
});

fillEl.addEventListener('click', async (e) => {
  const pick = e.target.closest('#fill-dd div[data-code]');
  if (pick) {
    fillEl.dataset.code = pick.dataset.code; fillEl.dataset.name = pick.dataset.name;
    document.getElementById('fill-stock').value = `${pick.dataset.name} (${pick.dataset.code})`;
    document.getElementById('fill-dd').hidden = true;
    return;
  }
  if (e.target.id === 'fill-cancel') { fillEl.hidden = true; return; }
  if (e.target.id !== 'fill-go') return;
  const used = placeholders(bodyEl.value).filter(t => varMap[t]);
  const vals = autoVals(used);
  for (const t of used) {
    if (varMap[t].source === 'stock_name') vals[t] = fillEl.dataset.name;
    if (varMap[t].source === 'stock_code') vals[t] = fillEl.dataset.code;
  }
  fillEl.querySelectorAll('input[data-tok]').forEach(i => { vals[i.dataset.tok] = i.value.trim(); });
  // 종목으로 채우는 장부·카드·카드 이후 변동 (/api/stocks/{code}/study)
  const byStock = used.filter(t => ['card', 'card_changes'].includes(varMap[t].source)
    || (varMap[t].source === 'ledger' && used.some(u => STOCK_SRC.includes(varMap[u].source))));
  if (byStock.length && fillEl.dataset.code) {
    const r = await fetch(`/api/stocks/${fillEl.dataset.code}/study`);
    const st = r.ok ? await r.json() : null;
    if (st) for (const t of byStock) vals[t] = st[varMap[t].source];
  }
  const lsel = document.getElementById('fill-ledger');
  if (lsel && lsel.value) {   // {장부} = 고른 장부의 마크다운, briefs = 그 장부 연결 종목의 리포트·공시
    const get = async (url) => { const r = await fetch(url); return r.ok ? (await r.json()).text : ''; };
    if (used.some(t => varMap[t].source === 'ledger')) {
      const md = await get(`/api/ledgers/${lsel.value}/markdown`);
      for (const t of used) if (varMap[t].source === 'ledger') vals[t] = md;
    }
    if (used.some(t => varMap[t].source === 'briefs')) {
      const b = await get(`/api/ledgers/${lsel.value}/briefs`);
      for (const t of used) if (varMap[t].source === 'briefs') vals[t] = b;
    }
  }
  if (await copyText(fill(bodyEl.value, vals))) { flash(e.target, '복사됨'); setTimeout(() => { fillEl.hidden = true; }, 900); }
});

async function loadLedgerOptions() {
  const sel = document.getElementById('fill-ledger');
  const r = await fetch('/api/ledgers');
  const rows = r.ok ? await r.json() : [];
  if (!sel) return;
  sel.innerHTML = '<option value="">장부 선택</option>'
    + rows.map(l => `<option value="${l.id}">[${esc(l.kind)}] ${esc(l.target)}</option>`).join('');
}

// ---------- 변수 설정 (두 사람 공용) ----------
const varsEl = document.getElementById('pr-vars');
function renderVars() {
  const opt = (sel) => Object.entries(SOURCES).map(([k, l]) =>
    `<option value="${k}"${k === sel ? ' selected' : ''}>${l}</option>`).join('');
  varsEl.innerHTML = `<table class="pr-vtable"><thead><tr><th>변수</th><th>값</th><th>고정값</th><th></th></tr></thead><tbody>` +
    vars.map(v => `<tr data-name="${esc(v.name)}">
      <td><span class="brace">{</span><input class="v-name" value="${esc(v.name)}" maxlength="20"><span class="brace">}</span></td>
      <td><select class="v-src">${opt(v.source)}</select></td>
      <td><input class="v-val" value="${esc(v.value || '')}" ${v.source === 'fixed' ? '' : 'disabled'} placeholder="${v.source === 'fixed' ? '값' : '-'}"></td>
      <td class="v-act"><button type="button" class="pr-btn v-save" disabled>저장</button>
        <button type="button" class="pr-btn v-del" title="삭제">삭제</button></td></tr>`).join('') +
    `<tr class="v-new"><td><span class="brace">{</span><input class="v-name" placeholder="새 변수" maxlength="20"><span class="brace">}</span></td>
      <td><select class="v-src">${opt('ask')}</select></td>
      <td><input class="v-val" disabled placeholder="-"></td>
      <td class="v-act"><button type="button" class="pr-btn v-add">추가</button></td></tr></tbody></table>`;
}
varsEl.addEventListener('input', (e) => {
  const tr = e.target.closest('tr'); if (!tr) return;
  const src = tr.querySelector('.v-src').value, val = tr.querySelector('.v-val');
  val.disabled = src !== 'fixed'; val.placeholder = src === 'fixed' ? '값' : '-';
  const btn = tr.querySelector('.v-save'); if (btn) btn.disabled = false;
});
varsEl.addEventListener('click', async (e) => {
  const tr = e.target.closest('tr'); if (!tr) return;
  const name = tr.querySelector('.v-name').value.trim();
  const source = tr.querySelector('.v-src').value, value = tr.querySelector('.v-val').value;
  let res;
  if (e.target.closest('.v-save')) {
    res = await fetch(`/api/prompt-vars/${encodeURIComponent(tr.dataset.name)}`, {
      method: 'PUT', headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify({ source, value, rename: name }) });
  } else if (e.target.closest('.v-add')) {
    if (!name) return;
    if (varMap[name]) { alert(`이미 있는 변수: {${name}}`); return; }
    res = await fetch(`/api/prompt-vars/${encodeURIComponent(name)}`, {
      method: 'PUT', headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify({ source, value }) });
  } else if (e.target.closest('.v-del')) {
    if (!(await confirmDelete('변수 삭제',
        `{${tr.dataset.name}} 변수를 지웁니다. 본문의 {${tr.dataset.name}} 는 바뀌지 않고 그대로 복사됩니다.`))) return;
    res = await fetch(`/api/prompt-vars/${encodeURIComponent(tr.dataset.name)}`, { method: 'DELETE' });
  } else return;
  if (!res.ok) { const d = await res.json().catch(() => ({})); alert(d.detail || '저장하지 못했습니다.'); return; }
  loadVars();
});

// ---------- 이전 버전 ----------
function renderVersions() {
  const vs = cur.versions || [];
  vcountEl.textContent = vs.length ? `(${vs.length})` : '(없음)';
  vpreview.hidden = true; viewing = null;
  vlistEl.innerHTML = vs.length ? vs.map(v => `<li data-id="${v.id}">${when(v.saved_at) || '처음 내용'}
      <span class="by">· ${esc(v.saved_by || '-')} · ${(v.length || 0).toLocaleString()}자</span></li>`).join('')
    : '<li style="cursor:default;color:var(--muted)">저장할 때마다 바뀌기 전 내용이 여기에 남습니다.</li>';
}

vlistEl.addEventListener('click', async (e) => {
  const li = e.target.closest('li[data-id]');
  if (!li) return;
  const r = await fetch(`/api/prompts/${cur.key}/versions/${li.dataset.id}`);
  if (!r.ok) return;
  viewing = await r.json();
  vlistEl.querySelectorAll('li').forEach(x => x.classList.toggle('active', x === li));
  vinfoEl.textContent = `${when(viewing.saved_at) || '처음 내용'} · ${viewing.saved_by || '-'}` +
    (viewing.status ? ` · ${viewing.status}` : '');
  vbodyEl.textContent = viewing.body;
  vpreview.hidden = false;
});

// 되돌리기 = 편집칸에 불러오기 (저장해야 반영 → 지금 내용도 버전으로 남음)
restoreBtn.addEventListener('click', () => {
  if (!viewing) return;
  if (dirty() && !confirm('편집 중인 내용을 이 버전으로 바꿀까요?')) return;
  bodyEl.value = viewing.body;
  if (viewing.status) { statusEl.value = normTag(viewing.status); renderTags(); }
  updateMeta();
  bodyEl.focus();
});

// ---------- 시작 ----------
(async () => {
  await loadVars();
  await loadList();
  const k = new URLSearchParams(location.search).get('k');
  const first = prompts.find(p => p.key === k) || prompts[0];
  if (first) open(first.key);
  else listEl.innerHTML = '<div class="pr-empty">프롬프트가 없습니다. (서버에서 initdb 필요)</div>';
})();
