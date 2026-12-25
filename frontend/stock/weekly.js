// 관심종목 '주간 판' 탭 (2026-12-19) — /api/weekly (backend/web/daily.py weekly()). 언제든 가장 최근 주.
// 표 하나: 종목마다 한 줄 = 주간 등락 · 매일 점검 판정 흐름(요일 구간·뜻) · 카드 주간 갱신 표시(⚠ 판단 확인·카드 갱신·그대로·카드 없음).
// 줄을 누르면 아래로 펼쳐 날짜별 판정 · 갱신 메모 · 종목상세 링크.
import { verdictChip } from '../common/daily_view.js?v=16';

const esc = (s) => String(s ?? '').replace(/[&<>"']/g, c =>
  ({ '&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;', "'": '&#39;' }[c]));
const md = (d) => (d || '').slice(5).replace('-', '.');
const star = (t) => t === 'focus' ? '★' : '☆';
const when = (iso) => !iso ? '' : new Date(iso).toLocaleString('ko-KR', { timeZone: 'Asia/Seoul', month: 'numeric', day: 'numeric', weekday: 'short', hour: '2-digit', minute: '2-digit', hour12: false });

export async function initWeekly(onStockSelect) {
  const el = document.getElementById('weekly-board');
  if (!el) return;
  let loaded = false;
  async function load() {
    if (loaded) return;
    loaded = true;
    el.innerHTML = '<div class="mb-empty-all">불러오는 중…</div>';
    const w = await fetch('/api/weekly').then(r => r.ok ? r.json() : null).catch(() => null);
    if (!w) { el.innerHTML = '<div class="mb-empty-all">불러오지 못했습니다.</div>'; loaded = false; return; }
    // 판정 흐름을 풀어서 (2026-12-19): 같은 판정이 이어진 날을 요일 구간으로 묶고 뜻을 붙인다.
    //   예) '월~화 관망(특별한 일 없음) → 수~금 근접(관심·조심 가격대 가까이)'  ·  '월~금 내내 관망(특별한 일 없음)'
    const MEAN = { review: '카드를 다시 볼 일', care: '아래 선 아래로 마감', brk: '위 선 위로 마감', zone: '가격선 가까이',
                   near: '가격선 가까이', wait: '특별한 일 없음' };
    const DOW = ['일', '월', '화', '수', '목', '금', '토'];
    const dow = (d) => DOW[new Date(d + 'T00:00:00+09:00').getDay()];
    const flowText = (flow) => {
      if (!flow.length) return '<span class="wk-na">매일 점검 대상 아님</span>';
      const seg = [];
      for (const f of flow) {
        const last = seg[seg.length - 1];
        if (last && last.v === f.verdict) { last.to = f.date; last.n++; }
        else seg.push({ v: f.verdict, label: f.label, from: f.date, to: f.date, n: 1 });
      }
      const span = (g) => g.n === 1 ? dow(g.from) : `${dow(g.from)}~${dow(g.to)}`;
      const one = (g) => `<span class="wk-seg"><span class="wk-d">${span(g)}</span> <b class="wk-v v-${esc(g.v)}">${esc(g.label)}</b><small>${esc(MEAN[g.v] || '')}</small></span>`;
      if (seg.length === 1 && seg[0].n >= 5) return `<span class="wk-seg"><span class="wk-d">한 주 내내</span> <b class="wk-v v-${esc(seg[0].v)}">${esc(seg[0].label)}</b><small>${esc(MEAN[seg[0].v] || '')}</small></span>`;
      return seg.map(one).join('<i>→</i>');
    };
    const pct = (v) => v == null ? '<span class="wk-na">-</span>' : `<span class="${v > 0 ? 'plus' : v < 0 ? 'minus' : ''}">${v > 0 ? '+' : ''}${v.toFixed(1)}%</span>`;
    // 카드 주간 갱신 결과를 종목 줄에 합침 (2026-12-19): 줄 끝 작은 표시(⚠ 판단 확인·바뀜·그대로·카드 없음),
    // 줄을 누르면 아래로 펼쳐 날짜별 판정·갱신 메모·종목상세 링크
    const rf = w.refresh || { items: [], no_card: [], counts: {} };
    const rfBy = new Map(rf.items.map(x => [x.code, x]));
    const noCard = new Map((rf.no_card || []).map(x => [x.code, x]));
    const tag = (x) => {
      const r = rfBy.get(x.code), n = noCard.get(x.code);
      if (r) return `<span class="wk-tag ${r.alert ? 'k-alert' : r.changed ? 'k-chg' : 'k-same'}">${r.alert ? '⚠ 판단 확인' : r.changed ? '카드 갱신' : '카드 그대로'}</span>`;
      if (n) return `<span class="wk-tag k-none">${esc(n.label)}</span>`;
      return '';
    };
    const detail = (x) => {
      const r = rfBy.get(x.code), n = noCard.get(x.code);
      const days = x.flow.length ? `<div class="wk-dt-row"><b>날짜별 알림</b>${x.flow.map(f =>
        `<span>${esc(md(f.date))}(${esc(dow(f.date))}) <b class="wk-v v-${esc(f.verdict)}">${esc(f.label)}</b></span>`).join('')}</div>` : '';
      const rfRow = r ? `<div class="wk-dt-row"><b>카드 주간 갱신</b><span>${esc(when(r.at))} · ${r.alert ? '<b class="wk-alert">⚠ 판단 확인</b> · ' : ''}${r.changed ? '일정·계획 바뀜' : '바뀐 것 없음'}</span></div>
          ${r.note ? `<p class="wk-dt-note">${esc(r.note)}</p>` : ''}`
        : n ? `<div class="wk-dt-row"><b>카드 주간 갱신</b><span>${esc(n.label)} — 갱신 대상 아님, 카드를 만들면 다음 주부터</span></div>` : '';
      return `<li class="wk-detail">${days}${rfRow}<a class="wk-go" href="/stock?code=${esc(x.code)}">종목상세 →</a></li>`;
    };
    const stocks = w.stocks.length ? w.stocks.map(x => `<li data-code="${esc(x.code)}" class="wk-row${rfBy.get(x.code)?.alert ? ' alert' : ''}">
        <span class="wk-star t-${x.tier}">${star(x.tier)}</span><span class="mb-name">${esc(x.name)}</span>
        <span class="wk-chg">${pct(x.chg)}</span>
        <span class="wk-flow">${flowText(x.flow)}</span>${tag(x)}</li>`).join('')
      : '<li class="mb-empty">초관심·관심 종목 없음</li>';
    const sum = rf.items.length ? `카드 주간 갱신 ${esc(when(rf.at))} · 갱신 <b>${rf.counts.changed}</b> · 그대로 <b>${rf.counts.same}</b>`
      + (rf.counts.alert ? ` · <span class="wk-alert">⚠ 판단 확인 <b>${rf.counts.alert}</b></span>` : '') : '최근 7일 안에 카드 주간 갱신 기록 없음 (일 08:00)';
    el.innerHTML = `<div class="mb-head"><span class="mb-date">${w.start ? `${esc(md(w.start))} ~ ${esc(md(w.end))} 한 주` : ''}</span>
        <span class="mb-date wk-sum">${sum}</span></div>
      <div class="mb-box"><div class="mb-t">이번 주 정리 <small>한 주 등락률 · 매일 점검 알림 흐름 · 카드 주간 갱신 — 줄을 누르면 자세히</small></div>
        <ul class="wk-stocks" id="wk-list">${stocks}</ul></div>`;
    w._detail = detail;
    data = w;
  }
  let data = null;
  el.addEventListener('click', (e) => {
    if (e.target.closest('.wk-detail')) return;          // 펼친 안(링크)은 그대로
    const li = e.target.closest('li.wk-row');
    if (!li || !data) return;
    const next = li.nextElementSibling;
    if (next && next.classList.contains('wk-detail')) { next.remove(); li.classList.remove('open'); return; }
    const x = data.stocks.find(s => s.code === li.dataset.code);
    li.insertAdjacentHTML('afterend', data._detail(x));
    li.classList.add('open');
  });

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
