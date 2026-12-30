// 관심종목: '아침 판' (4단계) — 관심·대기 목록 위 따로 한 카드(#morning-section), 오늘 볼 것만 한 장에.
// /api/morning (backend/web/daily.py morning() — 텔레그램 아침 요약과 같은 함수)
//  - 오늘 볼 종목: 기본 [볼 것] = 재점검·이탈·도달·근접 (무거운 순), [전체]·판정별 버튼으로 거르기(관망 포함)
//  - 판정 옆 '▲ 어제 관망'·'▼ 어제 이탈'(전 거래일과 다름) 또는 'n일째'(같은 판정 연속) — 예전 '판정 바뀜' 칸 대신(2026-12-19)
//  - 다가오는 일정: 카드 일정 중 날짜가 정해진 것, 14일 안, D-day 순
//  - 맨 아래 '카드 손볼 관심 종목': 장부·카드·계획 칸이 없어 가격 판정이 안 나오는 관심 종목
// 오늘 볼 종목을 누르면 그 자리에서 매일 점검 결과(daily_view dailyBody)가 펼쳐지고, 일정·카드 손볼 종목을 누르면 종목상세. 셋 다 비면 판을 숨김 (점검 기록이 없을 때도).
import { verdictChip, dailyBody } from '../common/daily_view.js?v=21';

const esc = (s) => String(s ?? '').replace(/[&<>"']/g, c =>
  ({ '&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;', "'": '&#39;' }[c]));
const star = (t) => t === 'focus' ? '★' : t === 'check' ? '○' : '☆';
const md = (d) => (d || '').slice(5).replace('-', '.');

export async function initMorning(onStockSelect) {
  const el = document.getElementById('morning-board');
  if (!el) return;
  const m = await fetch('/api/morning').then(r => r.ok ? r.json() : null).catch(() => null);
  if (!m || (!m.base_date && !m.events.length)) { el.innerHTML = '<div class="mb-empty-all">매일 점검 기록이 아직 없습니다.</div>'; return; }

  // 오늘 볼 종목 거르기 (2026-12-19): [볼 것] = 재점검·이탈·도달·근접(기본) · [전체] = 관망까지 · 판정별.
  const all = [...m.watch, ...(m.waits || [])];
  const VORDER = [['review', '재점검'], ['care', '이탈'], ['brk', '돌파'], ['near', '근접'], ['wait', '관망']];
  const cnt = {};
  all.forEach(x => { cnt[x.verdict] = (cnt[x.verdict] || 0) + 1; });
  let flt = 'main';
  const rowHtml = (x) => `<li data-code="${esc(x.code)}" class="v-${esc(x.verdict)}">
      <div class="mb-l1">${verdictChip(x.verdict, x.verdict_label, x.verdict_effect)}${trendTag(x)}<span class="mb-name" data-tc="${esc(x.code)}">${esc(x.name)}</span>${trendParen(x)}
        ${sigLine(x)}
        ${x.no_ledger ? '<span class="dc-chip c-none">장부 없음</span>' : ''}</div>
      ${(x.touch || []).map(t => `<div class="mb-touch"><b>◆ ${esc(t.label)}</b>${t.watch ? ` — ${esc(t.watch)}` : ''}</div>`).join('')}
      ${x.summary ? `<div class="mb-sum">${esc(x.summary)}</div>` : ''}
      <div class="mb-gb"><b class="mb-good">호재:</b> ${(x.goods || []).length ? x.goods.map(esc).join('<i> · </i>') : '-'}</div>
      <div class="mb-gb"><b class="mb-bad">악재:</b> ${(x.bads || []).length ? x.bads.map(esc).join('<i> · </i>') : '-'}</div>
      ${(x.actions || []).map(a => `<div class="mb-act">⚑ <b>${esc(a.name)}</b>${a.hold ? ` — 가지고 있다면: ${esc(a.hold)}` : ''}${a.nohold ? ` · 없다면: ${esc(a.nohold)}` : ''}</div>`).join('')}</li>`;
  // 추세 · 신호 (2026-12-26, 예전 가격 위치 줄 대신): 글자만, 좋음 빨강·나쁨 파랑·중간 회색 (신호 탭 색 그대로)
  const SIGC = { good: 'up', bad: 'down' };
  const SIG_MAX = 5;          // 신호는 순위 높은 5개까지, 나머지는 +N (마우스 = 나머지 이름)
  const sigLine = (x) => {
    const s = x.sig || [];
    if (!s.length) return '';
    const one = (c) => `<span class="mb-sg ${SIGC[c.tone] || ''}">${esc(c.label)}${c.when ? `<small>${esc(c.when)}</small>` : ''}</span>`;
    const ev = s.filter(c => !c.trend);
    return `<span class="mb-sgl">${
      ev.length ? `<span class="mb-sgk">신호</span>${ev.slice(0, SIG_MAX).map(one).join('<i>·</i>')}${ev.length > SIG_MAX
        ? `<span class="mb-sgmore" title="${esc(ev.slice(SIG_MAX).map(c => c.label + (c.when ? ' ' + c.when : '')).join('\n'))}">+${ev.length - SIG_MAX}</span>` : ''}` : ''}</span>`;
  };
  // 추세 = 이름 옆 괄호 (2026-12-26): 보통 글씨 + 색만 (상승 빨강·하락 파랑·바닥·천장 회색), 전환 날짜는 작게
  const trendParen = (x) => {
    const t = (x.sig || []).find(c => c.trend);
    if (!t) return '';
    return `<span class="mb-trd ${SIGC[t.tone] || ''}">(${esc(t.label.replace(/\s*→\s*/g, '→'))}${t.when ? `<small>${esc(t.when)}</small>` : ''})</span>`;
  };
  // 어제와 비교: ▲ 어제 관망(무거워짐) · ▼ 어제 이탈(가벼워짐) · 같은 판정 n일째 (설정 '매일 점검' 탭에 설명)
  const trendTag = (x) => x.prev
    ? `<span class="mb-tr ${x.prev.up ? 'up' : 'down'}" title="전 거래일 알림 ${esc(x.prev.label)} → 오늘 ${esc(x.verdict_label)}">${x.prev.up ? '▲' : '▼'} 어제 ${esc(x.prev.label)}</span>`
    : x.streak >= 2 ? `<span class="mb-tr" title="같은 알림이 ${x.streak}번의 점검째 이어짐">${x.streak}일째</span>` : '';
  // 관심종목 목록 순서대로 (2026-12-26, tiers.js 가 window.__trpOrder 로 알려 줌 — 아직 없으면 서버 순서)
  const byList = (arr) => {
    const o = window.__trpOrder;
    if (!o || !o.length) return arr;
    const ix = new Map(o.map((c, i) => [c, i]));
    // 알림 선 도달(◆)은 늘 맨 위 (2026-12-31)
    return [...arr].sort((a, b) => (!(b.touch || []).length - !(a.touch || []).length) * -1 || (ix.get(a.code) ?? 1e9) - (ix.get(b.code) ?? 1e9));
  };
  window.addEventListener('trp-order', () => { const ul = el.querySelector('#mb-watch-list'); if (ul) ul.innerHTML = watchList(); });
  function watchList() {
    const rows = byList(flt === 'main' ? m.watch : flt === 'all' ? all : all.filter(x => x.verdict === flt));
    return rows.length ? rows.map(rowHtml).join('')
      : `<li class="mb-empty">${m.base_date ? (flt === 'main' ? '선 도달·재점검·이탈·돌파·근접 종목 없음 — [전체]로 관망 종목 보기' : '해당 종목 없음') : '점검 기록 없음'}</li>`;
  }
  function filterBar() {
    if (!all.length) return '';
    const b = (k, label, n) => `<button type="button" class="mb-f${flt === k ? ' on' : ''}${k === 'main' || k === 'all' ? '' : ' v-' + k}" data-mbf="${k}">${label} <b>${n}</b></button>`;
    return `<div class="mb-fbar">${b('main', '볼 것', m.watch.length)}${b('all', '전체', all.length)}<span class="mb-fsep"></span>${
      VORDER.filter(([k]) => cnt[k]).map(([k, l]) => b(k, l, cnt[k])).join('')}</div>`;
  }

  // 다가오는 일정 = 아래쪽, 날짜별 (2026-12-26): D-day · 날짜(요일) · 그날 종목 일정들(종목마다 한 줄, 사이 얇은 선). 넓은 화면은 두 단. 없으면 줄을 숨김
  const WD = ['일', '월', '화', '수', '목', '금', '토'];
  const byDate = [];
  for (const x of m.events) {
    const g = byDate.length && byDate[byDate.length - 1].date === x.date ? byDate[byDate.length - 1] : null;
    if (g) g.items.push(x); else byDate.push({ date: x.date, when: x.when, days: x.days, items: [x] });
  }
  // 하루에 여러 종목이면 종목마다 한 줄 (2026-12-30) — 같은 종목 일정은 한 줄에 · 로
  const byCode = (items) => {
    const out = [];
    for (const x of items) {
      const c = out.find(o => o.code === x.code);
      if (c) c.items.push(x); else out.push({ code: x.code, name: x.name, items: [x] });
    }
    return out;
  };
  const dayLabel = (iso) => { const d = new Date(iso + 'T00:00:00'); return `${iso.slice(5, 7)}.${iso.slice(8, 10)}(${WD[d.getDay()]})`; };
  const events = byDate.length ? `<div class="mb-evbox"><div class="mb-t">다가오는 일정 <small>14일 안</small></div><ul class="mb-evlist">${
      byDate.map(g => `<li class="mb-evday"><b class="mb-dd${g.days <= 3 ? ' soon' : ''}">${esc(g.when)}</b><span class="mb-evdate">${esc(dayLabel(g.date))}</span>
        <span class="mb-evits">${byCode(g.items).map(c => `<a href="/stock?code=${esc(c.code)}" class="mb-evi" title="${esc(c.items.map(x => x.watch ? x.event + ' — 볼 것: ' + x.watch : x.event).join('\n'))}"><b data-tc="${esc(c.code)}">${esc(c.name)}</b> ${c.items.map(x => esc(x.event)).join('<i> · </i>')}</a>`).join('')}</span></li>`).join('')}</ul>${
      m.events_more ? `<div class="mb-evmore">그 밖에 ${m.events_more}개</div>` : ''}</div>` : '';

  const todo = (m.card_todo || []).length ? `<div class="mb-todo"><span class="mb-todo-t" title="카드에 계획 가격선이 있어야 이탈·돌파·근접 알림과 다가오는 일정이 나옵니다">카드 손볼 초관심 종목 <b>${m.card_todo.length}</b></span>${
      m.card_todo.map(x => `<button type="button" class="mb-todo-i" data-code="${esc(x.code)}" title="${esc(x.tip)}"><span data-tc="${esc(x.code)}">${esc(x.name)}</span><small class="k-${esc(x.key)}">${esc(x.label)}</small></button>`).join('')}</div>` : '';

  el.innerHTML = `<div class="mb-head">
      <span class="mb-date">${m.base_date ? `${esc(md(m.base_date))} 장 마감 기준` : ''}${m.prev_base_date ? ` · ▲▼ = ${esc(md(m.prev_base_date))} 대비` : ''}</span></div>
    ${m.warn ? `<div class="mb-warn">⚠ ${esc(m.warn)}</div>` : ''}
    <div class="mb-box mb-watch"><div class="mb-t">오늘 볼 종목</div>${filterBar()}<ul id="mb-watch-list">${watchList()}</ul></div>
    ${events}${todo}`;
  el.addEventListener('click', (e) => {
    const f = e.target.closest('[data-mbf]');
    if (f) {
      flt = f.dataset.mbf;
      el.querySelectorAll('[data-mbf]').forEach(x => x.classList.toggle('on', x.dataset.mbf === flt));
      el.querySelector('#mb-watch-list').innerHTML = watchList();
      return;
    }
    if (e.target.closest('.mb-detail')) return;               // 펼친 상세 안(뉴스 링크 등)은 그대로
    const w = e.target.closest('#mb-watch-list li[data-code]');
    if (w) { toggleDetail(w); return; }                        // 오늘 볼 종목 = 그 자리에서 매일 점검 결과 펼치기
    const li = e.target.closest('li[data-code], .mb-todo-i');  // 카드 손볼 종목 = 종목상세 (일정은 링크)
    if (li) onStockSelect(li.dataset.code);
  });

  // 매일 점검 결과 (종목마다 최근 한 건, /api/daily-checks/latest — 처음 펼칠 때 한 번 받음)
  let checks = null;
  async function toggleDetail(li) {
    const next = li.nextElementSibling;
    if (next && next.classList.contains('mb-detail')) { next.remove(); li.classList.remove('open'); return; }
    li.classList.add('open');
    const box = document.createElement('li');
    box.className = 'mb-detail';
    box.innerHTML = '<div class="summary-loading">불러오는 중…</div>';
    li.after(box);
    if (!checks) checks = await fetch('/api/daily-checks/latest').then(r => r.ok ? r.json() : null).catch(() => null);
    const ck = checks?.items?.[li.dataset.code];
    box.innerHTML = ck ? `${dailyBody(ck, { summary: true })}
        <div class="t-more">${esc(ck.base_date)} 장 마감 기준 · <a href="/stock?code=${esc(ck.code)}">종목상세 →</a></div>`
      : `<div class="summary-loading">점검 기록을 불러오지 못했습니다. <a href="/stock?code=${esc(li.dataset.code)}">종목상세 →</a></div>`;
  }
}
