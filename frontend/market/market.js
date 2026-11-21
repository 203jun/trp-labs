// 시장분석 페이지 진입점.
// 시장 전체 집계(거래대금/투자자순위/섹터/오버뷰)를 렌더하고,
// 종목 클릭 시 공용 상세 패널(common/detail.js)로 차트~AI를 표시한다.
import { initDetail } from '../common/detail.js?v=18';

const detail = initDetail();

const eok = (won) => (won == null ? '-' :
  (won / 1e8).toLocaleString('ko-KR', { maximumFractionDigits: 0 }) + '억');
const signed = (v) => (v == null ? '-' :
  (v > 0 ? '+' : '') + Math.round(v).toLocaleString('ko-KR'));

// 종목 클릭 → 상세 표시 + 스크롤
function openStock(code, name) {
  const anchor = document.getElementById('mkt-detail-anchor');
  anchor.style.display = '';
  detail.selectStock(code, name);
  anchor.scrollIntoView({ behavior: 'smooth', block: 'start' });
}

// 클릭 가능한 종목 span
function stockLink(code, name, extra = '') {
  return `<span class="mkt-stock" data-code="${code}" data-name="${name}">` +
         `${name}${extra ? ` <em>${extra}</em>` : ''}</span>`;
}

// ---- 4-1. 오버뷰 (지수 + 0780식 매매종합) ----
async function loadOverview() {
  const res = await fetch('/api/market/overview');
  if (!res.ok) return;
  const d = await res.json();

  document.getElementById('mkt-indices').innerHTML = d.indices.map(i => {
    const up = i.dir === 'RISING' || (parseFloat(i.rate) > 0);
    const cls = up ? 'plus' : (parseFloat(i.rate) < 0 ? 'minus' : '');
    const sign = up ? '▲' : (parseFloat(i.rate) < 0 ? '▼' : '');
    return `<div class="mkt-index-card">
      <div class="mkt-index-name">${i.label}</div>
      <div class="mkt-index-price ${cls}">${i.close}</div>
      <div class="mkt-index-chg ${cls}">${sign} ${i.change} (${i.rate}%)</div>
    </div>`;
  }).join('');

  document.getElementById('mkt-flow-date').textContent =
    d.bizdate ? `(${d.bizdate.slice(0,4)}-${d.bizdate.slice(4,6)}-${d.bizdate.slice(6,8)})` : '';
  // 열=투자자(개인/외국인/기관), 행=시장(코스피/코스닥/선물)
  const markets = d.flows;  // [{label, individual, foreign, institution}]
  const invs = [['individual','개인'], ['foreign','외국인'], ['institution','기관']];
  const cell = (v) => {
    const cls = v > 0 ? 'plus' : v < 0 ? 'minus' : '';
    return `<td class="${cls}">${signed(v)}</td>`;
  };
  let html = '<thead><tr><th>구분</th>' +
    invs.map(([, label]) => `<th>${label}</th>`).join('') + '</tr></thead><tbody>';
  for (const m of markets) {
    html += `<tr><th>${m.label}</th>` +
      invs.map(([key]) => cell(m[key])).join('') + '</tr>';
  }
  html += '</tbody>';
  document.getElementById('mkt-flow-table').innerHTML = html;
}

// ---- 4-2. 거래대금 상위 (섹터별 그룹) ----
function renderSectorGroups(containerId, rows) {
  // 섹터별로 묶되, 원래 거래대금 순위 순서를 유지 (섹터 첫 등장 순)
  const groups = new Map();
  for (const r of rows) {
    if (!groups.has(r.sector)) groups.set(r.sector, []);
    groups.get(r.sector).push(r);
  }
  const el = document.getElementById(containerId);
  el.innerHTML = [...groups.entries()].map(([sec, items]) => `
    <div class="mkt-sector-group">
      <div class="mkt-sector-name">${sec} <span>${items.length}</span></div>
      <ul>${items.map(r => `<li>
        ${stockLink(r.code, r.name)}
        <span class="mkt-tv-val">${eok(r.trade_value)}</span>
        ${r.rate != null ? `<span class="${r.rate>=0?'plus':'minus'}">${r.rate>=0?'+':''}${r.rate}%</span>` : ''}
      </li>`).join('')}</ul>
    </div>`).join('');
}

async function loadTradeValue() {
  const res = await fetch('/api/market/tradevalue');
  if (!res.ok) return;
  const d = await res.json();
  document.getElementById('mkt-tv-date').textContent =
    `(${d.date.slice(0,4)}-${d.date.slice(4,6)}-${d.date.slice(6,8)})`;
  renderSectorGroups('mkt-tv-today', d.today);
  renderSectorGroups('mkt-tv-cum', d.cum5);
}

// ---- 4-3. 섹터 매수세 강도 (수평 바) ----
async function loadSectorFlow() {
  const res = await fetch('/api/market/sector-flow');
  if (!res.ok) return;
  const d = await res.json();
  const max = Math.max(1, ...d.sectors.map(s => Math.abs(s.value)));
  document.getElementById('mkt-sector-flow').innerHTML = d.sectors.map(s => {
    const pct = Math.abs(s.value) / max * 100;
    const pos = s.value >= 0;
    return `<div class="mkt-sflow-row">
      <div class="mkt-sflow-label">${s.sector}</div>
      <div class="mkt-sflow-track">
        <div class="mkt-sflow-bar ${pos?'buy':'sell'}" style="width:${pct}%"></div>
      </div>
      <div class="mkt-sflow-val ${pos?'plus':'minus'}">${signed(s.value)}</div>
    </div>`;
  }).join('');
}

// ---- 4-3b. 섹터 매수세 순위 추이 (바둑판) ----
// 데이터 지표는 백엔드 _SECTOR_METRICS 에서 바꾼다. 화면은 label/unit 만 사용.
const SRANK_TOP_COLORS = ['#e8590c', '#2f9e44', '#7048e8', '#1c7ed6', '#c2255c'];
const SRANK_ABBR = {
  '전기/전자': '전기전자', 'IT 서비스': 'IT서비스', '기계/장비': '기계장비',
  '운송장비/부품': '운송장비', '의료/정밀기기': '의료정밀', '음식료/담배': '음식료',
  '오락/문화': '오락문화', '섬유/의류': '섬유의류', '운송/창고': '운송창고',
  '종이/목재': '종이목재', '전기/가스': '전기가스', '출판/매체복제': '출판매체',
  '일반서비스': '일반서비스',
};
const srankState = { days: 40, data: null, colors: new Map(), pinned: new Set(),
                     hover: null };

function srankColor(sector) {
  // 최근일 1~5위는 고정색, 나머지는 섹터별로 겹치지 않게 뽑은 임의색
  if (!srankState.colors.has(sector)) {
    const n = srankState.colors.size;
    srankState.colors.set(sector, `hsl(${Math.round((n * 137.508) % 360)} 62% 46%)`);
  }
  return srankState.colors.get(sector);
}

function srankPaint() {
  const tbl = document.getElementById('mkt-srank');
  const focus = new Set(srankState.pinned);
  if (srankState.hover) focus.add(srankState.hover);
  tbl.classList.toggle('focusing', focus.size > 0);
  for (const cell of tbl.querySelectorAll('td.srank-cell')) {
    const s = cell.dataset.sector;
    if (!s) continue;
    const isTop = cell.dataset.top === '1';
    const on = focus.has(s);
    cell.classList.toggle('on', on);
    cell.style.background = (on || isTop) ? srankColor(s) : '';
    cell.classList.toggle('colored', on || isTop);
  }
}

function srankRender() {
  const d = srankState.data;
  const tbl = document.getElementById('mkt-srank');
  const fmtD = (s) => `${s.slice(4, 6)}/${s.slice(6, 8)}`;
  document.getElementById('mkt-srank-sub').textContent = d.dates.length
    ? `${d.label} · ${fmtD(d.dates[0])}~${fmtD(d.dates[d.dates.length - 1])} ` +
      `${d.dates.length}거래일` : '';
  if (!d.dates.length) {
    tbl.innerHTML = '<tbody><tr><td>데이터 없음</td></tr></tbody>';
    return;
  }
  // 최근일 순위 1~5위 = 고정색 (색 배정 순서도 최근일 순위 순)
  srankState.colors = new Map();
  const top = new Set();
  d.sectors.forEach((s, i) => {
    if (i < 5 && s.ranks[s.ranks.length - 1]) {
      top.add(s.sector);
      srankState.colors.set(s.sector, SRANK_TOP_COLORS[i]);
    }
  });
  d.sectors.forEach(s => srankColor(s.sector));

  // grid[날짜][순위-1] = 섹터
  const nRank = d.sectors.length;
  const grid = d.dates.map(() => new Array(nRank).fill(null));
  for (const s of d.sectors) {
    s.ranks.forEach((r, di) => { if (r) grid[di][r - 1] = s; });
  }
  let head = '<thead><tr><th class="srank-rank">순위</th>';
  d.dates.forEach((dt, i) => {
    const newMonth = i === 0 || dt.slice(4, 6) !== d.dates[i - 1].slice(4, 6);
    head += `<th class="${newMonth ? 'mstart' : ''}">${fmtD(dt)}</th>`;
  });
  head += '</tr></thead>';
  let body = '<tbody>';
  for (let r = 0; r < nRank; r++) {
    body += `<tr><th class="srank-rank">${r + 1}</th>`;
    d.dates.forEach((dt, di) => {
      const s = grid[di][r];
      if (!s) { body += '<td class="srank-cell empty"></td>'; return; }
      const name = SRANK_ABBR[s.sector] || s.sector;
      body += `<td class="srank-cell" data-sector="${s.sector}" data-di="${di}"` +
        ` data-top="${top.has(s.sector) ? 1 : 0}">${name}</td>`;
    });
    body += '</tr>';
  }
  tbl.innerHTML = head + body + '</tbody>';

  document.getElementById('mkt-srank-legend').innerHTML = d.sectors.slice(0, 5)
    .filter(s => top.has(s.sector)).map((s, i) => {
      const v = s.values[s.values.length - 1];
      return `<span class="srank-chip" data-sector="${s.sector}">` +
        `<i style="background:${SRANK_TOP_COLORS[i]}"></i>${i + 1}. ${s.sector}` +
        ` <em class="${v >= 0 ? 'plus' : 'minus'}">${signed(v)}${d.unit}</em></span>`;
    }).join('');
  srankPaint();
  // 최신 날짜(오른쪽 끝)가 보이도록
  const sc = document.getElementById('mkt-srank-scroll');
  sc.scrollLeft = sc.scrollWidth;
}

async function loadSectorRank() {
  const res = await fetch(`/api/market/sector-rank-history?days=${srankState.days}`);
  if (!res.ok) return;
  srankState.data = await res.json();
  srankRender();
}

function initSectorRank() {
  const tbl = document.getElementById('mkt-srank');
  const tip = document.getElementById('mkt-srank-tip');
  const bySector = (name) => srankState.data.sectors.find(s => s.sector === name);

  tbl.addEventListener('mouseover', (e) => {
    const cell = e.target.closest('td.srank-cell[data-sector]');
    const s = cell ? cell.dataset.sector : null;
    if (s !== srankState.hover) { srankState.hover = s; srankPaint(); }
    if (!cell) { tip.hidden = true; return; }
    const d = srankState.data, di = +cell.dataset.di, ser = bySector(s);
    const dt = d.dates[di], v = ser.values[di];
    const prev = di > 0 ? ser.ranks[di - 1] : null, cur = ser.ranks[di];
    const move = prev && cur ? (prev - cur) : 0;
    tip.innerHTML = `<b>${s}</b><br>${dt.slice(0, 4)}-${dt.slice(4, 6)}-${dt.slice(6, 8)}` +
      ` · ${cur}위${move ? ` (${move > 0 ? '▲' : '▼'}${Math.abs(move)})` : ''}<br>` +
      `<span class="${v >= 0 ? 'plus' : 'minus'}">${signed(v)} ${d.unit}</span>` +
      `<br><span class="srank-tip-sub">최근일 ${ser.ranks[ser.ranks.length - 1] || '-'}위</span>`;
    tip.hidden = false;
  });
  tbl.addEventListener('mousemove', (e) => {
    if (tip.hidden) return;
    const x = Math.min(e.clientX + 14, window.innerWidth - tip.offsetWidth - 8);
    tip.style.left = `${x}px`;
    const below = e.clientY + 14 + tip.offsetHeight < window.innerHeight;
    tip.style.top = `${below ? e.clientY + 14 : e.clientY - tip.offsetHeight - 10}px`;
  });
  tbl.addEventListener('mouseleave', () => {
    srankState.hover = null; tip.hidden = true; srankPaint();
  });
  tbl.addEventListener('click', (e) => {
    const cell = e.target.closest('td.srank-cell[data-sector]');
    if (!cell) return;
    const s = cell.dataset.sector, p = srankState.pinned;
    p.has(s) ? p.delete(s) : p.add(s);
    srankPaint();
  });
  document.getElementById('mkt-srank-legend').addEventListener('click', (e) => {
    const chip = e.target.closest('.srank-chip');
    if (!chip) return;
    const s = chip.dataset.sector, p = srankState.pinned;
    p.has(s) ? p.delete(s) : p.add(s);
    srankPaint();
  });
  document.getElementById('mkt-srank-period').addEventListener('click', (e) => {
    const b = e.target.closest('button[data-days]');
    if (!b || +b.dataset.days === srankState.days) return;
    for (const x of b.parentElement.children) x.classList.toggle('active', x === b);
    srankState.days = +b.dataset.days;
    loadSectorRank();
  });
}

// ---- 4-4. 투자자 순매수/순매도 상위 ----
function rankList(arr) {
  if (!arr.length) return '<li class="empty">-</li>';
  return arr.map((r, i) => `<li>
    <span class="mkt-rank">${i+1}</span>
    ${stockLink(r.code, r.name)}
    <span class="mkt-rank-val ${r.value>=0?'plus':'minus'}">${signed(r.value)}</span>
  </li>`).join('');
}

async function loadInvestorRank() {
  const res = await fetch('/api/market/investor-rank');
  if (!res.ok) return;
  const d = await res.json();
  document.getElementById('mkt-inv-date').textContent =
    `(${d.date.slice(0,4)}-${d.date.slice(4,6)}-${d.date.slice(6,8)})`;
  const invs = ['individual', 'foreign', 'institution'];
  let html = '';
  for (const [mk, mkLabel] of [['KOSPI','코스피'], ['KOSDAQ','코스닥']]) {
    html += `<div class="mkt-inv-market"><h4>${mkLabel}</h4><div class="mkt-inv-grid">`;
    for (const inv of invs) {
      const b = d.markets[mk][inv];
      html += `<div class="mkt-inv-block">
        <div class="mkt-inv-head">${b.label}</div>
        <div class="mkt-inv-cols">
          <div><div class="mkt-inv-sub buy">순매수</div><ol>${rankList(b.buy)}</ol></div>
          <div><div class="mkt-inv-sub sell">순매도</div><ol>${rankList(b.sell)}</ol></div>
        </div>
      </div>`;
    }
    html += '</div></div>';
  }
  document.getElementById('mkt-investor-rank').innerHTML = html;
}

// 종목 클릭 위임
document.addEventListener('click', (e) => {
  const el = e.target.closest('.mkt-stock');
  if (el) openStock(el.dataset.code, el.dataset.name);
});

// 위쪽부터 순서대로 로드
(async () => {
  await loadOverview();
  await loadTradeValue();
  await loadSectorFlow();
  initSectorRank();
  await loadSectorRank();
  await loadInvestorRank();
})();
