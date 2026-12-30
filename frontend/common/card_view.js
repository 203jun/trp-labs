// 카드 보기 공용 (장부 화면 카드 탭 · 종목상세 핵심사항). 스타일은 common/card.css.
// d = /api/ledgers/{id}/card 또는 /api/stocks/{code}/cards 의 한 항목 {data, raw, as_of, saved_by, saved_at}
//   data = save_card 가 저장한 칸별 내용(backend/web/card.py). 없으면(2026-12-10 이전 붙여넣기 카드) raw 를 글로.
// 6칸: 한 줄 · 투자포인트(drivers) · 리스크 · 섹터 호재·악재 · 일정 · 장부 밖 점검.
// 동인·리스크는 '지금 상태'(문장)를 제목 아래 글로, 판정 칸(포기 조건 등)은 강조. 예전 판의 행동 조건(rules)은 그리지 않는다.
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
  return `<div class="cd-sec ${cls}"><div class="cd-s-title">${label}</div><div class="cd-items">
    ${list.map((x, i) => `<div class="cd-item ${cls}">
      <div class="cd-i-head"><span class="cd-no">${i + 1}</span><span class="cd-what">${esc(x.what)}</span>
</div>
      ${x.now ? `<p class="cd-now">${esc(x.now)}</p>` : ''}
      <dl>${fields.map(([k, t]) => `<div><dt>${t}</dt><dd>${dash(x[k])}</dd></div>`).join('')}</dl>
    </div>`).join('')}</div></div>`;
}

// 섹터 호재·악재(섹터 전체 이야기): 무엇 · 자세히 · 이 종목에 닿는 길 · 출처.
// 출처가 '장부에 없음…'이면 따로 표시 (다음 스터디에서 확인할 것). 2026-12-11 이전 판은 detail 없음
function sectorBox(title, list, cls) {
  return `<div class="cd-sct ${cls}"><b>${title}</b>${list.length ? `<ul>${list.map(x => {
    return `<li><div class="cd-sct-what">${esc(x.what)}</div>
      ${x.detail ? `<div class="cd-sct-det">${esc(x.detail)}</div>` : ''}
      <div class="cd-sct-imp"><span>이 종목</span>${esc(x.impact)}</div>
      </li>`;   // 출처(장부 이슈·장부 밖)는 저장만, 화면엔 안 보임 (2026-12-19)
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

// 계획 가격선 (2026-12-25): 위 2 · 위 1 · 아래 1 · 아래 2 — 서버가 가격대 후보에서 자동으로 고름(plan.py). 예전 역할(관심·조심·저항·과열)도 그림
const ROLE_CLS = { '위 2': 'hot', '위 1': 'res', '아래 1': 'watch', '아래 2': 'care', 저항: 'res', 과열: 'hot', 관심: 'watch', 조심: 'care' };
export const ROLE_DESC = {
  '위 2': '현재가 위 — 위 1 다음으로 막힐 곳',
  '위 1': '현재가 위 — 먼저 막힐 곳',
  '아래 1': '현재가 아래 — 먼저 받칠 곳',
  '아래 2': '현재가 아래 — 무너지면 계획을 다시 볼 곳',
};
const OLD_DESC = {
  과열: '(예전 계획) 현재가 위 — 넘으면 기대가 가격에 다 들어간 자리',
  저항: '(예전 계획) 현재가 위 — 올라가다 막힐 가능성이 높은 자리',
  관심: '(예전 계획) 현재가 아래 — 내려오면 다시 볼 만한 자리',
  조심: '(예전 계획) 현재가 아래 — 종가로 깨지면 생각을 다시 할 자리',
};
const man = (p) => p >= 10000 ? `${+(p / 10000).toFixed(p >= 1e6 ? 0 : 1)}만` : Number(p).toLocaleString();

export function planHtml(p, now, opts = {}) {
  const has = p && ((p.levels || []).length || (p.waiting || []).length || p.note);
  // [다시 고르기] = 서버가 지금 후보로 선을 다시 고름 · [직접 고르기] = 후보 목록에서 사람이 고름 (stock/cards.js)
  const btn = opts.planEdit ? `<span class="cd-plan-btns"><button type="button" class="cd-plan-edit" data-act="plan-auto"
      title="서버가 지금 가격대 후보에서 위 2·위 1·아래 1·아래 2 를 다시 고릅니다(겹침·최근 우선 — AI 가 고른 선·알림 선은 지워짐). 기다리는 것·한 줄은 그대로, 새 판으로 저장">서버로 다시 고르기</button>
    <button type="button" class="cd-plan-edit" data-act="plan-edit" title="가격대 후보 목록에서 선을 직접 고릅니다. 직접 고른 선은 주간 갱신 때 가격이 넘었을 때만 다시 맞춰집니다">직접 고르기</button></span>` : '';
  if (!has) {
    return opts.planEdit ? `<div class="cd-sec cd-plan empty"><div class="cd-s-title">계획 ${btn}</div>
      <p class="cd-none">계획 칸이 없습니다 — [다시 고르기]로 서버가 고르게 하거나 [직접 고르기]로 고르세요.</p></div>` : '';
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
    const src = p.mode === 'ai' || x.src === 'ai' ? `<small class="cd-pl-src ${x.src === 'ai' ? 'ai' : ''}" title="${x.src === 'ai' ? 'AI 가 카드 판단에 맞춰 서버 가격대 후보에서 고른 선' : x.src === 'manual' ? '사람이 직접 고른 선' : 'AI 가 고르지 않았거나 받아 주지 않은 칸 — 서버가 자동으로 고른 선'}">${x.src === 'ai' ? 'AI' : x.src === 'manual' ? '직접' : '서버'}</small>` : '';
    const why = String(x.why || '').replace(/[,·]?\s*(지금 걸친 구간이라\s*)?과거(\s*20일)?\s*지킴\s*(\d+%|수치 없음)/g, '').trim();
    rows.push(`<div class="cd-pl-row ${ROLE_CLS[x.role] || ''}">
      <span class="cd-pl-role" title="${esc(ROLE_DESC[x.role] || OLD_DESC[x.role] || '')}">${esc(x.role)}</span>
      <span class="cd-pl-rng">${x.lo === x.hi ? Number(x.lo).toLocaleString() : `${Number(x.lo).toLocaleString()} ~ ${Number(x.hi).toLocaleString()}`}</span>
      <span class="cd-pl-dist${inZone ? ' at' : ''}">${inZone ? '지금 여기' : `${dist > 0 ? '+' : ''}${dist.toFixed(1)}%`}</span>
      <span class="cd-pl-score" title="겹친 근거 ${x.score || 0}가지${x.families ? ': ' + x.families.join('·') : ''} (많을수록 단단한 자리)">${'●'.repeat(Math.min(x.score || 0, 5))}</span>
      ${held}
      <span class="cd-pl-why">${src}${x.reason ? `<span class="cd-pl-rs">${esc(x.reason)}</span><small class="cd-pl-ev"${why !== x.why ? ` title="${esc(x.why)}"` : ''}>근거: ${esc(why)}</small>`
        : `<span${why !== x.why ? ` title="${esc(x.why)}"` : ''}>${esc(why)}</span>`}${x.alert ? `<span class="cd-pl-alert" title="알림 선 — 그날 고가·저가가 이 구간에 닿으면 매일 점검이 이 종목을 봅니다(같은 선은 20거래일에 한 번)"><b>◆ 닿으면</b> ${esc(x.watch || '판단 다시 보기')}</span>` : ''}</span></div>`);
  }
  if (!done) rows.push(nowRow);
  const wait = (p.waiting || []).length ? `<div class="cd-pl-wait"><b>기다리는 것</b>${p.waiting.map(w =>
    `<span class="cd-pl-w">${esc(w.what)}${w.when ? ` <small>${esc(w.when)}</small>` : ''}</span>`).join('')}</div>` : '';
  const legend = `<details class="cd-pl-help"><summary>읽는 법</summary><ul>
    ${Object.entries(ROLE_DESC).map(([k, v]) => `<li><span><span class="cd-pl-chip ${ROLE_CLS[k]}">${k}</span></span><span>${esc(v.replace(' — ', ', '))}</span></li>`).join('')}
    <li class="full"><span>선은 카드를 만들 때 AI 가 카드 판단에 맞춰 서버 가격대 후보 구간에서 고릅니다(후보 ±2% 밖 가격은 서버가 받지 않음 — 그 칸은 서버 자동 선). 앞날을 맞히는 가격이 아니라 미리 정한 확인 지점입니다(백테스트: 선은 아무 가격에 그은 선과 결과가 같았음).</span></li>
    <li><b class="cd-pl-alert-k">◆ 닿으면</b><span>알림 선 — 그날 고가·저가가 닿으면 등급과 상관없이 매일 점검·아침 판·텔레그램 맨 위(같은 선은 20거래일에 한 번)</span></li>
    <li><b class="cd-pl-dot">●●●</b><span>겹친 근거 수(차트·매물대·평균단가·이평·수급·밸류·리포트) — 많을수록 단단한 자리</span></li>
    <li><b>지킴 N%</b><span>과거 5년 비슷한 구간에 닿은 뒤 20거래일 동안 지켜진 비율(종가가 구간 밖 2% 넘게 안 나감)</span></li>
    <li class="full"><span>AI 선은 가격이 넘어도 저녁 배치가 바꾸지 않고(알림만) 일요일 주간 갱신 때 AI 가 다시 봅니다 · 서버 자동 선은 넘으면 바로 다시 맞춤 · 매일 점검이 이 선과 그날 가격을 비교</span></li></ul></details>`;
  // 읽는 법 = 제목 줄 오른쪽 작은 버튼, 누르면 제목 아래로 펼침 (2026-12-19, 예전엔 맨 아래)
  const mode = p.mode === 'manual' ? '<small class="cd-pl-mode" title="사람이 직접 고른 선 — 주간 갱신 때 가격이 넘었을 때만 다시 맞춤">직접 고름</small>'
    : p.mode === 'ai' ? '<small class="cd-pl-mode" title="AI 가 카드 판단에 맞춰 서버 가격대 후보에서 고른 선(빠진 칸은 서버 자동 선) — 넘어도 주간 갱신 때 다시 고름">AI 선택</small>'
    : '<small class="cd-pl-mode auto" title="서버가 가까운 구간 중 겹침·최근 점수로 고른 선">서버 자동</small>';
  return `<div class="cd-sec cd-plan"><div class="cd-s-title">계획 <small class="cd-pl-base">${p.base_date ? `${esc(p.base_date)} 종가 ${man(p.close)} 기준` : ''}</small>${mode}${legend}${btn}</div>
    ${p.note ? `<div class="cd-pl-note">${esc(p.note)}</div>` : ''}
    <div class="cd-pl-list">${rows.join('')}</div>${wait}</div>`;
}

// 일정: 오늘 기준 D-day 가로 줄(좁은 화면은 세로). 지난 일정은 접고, 볼 것(watch)은 마우스·누르면 보임.
const DAY = 86400000;
function evWhen(s) {
  // exact = 날짜까지 → D-N, 아니면 기간(월·분기·반기) → D 대신 '2월 중'처럼. time = 정렬·지남 판단용(기간 시작), end = 기간 끝
  const t = String(s || '');
  const m = t.match(/(20\d\d)[-.\/년\s]*(\d{1,2})(?:[-.\/월\s]*(\d{1,2})(?!\d))?(?:\s*~\s*(\d{1,2}))?/);
  if (m && +m[2] >= 1 && +m[2] <= 12) {
    const y = +m[1], mo = +m[2], dd = m[3] ? +m[3] : null, mo2 = m[4] ? +m[4] : null;
    if (dd != null && dd >= 1 && dd <= 31) return { time: new Date(y, mo - 1, dd).getTime(), exact: true, end: null, y, date: `${mo}.${String(dd).padStart(2, '0')}` };
    const last = mo2 && mo2 > mo && mo2 <= 12 ? mo2 : mo;
    const part = (t.match(/초|중순|말/) || [''])[0];
    return { time: new Date(y, mo - 1, 1).getTime(), exact: false, end: new Date(y, last, 0).getTime(), y,
      period: last !== mo ? `${mo}~${last}월` : `${mo}월${part ? ' ' + part : ' 중'}` };
  }
  const h = t.match(/(20\d\d)\s*(상반기|하반기|[1-4]분기)/);
  if (h) {
    const y = +h[1], q = { 상반기: [0, 5], 하반기: [6, 11], '1분기': [0, 2], '2분기': [3, 5], '3분기': [6, 8], '4분기': [9, 11] }[h[2]];
    return { time: new Date(y, q[0], 1).getTime(), exact: false, end: new Date(y, q[1] + 1, 0).getTime(), y, period: h[2], wide: true };
  }
  return { time: null, exact: false, end: null, period: t, wide: true };
}
const TL_MAX = 5;   // 가로 줄에 보이는 다가오는 일정 수 — 나머지는 '이후 일정'으로 접음
// bare = 제목 없이 (종목상세는 핵심사항 아래 따로 '일정' 칸으로 보여 줌)
export function eventsHtml(events, bare = false) {
  if (!events?.length) return '';
  const today = new Date(); today.setHours(0, 0, 0, 0);
  const T = today.getTime();
  const key = (w) => w.time == null ? 9e15 : w.wide ? (w.time + w.end) / 2 : w.time;
  const rows = events.map(x => ({ ...x, w: evWhen(x.date) }))
    // 정렬 = 날짜·월은 시작, 반기·분기처럼 넓은 기간은 가운데(상반기가 1월 일정보다 앞에 오지 않게), 날짜 없으면 맨 뒤
    .sort((a, b) => key(a.w) - key(b.w));
  const yNow = today.getFullYear();
  const past = rows.filter(r => r.w.time != null && (r.w.exact ? r.w.time < T : (r.w.end ?? r.w.time) < T));
  const next = rows.filter(r => !past.includes(r));
  const dday = (r) => {
    const w = r.w;
    if (w.exact) {
      const n = Math.round((w.time - T) / DAY);
      return { txt: n === 0 ? 'D-day' : `D-${n}`, cls: n <= 7 ? 'soon' : n <= 30 ? 'near' : 'far', date: (w.y !== yNow ? `${w.y}.` : '') + w.date };
    }
    if (w.time == null) return { txt: '', cls: 'far', date: w.period };
    const on = w.time <= T;
    return { txt: on ? '진행 중' : w.period, cls: on ? 'near' : 'far', date: on ? `${w.period}${w.y !== yNow ? ` (${w.y})` : ''}` : (w.y !== yNow ? `${w.y}년` : '') };
  };
  const item = (r) => {
    const d = dday(r);
    return `<li class="cd-tl-i ${d.cls}"${r.watch ? ` title="볼 것: ${esc(r.watch)}"` : ''}>
      <span class="cd-tl-d">${esc(d.txt) || '&nbsp;'}</span><span class="cd-tl-dot"></span>
      <span class="cd-tl-date">${esc(d.date) || '&nbsp;'}</span>
      <span class="cd-tl-t">${esc(r.event)}</span>
      ${r.watch ? `<span class="cd-tl-w">${esc(r.watch)}</span>` : ''}</li>`;
  };
  const shown = next.slice(0, TL_MAX), later = next.slice(TL_MAX);
  const small = (list, title, cls = '') => list.length ? `<details class="cd-tl-past ${cls}"><summary>${title} ${list.length}개</summary><ul>${list.map(r => {
    const d = dday(r); return `<li${r.watch ? ` title="볼 것: ${esc(r.watch)}"` : ''}><span>${esc(r.w.exact ? d.date : r.w.period + (r.w.y && r.w.y !== yNow ? ` ${r.w.y}` : ''))}</span>${esc(r.event)}</li>`; }).join('')}</ul></details>` : '';
  const title = bare ? '' : `<div class="cd-s-title">일정 <small class="cd-pl-base">오늘 ${today.getMonth() + 1}.${String(today.getDate()).padStart(2, '0')} 기준</small></div>`;
  return `<div class="cd-sec cd-tl-sec">${title}
    ${shown.length ? `<ol class="cd-tl">${shown.map(item).join('')}</ol>` : '<p class="cd-none">다가오는 일정이 없습니다.</p>'}
    <div class="cd-tl-more">${small(later, '이후 일정', 'later')}${small(past, '지난 일정')}</div></div>`;
}

export function cardHtml(c, opts = {}) {
  const rf = c.data?.refreshed;   // 주간 갱신(일정·계획만 다시 맞춤, refresh.py)
  const meta = `기준일 ${esc(c.as_of || when(c.saved_at) || '-')}${c.saved_by && !rf ? ` · ${esc(c.saved_by)}` : ''}`
    + (rf ? ` · <span class="cd-rf" title="${esc(rf.note || '')}">일정·계획 갱신 ${esc(when(rf.at).slice(5).replace('-', '.'))}</span>` : '');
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
    ${planHtml(d.plan, c.close_now, opts)}
    ${items(d.drivers, 'drv', '투자포인트', [['watch', '확인 사항'], ['breaks', '포기 조건', true]])}
    ${items(d.risks, 'rsk', '리스크', [['signal', '사전 징후'], ['trigger', '현실화 조건', true]])}
    ${sec.good.length || sec.bad.length ? `<div class="cd-sec"><div class="cd-s-title">섹터${sec.name ? ` <span class="cd-sct-name">${esc(sec.name)}</span>` : ' 호재·악재'}</div>
      ${sec.now ? `<p class="cd-sct-now"><b>업황 지금</b>${esc(sec.now)}</p>` : ''}
      <div class="cd-sector">${sectorBox('호재', sec.good, 'good')}${sectorBox('악재', sec.bad, 'bad')}</div></div>` : ''}
    ${opts.noEvents ? '' : eventsHtml(d.events)}
    `;   // 장부 밖 점검(outside)은 저장·{카드} 글에만, 화면엔 안 보임 (2026-12-19)
}
