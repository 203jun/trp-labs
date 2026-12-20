// 아침 시황 (시장분석 맨 위, 2026-12-20) — backend/web/market_brief.py, /api/market/brief[?id=]
// 방향 예상(상승·하락·보합 + 자신) · 1 밤사이 세계 시장(AI 웹 검색) · 2 국장 상태(TRP 계산 + AI 해석) · 3 오늘 판단 ·
// 4 내 종목 · 5 밖의 큰 이슈 · 6 어제 예상 채점(다음 거래일 코스피, 서버 계산). 오른쪽 위 = 최근 10일 맞음·틀림 + 지난 시황 고르기.
const esc = (s) => String(s ?? '').replace(/[&<>"']/g, c => ({ '&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;', "'": '&#39;' }[c]));
const PRED = { up: ['▲ 상승 예상', 'up'], down: ['▼ 하락 예상', 'down'], flat: ['― 보합 예상', 'flat'] };
const PRED_S = { up: '상승', down: '하락', flat: '보합' };
const CONF = { high: '높음', mid: '보통', low: '낮음' };
const EFF = { good: '좋음', bad: '나쁨', mid: '중간' };
const WD = '일월화수목금토';

function when(iso) {
  if (!iso) return '';
  const d = new Date(iso);
  return `${d.getMonth() + 1}월 ${d.getDate()}일(${WD[d.getDay()]}) ${String(d.getHours()).padStart(2, '0')}:${String(d.getMinutes()).padStart(2, '0')}`;
}
const chgCls = (s) => (/^\s*\+/.test(s || '') ? 'plus' : (/^\s*[-−]/.test(s || '') ? 'minus' : ''));
const pct = (v) => (v == null ? '' : `${v > 0 ? '+' : ''}${v.toFixed(2)}%`);

function render(el, d) {
  if (!d.brief) {
    el.innerHTML = `<div class="br-hd"><h2>아침 시황</h2></div>
      <div class="br-empty">아직 없음 — 평일 07:00 claude.ai 예약 작업 'TRP 아침 시황'이 밤사이 세계 시장을 보고 오늘 국장 판단을 저장합니다.</div>`;
    return;
  }
  const b = d.brief, sc = d.score;
  const recent = d.history.slice(0, 10).reverse();
  const marks = recent.map(h => `<i class="${h.hit == null ? 'n' : (h.hit ? 'o' : 'x')}" title="${esc(h.base_date)} 기준 ${PRED_S[h.pred]} 예상(자신 ${CONF[h.conf]})${h.hit == null ? ' — 채점 전' : ` → 코스피 ${pct(h.result)} ${h.hit ? '맞음' : '틀림'}`}">${h.hit == null ? '·' : (h.hit ? '○' : '×')}</i>`).join('');
  const hi = sc?.by_conf?.high;
  const scoreTxt = sc?.n ? `<b>${sc.n}번 중 ${Math.round(sc.hit / sc.n * 100)}%</b>${hi?.n ? ` · 자신 높음 ${Math.round(hi.hit / hi.n * 100)}%` : ''}` : '채점 전';
  const opts = d.history.map(h => `<option value="${h.id}"${h.id === b.id ? ' selected' : ''}>${esc(h.base_date)} 기준 · ${PRED_S[h.pred]}${h.hit == null ? '' : (h.hit ? ' ○' : ' ×')}</option>`).join('');
  const [pTxt, pCls] = PRED[b.pred] || ['', ''];
  const w = b.world || {}, j = b.judge || {};
  const chips = (w.chips || []).map(c => `<span class="br-chip" title="${esc([c.source, c.at, c.note].filter(Boolean).join(' · '))}">${esc(c.name)}${c.value ? ` ${esc(c.value)}` : ''} <span class="${chgCls(c.chg)}">${esc(c.chg || '')}</span>${c.note ? ` <small>${esc(c.note)}</small>` : ''}</span>`).join('');
  const mine = (b.mine || []).map(m => `<div class="br-stk"><a class="nm" data-tc="${esc(m.code)}" href="/stock?code=${esc(m.code)}">${esc(m.name)}</a><span class="br-tag ${esc(m.effect)}">${EFF[m.effect] || ''}</span><span>${esc(m.text)}</span></div>`).join('')
    || '<p class="muted">오늘 영향 큰 내 종목 없음</p>';
  const outside = (b.outside || []).map(o => `<li><b>${esc(o.title)}</b> — ${esc(o.text)}</li>`).join('');
  const p = d.prev;
  const prevTxt = p ? `6. 어제 예상 채점 — ${esc(p.base_date)} 기준 <b>${PRED_S[p.pred]} 예상 · 자신 ${CONF[p.conf]}</b> → ${p.hit == null ? '<span class="muted">아직 채점 전</span>'
    : `${esc(p.target)} 코스피 <span class="${p.result > 0 ? 'plus' : (p.result < 0 ? 'minus' : '')}">${pct(p.result)}</span> <span class="${p.hit ? 'br-ok' : 'br-ng'}">${p.hit ? '맞음' : '틀림'}</span>`}` : '6. 어제 예상 채점 — 지난 시황 없음';
  const byConf = sc?.n ? Object.entries(sc.by_conf).filter(([, v]) => v.n).map(([k, v]) => `자신 ${CONF[k]} ${v.hit}/${v.n}`).join(' · ') : '';
  el.innerHTML = `
    <div class="br-hd">
      <h2>아침 시황</h2>
      <span class="br-meta">${when(b.saved_at)} · 국장 기준 ${esc(b.base_date)} 종가 · 해외 = AI 웹 검색 · 국장 = TRP 계산</span>
      <span class="br-hist" title="다음 거래일 코스피 종가로 채점 (±0.3% 안 = 보합)">최근 예상 ${marks} ${scoreTxt}
        <select class="br-pick" aria-label="지난 시황">${opts}</select></span>
    </div>
    <div class="br-pred ${pCls}">
      <span class="dir">${pTxt}</span><span class="conf">자신 ${CONF[b.conf] || ''}</span>
      <span class="one">${esc(b.summary)}</span>
    </div>
    <div class="br-grid">
      <div class="br-sec"><h3>1. 밤사이 세계 시장</h3>
        ${chips ? `<div class="br-chips">${chips}</div>` : ''}<p>${esc(w.text)}</p></div>
      <div class="br-sec"><h3>2. 국장 상태 <small>TRP 계산 · ${esc(b.base_date)} 종가</small></h3>
        ${(b.facts || []).length ? `<ul class="br-facts">${b.facts.map(f => `<li>${esc(f)}</li>`).join('')}</ul>` : ''}
        ${b.korea ? `<p>${esc(b.korea)}</p>` : ''}</div>
      <div class="br-sec"><h3>3. 오늘 판단</h3>
        <p>${esc(j.text)}</p>
        ${j.wrong_if ? `<div class="br-if">틀렸다고 볼 조건 — ${esc(j.wrong_if)}</div>` : ''}
        ${(j.schedule || []).length ? `<ul>${j.schedule.map(s => `<li>${esc(s)}</li>`).join('')}</ul>` : ''}
        ${b.watch ? `<p class="br-watch">내일 먼저 볼 것: ${esc(b.watch)}</p>` : ''}</div>
      <div class="br-sec"><h3>4. 내 종목 <small>관심·대기 중 오늘 영향 있는 것만</small></h3>${mine}</div>
      ${outside ? `<div class="br-sec br-wide"><h3>5. 밖의 큰 이슈 <small>내 종목과 상관없어도 알아둘 것</small></h3><ul>${outside}</ul></div>` : ''}
    </div>
    <div class="br-score"><span>${prevTxt}</span>${sc?.n ? `<span>최근 ${sc.n}번 <b>${sc.hit}/${sc.n} (${Math.round(sc.hit / sc.n * 100)}%)</b>${byConf ? ' · ' + byConf : ''}</span>` : ''}</div>`;
  el.querySelector('.br-pick').onchange = (e) => load(el, e.target.value);
}

async function load(el, id) {
  try {
    const r = await fetch('/api/market/brief' + (id ? `?id=${encodeURIComponent(id)}` : ''));
    if (!r.ok) throw new Error(r.status);
    render(el, await r.json());
  } catch (e) {
    el.innerHTML = `<div class="br-hd"><h2>아침 시황</h2></div><div class="br-empty">불러오지 못함 (${esc(e.message)})</div>`;
  }
  el.hidden = false;
}

export function initBrief() {
  const el = document.getElementById('mkt-brief');
  if (el) load(el);
}
