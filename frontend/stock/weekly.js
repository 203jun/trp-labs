// 관심종목 '주간 판' 탭 (2026-12-19) — /api/weekly (backend/web/daily.py weekly()). 언제든 가장 최근 주.
//  - 이번 주 정리: 관심·대기 종목 주간 등락 · 판정 흐름(그 주 매일 점검) · 재점검 횟수
//  - 다음 주 일정: 카드 일정 중 날짜가 정해진 것, 7일 안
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
    const pct = (v) => v == null ? '<span class="wk-na">-</span>' : `<span class="${v > 0 ? 'plus' : v < 0 ? 'minus' : ''}">${v > 0 ? '+' : ''}${v.toFixed(1)}%</span>`;
    const stocks = w.stocks.length ? w.stocks.map(x => `<li data-code="${esc(x.code)}">
        <span class="wk-star t-${x.tier}">${star(x.tier)}</span><span class="mb-name">${esc(x.name)}</span>
        <span class="wk-chg">${pct(x.chg)}</span>
        <span class="wk-flow">${x.flow.length ? x.flow.map(f => `<i class="tc-dot v-${esc(f.verdict)}" title="${esc(md(f.date))} ${esc(f.label)}"></i>`).join('')
          + (x.last ? ` <small>${esc(x.last.label)}</small>` : '') : '<small class="wk-na">점검 없음</small>'}</span>
        ${x.reviews ? `<span class="wk-rv">재점검 ${x.reviews}</span>` : ''}</li>`).join('')
      : '<li class="mb-empty">관심·대기 종목 없음</li>';
    const events = w.events.length ? w.events.map(x => `<li data-code="${esc(x.code)}" title="${esc(x.date + (x.watch ? ' · 볼 것: ' + x.watch : ''))}">
        <span class="mb-dd${x.days <= 3 ? ' soon' : ''}">${esc(x.when)}</span>
        <span class="mb-name">${star(x.tier)} ${esc(x.name)}</span><span class="mb-ev">${esc(x.event)}</span></li>`).join('')
      : '<li class="mb-empty">7일 안에 날짜가 정해진 카드 일정 없음</li>';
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
        <div class="mb-box"><div class="mb-t">이번 주 정리 <small>주간 등락 · 매일 점검 판정 흐름</small></div><ul class="wk-stocks">${stocks}</ul></div>
        <div class="mb-side"><div class="mb-box"><div class="mb-t">다음 주 일정 <small>7일 안</small></div><ul>${events}</ul></div></div>
      </div>
      <div class="mb-box wk-rf-box"><div class="mb-t">카드 주간 갱신 <small>일정·계획 다시 맞춤</small></div>${rfHtml}</div>`;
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
