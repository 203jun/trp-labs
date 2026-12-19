// 관심종목: '아침 판' (4단계) — 관심·대기 목록 위 따로 한 카드(#morning-section), 오늘 볼 것만 한 장에.
// /api/morning (backend/web/daily.py morning() — 텔레그램 아침 요약과 같은 함수)
//  - 오늘 볼 종목: 기본 [볼 것] = 재점검·이탈·도달·근접 (무거운 순), [전체]·판정별 버튼으로 거르기(관망 포함)
//  - 판정 바뀜: 전 거래일 점검과 판정이 달라진 종목 (▲ 무거워짐 · ▼ 가벼워짐)
//  - 다가오는 일정: 카드 일정 중 날짜가 정해진 것, 14일 안, D-day 순
//  - 맨 아래 '카드 손볼 관심 종목': 장부·카드·계획 칸이 없어 가격 판정이 안 나오는 관심 종목
// 종목을 누르면 종목상세. 셋 다 비면 판을 숨김 (점검 기록이 없을 때도).
import { verdictChip, alertChips } from '../common/daily_view.js?v=5';

const esc = (s) => String(s ?? '').replace(/[&<>"']/g, c =>
  ({ '&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;', "'": '&#39;' }[c]));
const star = (t) => t === 'focus' ? '★' : '☆';
const md = (d) => (d || '').slice(5).replace('-', '.');

export async function initMorning(onStockSelect) {
  const el = document.getElementById('morning-board');
  if (!el) return;
  const m = await fetch('/api/morning').then(r => r.ok ? r.json() : null).catch(() => null);
  if (!m || (!m.base_date && !m.events.length)) { (el.closest('section') || el).hidden = true; return; }

  // 오늘 볼 종목 거르기 (2026-12-19): [볼 것] = 재점검·이탈·도달·근접(기본) · [전체] = 관망까지 · 판정별.
  // 볼 것이 없는 날(전부 관망)은 [전체]로 시작해 판이 비어 보이지 않게.
  const all = [...m.watch, ...(m.waits || [])];
  const VORDER = [['review', '재점검'], ['care', '이탈'], ['zone', '도달'], ['near', '근접'], ['wait', '관망']];
  const cnt = {};
  all.forEach(x => { cnt[x.verdict] = (cnt[x.verdict] || 0) + 1; });
  let flt = m.watch.length ? 'main' : 'all';
  const rowHtml = (x) => `<li data-code="${esc(x.code)}" class="v-${esc(x.verdict)}">
      <div class="mb-l1">${verdictChip(x.verdict, x.verdict_label)}<span class="mb-name" data-tc="${esc(x.code)}">${esc(x.name)}</span>
        ${x.line ? `<span class="mb-line">${esc(x.line)}</span>` : ''}
        ${x.no_ledger ? '<span class="dc-chip c-none">장부 없음</span>' : ''}
        ${x.chips.map(c => `<span class="dc-chip c-${esc(c.tone)}" title="${esc(c.basis)}">${esc(c.label)}</span>`).join('')}</div>
      ${x.summary || (x.alerts || []).length ? `<div class="mb-l2">${alertChips(x).join('')}<span>${esc(x.summary)}</span></div>` : ''}</li>`;
  function watchList() {
    const rows = flt === 'main' ? m.watch : flt === 'all' ? all : all.filter(x => x.verdict === flt);
    return rows.length ? rows.map(rowHtml).join('')
      : `<li class="mb-empty">${m.base_date ? (flt === 'main' ? '재점검·이탈·도달·근접 종목 없음' : '해당 종목 없음') : '점검 기록 없음'}</li>`;
  }
  function filterBar() {
    if (!all.length) return '';
    const b = (k, label, n) => `<button type="button" class="mb-f${flt === k ? ' on' : ''}${k === 'main' || k === 'all' ? '' : ' v-' + k}" data-mbf="${k}">${label} <b>${n}</b></button>`;
    return `<div class="mb-fbar">${b('main', '볼 것', m.watch.length)}${b('all', '전체', all.length)}<span class="mb-fsep"></span>${
      VORDER.filter(([k]) => cnt[k]).map(([k, l]) => b(k, l, cnt[k])).join('')}</div>`;
  }

  const changes = m.changes.length ? m.changes.map(x => `<li data-code="${esc(x.code)}">
      <span class="mb-arrow ${x.up ? 'up' : 'down'}" title="${x.up ? '판정이 무거워짐' : '판정이 가벼워짐'}">${x.up ? '▲' : '▼'}</span>
      <span class="mb-name" data-tc="${esc(x.code)}">${esc(x.name)}</span>
      <span class="mb-chg">${verdictChip(x.from, x.from_label)}<i>→</i>${verdictChip(x.to, x.to_label)}</span></li>`).join('')
    : `<li class="mb-empty">${m.prev_base_date ? '바뀐 종목 없음' : '비교할 전 거래일 점검 없음'}</li>`;

  const events = m.events.length ? m.events.map(x => `<li data-code="${esc(x.code)}" title="${esc(x.date + (x.watch ? ' · 볼 것: ' + x.watch : ''))}">
      <span class="mb-dd${x.days <= 3 ? ' soon' : ''}">${esc(x.when)}</span>
      <span class="mb-name" data-tc="${esc(x.code)}">${esc(x.name)}</span>
      <span class="mb-ev">${esc(x.event)}</span></li>`).join('')
      + (m.events_more ? `<li class="mb-empty">그 밖에 ${m.events_more}개</li>` : '')
    : '<li class="mb-empty">14일 안에 날짜가 정해진 카드 일정 없음</li>';

  const todo = (m.card_todo || []).length ? `<div class="mb-todo"><span class="mb-todo-t" title="카드에 계획 가격대가 있어야 이탈·도달·근접 판정과 다가오는 일정이 나옵니다">카드 손볼 관심 종목 <b>${m.card_todo.length}</b></span>${
      m.card_todo.map(x => `<button type="button" class="mb-todo-i" data-code="${esc(x.code)}" title="${esc(x.tip)}"><span data-tc="${esc(x.code)}">${esc(x.name)}</span><small class="k-${esc(x.key)}">${esc(x.label)}</small></button>`).join('')}</div>` : '';

  el.innerHTML = `<div class="mb-head"><b>아침 판</b>
      <span class="mb-date">${m.base_date ? `${esc(md(m.base_date))} 장 마감 기준` : ''}${m.prev_base_date ? ` · 바뀜 = ${esc(md(m.prev_base_date))} 대비` : ''}</span></div>
    ${m.warn ? `<div class="mb-warn">⚠ ${esc(m.warn)}</div>` : ''}
    <div class="mb-cols">
      <div class="mb-box mb-watch"><div class="mb-t">오늘 볼 종목</div>${filterBar()}<ul id="mb-watch-list">${watchList()}</ul></div>
      <div class="mb-side">
        <div class="mb-box"><div class="mb-t">판정 바뀜 <b>${m.changes.length}</b></div><ul>${changes}</ul></div>
        <div class="mb-box"><div class="mb-t">다가오는 일정 <small>14일 안</small></div><ul>${events}</ul></div>
      </div>
    </div>${todo}`;
  (el.closest('section') || el).hidden = false;
  el.addEventListener('click', (e) => {
    const f = e.target.closest('[data-mbf]');
    if (f) {
      flt = f.dataset.mbf;
      el.querySelectorAll('[data-mbf]').forEach(x => x.classList.toggle('on', x.dataset.mbf === flt));
      el.querySelector('#mb-watch-list').innerHTML = watchList();
      return;
    }
    const li = e.target.closest('li[data-code], .mb-todo-i');
    if (li) onStockSelect(li.dataset.code);
  });
}
