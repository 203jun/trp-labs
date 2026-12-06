// 주도섹터 (명세서 v1.5) — 한 페이지 + 팝업. 데이터: /api/sector/*
import { confirmDelete } from '/static/common/confirm_delete.js';

const $ = (s, el = document) => el.querySelector(s);
const esc = (s) => String(s ?? '').replace(/[&<>"']/g, c =>
  ({ '&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;', "'": '&#39;' }[c]));
const fd = (d) => d ? `${d.slice(4, 6)}/${d.slice(6, 8)}` : '';
const fdFull = (d) => d ? `${d.slice(0, 4)}-${d.slice(4, 6)}-${d.slice(6, 8)}` : '';
const pct = (v, dig = 1, sign = true) => v == null ? '–' : `${sign && v > 0 ? '+' : ''}${(v * 100).toFixed(dig)}%`;
const num = (v, dig = 0) => v == null ? '–' : Number(v).toLocaleString('ko-KR', { maximumFractionDigits: dig, minimumFractionDigits: dig });
const won = (v) => v == null ? '–' : Math.round(v).toLocaleString('ko-KR');
const eok = (v) => v == null ? '–' : `${Math.round(v / 1e8).toLocaleString('ko-KR')}억`;
const cls = (v) => v == null ? '' : v > 0 ? 'up' : v < 0 ? 'down' : '';
const stLabel = (s) => s === '후보' ? '예비' : s;
const stChip = (s) => s ? `<span class="st st-${esc(s)}">${esc(stLabel(s))}</span>` : '<span class="dim">–</span>';
// 상태 연속 일수 (중립은 표시 안 함)
const stDays = (s, n) => n && s && s !== '중립' ? ` <span class="sec-small" title="이 상태로 ${n}거래일째">${n}일째</span>` : '';
const ST_COLOR = { '주도': '#2f9e44', '후보': '#69db7c', '중립': '#adb5bd', '약화': '#f59f00', '이탈': '#e52e2e' };
const PALETTE = ['#1c7ed6', '#e8590c', '#2f9e44', '#7048e8', '#c2255c', '#0ca678', '#f59f00', '#495057'];

let ME = null;          // {username, role}
let OV = null;          // overview
const isAdmin = () => ME?.role === 'admin';

async function api(url, opts = {}) {
  const r = await fetch(url, {
    headers: opts.body ? { 'Content-Type': 'application/json' } : undefined, ...opts,
    body: opts.body ? JSON.stringify(opts.body) : undefined });
  let d = null;
  try { d = await r.json(); } catch { /* 빈 응답 */ }
  if (!r.ok) throw new Error(d?.detail || `HTTP ${r.status}`);
  return d;
}

// ------------------------------------------------------------------ 팝업
const dlg = $('#sec-dlg');
let dlgClose = null;
function openDlg(title, bodyHtml, footHtml = '', narrow = false) {
  $('#sec-dlg-title').textContent = title;
  $('#sec-dlg-body').innerHTML = bodyHtml;
  $('#sec-dlg-foot').innerHTML = footHtml;
  dlg.classList.toggle('narrow', narrow);
  if (!dlg.open) dlg.showModal();
  return { body: $('#sec-dlg-body'), foot: $('#sec-dlg-foot') };
}
function closeDlg() { if (dlg.open) dlg.close(); }
$('.sec-dlg-x').addEventListener('click', closeDlg);
dlg.addEventListener('close', () => { if (dlgClose) { const f = dlgClose; dlgClose = null; f(); } });

// 사용자 확인 팝업 (Promise<boolean>). 별도 <dialog> 라 다른 팝업 위에 뜬다.
function confirmBox(title, html, okText = '확인', danger = true) {
  return new Promise((resolve) => {
    const d = document.createElement('dialog');
    d.className = 'sec-dlg narrow';
    d.innerHTML = `<div class="sec-dlg-head"><h4>${esc(title)}</h4></div>
      <div class="sec-dlg-body"><div class="sec-confirm-msg">${html}</div></div>
      <div class="sec-dlg-foot"><button type="button" class="sec-btn" data-a="no">취소</button>
      <button type="button" class="sec-btn ${danger ? 'danger' : 'primary'}" data-a="yes">${esc(okText)}</button></div>`;
    document.body.appendChild(d);
    let res = false;
    d.addEventListener('click', (e) => {
      const a = e.target.closest('button')?.dataset.a;
      if (a) { res = a === 'yes'; d.close(); }
    });
    d.addEventListener('close', () => { d.remove(); resolve(res); });
    d.showModal();
  });
}

// ------------------------------------------------------------------ 개요
async function loadOverview() {
  OV = await api('/api/sector/overview');
  const m = OV.meta || {};
  $('#sec-asof').textContent = m.last_date ? `${fdFull(m.last_date)} 종가 기준 · 계산 ${new Date(m.computed_at).toLocaleString('ko-KR')}` : '';
  renderNotes();
  renderRegime();
  renderChanges();
  renderRank();
  renderRRG();
  renderFlow();
  renderCands();
  const pending = OV.themes.filter(t => t.pending).length;
  $('#sec-pending-n').textContent = pending ? `(${pending})` : '';
  if (OV.refresh?.running) pollRefresh();
}

function renderNotes() {
  const notes = [...(OV.meta?.notes || [])];
  if (!OV.theme_count) notes.unshift('아직 후보 테마가 없습니다. [구성 관리] → 키움 테마 탭에서 점수를 보고 후보 테마를 만든 뒤 구성종목을 확정하세요 (관리자).');
  else if (OV.themes.some(t => t.pending)) notes.push('구성종목이 없거나 아직 계산되지 않은 테마가 있습니다. 구성 확정 후 [데이터 갱신·재계산]을 누르세요.');
  if (OV.overlaps?.length) notes.push('상관 0.8 초과 테마 쌍이 있습니다 — 통합 검토: ' +
    OV.overlaps.map(o => `${esc(o.a_name)}↔${esc(o.b_name)} (${o.corr})`).join(', '));
  $('#sec-notes').innerHTML = notes.length ? `<div class="sec-warn">${notes.map(n => `• ${n}`).join('<br>')}</div>` : '';
}

function renderRegime() {
  const r = OV.regime;
  const el = $('#sec-regime');
  if (!r) { el.innerHTML = '<div class="sec-empty">시장 국면 계산 전입니다.</div>'; return; }
  const left = r.on ? `꺼지려면 성립 1개 이하 ${Math.max(0, 5 - (r.off_streak || 0))}일 더` :
    `켜지려면 2개 이상 성립 ${Math.max(0, 2 - (r.on_streak || 0))}일 더`;
  el.innerHTML = `
    <div class="sec-reg-badge ${r.on ? 'on' : 'off'}">시장 하락 국면 D ${r.on ? '켜짐' : '꺼짐'}</div>
    <div class="sec-reg-conds">
      <span class="sec-cond ${r.D1 ? 'hit' : ''}" title="테마 중 지수 종가 < MA20 비율 ≥ 70%">D1 테마 MA20 아래 ${pct(r.d1_ratio, 0, false)}</span>
      <span class="sec-cond ${r.D2 ? 'hit' : ''}" title="KOSPI 종가 < MA50">D2 KOSPI ${num(r.kospi, 2)} / MA50 ${num(r.kospi_ma50, 2)}</span>
      <span class="sec-cond ${r.D3 ? 'hit' : ''}" title="시장 MA50 위 종목 비율 < 30%">D3 MA50 위 종목 ${pct(r.above50, 0, false)}</span>
    </div>
    <div class="sec-reg-hist" title="최근 30거래일 (빨강 = 켜짐)">${OV.regime_hist.map(h =>
      `<i class="${h.on ? 'on' : ''}" style="height:${6 + (h.cnt || 0) * 5}px" title="${fd(h.date)} 성립 ${h.cnt}개"></i>`).join('')}</div>
    <div class="sec-reg-txt">${left}${r.on ? ' · 켜진 동안: 신규 매수 중단, 손절 k ≤ 2, 총 주식 비중 50% 이하' : ''}</div>
    ${r.bear ? `<div class="sec-reg-txt"><b>약세장</b>: 코스피 ${num(r.kospi, 2)} &lt; 200일선 ${num(r.kospi_ma200, 2)} — 새로 예비·주도가 되려면 점수 80 이상, 신규 매수 쉼.</div>` : ''}`;
}

function renderChanges() {
  const el = $('#sec-changes');
  if (!OV.changes.length) { el.innerHTML = '<div class="sec-empty">최근 5거래일 상태 변화 없음</div>'; return; }
  el.innerHTML = OV.changes.map(c => {
    const kind = c.to === '이탈' ? (c.c_to?.length ? '교체' : '이탈') : c.to === '약화' ? '경고' :
      c.to === '주도' ? '주도' : c.to === '후보' ? '예비' : '해제';
    const color = { '교체': ST_COLOR['이탈'], '이탈': ST_COLOR['이탈'], '경고': ST_COLOR['약화'], '주도': ST_COLOR['주도'] }[kind] || '#868e96';
    const to = c.c_to_names?.length ? ` → 돈이 옮겨 간 테마: ${c.c_to_names.map(esc).join('·')}` : '';
    return `<div class="sec-chg"><span class="d">${fd(c.date)}</span>
      <span class="sec-tag" style="background:${color};color:#fff">${kind}</span>
      <span><b>${esc(c.name)}</b>: ${esc(stLabel(c.from))} → ${esc(stLabel(c.to))} <span class="dim">(${esc(c.why || '')})</span>${to}</span></div>`;
  }).join('');
}

const flagHtml = (t) => `<span class="sec-flags">${(t.W || []).map(w => `<span class="sec-flag w">${w}</span>`).join('')}${(t.X || []).map(x => `<span class="sec-flag x">${x}</span>`).join('')}</span>`;

const nCell = (t) => `<span title="계산에 쓴 종목 수 / 확정 구성 수 (겹치는 종목은 상관이 높은 한 테마에만 배정)">${t.n ?? 0}${t.n_conf != null && t.n_conf !== t.n ? `<span class="dim"> / ${t.n_conf}</span>` : ''}</span>`;
function renderRank() {
  const tbl = $('#sec-rank');
  const rows = OV.themes;
  const n = rows.filter(t => t.rank).length;
  $('#sec-rank-sub').textContent = n ? `계산 가능 ${n}개 테마 · 순위는 기준 집단 ${OV.universe ?? '–'}개(키움 그룹 + 후보 테마) 안에서${rows.find(t => t.bear) ? ' · 약세장(KOSPI < MA200): 진입 기준 80' : ''}` : '';
  tbl.classList.toggle('empty', !rows.length);
  if (!rows.length) { tbl.innerHTML = '<tbody><tr><td class="l sec-empty">후보 테마가 없습니다.</td></tr></tbody>'; return; }
  tbl.innerHTML = `<thead><tr>
    <th>순위</th><th class="l">테마</th><th class="l">상태</th><th>주도점수</th><th class="l">RRG</th>
    <th title="거래대금 비중: 시장 거래대금 중 이 테마 몫 (20일)">TVS</th><th title="TVS 20일 변화율">TVS 변화</th>
    <th title="테마 종목 중 MA50 위 비율">BR50</th><th title="20일 외국인+기관 순매수 / 시총">수급</th>
    <th title="RS-Ratio / RS-Momentum">RSR / RSM</th><th class="l">성립 조건</th><th>종목</th></tr></thead>
    <tbody>${rows.map(t => {
      if (t.pending) return `<tr><td class="dim">–</td><td class="l nm">${esc(t.name)}</td>
        <td class="l" colspan="10"><span class="dim">${t.n ? '계산 대기 — 데이터 갱신·재계산 필요' : '구성종목 미확정'}</span></td></tr>`;
      const dr = t.prev_rank && t.rank ? t.prev_rank - t.rank : 0;
      const kq = t.kq_share != null && t.kq_share >= 0.5 && t.rsr_kq != null ? `<div class="sec-small">KOSDAQ 대비 RSR ${num(t.rsr_kq, 1)}</div>` : '';
      return `<tr class="row" data-id="${t.id}">
        <td title="기준 집단(키움 그룹 전체 + 후보 테마) ${t.N ?? '–'}개 중 순위">${t.rank ?? '–'}<span class="sec-small">/${t.N ?? '–'}</span> ${dr ? `<span class="sec-small ${dr > 0 ? 'up' : 'down'}">${dr > 0 ? '▲' : '▼'}${Math.abs(dr)}</span>` : ''}</td>
        <td class="l"><span class="nm">${esc(t.name)}</span>${t.ref ? '<span class="ref">참고</span>' : ''}${t.insufficient ? '<span class="ref">종목 5개 미만</span>' : ''}</td>
        <td class="l">${stChip(t.state)}${stDays(t.state, t.state_days)}${t.prev_state && t.prev_state !== t.state ? `<span class="sec-small"> ← ${esc(stLabel(t.prev_state))}</span>` : ''}</td>
        <td><span class="sec-bar" style="width:${Math.max(2, (t.score || 0) * 0.6)}px"></span>${num(t.score, 1)}${t.gate === false ? ' 🔒' : ''}</td>
        <td class="l">${esc(t.rrg || '–')}</td>
        <td>${pct(t.tvs, 1, false)}</td><td class="${cls(t.dtvs)}">${pct(t.dtvs)}</td>
        <td>${pct(t.br50, 0, false)}</td><td class="${cls(t.flow)}">${t.flow == null ? '–' : (t.flow * 100).toFixed(2) + '%'}</td>
        <td>${num(t.rsr, 1)} / ${num(t.rsm, 1)}${kq}</td>
        <td class="l">${flagHtml(t)}</td><td>${nCell(t)}</td></tr>`;
    }).join('')}</tbody>`;
  tbl.querySelectorAll('tr.row').forEach(tr => tr.addEventListener('click', () => toggleDetail(tr)));
}

const W_TXT = { W1: 'RSM<100 3일 연속', W2: '주도점수<60', W3: 'BR50<50%', W4: 'TVS 60일 최고 대비 −25%', W5: '종가<MA20 3일', W6: '대장주 2/3 MA50 아래' };
const X_TXT = { X1: '종가<MA50 & RSR<100 2일', X2: 'Lagging 3일', X3: '주도점수<45 3일', X4: '60일 고점 대비 3×ATR 급락', X5: 'MA50 하락 & 종가<MA50 3일', X6: '주도 교체 확정' };

// 키움 테마그룹 참고 점수 칸 (점수(순위) · 상태 · 초과수익)
function pvCells(v) {
  if (!v) return '<td class="dim">–</td><td></td><td class="dim">–</td>';
  const m = `<td class="${cls(v.M)}" title="테마 지수 20·60·120일 수익률 − 코스피 (가중 0.4·0.3·0.3)">${pct(v.M)}</td>`;
  if (v.insufficient) return `<td class="dim" title="시장 범위 안 종목이 ${v.n}개 — 5개 미만이면 점수·순위 계산에서 빠짐">종목 부족</td><td></td>${m}`;
  const sc = v.score == null ? '–' : `<b>${num(v.score, 1)}</b> <span class="sec-small">(${v.rank ?? '–'}/${v.N ?? '–'})</span>`;
  const st = `${stChip(v.state)}${stDays(v.state, v.state_days)}${v.gate === false ? ' <span class="sec-small" title="추세 게이트: 테마 지수가 50일선 아래이거나, 50일선이 내려가는 중이거나, 20일 수익률이 0 이하 — 진입 판정 점수 40 제한">🔒</span>' : ''}`;
  return `<td>${sc}</td><td class="l">${st}</td>${m}`;
}

// 주체별 수급 표 (표시 전용 — 점수의 FLOW 는 외국인+기관 합계 순매수만 씀)
const eokS = (v) => v == null ? '–' : `${v > 0 ? '+' : ''}${eok(v)}`;
function flowTable(f) {
  if (!f || !f.rows?.length) return '';
  const w = f.days?.length ? `${fd(f.days[0])}~${fd(f.days[1])}` : '';
  const warn = [];
  if (f.net_src === 'gross') warn.push('순매수는 매수 − 매도 금액으로 계산했습니다 (순매수 수집이 밀려 있음).');
  if (f.net_days < 20) warn.push(`순매수 데이터가 20일 중 ${f.net_days}일만 있습니다${f.net_last ? ` (${fdFull(f.net_last)}까지)` : ''}.`);
  if (!f.net5_days && f.net_days) warn.push('최근 5거래일 순매수 데이터가 없어 5일 순매수는 비웠습니다.');
  if (f.gross_days < 20) warn.push(f.gross_days ? `매수·매도 금액은 20일 중 ${f.gross_days}일만 있습니다 (${fdFull(f.gross_last)}까지).`
    : f.gross_codes ? `매수·매도 금액이 있는 종목이 ${f.n_codes}개 중 ${f.gross_codes}개뿐이라 비웠습니다 — 새로 넣은 구성종목은 다음 저녁 수집 때 채워집니다.`
      : '매수·매도 금액은 아직 수집 전입니다 (저녁 수집 때 채워집니다).');
  return `<h4 class="sec-h4">주체별 수급 <span class="sec-small">최근 20거래일 ${w} · 구성종목 ${f.n_codes}개 합계 · 점수에는 안 씀 (표시 전용)</span></h4>
  <div class="sec-tbl-wrap"><table class="sec-mini"><thead><tr><th class="l">주체</th>
    <th title="최근 20거래일 순매수 합계">20일 순매수</th><th title="최근 5거래일 순매수 합계">5일 순매수</th>
    <th title="20일 순매수 ÷ 테마 시가총액">시총 대비</th><th title="20일 매수 금액 합계">20일 매수</th>
    <th title="20일 매도 금액 합계">20일 매도</th><th title="그 주체의 매수 금액 ÷ 테마 거래대금 — 테마 거래에서 그 주체가 사는 쪽으로 차지한 몫">매수 비중</th></tr></thead>
  <tbody>${f.rows.map(r => `<tr class="${r.sub ? 'sub' : ''}"><td class="l">${r.sub ? '└ ' : ''}${esc(r.label)}</td>
    <td class="${cls(r.net20)}">${eokS(r.net20)}</td><td class="${cls(r.net5)}">${eokS(r.net5)}</td>
    <td class="${cls(r.net_mcap)}">${r.net_mcap == null ? '–' : (r.net_mcap * 100).toFixed(2) + '%'}</td>
    <td>${eok(r.buy)}</td><td>${eok(r.sell)}</td><td>${pct(r.buy_share, 1, false)}</td></tr>`).join('')}</tbody></table></div>
  <p class="sec-note">└ 표시는 '기관 합계'에 들어가는 세부 주체입니다. 금융투자는 ETF 설정·환매와 차익거래 물량이 섞여 방향성이 흐릴 수 있습니다.
    ${warn.length ? `<br><b>${warn.join(' ')}</b>` : ''}</p>`;
}

async function toggleDetail(tr) {
  const open = tr.nextElementSibling?.classList.contains('sec-detail');
  document.querySelectorAll('#sec-rank .sec-detail').forEach(x => x.remove());
  document.querySelectorAll('#sec-rank tr.open').forEach(x => x.classList.remove('open'));
  if (open) return;
  tr.classList.add('open');
  const id = tr.dataset.id;
  const det = document.createElement('tr');
  det.className = 'sec-detail';
  det.innerHTML = `<td colspan="12"><div class="sec-detail-in"><div><div class="sec-chart"></div>
    <div class="sec-legend"><span><i style="background:#1c7ed6"></i>테마 지수(시총×순수도, 상한 25%)</span>
    <span><i style="background:#e8590c"></i>동일가중</span><span><i style="background:#868e96"></i>KOSPI(같은 출발점)</span></div>
    <div class="sec-kv"></div></div><div class="sec-mem">불러오는 중…</div><div class="sec-flowtbl"></div></div></td>`;
  tr.after(det);
  try {
    const d = await api(`/api/sector/theme/${id}`);
    drawThemeChart(det.querySelector('.sec-chart'), d.series);
    const L = d.last || {};
    const pc = L.pct || {};
    det.querySelector('.sec-kv').innerHTML = [
      ['주도점수(EMA5)', num(L.score, 1)], ['원점수', num(L.raw, 1)], ['진입 판정 점수', num(L.entry, 1)],
      ['진입 기준', num(L.thr)], ['초과모멘텀 M', `${pct(L.M)} (${num(pc.M)})`], ['RSR', `${num(L.rsr, 1)} (${num(pc.RSR)})`],
      ['RSM', `${num(L.rsm, 1)} (${num(pc.RSM)})`], ['TVS', `${pct(L.tvs, 2, false)} (${num(pc.TVS)})`],
      ['TVS 변화', `${pct(L.dtvs)} (${num(pc.dTVS)})`], ['TVS/60일 최고', pct(L.tvs_hi, 0, false)],
      ['BR50', `${pct(L.br50, 0, false)} (${num(pc.BR50)})`], ['NH60', `${pct(L.nh60, 0, false)} (${num(pc.NH60)})`],
      ['수급 FLOW', `${L.flow == null ? '–' : (L.flow * 100).toFixed(2) + '%'} (${num(pc.FLOW)})`],
      ['대장주 LH', `${L.lh == null ? '–' : Math.round(L.lh * 3) + '/3'} (${num(pc.LH)})`],
      ['MA50 기울기', pct(L.slope, 2)], ['ATR20', num(L.atr, 1)],
    ].map(([k, v]) => `<div><span>${k}</span><b>${v}</b></div>`).join('') +
      `<div style="grid-column:1/-1"><span>성립 조건</span><b>${[...(L.W || []).map(w => `${w} ${W_TXT[w]}`), ...(L.X || []).map(x => `${x} ${X_TXT[x]}`)].join(' · ') || '없음'}</b></div>`;
    det.querySelector('.sec-mem').innerHTML = `<table class="sec-mini"><thead><tr><th class="l">종목</th><th class="l">분류</th>
      <th>시총</th><th title="그 종목을 뺀 테마 지수와의 120일 상관 / 베타 (E4)">E4 상관/베타</th></tr></thead><tbody>${d.members.map(m => `
      <tr><td class="l">${esc(m.name)} <span class="sec-small">${m.code}</span>${m.assigned_here ? '' : ` <span class="sec-small" title="여러 테마에 걸려 다른 테마에 배정됨">→ 다른 테마</span>`}</td>
      <td class="l">${m.cls}${m.pinned ? ' 📌' : ''}</td><td>${eok(m.mcap)}</td>
      <td>${m.e4 ? `${num(m.e4.corr, 2)} / ${num(m.e4.beta, 2)}${m.e4.review ? ' <b class="up">검토</b>' : ''}` : '–'}</td></tr>`).join('')}</tbody></table>
      <p class="sec-note">E4 검토 = 상관 &lt; 0.4 그리고 베타 &lt; 0.5. 자동 제외 없음 — 구성 관리에서 결정.</p>`;
    det.querySelector('.sec-flowtbl').innerHTML = flowTable(d.flows);
  } catch (e) {
    det.querySelector('.sec-mem').textContent = `불러오기 실패: ${e.message}`;
  }
}

function chartColors() {
  const cs = getComputedStyle(document.documentElement);
  return { text: cs.getPropertyValue('--text2').trim(), grid: cs.getPropertyValue('--border').trim() };
}

function drawThemeChart(el, series) {
  if (!window.LightweightCharts || !series.length) { el.textContent = '차트 데이터 없음'; return; }
  const c = chartColors();
  const chart = LightweightCharts.createChart(el, { height: 260, autoSize: true,
    layout: { background: { color: 'transparent' }, textColor: c.text },
    grid: { vertLines: { color: c.grid }, horzLines: { color: c.grid } },
    rightPriceScale: { borderVisible: false }, timeScale: { borderVisible: false } });
  const t = (d) => fdFull(d);
  const s0 = series.find(s => s.I && s.Ieq && s.kospi);
  const base = s0 ? s0.I : 1000;
  const eqK = s0 ? base / s0.Ieq : 1, kK = s0 ? base / s0.kospi : 1;
  const add = (color, width, data) => chart.addSeries(LightweightCharts.LineSeries,
    { color, lineWidth: width, priceLineVisible: false, lastValueVisible: false }).setData(data);
  add('#868e96', 1, series.filter(s => s.kospi).map(s => ({ time: t(s.d), value: s.kospi * kK })));
  add('#e8590c', 1, series.filter(s => s.Ieq).map(s => ({ time: t(s.d), value: s.Ieq * eqK })));
  add('#1c7ed6', 2, series.filter(s => s.I).map(s => ({ time: t(s.d), value: s.I })));
  chart.timeScale().fitContent();
}

// ------------------------------------------------------------------ RRG · 돈의 흐름 (SVG)
const tip = $('#sec-tip');
function showTip(e, html) {
  tip.innerHTML = html; tip.hidden = false;
  const x = Math.min(e.clientX + 12, innerWidth - tip.offsetWidth - 8);
  const y = Math.min(e.clientY + 12, innerHeight - tip.offsetHeight - 8);
  tip.style.left = `${x}px`; tip.style.top = `${y}px`;
}
const hideTip = () => { tip.hidden = true; };

function renderRRG() {
  const el = $('#sec-rrg');
  const items = OV.themes.filter(t => !t.pending && OV.rrg[t.id]?.length);
  if (!items.length) { el.innerHTML = '<div class="sec-empty">데이터 없음</div>'; return; }
  const pts = items.flatMap(t => OV.rrg[t.id].filter(p => p.x != null && p.y != null));
  const span = (k) => Math.max(2, ...pts.map(p => Math.abs(p[k] - 100))) * 1.15;
  const sx = span('x'), sy = span('y');
  const W = 460, H = 340, P = 30;
  const X = (v) => P + (v - (100 - sx)) / (2 * sx) * (W - 2 * P);
  const Y = (v) => H - P - (v - (100 - sy)) / (2 * sy) * (H - 2 * P);
  const q = (x, y, txt, color) => `<text x="${x}" y="${y}" style="fill:${color};font-weight:700;opacity:.55">${txt}</text>`;
  let svg = `<svg viewBox="0 0 ${W} ${H}">
    <rect x="${X(100)}" y="${P}" width="${W - P - X(100)}" height="${Y(100) - P}" fill="#2f9e44" opacity=".06"/>
    <rect x="${P}" y="${Y(100)}" width="${X(100) - P}" height="${H - P - Y(100)}" fill="#e52e2e" opacity=".06"/>
    <line x1="${X(100)}" y1="${P}" x2="${X(100)}" y2="${H - P}" stroke="var(--border2)"/>
    <line x1="${P}" y1="${Y(100)}" x2="${W - P}" y2="${Y(100)}" stroke="var(--border2)"/>
    ${q(W - P - 60, P + 14, 'Leading', '#2f9e44')}${q(W - P - 74, H - P - 6, 'Weakening', '#f59f00')}
    ${q(P + 4, H - P - 6, 'Lagging', '#e52e2e')}${q(P + 4, P + 14, 'Improving', '#1c7ed6')}
    <text x="${W - P}" y="${H - 8}" text-anchor="end">RS-Ratio →</text><text x="6" y="${P - 10}">↑ RS-Momentum</text>`;
  // 계산 가능 테마는 진하게·이름 표시, 종목 부족 테마는 흐리게 점만 (이름은 툴팁)
  const labels = [];
  for (const t of [...items].sort((a, b) => (b.insufficient ? 0 : 1) - (a.insufficient ? 0 : 1))) {
    const tr = OV.rrg[t.id].filter(p => p.x != null && p.y != null);
    if (!tr.length) continue;
    const col = t.insufficient ? '#adb5bd' : (ST_COLOR[t.state] || '#868e96');
    const op = t.insufficient ? '.35' : '.75';
    const last = tr[tr.length - 1];
    svg += `<polyline points="${tr.map(p => `${X(p.x)},${Y(p.y)}`).join(' ')}" fill="none" stroke="${col}" stroke-width="1.5" opacity="${op}"/>
      <circle cx="${X(last.x)}" cy="${Y(last.y)}" r="${t.insufficient ? 3.5 : 5}" fill="${col}" data-id="${t.id}" style="cursor:pointer"/>`;
    if (!t.insufficient) labels.push({ x: X(last.x) + 7, y: Y(last.y) + 4, txt: t.name });
  }
  // 이름 겹침 방지: y 순으로 정렬해 12px 이상 벌린다
  labels.sort((a, b) => a.y - b.y);
  for (let i = 1; i < labels.length; i++) {
    const p = labels[i - 1], c = labels[i];
    if (Math.abs(c.x - p.x) < 140 && c.y - p.y < 12) c.y = p.y + 12;
  }
  for (const l of labels) svg += `<text x="${l.x}" y="${l.y}" style="paint-order:stroke;stroke:var(--panel);stroke-width:3px">${esc(l.txt)}</text>`;
  el.innerHTML = svg + '</svg>';
  el.querySelectorAll('circle').forEach(c => {
    const t = items.find(i => String(i.id) === c.dataset.id);
    const l = OV.rrg[t.id].at(-1);
    c.addEventListener('mousemove', e => showTip(e, `<b>${esc(t.name)}</b> ${esc(t.state)}<br>RSR ${num(l.x, 1)} · RSM ${num(l.y, 1)}`));
    c.addEventListener('mouseleave', hideTip);
  });
}

function renderFlow() {
  const el = $('#sec-flow');
  const dates = OV.tvs_dates || [];
  const items = OV.themes.filter(t => !t.pending && OV.tvs[t.id]?.some(v => v != null))
    .sort((a, b) => (b.tvs || 0) - (a.tvs || 0)).slice(0, 6);
  if (!items.length || dates.length < 2) { el.innerHTML = '<div class="sec-empty">데이터 없음</div>'; return; }
  const W = 460, H = 320, P = 30, LG = 0;
  const stack = dates.map((_, i) => { let acc = 0; return items.map(t => { const v = OV.tvs[t.id][i] || 0; acc += v; return acc; }); });
  const maxV = Math.max(...stack.map(s => s[s.length - 1])) * 1.08 || 1;
  const X = (i) => P + i / (dates.length - 1) * (W - 2 * P);
  const Y = (v) => H - P - LG - v / maxV * (H - 2 * P - LG);
  let svg = `<svg viewBox="0 0 ${W} ${H}">`;
  for (let k = items.length - 1; k >= 0; k--) {
    const top = dates.map((_, i) => `${X(i)},${Y(stack[i][k])}`);
    const bot = dates.map((_, i) => `${X(i)},${Y(k ? stack[i][k - 1] : 0)}`).reverse();
    svg += `<polygon points="${[...top, ...bot].join(' ')}" fill="${PALETTE[k]}" opacity=".75" data-k="${k}"/>`;
  }
  for (let g = 0; g <= 4; g++) {
    const v = maxV / 1.08 * g / 4;
    svg += `<text x="2" y="${Y(v) + 4}">${(v * 100).toFixed(0)}%</text>`;
  }
  svg += `<text x="${X(0)}" y="${H - 10}">${fd(dates[0])}</text><text x="${X(dates.length - 1)}" y="${H - 10}" text-anchor="end">${fd(dates.at(-1))}</text>`;
  el.innerHTML = svg + '</svg><div class="sec-legend">' + items.map((t, k) =>
    `<span><i style="background:${PALETTE[k]};height:10px;width:10px"></i>${esc(t.name)}</span>`).join('') + '</div>';
  const svgEl = el.querySelector('svg');
  svgEl.addEventListener('mousemove', (e) => {
    const r = svgEl.getBoundingClientRect();
    const i = Math.round(((e.clientX - r.left) / r.width * W - P) / (W - 2 * P) * (dates.length - 1));
    if (i < 0 || i >= dates.length) return hideTip();
    showTip(e, `<b>${fdFull(dates[i])}</b><br>` + items.map((t, k) =>
      `<span style="color:${PALETTE[k]}">■</span> ${esc(t.name)} ${pct(OV.tvs[t.id][i], 1, false)}`).join('<br>'));
  });
  svgEl.addEventListener('mouseleave', hideTip);
}

function renderCands() {
  const el = $('#sec-cands');
  if (OV.regime?.on) { el.innerHTML = '<div class="sec-empty">시장 하락 국면 D 켜짐 — 신규 매수 후보 중단</div>'; return; }
  if (OV.regime?.bear) { el.innerHTML = `<div class="sec-empty">코스피가 200일선 아래 (약세장: ${num(OV.regime.kospi, 2)} &lt; ${num(OV.regime.kospi_ma200, 2)}) — 신규 매수 쉼. 테마 상태는 계속 계산합니다.</div>`; return; }
  if (!OV.candidates.length) { el.innerHTML = '<div class="sec-empty">주도 상태 테마의 조건 충족 종목이 없습니다.</div>'; return; }
  el.innerHTML = `<div class="sec-tbl-wrap"><table class="sec-mini"><thead><tr><th class="l">테마</th><th class="l">종목</th><th class="l">분류</th>
    <th>종가</th><th title="20일 종목 수익 / 테마 지수 수익">테마 대비 20일</th><th class="l">변동성</th></tr></thead><tbody>${OV.candidates.map(c => `
    <tr><td class="l">${esc(c.theme)}</td><td class="l"><a href="/stock?code=${c.code}">${esc(c.name)}</a></td><td class="l">${c.cls}</td>
    <td>${won(c.close)}</td><td class="${cls(c.rel20 - 1)}">${pct(c.rel20 - 1)}</td>
    <td class="l">${c.vol_flag ? '<span class="up">2.5×ATR > 10% — -10% 트레일링에 흔들려 걸리기 쉬움 (눌림 진입·비중 축소 검토)</span>' : '보통'}</td></tr>`).join('')}
    </tbody></table></div><p class="sec-note">최종 선택은 사용자. 매수 후보는 판단 참고용이며 주문 기능은 없습니다.</p>`;
}

// ------------------------------------------------------------------ 보유 종목
async function loadHoldings() {
  const el = $('#sec-holdings');
  let d;
  try { d = await api('/api/sector/holdings'); } catch (e) { el.innerHTML = `<div class="sec-empty">불러오기 실패: ${esc(e.message)}</div>`; return; }
  if (!d.users.length) { el.innerHTML = '<div class="sec-empty">입력된 보유 종목이 없습니다. [+ 보유 종목 추가]로 종목·매수가·매수일을 넣으면 수익률과 손절 점검이 자동으로 나옵니다.</div>'; return; }
  const users = [...d.users].sort((a, b) => (a.username === d.me ? -1 : b.username === d.me ? 1 : a.username.localeCompare(b.username)));
  el.innerHTML = users.map(u => `
    <div class="sec-user"><h4>${esc(u.username)}${u.username === d.me ? '<em>(나)</em>' : ''}<em>${u.items.length}종목</em></h4>
    <div class="sec-tbl-wrap"><table class="sec-tbl" style="min-width:1100px"><thead><tr>
      <th class="l">종목</th><th>매수일</th><th>매수가</th><th>현재가</th><th>수익률</th><th class="l">관리 테마</th>
      <th title="첫 매수일 이후 최고 종가">고점 H</th><th title="H × 0.90 (방식 1, 절대 우선)">−10% 선</th>
      <th title="ATR 추적 손절선 (k × ATR20)">ATR 손절선</th><th class="l">k (출처)</th><th class="l">진단</th>
      <th title="내일 기준선 = max(−10% 선, ATR 손절선)">내일 기준선</th><th class="l">오늘 할 일</th><th></th></tr></thead><tbody>
      ${u.items.map(h => h.error ? `<tr><td class="l">${esc(h.name || h.code)}</td><td colspan="13" class="l dim">${esc(h.error)}</td></tr>` : `
      <tr><td class="l"><a href="/stock?code=${h.code}" class="nm">${esc(h.name)}</a> <span class="sec-small">${h.code}</span></td>
        <td>${fdFull(h.buy_date)}</td><td>${won(h.buy_price)}</td><td>${won(h.close)}<div class="sec-small">${fd(h.date)}</div></td>
        <td class="${cls(h.ret)}"><b>${pct(h.ret, 2)}</b></td>
        <td class="l">${h.theme ? `${esc(h.theme)} ${stChip(h.state)}${h.ref ? '<span class="ref">참고</span>' : ''}` : '<span class="dim">테마 밖</span>'}</td>
        <td>${won(h.H)}<div class="sec-small ${cls(h.from_high)}">${pct(h.from_high)}</div></td>
        <td>${won(h.trail)}</td><td>${won(h.stop)}</td>
        <td class="l">${h.k ?? '–'} <span class="sec-small">${esc((h.k_src || []).join(', '))}</span>${h.k_next !== h.k ? `<div class="sec-small">내일 k=${h.k_next}</div>` : ''}</td>
        <td class="l">${h.diag ? `<b>${esc(h.diag)}</b>` : '<span class="dim">–</span>'}${h.d_on ? ' <span class="sec-small up">D</span>' : ''}</td>
        <td>${won(h.line_tomorrow)}<div class="sec-small">${pct(h.line_dist)}</div></td>
        <td class="l"><span class="sec-act ${h.today === '보유' ? 'hold' : h.today === '1/3 매도' ? 'part' : 'sell'}">${esc(h.today)}</span>
          <div class="sec-small">${esc(h.today_why)}${h.mode2 ? ` · 방식2: ${esc(h.mode2)}` : ''}</div>
          ${h.first_signal && h.first_signal.date !== h.date ? `<div class="sec-small">첫 신호 ${fd(h.first_signal.date)} ${esc(h.first_signal.action)}</div>` : ''}</td>
        <td>${h.can_edit ? `<button type="button" class="sec-ibtn" data-edit="${h.id}">수정</button> <button type="button" class="sec-ibtn" data-del="${h.id}">삭제</button>` : ''}</td></tr>`).join('')}
    </tbody></table></div></div>`).join('') +
    `<p class="sec-note">수량을 받지 않으므로 ‘1/3 매도’는 지시 문구로만 표시하고 집중도·D 국면 비중 상한은 계산하지 않습니다. 매수가는 수정주가 조정(무상증자·분할)을 하지 않은 입력값 그대로입니다.</p>`;
  const all = users.flatMap(u => u.items);
  // 수정은 누르는 순간 먼저 확인받는다 (한 번 넣은 값은 손절 계산의 기준이라 바꾸면 기록이 어긋난다)
  el.querySelectorAll('[data-edit]').forEach(b => b.addEventListener('click', async () => {
    const h = all.find(x => String(x.id) === b.dataset.edit);
    const ok = await confirmBox('보유 종목 수정', `<span class="sec-small">${esc(h.name)} · ${fdFull(h.buy_date)} · ${won(h.buy_price)}원</span><br>정말 수정할까요?<br><b>수정하면 개판이 됩니다.</b><br><span class="sec-small">이전 값은 수정 로그에 남습니다.</span>`, '수정하기');
    if (ok) holdingForm(h);
  }));
  el.querySelectorAll('[data-del]').forEach(b => b.addEventListener('click', async () => {
    const h = all.find(x => String(x.id) === b.dataset.del);
    if (!(await confirmDelete('보유 종목 삭제', `${h.name} (${fdFull(h.buy_date)} ${won(h.buy_price)}원) 를 지웁니다. 수정 로그에는 남습니다.`))) return;
    try { await api(`/api/sector/holdings/${h.id}`, { method: 'DELETE' }); loadHoldings(); } catch (e) { alert(e.message); }
  }));
}

function stockPicker(input, onPick) {
  const box = document.createElement('div');
  box.className = 'sec-ac-list'; box.hidden = true;
  input.parentElement.appendChild(box);
  let timer = null;
  input.addEventListener('input', () => {
    clearTimeout(timer);
    onPick(null);
    const q = input.value.trim();
    if (!q) { box.hidden = true; return; }
    timer = setTimeout(async () => {
      const rows = await api(`/api/stocks/search?q=${encodeURIComponent(q)}&limit=10`).catch(() => []);
      box.innerHTML = rows.map(r => `<div data-c="${r.code}" data-n="${esc(r.name)}">${esc(r.name)}<em>${r.code} ${esc(r.market || '')}</em></div>`).join('');
      box.hidden = !rows.length;
    }, 200);
  });
  box.addEventListener('mousedown', (e) => {
    const it = e.target.closest('[data-c]');
    if (!it) return;
    input.value = it.dataset.n; box.hidden = true;
    onPick({ code: it.dataset.c, name: it.dataset.n });
  });
  input.addEventListener('blur', () => setTimeout(() => { box.hidden = true; }, 150));
}

function holdingForm(h = null) {
  const edit = !!h;
  const { body, foot } = openDlg(edit ? '보유 종목 수정' : '보유 종목 추가', `
    <div class="sec-form">
      <label>종목명</label><div class="sec-ac"><input id="hf-name" autocomplete="off" placeholder="이름 또는 코드로 검색" value="${esc(h?.name || '')}"></div>
      <label>매수가격 (원)</label><input id="hf-price" inputmode="decimal" value="${h ? h.buy_price : ''}">
      <label>매수 날짜</label><input id="hf-date" type="date" value="${h ? fdFull(h.buy_date) : ''}" max="${new Date().toISOString().slice(0, 10)}">
    </div>
    <p class="sec-note">수량은 넣지 않습니다. 수익률·고점·손절선은 매일 종가로 자동 계산됩니다.${edit ? '' : ' 다른 아이디도 이 목록을 볼 수 있습니다.'}</p>
    <div class="sec-err" id="hf-err"></div>`,
  `<button type="button" class="sec-btn" id="hf-cancel">취소</button><button type="button" class="sec-btn primary" id="hf-ok">${edit ? '수정' : '추가'}</button>`, true);
  let pick = h ? { code: h.code, name: h.name } : null;
  stockPicker($('#hf-name', body), (p) => { pick = p; });
  $('#hf-cancel', foot).addEventListener('click', closeDlg);
  $('#hf-ok', foot).addEventListener('click', async () => {
    const err = $('#hf-err', body);
    if (!pick) { err.textContent = '종목을 검색 목록에서 고르세요.'; return; }
    const payload = { code: pick.code, buy_price: $('#hf-price', body).value, buy_date: $('#hf-date', body).value };
    try {
      await api(edit ? `/api/sector/holdings/${h.id}` : '/api/sector/holdings', { method: edit ? 'PUT' : 'POST', body: payload });
      closeDlg(); loadHoldings();
    } catch (e) { err.textContent = e.message; }
  });
}

async function holdingLog() {
  const rows = await api('/api/sector/holdings/log');
  const f = (o) => o ? `${esc(o.code)} · ${won(o.buy_price)}원 · ${fdFull(o.buy_date)}` : '–';
  openDlg('보유 종목 수정 로그', rows.length ? `<table class="sec-mini"><thead><tr><th class="l">시각</th><th class="l">아이디</th><th class="l">한 사람</th>
    <th class="l">동작</th><th class="l">종목</th><th class="l">이전</th><th class="l">이후</th></tr></thead><tbody>${rows.map(r => `
    <tr><td class="l">${new Date(r.at).toLocaleString('ko-KR')}</td><td class="l">${esc(r.owner)}</td><td class="l">${esc(r.actor)}</td>
    <td class="l">${{ create: '추가', update: '<b class="up">수정</b>', delete: '삭제' }[r.action] || esc(r.action)}</td>
    <td class="l">${esc(r.name || '')}</td><td class="l">${f(r.before)}</td><td class="l">${f(r.after)}</td></tr>`).join('')}</tbody></table>`
    : '<div class="sec-empty">기록 없음</div>');
}

// ------------------------------------------------------------------ 구성 관리 (테마 목록 · 후보 · 구성종목 확정)
async function pendingDlg(tab = 'themes') {
  const [kw] = await Promise.all([api('/api/sector/kw-groups')]);
  const admin = isAdmin();
  const tabs = [['themes', `후보 테마 (${OV.theme_count})`], ['kw', '키움 테마'], ['new', `새로 뜨는 키움 테마 (${kw.new_candidates.length})`], ['overlap', `겹침 점검 (${OV.overlaps.length})`]];
  const { body } = openDlg('구성 관리', `<div class="sec-tabs">${tabs.map(([k, l]) => `<button type="button" data-t="${k}" class="${k === tab ? 'on' : ''}">${l}</button>`).join('')}</div><div id="pd-body"></div>
    ${admin ? '' : '<p class="sec-note">테마·구성 확정은 관리자만 할 수 있습니다 (보기만 가능).</p>'}`);
  const sortSt = { kw: { key: 'score', dir: -1 }, new: { key: 'growth', dir: -1 } };
  const sortCols = [['name', '키움 테마그룹', 'l'], ['n', '종목'], ['score', '점수 (순위)'], ['state', '상태', 'l'], ['M', '초과수익'],
    ['tv20', '20일 거래대금'], ['growth', '증가율'], ['overlap', '기존 테마와 겹침']];
  const ST_ORD = { 주도: 4, 후보: 3, 약화: 2, 이탈: 1, 중립: 0 };
  const sval = (g, key) => key === 'score' ? g.pv?.score : key === 'M' ? g.pv?.M
    : key === 'state' ? (g.pv && !g.pv.insufficient ? ST_ORD[g.pv.state] * 1000 + Math.min(999, g.pv.state_days || 0) : null) : g[key];
  const sorted = (arr, { key, dir }) => [...arr].sort((a, b) => {
    const x = sval(a, key), y = sval(b, key);
    if (x == null && y == null) return 0;
    if (x == null) return 1;
    if (y == null) return -1;
    return (key === 'name' ? String(x).localeCompare(String(y), 'ko') : x - y) * dir;
  });
  const show = (t) => {
    body.querySelectorAll('.sec-tabs button').forEach(b => b.classList.toggle('on', b.dataset.t === t));
    const pb = $('#pd-body', body);
    if (t === 'themes') {
      const rows = OV.themes;
      pb.innerHTML = `${admin ? '<div class="sec-actions" style="margin-bottom:10px"><button type="button" class="sec-btn primary" data-new>+ 테마 직접 만들기</button></div>' : ''}
        <p class="sec-note">권장 15~20개 (최소 8개). 테마 소속은 관련성으로만 정하고 최근 성과로 넣고 빼지 않습니다 (3장).</p>
        ${rows.length ? `<table class="sec-mini"><thead><tr><th class="l">테마</th><th class="l">상태</th><th>종목</th><th></th></tr></thead><tbody>${rows.map(t => `
        <tr><td class="l"><b>${esc(t.name)}</b></td><td class="l">${t.pending ? '<span class="up">구성 미확정/계산 대기</span>' : stChip(t.state)}</td><td>${nCell(t)}</td>
        <td>${admin ? `<button type="button" class="sec-ibtn" data-mem="${t.id}">구성종목 확정</button> <button type="button" class="sec-ibtn" data-edit="${t.id}">수정</button> <button type="button" class="sec-ibtn" data-del="${t.id}">삭제</button>` : ''}</td></tr>`).join('')}</tbody></table>` : '<div class="sec-empty">후보 테마가 없습니다. ‘키움 테마’ 탭에서 고르세요.</div>'}`;
    } else if (t === 'kw' || t === 'new') {
      const so = sortSt[t];
      const list = sorted(t === 'kw' ? (kw.all_groups || kw.groups) : kw.new_candidates, so);
      const head = sortCols.map(([k, l, c]) => `<th class="sec-sort${c ? ' ' + c : ''}${so.key === k ? ' on' : ''}" data-sort="${k}" title="누르면 이 항목으로 정렬 (한 번 더 누르면 반대로)">${l}${so.key === k ? (so.dir < 0 ? ' ▼' : ' ▲') : ''}</th>`).join('');
      pb.innerHTML = `<p class="sec-note">${t === 'kw' ? `키움 테마그룹 전체 ${list.length}개 (스냅숏 ${fdFull(kw.snapshot)}) · 항목 이름을 누르면 그 기준으로 정렬.
          <b>점수·순위·상태는 후보 테마와 같은 계산·같은 기준 집단(키움 그룹 전체 + 후보 테마)으로 낸 값</b>${kw.pv_date ? ` (${fdFull(kw.pv_date)} 기준)` : ' (아직 계산 전 — [데이터 갱신·재계산])'} —
          그룹을 그대로 후보 테마로 올리면 같은 점수가 나옵니다. 그룹 구성은 시총 하한 없이 보통주만, 과거 구간도 오늘 구성. 종목이 5개 미만이면 점수 없음` :
        '20일 거래대금 증가율 상위 5개 중 기존 테마와 구성종목 겹침 50% 미만 (3.8, 리포트만 — 추가 여부는 사용자 결정)'}. 체크 후 [선택으로 테마 만들기] — 여러 그룹을 묶어 한 테마로 만들 수 있습니다.</p>
        ${list.length ? `<table class="sec-mini"><thead><tr><th></th>${head}</tr></thead><tbody>${list.map(g => `
        <tr><td>${admin && !g.mapped ? `<input type="checkbox" data-g="${g.grp_cd}" data-n="${esc(g.name)}">` : ''}</td>
        <td class="l"><button type="button" class="sec-kw-tg" data-kw="${g.grp_cd}" title="구성종목 보기">▸ ${esc(g.name)}</button>${g.mapped ? ' <span class="sec-small">(후보 테마에 들어감)</span>' : ''}</td><td>${g.n}</td>
        ${pvCells(g.pv)}<td>${eok(g.tv20)}</td>
        <td class="${cls(g.growth)}">${pct(g.growth, 0)}</td><td>${pct(g.overlap, 0, false)}</td></tr>
        <tr class="sec-kw-row" data-kwrow="${g.grp_cd}" hidden><td></td><td class="l wrap-all" colspan="8">${(g.stocks || []).length ? g.stocks.map(m =>
          `<span class="sec-kw-st${m.in ? ' in' : ''}" title="${m.code}${m.r ? ` · 수익률 ${(kw.mom_windows || [20, 60, 120]).map((w, i) => `${w}일 ${pct(m.r[i])}`).join(' / ')}` : ''} · 20일 거래대금 ${eok(m.tv20)} (직전 20일 대비 ${pct(m.growth, 0)})${m.in ? ' · 이미 다른 후보 테마에 들어 있음' : ''}">${esc(m.name)}
            <span class="${cls(m.M)}">${pct(m.M)}</span> <span class="sec-small">${eok(m.tv20)} <span class="${cls(m.growth)}">${pct(m.growth, 0)}</span></span></span>`).join('')
          : '<span class="dim">구성종목 없음</span>'}</td></tr>`).join('')}</tbody></table>
        <p class="sec-note">테마그룹 이름을 누르면 구성종목이 펼쳐집니다 (20일 거래대금 순). 종목 옆 숫자 = 초과수익 · 20일 거래대금 · 거래대금 증가율 — 그룹 칸과 같은 기간·같은 계산 (마우스를 올리면 20·60·120일 수익률). 굵은 글씨 = 이미 다른 후보 테마에 들어 있는 종목.</p>` : '<div class="sec-empty">후보 없음 (키움 테마 스냅숏이 필요합니다)</div>'}
        ${admin && list.length ? '<div class="sec-actions" style="margin-top:10px"><button type="button" class="sec-btn primary" data-mk>선택으로 테마 만들기</button></div>' : ''}`;
    } else {
      pb.innerHTML = OV.overlaps.length ? `<p class="sec-note">테마 지수 120일 상관 0.8 초과 쌍 — 통합 검토 대상 (3.1). 합칠지는 사용자가 정합니다.</p>
        <table class="sec-mini"><thead><tr><th class="l">테마 A</th><th class="l">테마 B</th><th>상관</th></tr></thead><tbody>${OV.overlaps.map(o => `
        <tr><td class="l">${esc(o.a_name)}</td><td class="l">${esc(o.b_name)}</td><td>${o.corr}</td></tr>`).join('')}</tbody></table>`
        : '<div class="sec-empty">상관 0.8 초과 테마 쌍 없음</div>';
    }
    pb.querySelectorAll('th[data-sort]').forEach(th => th.addEventListener('click', () => {
      const so = sortSt[t], k = th.dataset.sort;
      if (so.key === k) so.dir = -so.dir;
      else { so.key = k; so.dir = k === 'name' ? 1 : -1; }
      show(t);
    }));
    pb.querySelectorAll('[data-kw]').forEach(b => b.addEventListener('click', () => {
      const row = pb.querySelector(`[data-kwrow="${b.dataset.kw}"]`);
      row.hidden = !row.hidden;
      b.textContent = (row.hidden ? '▸ ' : '▾ ') + b.textContent.slice(2);
    }));
    pb.querySelector('[data-new]')?.addEventListener('click', () => themeForm(null, [], kw));
    pb.querySelector('[data-mk]')?.addEventListener('click', () => {
      const sel = [...pb.querySelectorAll('input[data-g]:checked')].map(c => ({ grp_cd: c.dataset.g, name: c.dataset.n }));
      if (!sel.length) return alert('키움 테마그룹을 하나 이상 체크하세요.');
      themeForm(null, sel, kw);
    });
    pb.querySelectorAll('[data-mem]').forEach(b => b.addEventListener('click', () => membersDlg(+b.dataset.mem)));
    pb.querySelectorAll('[data-edit]').forEach(b => b.addEventListener('click', async () => {
      const d = await api(`/api/sector/theme/${b.dataset.edit}`);
      themeForm(d.theme, [], kw);
    }));
    pb.querySelectorAll('[data-del]').forEach(b => b.addEventListener('click', async () => {
      const t = OV.themes.find(x => String(x.id) === b.dataset.del);
      if (!(await confirmDelete('테마 삭제', `'${t.name}' 테마와 확정한 구성종목이 지워집니다. 변경 기록에는 남습니다.`))) return;
      await api(`/api/sector/themes/${t.id}`, { method: 'DELETE' }).catch(e => alert(e.message));
      await loadOverview(); pendingDlg('themes');
    }));
  };
  body.querySelectorAll('.sec-tabs button').forEach(b => b.addEventListener('click', () => show(b.dataset.t)));
  show(tab);
}

function themeForm(theme, preGroups, kw) {
  const groups = new Map((kw.all_groups || []).map(g => [g.grp_cd, g.name]));
  const sel = new Set(theme ? JSON.parse(theme.kw_groups || '[]') : preGroups.map(g => g.grp_cd));
  const { body, foot } = openDlg(theme ? `테마 수정: ${theme.name}` : '새 테마 확정', `
    <div class="sec-form">
      <label>테마 이름</label><input id="tf-name" maxlength="40" value="${esc(theme?.name || (preGroups.length === 1 ? preGroups[0].name : ''))}" placeholder="예: 조선">
      <label>설명</label><input id="tf-desc" maxlength="300" value="${esc(theme?.description || '')}" placeholder="예: 선박 건조·기자재">
      <label>키워드</label><input id="tf-kw" maxlength="300" value="${esc(theme?.keywords || '')}" placeholder="쉼표로 구분 (E3 관련 매출 추출 때 사용 예정)">
      <label>ETF 코드</label><input id="tf-etf" value="${esc(JSON.parse(theme?.etfs || '[]').join(','))}" placeholder="선택 · 쉼표로 구분 (E1 — 구성종목 소스 연결 후 사용)">
      <label>키움 테마그룹</label><div><input id="tf-gq" placeholder="그룹 이름으로 찾기" style="margin-bottom:6px"><div class="sec-chips" id="tf-groups"></div></div>
    </div><div class="sec-err" id="tf-err"></div>`,
  `<button type="button" class="sec-btn" id="tf-cancel">취소</button><button type="button" class="sec-btn primary" id="tf-ok">${theme ? '수정' : '테마 확정'}</button>`);
  const drawChips = () => {
    const q = $('#tf-gq', body).value.trim();
    const list = [...groups.entries()].filter(([cd, n]) => sel.has(cd) || (q && n.includes(q))).slice(0, 60);
    $('#tf-groups', body).innerHTML = list.map(([cd, n]) => `<span class="sec-chip ${sel.has(cd) ? 'on' : ''}" data-cd="${cd}">${esc(n)}</span>`).join('') ||
      '<span class="sec-small">이름을 입력하면 그룹이 나옵니다</span>';
  };
  $('#tf-gq', body).addEventListener('input', drawChips);
  $('#tf-groups', body).addEventListener('click', (e) => {
    const c = e.target.closest('[data-cd]'); if (!c) return;
    sel.has(c.dataset.cd) ? sel.delete(c.dataset.cd) : sel.add(c.dataset.cd); drawChips();
  });
  drawChips();
  $('#tf-cancel', foot).addEventListener('click', () => pendingDlg('themes'));
  $('#tf-ok', foot).addEventListener('click', async () => {
    const payload = { name: $('#tf-name', body).value, description: $('#tf-desc', body).value, keywords: $('#tf-kw', body).value,
      etfs: $('#tf-etf', body).value.split(',').map(s => s.trim()).filter(Boolean), kw_groups: [...sel] };
    try {
      const r = await api(theme ? `/api/sector/themes/${theme.id}` : '/api/sector/themes', { method: theme ? 'PUT' : 'POST', body: payload });
      await loadOverview();
      membersDlg(theme ? theme.id : r.id);
    } catch (e) { $('#tf-err', body).textContent = e.message; }
  });
}

async function membersDlg(tid) {
  const d = await api(`/api/sector/themes/${tid}/member-candidates`);
  const admin = isAdmin();
  const state = new Map(d.members.map(m => [m.code, { cls: m.cls || m.suggest, pinned: m.pinned }]));
  const { body, foot } = openDlg(`구성종목 확정: ${d.theme.name}`, `
    <p class="sec-note">${esc(d.rule_note)} 회색 기본값은 제안(키움 테마 포함 + 보통주 + 시총 3,000억 이상 → related)이며, [확정]을 눌러야 반영됩니다. 승인 다음 거래일부터 적용 (3.9).</p>
    <div class="sec-tbl-wrap"><table class="sec-mini"><thead><tr><th class="l">종목</th><th>시총</th><th>20일 평균 거래대금</th>
      <th title="ETF 포함 비율 — 소스 미확정">E1</th><th title="키움 테마 포함">E2</th><th title="사업보고서 관련 매출 비중 — 미연결">E3</th>
      <th title="그 종목을 뺀 테마 지수와의 120일 상관/베타">E4</th><th class="l">다른 테마</th><th class="l">분류</th><th title="여러 테마에 걸릴 때 이 테마로 고정">고정</th></tr></thead>
      <tbody>${d.members.map(m => `<tr data-code="${m.code}">
        <td class="l"><b>${esc(m.name)}</b> <span class="sec-small">${m.code} ${esc(m.market)}</span>
          ${m.not_common ? '<div class="sec-small up">보통주 아님 (시장 범위 밖)</div>' : ''}${m.small ? '<div class="sec-small up">시총 하한 미달</div>' : ''}${m.low_tv ? '<div class="sec-small up">거래대금 하한 미달</div>' : ''}</td>
        <td>${eok(m.mcap)}</td><td>${eok(m.tv20)}</td><td class="dim">–</td>
        <td>${m.E2 ? `<span title="${esc(m.E2_groups.join(', '))}">1</span>` : '0'}</td><td class="dim">–</td>
        <td>${m.E4 ? `${num(m.E4.corr, 2)}/${num(m.E4.beta, 2)}${m.E4.review ? ' <b class="up">검토</b>' : ''}` : '–'}</td>
        <td class="l sec-small wrap">${esc(m.other_themes.join(', '))}</td>
        <td class="l"><span class="sec-seg">${['core', 'related', 'exclude'].map(v => `<button type="button" data-v="${v}" ${admin ? '' : 'disabled'}>${{ core: 'core', related: 'related', exclude: '제외' }[v]}</button>`).join('')}</span>
          ${m.cls ? '' : '<span class="sec-small"> 제안</span>'}</td>
        <td><input type="checkbox" data-pin ${m.pinned ? 'checked' : ''} ${admin ? '' : 'disabled'}></td></tr>`).join('')}</tbody></table></div>
    <div class="sec-actions" style="margin-top:10px"><div class="sec-ac" style="width:260px"><input id="md-add" class="sec-btn" style="width:100%;text-align:left" placeholder="+ 종목 직접 추가 (검색)" ${admin ? '' : 'disabled'}></div></div>
    <div class="sec-err" id="md-err"></div>`,
  admin ? `<button type="button" class="sec-btn" id="md-back">테마 목록</button><button type="button" class="sec-btn primary" id="md-ok">확정</button>`
    : `<button type="button" class="sec-btn" id="md-back">테마 목록</button>`);
  const paint = () => body.querySelectorAll('tr[data-code]').forEach(tr => {
    const s = state.get(tr.dataset.code);
    tr.querySelectorAll('.sec-seg button').forEach(b => b.classList.toggle('on', b.dataset.v === s.cls));
    tr.style.opacity = s.cls === 'exclude' ? '.55' : '1';
  });
  body.addEventListener('click', (e) => {
    const b = e.target.closest('.sec-seg button'); if (!b || b.disabled) return;
    state.get(b.closest('tr').dataset.code).cls = b.dataset.v; paint();
  });
  body.addEventListener('change', (e) => {
    if (e.target.matches('[data-pin]')) state.get(e.target.closest('tr').dataset.code).pinned = e.target.checked;
  });
  paint();
  if (admin) stockPicker($('#md-add', body), (p) => {
    if (!p || state.has(p.code)) return;
    state.set(p.code, { cls: 'related', pinned: false });
    const tr = document.createElement('tr');
    tr.dataset.code = p.code;
    tr.innerHTML = `<td class="l"><b>${esc(p.name)}</b> <span class="sec-small">${p.code} 직접 추가</span></td><td colspan="7" class="dim l">E2 없음 — 사용자 판단으로 추가</td>
      <td class="l"><span class="sec-seg">${['core', 'related', 'exclude'].map(v => `<button type="button" data-v="${v}">${{ core: 'core', related: 'related', exclude: '제외' }[v]}</button>`).join('')}</span></td><td><input type="checkbox" data-pin></td>`;
    body.querySelector('tbody').prepend(tr); paint(); $('#md-add', body).value = '';
  });
  $('#md-back', foot).addEventListener('click', () => pendingDlg('themes'));
  $('#md-ok', foot)?.addEventListener('click', async () => {
    const members = [...state.entries()].map(([code, s]) => {
      const m = d.members.find(x => x.code === code) || {};
      return { code, cls: s.cls, pinned: s.pinned, evidence: { E1: null, E2: m.E2 ?? 0, E2_groups: m.E2_groups || [], E3: null, E4: m.E4 || null } };
    });
    const nIn = members.filter(m => m.cls !== 'exclude').length;
    const ok = await confirmBox('구성종목 확정', `<b>${esc(d.theme.name)}</b>: core·related ${nIn}개로 확정합니다.${nIn < 5 ? '<br><b>5개 미만이면 순위·점수 계산에서 빠집니다 (insufficient).</b>' : ''}<br><span class="sec-small">변경 기록에 남고, 다음 [데이터 갱신·재계산]부터 반영됩니다.</span>`, '확정', false);
    if (!ok) return;
    try {
      const r = await api(`/api/sector/themes/${tid}/members`, { method: 'PUT', body: { members } });
      $('#md-err', body).textContent = '';
      await loadOverview();
      openDlg('확정 완료', `<p>${r.changed}건 반영 (적용 시작 ${esc(r.effective_from)}).</p><p>점수·신호등에 반영하려면 [데이터 갱신·재계산]을 누르세요.</p>`,
        `<button type="button" class="sec-btn" id="dn-list">테마 목록</button><button type="button" class="sec-btn primary" id="dn-re">지금 재계산</button>`, true);
      $('#dn-list').addEventListener('click', () => pendingDlg('themes'));
      $('#dn-re').addEventListener('click', () => { closeDlg(); startRefresh(false); });
    } catch (e) { $('#md-err', body).textContent = e.message; }
  });
}

// ------------------------------------------------------------------ 갱신 · 변경 기록
async function refreshDlg() {
  openDlg('데이터 갱신·재계산', `<p>① 키움 테마 스냅숏 (조회 전용 TR ka90001·ka90002, 2~3분) ② KOSPI·KOSDAQ 지수 ③ 시장 합계·점수·신호등·국면 재계산.</p>
    <p>저녁 배치(평일 20:05)가 매일 자동으로 돌리므로 보통은 누를 필요가 없습니다. 구성 확정 직후 바로 보고 싶을 때 쓰세요.</p>`,
  `<button type="button" class="sec-btn" id="rf-calc">재계산만 (빠름)</button><button type="button" class="sec-btn primary" id="rf-all">스냅숏 포함 전체</button>`, true);
  $('#rf-calc').addEventListener('click', () => { closeDlg(); startRefresh(false); });
  $('#rf-all').addEventListener('click', () => { closeDlg(); startRefresh(true); });
}

async function startRefresh(snapshot) {
  try { await api('/api/sector/refresh', { method: 'POST', body: { snapshot } }); } catch (e) { return alert(e.message); }
  pollRefresh();
}

async function pollRefresh() {
  const b = $('#sec-btn-refresh');
  b.disabled = true; b.textContent = '계산 중…';
  for (;;) {
    await new Promise(r => setTimeout(r, 2000));
    const s = await api('/api/sector/refresh').catch(() => null);
    if (!s || !s.running) {
      b.disabled = false; b.textContent = '데이터 갱신·재계산';
      if (s?.error) alert(`갱신 실패: ${s.error}`);
      await loadOverview(); await loadHoldings();
      return;
    }
  }
}

async function changeLog() {
  const rows = await api('/api/sector/change-log');
  const A = { theme_create: '테마 생성', theme_update: '테마 수정', theme_delete: '테마 삭제', members_update: '구성 확정' };
  openDlg('테마·구성 변경 기록', rows.length ? `<table class="sec-mini"><thead><tr><th class="l">시각</th><th class="l">사람</th><th class="l">동작</th><th class="l">대상</th><th class="l">내용</th></tr></thead><tbody>${rows.map(r => {
    let det = '';
    try {
      const j = JSON.parse(r.detail);
      det = Array.isArray(j) ? j.map(c => `${c.name ? c.name + ' ' : ''}${c.code} ${c.from || '신규'}→${c.to}${c.pinned ? '📌' : ''}`).join(', ') : (j.name || j.after?.name || '');
    } catch { det = r.detail; }
    const tname = r.action === 'members_update' ? (OV.themes.find(t => String(t.id) === r.target)?.name || r.target) : r.target;
    return `<tr><td class="l">${new Date(r.at).toLocaleString('ko-KR')}</td><td class="l">${esc(r.actor)}</td><td class="l">${A[r.action] || esc(r.action)}</td>
      <td class="l">${esc(tname)}</td><td class="l sec-small" style="white-space:normal">${esc(det)}</td></tr>`;
  }).join('')}</tbody></table>` : '<div class="sec-empty">기록 없음</div>');
}

// ------------------------------------------------------------------ 시작
$('#sec-btn-add').addEventListener('click', () => holdingForm());
$('#sec-btn-hlog').addEventListener('click', () => holdingLog().catch(e => alert(e.message)));
$('#sec-btn-pending').addEventListener('click', () => pendingDlg().catch(e => alert(e.message)));
$('#sec-btn-refresh').addEventListener('click', refreshDlg);
$('#sec-btn-log').addEventListener('click', () => changeLog().catch(e => alert(e.message)));
window.addEventListener('trp-theme-changed', () => { if (OV) { renderRRG(); renderFlow(); } });

(async () => {
  ME = (await api('/api/me').catch(() => null))?.user || null;
  if (isAdmin()) $('#sec-btn-refresh').hidden = false;
  await loadOverview().catch(e => { $('#sec-notes').innerHTML = `<div class="sec-warn">불러오기 실패: ${esc(e.message)}</div>`; });
  await loadHoldings();
})();
