// 아침 시황 · 마감 점검 (시장분석 맨 위, 2026-12-20) — 탭 [아침 시황 | 마감 점검] (15:55 뒤엔 마감 점검 먼저)
// 아침 = backend/web/market_brief.py, /api/market/brief[?id=] · 마감 = backend/web/market_close.py, /api/market/close-brief[?id=]
// 방향 예상(상승·하락·보합 + 자신) · 왼쪽 = 밤사이 세계 시장(칩 + 지역별 한 줄 points) · 국장 상태(TRP 계산 + AI 해석)
// 오른쪽 = 오늘 판단(어제 돌아보기 review · 본문 · 대응 plan if→then · 틀렸다고 볼 조건 · 일정) · 내 종목 · 밖의 큰 이슈 · 아래 = 어제 예상 채점(다음 거래일 코스피, 서버 계산). 오른쪽 위 = 최근 10일 맞음·틀림 + 지난 시황 고르기.
const esc = (s) => String(s ?? '').replace(/[&<>"']/g, c => ({ '&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;', "'": '&#39;' }[c]));
const PRED = { up: ['▲ 오늘 코스피 상승 예상', 'up'], down: ['▼ 오늘 코스피 하락 예상', 'down'], flat: ['― 오늘 코스피 보합 예상', 'flat'] };
const CONF_N = { high: '근거가 한쪽으로 모임', mid: '근거가 조금 더 한쪽', low: '반반에 가까움' };
const PRED_S = { up: '상승', down: '하락', flat: '보합' };
const CONF = { high: '높음', mid: '보통', low: '낮음' };
const EFF = { good: '좋음', bad: '나쁨', mid: '중간' };
const WD = '일월화수목금토';

// 마감 점검 저장 시각 — 15:30 뒤면 종가 기준, 그 전이면 장중 값
function snapNote(at) {
  const hm = (at || '').slice(11, 16);
  if (!hm) return '';
  return hm >= '15:30' ? `${esc(hm)} 저장 · 종가 기준 (수급은 잠정)` : `장중 ${esc(hm)} 숫자 기준 (종가 아님)`;
}

function when(iso) {
  if (!iso) return '';
  const d = new Date(iso);
  return `${d.getMonth() + 1}월 ${d.getDate()}일(${WD[d.getDay()]}) ${String(d.getHours()).padStart(2, '0')}:${String(d.getMinutes()).padStart(2, '0')}`;
}
const chgCls = (s) => (/^\s*\+/.test(s || '') ? 'plus' : (/^\s*[-−]/.test(s || '') ? 'minus' : ''));
const pct = (v) => (v == null ? '' : `${v > 0 ? '+' : ''}${v.toFixed(2)}%`);

// 국장 상태 — 새 형식 facts2 = [{k 이름표, v 숫자 한 줄, n 풀이, t 색}], 없으면 예전 줄(facts 글)
function factsHtml(b) {
  if ((b.facts2 || []).length) {
    return `<div class="br-facts2">${b.facts2.map(r => `<div class="r"><b>${esc(r.k)}</b><div><div class="v ${r.t === 'up' ? 'plus' : (r.t === 'down' ? 'minus' : '')}">${esc(r.v)}</div>${r.n ? `<div class="n">${esc(r.n)}</div>` : ''}</div></div>`).join('')}</div>`;
  }
  return (b.facts || []).length ? `<ul class="br-facts">${b.facts.map(f => `<li>${esc(f)}</li>`).join('')}</ul>` : '';
}

const TABS = { morning: '아침 시황', close: '마감 점검' };
let kind = 'morning';
const tabsHtml = () => `<span class="br-tabs">${Object.entries(TABS).map(([k, t]) => `<button type="button" data-k="${k}" class="${k === kind ? 'on' : ''}">${t}</button>`).join('')}</span>`;
const sec = (t, sub, body) => `<div class="br-sec"><div class="br-t">${t}${sub ? ` <small>${sub}</small>` : ''}</div>${body}</div>`;
const chipHtml = (c) => `<span class="br-chip" title="${esc([c.source, c.at, c.note].filter(Boolean).join(' · '))}">${esc(c.name)}${c.value ? ` ${esc(c.value)}` : ''} <span class="${chgCls(c.chg)}">${esc(c.chg || '')}</span>${c.note ? ` <small>${esc(c.note)}</small>` : ''}</span>`;
const marksHtml = (hist, what) => hist.slice(0, 10).reverse().map(h => `<i class="${h.hit == null ? 'n' : (h.hit ? 'o' : 'x')}" title="${esc(h.base_date)} ${PRED_S[h.pred]} 예상(확신 ${CONF[h.conf]})${h.hit == null ? ' — 채점 전' : ` → ${what} ${pct(h.result)} ${h.hit ? '맞음' : '틀림'}`}">${h.hit == null ? '·' : (h.hit ? '○' : '×')}</i>`).join('');

function render(el, d) {
  if (!d.brief) {
    el.innerHTML = `<div class="br-hd">${tabsHtml()}</div>
      <div class="br-empty">아직 없음 — 평일 07:00 claude.ai 예약 작업 'TRP 아침 시황'이 밤사이 세계 시장을 보고 오늘 국장 판단을 저장합니다.</div>`;
    return;
  }
  const b = d.brief, sc = d.score;
  const marks = marksHtml(d.history, '다음 날 코스피');
  const hi = sc?.by_conf?.high;
  const scoreTxt = sc?.n ? `<b>${sc.n}번 중 ${Math.round(sc.hit / sc.n * 100)}%</b>${hi?.n ? ` · 확신 높음 ${Math.round(hi.hit / hi.n * 100)}%` : ''}` : '채점 전';
  const opts = d.history.map(h => `<option value="${h.id}"${h.id === b.id ? ' selected' : ''}>${esc(h.base_date)} 기준 · ${PRED_S[h.pred]}${h.hit == null ? '' : (h.hit ? ' ○' : ' ×')}</option>`).join('');
  const [pTxt, pCls] = PRED[b.pred] || ['', ''];
  const w = b.world || {}, j = b.judge || {};
  const chips = (w.chips || []).map(chipHtml).join('');
  const mine = (b.mine || []).map(m => `<li class="br-stk"><a class="nm" data-tc="${esc(m.code)}" href="/stock?code=${esc(m.code)}">${esc(m.name)}</a><span class="br-tag ${esc(m.effect)}">${EFF[m.effect] || ''}</span><span class="tx">${esc(m.text)}</span></li>`).join('');
  const outside = (b.outside || []).map(o => `<li><b>${esc(o.title)}</b><span class="tx">${esc(o.text)}</span></li>`).join('');
  // 세계 시장: 새 형식 = points[{area,text}], 예전 기록 = text 한 문단
  const points = (w.points || []).length
    ? `<ul class="br-list">${w.points.map(x => `<li><b>${esc(x.area)}</b><span class="tx">${esc(x.text)}</span></li>`).join('')}</ul>`
    : (w.text ? `<p>${esc(w.text)}</p>` : '');
  const plan = (j.plan || []).map(x => `<li><span class="if">${esc(x.if)}</span><span class="ar">→</span><span class="th">${esc(x.then)}</span></li>`).join('');
  const p = d.prev;
  const prevTxt = p ? `어제 예상 — ${esc(p.base_date)} 기준 <b>${PRED_S[p.pred]} · 확신 ${CONF[p.conf]}</b> → ${p.hit == null ? '<span class="muted">아직 채점 전</span>'
    : `${esc(p.target)} 코스피 <span class="${p.result > 0 ? 'plus' : (p.result < 0 ? 'minus' : '')}">${pct(p.result)}</span> <span class="${p.hit ? 'br-ok' : 'br-ng'}">${p.hit ? '맞음' : '틀림'}</span>`}` : '어제 예상 — 지난 시황 없음';
  const byConf = sc?.n ? Object.entries(sc.by_conf).filter(([, v]) => v.n).map(([k, v]) => `확신 ${CONF[k]} ${v.hit}/${v.n}`).join(' · ') : '';
  el.innerHTML = `
    <div class="br-hd">
      ${tabsHtml()}
      <span class="br-meta">${when(b.saved_at)} · 국장 ${esc(b.base_date)} 종가 기준</span>
      <span class="br-hist" title="다음 거래일 코스피 종가로 채점 (±0.3% 안 = 보합)">최근 ${marks} ${scoreTxt}
        <select class="br-pick" aria-label="지난 시황">${opts}</select></span>
    </div>
    <div class="br-pred ${pCls}">
      <div class="top"><span class="dir">${pTxt}</span><span class="conf" title="${esc(CONF_N[b.conf] || '')}">확신 ${CONF[b.conf] || ''}<small> · ${esc(CONF_N[b.conf] || '')}</small></span></div>
      <p class="one">${esc(b.summary)}</p>
    </div>
    <div class="br-grid">
      <div class="br-col">
        ${sec('밤사이 세계 시장', 'AI 웹 검색', `${chips ? `<div class="br-chips">${chips}</div>` : ''}${points}`)}
        ${sec('국장 상태', `TRP 계산 · ${esc(b.base_date)} 종가`, `${factsHtml(b)}${b.korea ? `<p class="br-korea"><b>AI 해석</b> ${esc(b.korea)}</p>` : ''}`)}
      </div>
      <div class="br-col">
        ${sec('오늘 판단', '', `${j.review ? `<p class="br-review">어제 판단 돌아보기 · ${esc(j.review)}</p>` : ''}
          <p>${esc(j.text)}</p>
          ${plan ? `<ul class="br-plan">${plan}</ul>` : ''}
          ${j.wrong_if ? `<p class="br-if"><b>틀렸다고 볼 조건</b> ${esc(j.wrong_if)}</p>` : ''}
          ${(j.schedule || []).length ? `<ul class="br-sched">${j.schedule.map(x => `<li>${esc(x)}</li>`).join('')}</ul>` : ''}`)}
        ${sec('내 종목', '초관심·관심 중 오늘 영향 있는 것만', mine ? `<ul class="br-list">${mine}</ul>` : '<p class="br-none">오늘 영향 큰 내 종목 없음</p>')}
        ${outside ? sec('밖의 큰 이슈', '내 종목과 상관없어도 알아둘 것', `<ul class="br-list">${outside}</ul>`) : ''}
        ${b.watch ? `<p class="br-watch"><b>다음에 볼 것</b> ${esc(b.watch)}</p>` : ''}
      </div>
    </div>
    <div class="br-score"><span>${prevTxt}</span>${sc?.n ? `<span>최근 ${sc.n}번 <b>${sc.hit}/${sc.n} (${Math.round(sc.hit / sc.n * 100)}%)</b>${byConf ? ' · ' + byConf : ''}</span>` : ''}</div>`;
}

// ---------- 마감 점검 ----------
const CPRED = { up: ['▲ 내일 시가 높게 시작 예상', 'up'], down: ['▼ 내일 시가 낮게 시작 예상', 'down'], flat: ['― 내일 시가 비슷하게 시작 예상', 'flat'] };
const STANCE = { buy: ['종가 매수 괜찮음', 'buy'], pick: ['골라서만', 'pick'], skip: ['오늘은 쉬기', 'skip'] };
const VCLS = { care: 'care', brk: 'brk', zone: 'near', near: 'near', review: 'review', wait: 'wait' };

function ovTxt(m) {
  const s = m.ov_same, a = m.ov_all;
  if (s?.n) return `오늘처럼 ${esc(s.label.replace(/ 날$/, ''))} 때 다음 날 시가 높게 시작 <b>${s.win}%</b> (${s.n}번${s.n < 30 ? ', 표본 적음' : ''}, 평균 ${pct(s.avg)})`;
  if (a?.n) return `종가 매수 → 다음 날 시가: 높게 시작 ${a.win}% (${a.n}번)`;
  return '';
}

function renderClose(el, d) {
  if (!d.brief) {
    el.innerHTML = `<div class="br-hd">${tabsHtml()}</div>
      <div class="br-empty">아직 없음 — 평일 15:50 서버가 오늘 장 숫자를 저장하고, 15:57 claude.ai 예약 작업 'TRP 마감 점검'이 시간외·내일 대응 판단을 저장합니다.</div>`;
    return;
  }
  const b = d.brief, sc = d.score;
  const opts = d.history.map(h => `<option value="${h.id}"${h.id === b.id ? ' selected' : ''}>${esc(h.base_date)} · ${(STANCE[h.stance] || [''])[0]}${h.hit == null ? '' : (h.hit ? ' ○' : ' ×')}</option>`).join('');
  const [pTxt, pCls] = CPRED[b.pred] || ['', ''];
  const [sTxt, sCls] = STANCE[b.stance] || ['', ''];
  const n = b.night || {};
  const pts = (b.today?.points || []).map(x => `<li><b>${esc(x.area)}</b><span class="tx">${esc(x.text)}</span></li>`).join('');
  const mine = (b.mine || []).map(m => `<li class="br-cm">
      <div class="l1"><a class="nm" data-tc="${esc(m.code)}" href="/stock?code=${esc(m.code)}">${esc(m.name)}</a>
        <span class="px">${Number(m.price).toLocaleString()} <span class="${m.chg > 0 ? 'plus' : (m.chg < 0 ? 'minus' : '')}">${pct(m.chg)}</span></span>
        ${m.verdict_label ? `<span class="br-v ${VCLS[m.verdict] || ''}">${esc(m.verdict_label)}</span>` : ''}<span class="pl">${esc(m.pos_line || '')}</span></div>
      ${(m.alert || []).map(a => `<div class="br-touch">${esc(a)}</div>`).join('')}
      <div class="tx">${esc(m.text)}</div>
      ${ovTxt(m) ? `<div class="ov">${ovTxt(m)}</div>` : ''}</li>`).join('');
  const p = d.prev;
  const prevTxt = p ? `지난 점검 — ${esc(p.base_date)} <b>${PRED_S[p.pred]} 예상</b> → ${p.hit == null ? '<span class="muted">아직 채점 전</span>'
    : `${esc(p.target)} 시가 <span class="${p.result > 0 ? 'plus' : (p.result < 0 ? 'minus' : '')}">${pct(p.result)}</span> <span class="${p.hit ? 'br-ok' : 'br-ng'}">${p.hit ? '맞음' : '틀림'}</span>`}` : '지난 점검 없음';
  el.innerHTML = `
    <div class="br-hd">
      ${tabsHtml()}
      <span class="br-meta">${when(b.saved_at)} · ${snapNote(b.snap_at)}</span>
      <span class="br-hist" title="다음 날 코스피 시가가 그날 종가보다 위·아래·비슷(±0.2%)으로 채점">최근 ${marksHtml(d.history, '다음 날 시가')} ${sc?.n ? `<b>${sc.n}번 중 ${Math.round(sc.hit / sc.n * 100)}%</b>` : '채점 전'}
        <select class="br-pick" aria-label="지난 점검">${opts}</select></span>
    </div>
    <div class="br-pred ${pCls}">
      <div class="top"><span class="br-stance ${sCls}">${sTxt}</span><span class="dir">${pTxt}</span><span class="conf" title="${esc(CONF_N[b.conf] || '')}">확신 ${CONF[b.conf] || ''}</span></div>
      <p class="one">${esc(b.summary)}</p>
    </div>
    <div class="br-grid">
      <div class="br-col">
        ${sec('오늘 시장', `TRP 서버 · ${esc((b.snap_at || '').slice(11, 16))} 저장`, factsHtml(b))}
        ${pts ? sec('오늘 장', 'AI 웹 검색', `<ul class="br-list">${pts}</ul>`) : ''}
      </div>
      <div class="br-col">
        ${b.review ? sec('아침 판단 확인', '', `<p>${esc(b.review)}</p>`) : ''}
        ${sec('오늘 밤', '종가에 사면 지는 위험', `${(n.chips || []).length ? `<div class="br-chips">${n.chips.map(chipHtml).join('')}</div>` : ''}
          ${n.risk ? `<p class="br-if"><b>밤사이 위험</b> ${esc(n.risk)}</p>` : ''}
          ${(n.schedule || []).length ? `<ul class="br-sched">${n.schedule.map(x => `<li>${esc(x)}</li>`).join('')}</ul>` : ''}`)}
        ${sec('내 종목', '자리 = 오늘 가격을 카드 계획에 넣은 서버 판정', mine ? `<ul class="br-list br-cms">${mine}</ul>` : '<p class="br-none">자리에 온 종목·소식 있는 종목 없음</p>')}
        ${b.watch ? `<p class="br-watch"><b>다음에 볼 것</b> ${esc(b.watch)}</p>` : ''}
      </div>
    </div>
    <div class="br-score"><span>${prevTxt}</span>${sc?.n ? `<span>최근 ${sc.n}번 <b>${sc.hit}/${sc.n}</b></span>` : ''}</div>`;
}

async function load(el, id) {
  const url = kind === 'close' ? '/api/market/close-brief' : '/api/market/brief';
  try {
    const r = await fetch(url + (id ? `?id=${encodeURIComponent(id)}` : ''));
    if (!r.ok) throw new Error(r.status);
    (kind === 'close' ? renderClose : render)(el, await r.json());
  } catch (e) {
    el.innerHTML = `<div class="br-hd">${tabsHtml()}</div><div class="br-empty">불러오지 못함 (${esc(e.message)})</div>`;
  }
  const pick = el.querySelector('.br-pick');
  if (pick) pick.onchange = (e) => load(el, e.target.value);
  el.querySelectorAll('.br-tabs button').forEach(bt => { bt.onclick = () => { kind = bt.dataset.k; load(el); }; });
  el.hidden = false;
}

export function initBrief() {
  const el = document.getElementById('mkt-brief');
  if (!el) return;
  // 평일 15:55 뒤(한국 시간)엔 마감 점검 먼저
  const k = new Date(Date.now() + 9 * 3600e3);
  const wd = k.getUTCDay(), hm = k.getUTCHours() * 60 + k.getUTCMinutes();
  kind = wd >= 1 && wd <= 5 && hm >= 15 * 60 + 55 ? 'close' : 'morning';
  load(el);
}
