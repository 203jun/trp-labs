// 카드 보기 공용 (장부 화면 카드 탭 · 종목상세 핵심사항). 스타일은 common/card.css.
// d = /api/ledgers/{id}/card 또는 /api/stocks/{code}/cards 의 한 항목 {data, raw, as_of, saved_by, saved_at}
//   data = save_card 가 저장한 칸별 내용(backend/web/card.py). 없으면(2026-12-10 이전 붙여넣기 카드) raw 를 글로.
// 7칸: 한 줄 · 시장과 다른 점 · 핵심 동인 · 리스크 · 섹터 호재·악재 · 일정 · 장부 밖 점검.
// 동인·리스크는 '지금 상태'(문장)를 제목 아래 글로, 판정 칸(깨지는 조건 등)은 강조. 예전 판의 행동 조건(rules)은 그리지 않는다.
// opts.compact = 종목상세: 장부 밖 점검은 접어 둔다. opts.planEdit = 계획 칸에 [계획 고치기] 버튼(동작은 stock/cards.js).
// 계획(2026-12-18, backend/web/plan.py) = 가격대(역할·구간·겹침·과거 20일 지킴 %·이유) + 기다리는 것 + 한 줄.
//   c.close_now(최신 종가)가 있으면 '지금 대비'와 현재가 줄을 그 값으로.
import { mdHtml } from './md.js?v=2';

const esc = (s) => String(s ?? '').replace(/[&<>"']/g, c =>
  ({ '&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;', "'": '&#39;' }[c]));
const dash = (s) => (s && s !== '-' ? esc(s) : '<span class="cd-none">-</span>');
const when = (iso) => !iso ? '' : new Date(iso).toLocaleString('sv-SE',
  { timeZone: 'Asia/Seoul', year: 'numeric', month: '2-digit', day: '2-digit' });

function items(list, cls, label, fields) {
  if (!list.length) return '';
  return `<div class="cd-sec"><div class="cd-s-title">${label}</div><div class="cd-items">
    ${list.map((x, i) => `<div class="cd-item ${cls}">
      <div class="cd-i-head"><span class="cd-no">${i + 1}</span><span class="cd-what">${esc(x.what)}</span>
        ${x.basis ? `<span class="cd-basis">${esc(x.basis)}</span>` : ''}</div>
      ${x.now ? `<p class="cd-now">${esc(x.now)}</p>` : ''}
      <dl>${fields.map(([k, t, hl]) => `<div class="${hl ? 'hl' : ''}"><dt>${t}</dt><dd>${dash(x[k])}</dd></div>`).join('')}</dl>
    </div>`).join('')}</div></div>`;
}

// 섹터 호재·악재(섹터 전체 이야기): 무엇 · 자세히 · 이 종목에 닿는 길 · 출처.
// 출처가 '장부에 없음…'이면 따로 표시 (다음 스터디에서 확인할 것). 2026-12-11 이전 판은 detail 없음
function sectorBox(title, list, cls) {
  return `<div class="cd-sct ${cls}"><b>${title}</b>${list.length ? `<ul>${list.map(x => {
    const out = /장부에\s*없/.test(x.source || '');
    return `<li><div class="cd-sct-what">${esc(x.what)}</div>
      ${x.detail ? `<div class="cd-sct-det">${esc(x.detail)}</div>` : ''}
      <div class="cd-sct-imp"><span>이 종목</span>${esc(x.impact)}</div>
      ${x.source ? `<div class="cd-sct-src${out ? ' out' : ''}">${esc(x.source)}</div>` : ''}</li>`;
  }).join('')}</ul>` : '<span class="cd-none">없음</span>'}</div>`;
}

function table(heads, rows, cls = '') {
  return `<div class="cd-tw"><table class="cd-tbl ${cls}"><thead><tr>${heads.map(h => `<th>${h}</th>`).join('')}</tr></thead>
    <tbody>${rows.map(r => `<tr>${r.map((c, i) => `<td class="${i === 0 ? 'v' : ''}">${dash(c)}</td>`).join('')}</tr>`).join('')}</tbody></table></div>`;
}

function fold(title, n, body, open = false) {
  return `<details class="cd-sec cd-fold-sec"${open ? ' open' : ''}><summary>${title}
    ${n != null ? `<span class="cd-n">${n}</span>` : ''}</summary>${body}</details>`;
}

const ROLE_CLS = { 저항: 'res', 과열: 'hot', 관심: 'watch', 조심: 'care' };
export const ROLE_DESC = {
  과열: '현재가 위 — 넘으면 기대가 가격에 다 들어간 자리',
  저항: '현재가 위 — 올라가다 막힐 가능성이 높은 자리',
  관심: '현재가 아래 — 내려오면 다시 볼 만한 자리',
  조심: '현재가 아래 — 종가로 깨지면 생각을 다시 할 자리',
};
const man = (p) => p >= 10000 ? `${+(p / 10000).toFixed(p >= 1e6 ? 0 : 1)}만` : Number(p).toLocaleString();

export function planHtml(p, now, opts = {}) {
  const has = p && ((p.levels || []).length || (p.waiting || []).length || p.note);
  const btn = opts.planEdit ? `<button type="button" class="cd-plan-edit" data-act="plan-edit">${has ? '계획 고치기' : '계획 직접 만들기'}</button>` : '';
  if (!has) {
    return opts.planEdit ? `<div class="cd-sec cd-plan empty"><div class="cd-s-title">계획 ${btn}</div>
      <p class="cd-none">계획 칸이 없습니다 — 오른쪽 위 [카드 만들기]로 다시 만들거나 직접 만드세요.</p></div>` : '';
  }
  const close = now?.close || p.close;
  const lv = [...(p.levels || [])].sort((a, b) => b.hi - a.hi);
  const rows = [];
  let done = !close;
  const nowRow = `<div class="cd-pl-now"><span>현재가 ${Number(close).toLocaleString()}${now?.date ? ` <small>${now.date.slice(4, 6)}.${now.date.slice(6)}</small>` : ''}</span></div>`;
  for (const x of lv) {
    if (!done && (x.lo + x.hi) / 2 < close) { rows.push(nowRow); done = true; }
    const dist = close ? ((x.lo + x.hi) / 2 / close - 1) * 100 : x.dist;
    const inZone = close && x.lo <= close && close <= x.hi;
    const held = x.held20 != null ? `<span class="cd-pl-held" title="과거 비슷한 구간(같은 방향·겹침·폭)이 닿은 뒤 20거래일 지켜진 비율${x.base20 != null ? ` · 같은 폭 아무 가격 ${x.base20}%` : ''}">지킴 ${Math.round(x.held20)}%</span>`
      : `<span class="cd-pl-held none" title="${inZone || x.dist === 0 || (x.lo <= p.close && p.close <= x.hi) ? '저장 때 가격이 이 구간 안에 있어 과거 지킴 수치가 없음' : '과거 지킴 수치 없음'}">지킴 –</span>`;
    // 예전 카드: why 끝에 AI 가 다시 적은 숫자(과거 20일 지킴 N% 등)는 옆 칸과 겹치니 지운다
    const why = String(x.why || '').replace(/[,·]?\s*(지금 걸친 구간이라\s*)?과거(\s*20일)?\s*지킴\s*(\d+%|수치 없음)/g, '').trim();
    rows.push(`<div class="cd-pl-row ${ROLE_CLS[x.role] || ''}">
      <span class="cd-pl-role" title="${esc(ROLE_DESC[x.role] || '')}">${esc(x.role)}</span>
      <span class="cd-pl-rng">${x.lo === x.hi ? Number(x.lo).toLocaleString() : `${Number(x.lo).toLocaleString()} ~ ${Number(x.hi).toLocaleString()}`}</span>
      <span class="cd-pl-dist${inZone ? ' at' : ''}">${inZone ? '지금 여기' : `${dist > 0 ? '+' : ''}${dist.toFixed(1)}%`}</span>
      <span class="cd-pl-score" title="겹친 근거 ${x.score || 0}가지${x.families ? ': ' + x.families.join('·') : ''} (많을수록 단단한 자리)">${'●'.repeat(Math.min(x.score || 0, 5))}</span>
      ${held}
      <span class="cd-pl-why"${why !== x.why ? ` title="${esc(x.why)}"` : ''}>${esc(why)}</span></div>`);
  }
  if (!done) rows.push(nowRow);
  const wait = (p.waiting || []).length ? `<div class="cd-pl-wait"><b>기다리는 것</b>${p.waiting.map(w =>
    `<span class="cd-pl-w">${esc(w.what)}${w.when ? ` <small>${esc(w.when)}</small>` : ''}</span>`).join('')}</div>` : '';
  const legend = `<details class="cd-pl-help"><summary>읽는 법</summary><ul>
    ${Object.entries(ROLE_DESC).map(([k, v]) => `<li><span><span class="cd-pl-chip ${ROLE_CLS[k]}">${k}</span></span><span>${esc(v.replace(' — ', ', '))}</span></li>`).join('')}
    <li><b class="cd-pl-dot">●●●</b><span>겹친 근거 수(차트·매물대·평균단가·이평·수급·밸류·리포트) — 많을수록 단단한 자리</span></li>
    <li><b>지킴 N%</b><span>과거 5년 비슷한 구간에 닿은 뒤 20거래일 동안 지켜진 비율(종가가 구간 밖 2% 넘게 안 나감)</span></li>
    <li class="full"><span>가격은 서버 가격대 후보에서만 고름 · 매일 점검이 이 계획과 그날 가격을 비교</span></li></ul></details>`;
  return `<div class="cd-sec cd-plan"><div class="cd-s-title">계획 <small class="cd-pl-base">${p.base_date ? `${esc(p.base_date)} 종가 ${man(p.close)} 기준` : ''}</small>${btn}</div>
    ${p.note ? `<div class="cd-pl-note">${esc(p.note)}</div>` : ''}
    <div class="cd-pl-list">${rows.join('')}</div>${wait}${legend}</div>`;
}

export function cardHtml(c, opts = {}) {
  const meta = `기준일 ${esc(c.as_of || when(c.saved_at) || '-')}${c.saved_by ? ` · ${esc(c.saved_by)}` : ''}`;
  const d = c.data;
  if (!d) {
    return `<div class="cd-head"><div class="cd-asof">${meta} · 예전 형식 카드</div></div>
      <div class="cd-old">${mdHtml(c.raw || '')}</div>`;
  }
  const sec = d.sector || { good: [], bad: [] };
  return `
    <div class="cd-head">
      <div class="cd-asof">${meta}</div>
      <div class="cd-one">${esc(d.oneline)}</div>
    </div>
    <div class="cd-view">
      <div class="cd-v market"><b>시장이 보는 것</b><span>${dash(d.view.market)}</span></div>
      <div class="cd-v ours"><b>우리가 보는 것</b><span>${dash(d.view.ours)}</span></div>
    </div>
    ${planHtml(d.plan, c.close_now, opts)}
    ${items(d.drivers, 'drv', '핵심 동인', [['watch', '볼 지표'], ['breaks', '깨지는 조건', true]])}
    ${items(d.risks, 'rsk', '리스크', [['signal', '먼저 오는 신호'], ['trigger', '현실이 되는 조건', true]])}
    ${sec.good.length || sec.bad.length ? `<div class="cd-sec"><div class="cd-s-title">섹터${sec.name ? ` <span class="cd-sct-name">${esc(sec.name)}</span>` : ' 호재·악재'}</div>
      ${sec.now ? `<p class="cd-sct-now"><b>업황 지금</b>${esc(sec.now)}</p>` : ''}
      <div class="cd-sector">${sectorBox('호재', sec.good, 'good')}${sectorBox('악재', sec.bad, 'bad')}</div></div>` : ''}
    ${d.events.length ? `<div class="cd-sec"><div class="cd-s-title">일정</div><div class="cd-events">
      ${d.events.map(x => `<div class="cd-ev"><span class="cd-date">${esc(x.date)}</span><span class="cd-ev-t">${esc(x.event)}</span>
        ${x.watch ? `<span class="cd-ev-w">${esc(x.watch)}</span>` : ''}</div>`).join('')}</div></div>` : ''}
    ${(d.outside || []).length ? fold('장부 밖 점검', d.outside.length,
      table(['무엇', '출처', '다음 스터디 질문'], d.outside.map(x => [x.what, x.source, x.question])), !opts.compact) : ''}`;
}
