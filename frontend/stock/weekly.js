// 관심종목 '주간 판' 탭 (2026-12-19) — /api/weekly (backend/web/daily.py weekly()). 언제든 가장 최근 주.
//  - 이번 주 정리: 관심·대기 종목 주간 등락 · 판정 흐름(그 주 매일 점검) · 재점검 횟수
//  - 카드 주간 갱신: 종목마다 바뀜 / 그대로 / ⚠ 판단 확인 + 메모, 카드 없는 관심 종목
// 종목을 누르면 종목상세.
import { verdictChip } from '../common/daily_view.js?v=7';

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
    const MEAN = { review: '카드를 다시 볼 일', care: '조심 가격 아래로 마감', zone: '관심 가격대 도착',
                   near: '가격대·일정 가까이', wait: '특별한 일 없음' };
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
    const stocks = w.stocks.length ? w.stocks.map(x => `<li data-code="${esc(x.code)}">
        <span class="wk-star t-${x.tier}">${star(x.tier)}</span><span class="mb-name">${esc(x.name)}</span>
        <span class="wk-chg">${pct(x.chg)}</span>
        <span class="wk-flow" title="${esc(x.flow.map(f => `${md(f.date)} ${f.label}`).join('\n'))}">${flowText(x.flow)}</span></li>`).join('')
      : '<li class="mb-empty">관심·대기 종목 없음</li>';
    const rf = w.refresh;
    const rfHtml = !rf ? '<p class="mb-empty-all">최근 7일 안에 주간 갱신 기록이 없습니다 (토 14:00 예약 작업).</p>' : `
      <div class="wk-rf-sum">${rf.at ? `${esc(when(rf.at))} · ` : ''}바뀜 <b>${rf.counts.changed}</b> · 그대로 <b>${rf.counts.same}</b>${rf.counts.alert ? ` · <span class="wk-alert">⚠ 판단 확인 <b>${rf.counts.alert}</b></span>` : ''}</div>
      <ul class="wk-rf">${rf.items.map(x => `<li data-code="${esc(x.code)}" class="${x.alert ? 'alert' : ''}">
        <span class="wk-tag ${x.alert ? 'k-alert' : x.changed ? 'k-chg' : 'k-same'}">${x.alert ? '⚠ 판단 확인' : x.changed ? '바뀜' : '그대로'}</span>
        <span class="mb-name">${esc(x.name)}</span><span class="wk-note">${esc(x.note)}</span></li>`).join('')}
        ${rf.no_card.map(x => `<li data-code="${esc(x.code)}"><span class="wk-tag k-none">${esc(x.label)}</span><span class="mb-name">${esc(x.name)}</span>
          <span class="wk-note">갱신 대상 아님 — 카드를 만들면 다음 주부터</span></li>`).join('')}</ul>`;
    el.innerHTML = `<div class="mb-head"><span class="mb-date">${w.start ? `${esc(md(w.start))} ~ ${esc(md(w.end))} 한 주` : ''}</span></div>
      <div class="mb-cols">
        <div class="mb-box"><div class="mb-t">이번 주 정리 <small>한 주 등락률 · 매일 점검 판정이 어떻게 이어졌나</small></div><ul class="wk-stocks">${stocks}</ul></div>
        <div class="mb-box"><div class="mb-t">카드 주간 갱신 <small>일정·계획 다시 맞춤</small></div>${rfHtml}</div>
      </div>`;
  }
  el.addEventListener('click', (e) => {
    const li = e.target.closest('li[data-code]');
    if (li) onStockSelect(li.dataset.code);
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
