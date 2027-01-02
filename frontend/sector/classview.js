// 주도섹터 '분류 둘러보기' 탭 (2026-12-16) — 종목 분류(classify.py)를 섹터·업종 / 테마로 훑어보기.
// 왼쪽 = /api/class/tree (이름 + 종목 수), 오른쪽 = /api/class/group (고른 묶음 하나의 종목 + 최근 21거래일 시세).
// 탭·선택은 주소 # 에 남김: #class, #class:theme:이름, #class:industry:섹터:업종, #class:sector:섹터
const $ = (s, el = document) => el.querySelector(s);
const esc = (s) => String(s ?? '').replace(/[&<>"']/g, c =>
  ({ '&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;', "'": '&#39;' }[c]));
const won = (v) => v == null ? '–' : Math.round(v).toLocaleString('ko-KR');
const rate = (v) => v == null ? '<span class="dim">–</span>' :
  `<span class="${v > 0 ? 'up' : v < 0 ? 'down' : ''}">${v > 0 ? '+' : ''}${v.toFixed(2)}%</span>`;
const mcapTxt = (v) => {
  if (!v) return '–';
  const eok = v / 1e8;
  return eok >= 10000 ? `${(eok / 10000).toFixed(eok >= 100000 ? 0 : 1)}조` : `${Math.round(eok).toLocaleString('ko-KR')}억`;
};
const fdFull = (d) => d ? `${d.slice(0, 4)}-${d.slice(4, 6)}-${d.slice(6, 8)}` : '';

let TREE = null;
let mode = 'sector';         // sector | theme
let tsort = 'n';             // 테마 정렬: n(종목 수) | name
let sel = null;              // {kind, name, sector}
let G = null;                // 고른 묶음 응답
let coreOnly = false;
let sortKey = 'mcap', sortDir = -1;
const opened = new Set();    // 펼친 섹터

// ------------------------------------------------------------------ 탭
const tabs = $('#sec-tabs');
function showTab(t) {
  for (const b of tabs.querySelectorAll('button')) b.classList.toggle('on', b.dataset.tab === t);
  $('#tab-rank').hidden = t !== 'rank';
  $('#tab-class').hidden = t !== 'class';
  $('#tab-cond').hidden = t !== 'cond';
  $('#sec-actions').hidden = true;                 // 주도섹터 안 씀(2026-12-19) — 구성 관리·갱신 버튼 숨김
  $('#sec-asof').hidden = $('#sec-sub').hidden = t !== 'rank';
  if (t === 'class' && !TREE) loadTree();
  if (t === 'cond') loadCond();
}

// 키움 조건식 탭 (2026-12-19, 예전 종목분석 화면에서 옮김): 처음 열 때 한 번 불러옴
let condOn = false;
function loadCond() {
  if (condOn) return;
  condOn = true;
  const go = (code) => { location.href = `/stock?code=${encodeURIComponent(code)}`; };
  import('../stock/conditions.js?v=23').then(m => m.initConditions(go));
  import('../stock/turtle.js?v=2').then(m => m.initTurtle(go));   // 터틀 분석 (실시간 포착 아래, 2027-01-02)
}
tabs.addEventListener('click', (e) => {
  const b = e.target.closest('button[data-tab]');
  if (!b) return;
  if (b.dataset.tab === 'class') setHash(sel);
  else history.replaceState(null, '', location.pathname + location.search + (b.dataset.tab === 'rank' ? '#rank' : ''));
  showTab(b.dataset.tab);
});

function setHash(s) {
  const parts = ['class'];
  if (s) parts.push(s.kind, ...(s.kind === 'industry' ? [s.sector, s.name] : [s.name]));
  history.replaceState(null, '', '#' + parts.map(encodeURIComponent).join(':'));
}
function readHash() {
  const p = location.hash.slice(1).split(':').map(decodeURIComponent);
  if (p[0] !== 'class') return undefined;
  if (p[1] === 'industry' && p[3]) return { kind: 'industry', sector: p[2], name: p[3] };
  if ((p[1] === 'sector' || p[1] === 'theme') && p[2]) return { kind: p[1], name: p[2] };
  return null;
}

// ------------------------------------------------------------------ 왼쪽 목록
async function loadTree() {
  $('#cv-tree').innerHTML = '<div class="sec-empty">불러오는 중…</div>';
  try {
    const r = await fetch('/api/class/tree');
    if (!r.ok) throw new Error(`HTTP ${r.status}`);
    TREE = await r.json();
  } catch (e) {
    $('#cv-tree').innerHTML = `<div class="sec-empty">불러오지 못했습니다 (${esc(e.message)})</div>`;
    return;
  }
  const s = TREE.stats;
  $('#cv-stats').innerHTML = `분류 <b>${won(s.classified)}</b> / ${won(s.stocks)}종목` +
    ` · 테마 없음 ${won(s.no_theme)} · 사람이 고침 ${won(s.manual)}` +
    (s.last ? ` · 마지막 분류 ${new Date(s.last).toLocaleString('ko-KR')}` : '') +
    `<span class="dim"> · 보통주 기준(우선주는 보통주를 따름)</span>`;
  if (sel) { setMode(sel.kind === 'theme' ? 'theme' : 'sector'); if (sel.kind !== 'theme') opened.add(sel.sector || sel.name); }
  renderTree();
  if (sel) loadGroup(sel);
  else $('#cv-head').innerHTML = '<div class="sec-empty">왼쪽에서 섹터·업종이나 테마를 고르세요.</div>';
}

function setMode(m) {
  mode = m;
  for (const b of document.querySelectorAll('.cv-mode button')) b.classList.toggle('on', b.dataset.mode === m);
  $('#cv-tsort').hidden = m !== 'theme';
}

const isSel = (kind, name, sector) => sel && sel.kind === kind && sel.name === name && (kind !== 'industry' || sel.sector === sector);

function renderTree() {
  if (!TREE) return;
  const q = $('#cv-q').value.trim().toLowerCase();
  const hit = (n) => !q || n.toLowerCase().includes(q);
  let html = '';
  if (mode === 'sector') {
    for (const s of TREE.sectors) {
      const inds = s.industries.filter(i => hit(i.name) || hit(s.name));
      if (!inds.length && !hit(s.name)) continue;
      const open = q || opened.has(s.name);
      html += `<div class="cv-sec">
        <div class="cv-item cv-sname ${isSel('sector', s.name) ? 'on' : ''}" data-kind="sector" data-name="${esc(s.name)}" title="${esc(s.description || '')}">
          <span class="cv-car" data-toggle="${esc(s.name)}">${open ? '▾' : '▸'}</span><span class="cv-nm">${esc(s.name)}</span><span class="cv-n">${s.n}</span></div>
        ${open ? inds.map(i => `<div class="cv-item cv-ind ${i.n ? '' : 'zero'} ${isSel('industry', i.name, s.name) ? 'on' : ''}"
            data-kind="industry" data-sector="${esc(s.name)}" data-name="${esc(i.name)}">
            <span class="cv-nm">${esc(i.name)}</span><span class="cv-n">${i.n}</span></div>`).join('') : ''}
      </div>`;
    }
  } else {
    const list = TREE.themes.filter(t => hit(t.name)).slice();
    if (tsort === 'n') list.sort((a, b) => (b.core + b.related) - (a.core + a.related) || b.core - a.core);
    else list.sort((a, b) => a.name.localeCompare(b.name, 'ko'));
    html = list.map(t => `<div class="cv-item cv-theme ${t.core + t.related ? '' : 'zero'} ${isSel('theme', t.name) ? 'on' : ''}"
        data-kind="theme" data-name="${esc(t.name)}" title="${esc(t.description || '')}">
        <span class="cv-nm">${esc(t.name)}</span>
        <span class="cv-n" title="핵심 ${t.core} · 관련 ${t.related}"><b>${t.core}</b><i>${t.related ? ' + ' + t.related : ''}</i></span></div>`).join('');
  }
  $('#cv-tree').innerHTML = html || '<div class="sec-empty">맞는 이름이 없습니다.</div>';
}

$('.cv-mode').addEventListener('click', (e) => {
  const b = e.target.closest('button[data-mode]');
  if (b) { setMode(b.dataset.mode); renderTree(); }
});
$('#cv-tsort').addEventListener('click', (e) => {
  const b = e.target.closest('button[data-s]');
  if (!b) return;
  tsort = b.dataset.s;
  for (const x of $('#cv-tsort').querySelectorAll('button')) x.classList.toggle('on', x === b);
  renderTree();
});
$('#cv-q').addEventListener('input', renderTree);
$('#cv-tree').addEventListener('click', (e) => {
  const tog = e.target.closest('[data-toggle]');
  if (tog) {
    const n = tog.dataset.toggle;
    opened.has(n) ? opened.delete(n) : opened.add(n);
    renderTree();
    return;
  }
  const it = e.target.closest('.cv-item');
  if (!it) return;
  if (it.dataset.kind === 'sector') opened.add(it.dataset.name);
  pick({ kind: it.dataset.kind, name: it.dataset.name, sector: it.dataset.sector || undefined });
});

function pick(s) {
  sel = s;
  setHash(s);
  renderTree();
  loadGroup(s);
}

// ------------------------------------------------------------------ 오른쪽 종목 표
let reqNo = 0;
async function loadGroup(s) {
  const no = ++reqNo;
  $('#cv-head').innerHTML = `<h3>${esc(s.name)}</h3><div class="sec-empty">불러오는 중…</div>`;
  $('#cv-tbl').innerHTML = '';
  const q = new URLSearchParams({ kind: s.kind, name: s.name });
  if (s.sector) q.set('sector', s.sector);
  try {
    const r = await fetch('/api/class/group?' + q);
    if (!r.ok) throw new Error(`HTTP ${r.status}`);
    const d = await r.json();
    if (no !== reqNo) return;
    G = d;
  } catch (e) {
    if (no === reqNo) $('#cv-head').innerHTML = `<div class="sec-empty">불러오지 못했습니다 (${esc(e.message)})</div>`;
    return;
  }
  renderGroup();
}

const KIND_LABEL = { sector: '섹터', industry: '세부 업종', theme: '테마' };

function renderGroup() {
  const g = G;
  const isTheme = g.kind === 'theme';
  const nCore = g.stocks.filter(x => x.level === 'core').length;
  const where = g.kind === 'industry' && g.sector ? `<span class="cv-path" data-go-sector="${esc(g.sector)}">${esc(g.sector)}</span> › ` : '';
  $('#cv-head').innerHTML = `
    <div class="cv-title"><span class="cv-kind">${KIND_LABEL[g.kind]}</span><h3>${where}${esc(g.name)}</h3>
      <span class="cv-cnt">${g.stocks.length}종목${isTheme ? ` (핵심 ${nCore} · 관련 ${g.stocks.length - nCore})` : ''}</span>
      ${g.date ? `<span class="info-date">${fdFull(g.date)} 종가 기준</span>` : ''}
      ${isTheme ? `<span class="cv-core-tg"><button type="button" data-core="0" class="${coreOnly ? '' : 'on'}">관련 포함</button><button type="button" data-core="1" class="${coreOnly ? 'on' : ''}">핵심만</button></span>` : ''}
    </div>
    ${g.description ? `<p class="cv-desc">${esc(g.description)}</p>` : ''}`;
  renderTable();
}

const COLS = [
  { k: 'name', t: '종목', l: true },
  { k: 'class', t: '분류', l: true, nosort: true },
  { k: 'themes', t: '테마', l: true, nosort: true },
  { k: 'close', t: '현재가' },
  { k: 'change_rate', t: '전일비' },
  { k: 'spark', t: '20일 추이', nosort: true },
  { k: 'chg10', t: '10일' },
  { k: 'chg20', t: '20일 등락' },
  { k: 'mcap', t: '시총' },
];

function renderTable() {
  const g = G;
  if (!g) return;
  const isTheme = g.kind === 'theme';
  let rows = g.stocks.filter(x => !(isTheme && coreOnly && x.level !== 'core'));
  rows = rows.slice().sort((a, b) => {
    if (sortKey === 'name') return sortDir * a.name.localeCompare(b.name, 'ko');
    const va = a[sortKey], vb = b[sortKey];
    if (va == null && vb == null) return 0;
    if (va == null) return 1;
    if (vb == null) return -1;
    return sortDir * (va - vb);
  });
  // 테마 화면은 핵심 → 관련 순으로 묶되, 그 안에서는 고른 정렬
  if (isTheme) rows.sort((a, b) => (a.level === 'core' ? 0 : 1) - (b.level === 'core' ? 0 : 1));
  const head = `<thead><tr>${COLS.map(c => `<th class="${c.l ? 'l' : ''} ${c.nosort ? '' : 'srt'} ${sortKey === c.k ? 'on' : ''}" ${c.nosort ? '' : `data-k="${c.k}"`}>${c.t}${sortKey === c.k ? (sortDir < 0 ? ' ▾' : ' ▴') : ''}</th>`).join('')}</tr></thead>`;
  if (!rows.length) { $('#cv-tbl').innerHTML = head + `<tbody><tr><td colspan="${COLS.length}" class="l dim">종목이 없습니다.</td></tr></tbody>`; return; }
  const body = rows.map(r => {
    const cls = g.kind === 'theme' ? `<span class="cv-lnk" data-go-ind="${esc(r.sector)}|${esc(r.industry)}">${esc(r.sector)} › ${esc(r.industry)}</span>`
      : g.kind === 'sector' ? `<span class="cv-lnk" data-go-ind="${esc(r.sector)}|${esc(r.industry)}">${esc(r.industry)}</span>`
      : `<span class="dim">${esc(r.industry)}</span>`;
    const th = r.themes.map(t => `<span class="cv-chip ${t.level} ${isTheme && t.theme === g.name ? 'me' : ''}" data-go-theme="${esc(t.theme)}"
        title="${t.level === 'core' ? '핵심' : '관련'}${t.pct != null ? ` · 관련 매출 약 ${t.pct}%` : ''}">${esc(t.theme)}</span>`).join('') || '<span class="dim">–</span>';
    // 종목 하나 = tbody 하나(위 줄 = 분류·시세, 아래 줄 = 근거 전체 폭) → 마우스 올림·누름을 두 줄이 함께
    return `<tbody class="cv-grp ${isTheme && r.level !== 'core' ? 'rel' : ''}"><tr class="row" data-code="${esc(r.code)}">
      <td class="l"><span class="nm" data-tc="${esc(r.code)}">${esc(r.name)}</span> <span class="dim cv-code">${esc(r.code)}</span>${r.manual ? ' <span class="cv-man" title="사람이 고친 분류">고침</span>' : ''}</td>
      <td class="l">${cls}</td>
      <td class="l cv-themes">${th}</td>
      <td>${won(r.close)}</td>
      <td>${rate(r.change_rate)}</td>
      <td>${spark(r.spark, `20일 ${r.chg20 ?? '–'}% · 10일 ${r.chg10 ?? '–'}%`)}</td>
      <td>${rate(r.chg10)}</td>
      <td>${rate(r.chg20)}</td>
      <td>${mcapTxt(r.mcap)}</td>
    </tr>${r.reason ? `<tr class="row cv-sub" data-code="${esc(r.code)}"><td class="l cv-reason" colspan="${COLS.length}">${esc(r.reason)}</td></tr>` : ''}</tbody>`;
  }).join('');
  $('#cv-tbl').innerHTML = head + body;
}

// 최근 21거래일 종가 선 그래프 (종목분석 관심·대기 목록과 같은 모양): 20일 전보다 오르면 빨강, 내리면 파랑.
// 점선 = 20일 전 종가, 작은 점 = 10일 전
function spark(v, tip) {
  if (!v || v.length < 2) return '<span class="cv-spark"></span>';
  const W = 84, H = 22, P = 2;
  const lo = Math.min(...v), hi = Math.max(...v), span = hi - lo || 1;
  const x = (i) => P + i * (W - 2 * P) / (v.length - 1);
  const y = (c) => P + (hi - c) * (H - 2 * P) / span;
  const pts = v.map((c, i) => `${x(i).toFixed(1)},${y(c).toFixed(1)}`).join(' ');
  const last = v[v.length - 1], first = v[0];
  const c = last > first ? 'up' : last < first ? 'down' : 'flat';
  const i10 = v.length - 11;
  return `<span class="cv-spark ${c}" title="${esc(tip)}"><svg viewBox="0 0 ${W} ${H}" width="${W}" height="${H}">
    <line x1="${P}" x2="${W - P}" y1="${y(first).toFixed(1)}" y2="${y(first).toFixed(1)}" class="base"/>
    <polyline points="${pts}"/>${i10 >= 0 ? `<circle cx="${x(i10).toFixed(1)}" cy="${y(v[i10]).toFixed(1)}" r="1.6" class="mid"/>` : ''}
    <circle cx="${x(v.length - 1).toFixed(1)}" cy="${y(last).toFixed(1)}" r="2"/></svg></span>`;
}

$('#cv-head').addEventListener('click', (e) => {
  const b = e.target.closest('button[data-core]');
  if (b) { coreOnly = b.dataset.core === '1'; renderGroup(); return; }
  const s = e.target.closest('[data-go-sector]');
  if (s) { setMode('sector'); opened.add(s.dataset.goSector); pick({ kind: 'sector', name: s.dataset.goSector }); }
});
$('#cv-tbl').addEventListener('click', (e) => {
  const th = e.target.closest('th[data-k]');
  if (th) {
    const k = th.dataset.k;
    if (sortKey === k) sortDir = -sortDir; else { sortKey = k; sortDir = k === 'name' ? 1 : -1; }
    renderTable();
    return;
  }
  const t = e.target.closest('[data-go-theme]');
  if (t) { setMode('theme'); $('#cv-q').value = ''; pick({ kind: 'theme', name: t.dataset.goTheme }); return; }
  const ind = e.target.closest('[data-go-ind]');
  if (ind) {
    const [sector, name] = ind.dataset.goInd.split('|');
    setMode('sector'); $('#cv-q').value = ''; opened.add(sector);
    pick({ kind: 'industry', sector, name });
    return;
  }
  const tr = e.target.closest('tr.row');
  if (tr) {
    const url = `/stock?code=${encodeURIComponent(tr.dataset.code)}`;
    if (e.ctrlKey || e.metaKey) window.open(url, '_blank'); else location.href = url;
  }
});

// ------------------------------------------------------------------ 시작
const h = readHash();
// 탭 순서·기본 (2026-12-19): 키움 조건식(기본) · 분류 둘러보기 · 주도섹터(사용 안 함, #rank)
if (h !== undefined) { sel = h; showTab('class'); }
else showTab(location.hash === '#rank' ? 'rank' : 'cond');
