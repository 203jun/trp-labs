// 관심종목 '주간 판' 탭 (2026-12-26 다시 짬) — /api/weekly (backend/web/daily.py weekly()). 언제든 가장 최근 주.
// ① 이번 주 한눈에: 관심 종목 평균 등락 vs 코스피·코스닥, 많이 오른·내린 종목
// ② 이번 주 바뀐 것: 이탈·돌파·재점검(그날 한 줄)·추세 전환·강한 신호·호재·악재·⚠ 판단 확인이 있는 종목만, 나머지는 '조용했던 종목' 한 줄
// ③ 다음 주 볼 것: 카드 일정(7일 안) · 선 근처(마지막 점검이 근접)
const esc = (s) => String(s ?? '').replace(/[&<>"']/g, c =>
  ({ '&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;', "'": '&#39;' }[c]));
const md = (d) => (d || '').slice(5).replace('-', '.');
const when = (iso) => !iso ? '' : new Date(iso).toLocaleString('ko-KR', { timeZone: 'Asia/Seoul', month: 'numeric', day: 'numeric', weekday: 'short', hour: '2-digit', minute: '2-digit', hour12: false });
const pct = (v) => v == null ? '<span class="wk-na">-</span>' : `<span class="${v > 0 ? 'plus' : v < 0 ? 'minus' : ''}">${v > 0 ? '+' : ''}${v.toFixed(1)}%</span>`;
const TONE = { good: 'wk-good', bad: 'wk-bad' };
const name = (x) => `<a class="wk-nm" href="/stock?code=${esc(x.code)}"><b data-tc="${esc(x.code)}">${esc(x.name)}</b></a>`;

// 관심종목 목록 순서대로 (2026-12-26, tiers.js 가 window.__trpOrder 로 알려 줌)
function byList(arr) {
  const o = window.__trpOrder;
  if (!o || !o.length) return arr;
  const ix = new Map(o.map((c, i) => [c, i]));
  return [...arr].sort((a, b) => (ix.get(a.code) ?? 1e9) - (ix.get(b.code) ?? 1e9));
}

function render(w) {
  const st = w.stocks || [];
  // ① 한눈에
  const withChg = st.filter(x => x.chg != null);
  const avg = withChg.length ? withChg.reduce((a, x) => a + x.chg, 0) / withChg.length : null;
  const ix = w.index || {};
  const up = [...withChg].sort((a, b) => b.chg - a.chg).filter(x => x.chg > 0).slice(0, 3);
  const dn = [...withChg].sort((a, b) => a.chg - b.chg).filter(x => x.chg < 0).slice(0, 3);
  const mv = (arr) => arr.map(x => `${name(x)} ${pct(x.chg)}`).join('<i> · </i>') || '<span class="wk-na">-</span>';
  const glance = `<div class="wk-sec"><div class="mb-t">이번 주 한눈에</div>
    <div class="wk-line"><span class="wk-k">관심 종목 평균</span>${pct(avg)}
      <span class="wk-sub">(코스피 ${pct(ix.KOSPI)}, 코스닥 ${pct(ix.KOSDAQ)})</span></div>
    <div class="wk-line"><span class="wk-k">많이 오름</span>${mv(up)}</div>
    <div class="wk-line"><span class="wk-k">많이 내림</span>${mv(dn)}</div></div>`;
  // ② 바뀐 것
  const changed = byList(st.filter(x => (x.changes || []).length));
  const quiet = byList(st.filter(x => !(x.changes || []).length));
  // 묶음마다 제목(알림·추세·신호·호재·악재·판단 확인), 하나면 같은 줄, 여럿이면 제목 아래 들여 써서 하나씩
  const TITLE = { good: 'wk-good', bad: 'wk-bad' };
  const item = (i) => `<span class="${TONE[i.tone] || ''}">${esc(i.text)}</span>${i.date ? `<small>${esc(md(i.date))}</small>` : ''}`;
  const chLine = (c) => c.items.length === 1
    ? `<div class="wk-ch"><b class="wk-ct ${TITLE[c.kind] || ''}">${esc(c.title)}</b>${item(c.items[0])}</div>`
    : `<div class="wk-ch"><b class="wk-ct ${TITLE[c.kind] || ''}">${esc(c.title)}</b></div>${c.items.map(i => `<div class="wk-ch wk-ci">${item(i)}</div>`).join('')}`;
  const trend = (x) => x.trend ? `<span class="wk-trd ${TONE[x.trend.tone] || ''}">(${esc(x.trend.label)})</span>` : '';
  const block = (x) => `<li class="wk-item"><div class="wk-h">${name(x)}${trend(x)}<span class="wk-chg">${pct(x.chg)}</span></div>
      ${x.changes.map(chLine).join('')}</li>`;
  const changes = `<div class="wk-sec"><div class="mb-t">이번 주 바뀐 것 <small>이탈·돌파·재점검 · 추세 전환 · 강한 신호 · 호재·악재 · 판단 확인</small></div>
    ${changed.length ? `<ul class="wk-list">${changed.map(block).join('')}</ul>` : '<div class="wk-na wk-empty">바뀐 것 없는 한 주</div>'}
    ${quiet.length ? `<div class="wk-quiet"><span class="wk-k">조용했던 종목 ${quiet.length}</span>${quiet.map(x => `${name(x)} ${pct(x.chg)}`).join('<i> · </i>')}</div>` : ''}</div>`;
  // ③ 다음 주
  const evs = (w.events || []).map(x => `<div class="wk-line"><b class="mb-dd${x.days <= 3 ? ' soon' : ''}">${esc(x.when)}</b>
      <span class="wk-sub">${esc(md(x.date))}</span>${name(x)} <span title="${esc(x.watch ? '볼 것: ' + x.watch : '')}">${esc(x.event)}</span></div>`).join('');
  const near = byList(w.near || []).map(x => `${name(x)} <span class="wk-sub">${esc(x.label)}${x.line ? ' · ' + esc(x.line) : ''}</span>`).join('<i> · </i>');
  const next = `<div class="wk-sec"><div class="mb-t">다음 주 볼 것</div>
    ${evs || '<div class="wk-line wk-na">7일 안 날짜가 정해진 카드 일정 없음</div>'}
    ${near ? `<div class="wk-line"><span class="wk-k">선 근처</span>${near}</div>` : ''}</div>`;
  const rf = w.refresh;
  const sum = rf && rf.items.length ? `카드 주간 갱신 ${esc(when(rf.at))} · 갱신 <b>${rf.counts.changed}</b> · 그대로 <b>${rf.counts.same}</b>`
    + (rf.counts.alert ? ` · 판단 확인 <b>${rf.counts.alert}</b>` : '') : '최근 7일 안에 카드 주간 갱신 기록 없음 (일 08:00)';
  return `<div class="mb-head"><span class="mb-date">${w.start ? `${esc(md(w.start))} ~ ${esc(md(w.end))} 한 주` : ''}</span>
      <span class="mb-date wk-sum">${sum}</span></div>${glance}${changes}${next}`;
}

export async function initWeekly() {
  const el = document.getElementById('weekly-board');
  if (!el) return;
  let loaded = false;
  async function load() {
    if (loaded) return;
    loaded = true;
    el.innerHTML = '<div class="mb-empty-all">불러오는 중…</div>';
    const w = await fetch('/api/weekly').then(r => r.ok ? r.json() : null).catch(() => null);
    if (!w) { el.innerHTML = '<div class="mb-empty-all">불러오지 못했습니다.</div>'; loaded = false; return; }
    el.innerHTML = render(w);
    window.addEventListener('trp-order', () => { el.innerHTML = render(w); });
  }

  // 탭: 기본 = 평일 아침 판, 토·일 주간 판. 고른 탭은 이 브라우저에 기억하지 않음(날마다 기본으로)
  const tabs = document.getElementById('mb-tabs');
  const day = document.getElementById('morning-board');
  function show(t) {
    tabs.querySelectorAll('[data-mbt]').forEach(b => b.classList.toggle('on', b.dataset.mbt === t));
    day.hidden = t !== 'day';
    el.hidden = t !== 'week';
    if (t === 'week') load();
  }
  tabs.addEventListener('click', (e) => { const b = e.target.closest('[data-mbt]'); if (b) show(b.dataset.mbt); });
  const dow = new Date(new Date().toLocaleString('en-US', { timeZone: 'Asia/Seoul' })).getDay();   // 0 일 · 6 토 (한국 시간)
  show(dow === 0 || dow === 6 ? 'week' : 'day');
}
