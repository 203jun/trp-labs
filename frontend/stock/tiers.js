// 관심종목: 초관심(focus) · 관심(wait) · 체크(check) 종목 목록 (stock_tier, 두 사람 공용, 이름 2026-12-25 — 예전 관심·대기) — 첫 번째 핵심 테마로 묶어 보여 줌(2026-12-25, 예전 섹터 → 업종, 종목 분류 classify.py).
// 초관심 ★ = 진하게, 관심 ☆ = 흐리게, 체크 ○ = 더 흐리게(주가만 — 신호·점검 없음). 묶음 안은 판정 무거운 순 → 초관심 먼저.
// - 장부·카드·계획 없음 표시는 목록에서 뺌(2026-12-19) — 아침 판 '카드 손볼 초관심 종목'에만
// - 종목 클릭 → 종목상세. ('포착' 표시는 2026-12-19 뺌 — 키움 조건식은 종목찾기 탭에서)
// - 종목 이름 아래 = 추세 줄·신호 줄(추세·사건, 설정 '신호' 탭 기준·설명 — 마우스를 올리면 설명)
// - 매일 점검(새벽 예약 작업, backend/web/daily.py)이 있으면 종목 아래에 판정 + 한 줄. 그 줄을 누르면 상세가 펼쳐짐.
// - 순서(2026-12-25) = 사람이 [순서 바꾸기]로 끌어서 정함(묶음·종목 모두, 놓으면 바로 저장 PUT /api/tiers/order, 두 사람 공용).
//   정하지 않은 묶음·종목은 뒤에 예전 규칙(판정 무거운 순 → 초관심 → 관심 → 체크 → 최근 지정)으로.
//   판정 줄 = 판정 + 계획 자리(서버: 관심까지 -2.1% · 다음: 실적 D-12) + 칩(저항 돌파·소식 호재/악재), 그 아래 AI 한 줄.
import { dailyBody, effectChip } from '../common/daily_view.js?v=19';

const RANK = { review: 0, care: 1, zone: 2, near: 3, wait: 4 };
const VLABEL = { review: '재점검', care: '이탈', brk: '돌파', near: '근접', wait: '관망', nocheck: '점검 없음' };

export function initTiers(onStockSelect) {
  const el = document.getElementById('tier-lists');
  let data = null;
  let checks = {}, checkBase = null, prevBase = null;   // code → 최근 매일 점검, 최신 기준일(오늘), 전 거래일(어제)
  let sigs = {};                       // code → 신호 칩 (추세·사건, /api/signals/tiers)
  const open = new Set();              // 상세를 펼친 종목
  let filter = null;                   // 요약 줄에서 고른 판정 (null = 전부)
  let editing = false;                 // 순서 바꾸기 모드 (끌어서 놓기)
  let liveAt = null;                   // 장중 현재가 받은 시각 'HH:MM' (/api/tiers/live, null = DB 종가)
  const strip = document.getElementById('tier-strip');
  const rowsAll = () => [...data.focus, ...data.wait, ...(data.check || [])];
  const TSTAR = { focus: ['★', '초관심'], wait: ['☆', '관심'], check: ['○', '체크'] };
  const TCLS = { focus: 'focus', wait: 'wait', check: 'chk' };
  const TRANK = { focus: 0, wait: 5000, check: 7000 };
  const esc = (s) => String(s ?? '').replace(/[&<>"']/g, c =>
    ({ '&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;', "'": '&#39;' }[c]));

  // 최근 21거래일 종가 선 그래프: 20일 전보다 오르면 빨강, 내리면 파랑. 점선 = 20일 전 종가, 점 = 10일 전
  function sparkSvg(v, tip) {
    if (!v || v.length < 2) return '<span class="t-spark"></span>';
    const W = 84, H = 22, P = 2;
    const lo = Math.min(...v), hi = Math.max(...v), span = hi - lo || 1;
    const x = (i) => P + i * (W - 2 * P) / (v.length - 1);
    const y = (c) => P + (hi - c) * (H - 2 * P) / span;
    const pts = v.map((c, i) => `${x(i).toFixed(1)},${y(c).toFixed(1)}`).join(' ');
    const last = v[v.length - 1], first = v[0];
    const cls = last > first ? 'up' : last < first ? 'down' : 'flat';
    const i10 = v.length - 11;
    return `<span class="t-spark ${cls}" title="${esc(tip)}"><svg viewBox="0 0 ${W} ${H}" width="${W}" height="${H}">
      <line x1="${P}" x2="${W - P}" y1="${y(first).toFixed(1)}" y2="${y(first).toFixed(1)}" class="base"/>
      <polyline points="${pts}"/>${i10 >= 0 ? `<circle cx="${x(i10).toFixed(1)}" cy="${y(v[i10]).toFixed(1)}" r="1.6" class="mid"/>` : ''}
      <circle cx="${x(v.length - 1).toFixed(1)}" cy="${y(last).toFixed(1)}" r="2"/></svg></span>`;
  }

  // 종목 한 줄. 초관심(★) = 진하게, 관심(☆) = 흐리게·작게, 체크(○) = 더 흐리게 (stock.css .t-focus / .t-wait / .t-chk)
  function item(r) {
    // 한 줄 칸 나누기 (2026-12-19): ★ 이름 · 종가 · 등락 · 20일 선을 붙여 앞에, 추세 | 신호 | 매일 점검은 뒤에 흐리게.
    // 점검 칸을 누르면 아래로 상세(AI 한 줄·소식·무슨 일…)가 펼쳐짐. 좁은 화면은 추세·신호·점검을 이름 아래 한 줄로.
    const rate = r.change_rate == null ? '-' :
      `<span class="${r.change_rate > 0 ? 'plus' : r.change_rate < 0 ? 'minus' : ''}">` +
      `${r.change_rate > 0 ? '+' : ''}${r.change_rate.toFixed(2)}%</span>`;
    const fmt = (v) => v == null ? '-' : `${v > 0 ? '+' : ''}${v.toFixed(1)}%`;
    const spark = sparkSvg(r.spark, `20일 ${fmt(r.chg20)} · 10일 ${fmt(r.chg10)}`);
    const chips = (sigs[r.code] || {}).chips || [];
    const txt = (c) => `<span class="tt ${esc(c.tone || 'mid')}" title="${esc(c.note)}&#10;${esc(c.basis)}">${esc(c.chip)}${c.when ? ` <small>${esc(c.when)}</small>` : ''}</span>`;
    const trend = chips.filter(c => c.key.startsWith('stage'));
    const ev = chips.filter(c => !c.key.startsWith('stage'));
    const evRest = ev.slice(1);
    const sigHtml = ev.length ? txt(ev[0]) + (evRest.length ? ` <span class="tt mid" title="${esc(evRest.map(c =>
      c.chip + (c.when ? ' ' + c.when : '') + ' — ' + c.basis.split('\n')[0]).join('\n'))}">+${evRest.length}</span>` : '') : '';
    // 오늘(최신 기준일) 점검 = 그대로, 어제(전 거래일) = 흐리게 '어제', 그 전 = 목록에서 숨김 (종목상세엔 남음)
    const ck0 = checks[r.code];
    const old = ck0 && checkBase && ck0.base_date !== checkBase;
    const ck = ck0 && (!old || (prevBase && ck0.base_date === prevBase)) ? ck0 : null;
    const pp = ck ? ((ck.data || {}).plan_pos || {}) : {};
    // 목록 칸 (2026-12-26 줄임): 알림 + 재점검 호재·악재 + 어제 + 한 줄 요약(넘치면 …) + ⚑ 행동 규칙.
    // 위치 줄·조용·소식 수는 뺌 — 누르면 펼친 상세에 다 있음
    const quietV = ck && (ck.verdict === 'wait' || ck.verdict === 'none' || ck.verdict === 'info');
    const chk = ck ? `<span class="tc-check${old ? ' old' : ''}${quietV ? ' tc-wait' : ''}${open.has(r.code) ? ' open' : ''}" data-check="${esc(r.code)}"
        title="${esc((old ? '어제 · ' : '') + ck.verdict_label + ' · ' + (ck.summary || ''))}&#10;누르면 상세">
        <i class="tc-dot v-${esc(ck.verdict)}"></i><b>${esc(ck.verdict_label)}</b>${effectChip(ck.verdict_effect)}${old ? '<small>어제</small>' : ''}${ck.summary ? `<span class="tc-sum">${esc(ck.summary)}</span>` : ''}
        ${((ck.data || {}).actions || []).map(a => `<span class="tc-act" title="${esc((a.hold ? '가지고 있다면: ' + a.hold : '') + (a.nohold ? '\n없다면: ' + a.nohold : ''))}">⚑ ${esc(a.name)}</span>`).join('')}</span>` : '';
    const detail = ck && open.has(r.code) ? `<div class="t-detail">${dailyBody(ck, { summary: true })}
        <div class="t-more">${esc(ck.base_date)} 장 마감 기준 · <a href="/stock?code=${esc(r.code)}">종목상세에서 지난 점검 보기 →</a></div></div>` : '';
    const tier = TSTAR[r.tier] ? r.tier : 'wait';
    const dash = '<span class="tt none">-</span>';
    return `<li data-code="${esc(r.code)}" class="t-${TCLS[tier]}${ck && !old ? ' vb v-' + esc(ck.verdict) : ''}"><div class="t-grid">
        <span class="t-star" title="${TSTAR[tier][1]}">${TSTAR[tier][0]}</span>
        <span class="tc-name"><span class="t-name">${esc(r.name)}</span>${r.card && r.card.key !== 'no_plan'
          ? `<span class="t-pen" title="${r.card.key === 'no_ledger' ? '장부·카드 없음' : '카드 없음'} — 스터디·카드 만들기 필요">✎</span>` : ''}</span>
        <span class="t-px${r.live ? ' live' : ''}"${r.live ? ` title="${esc(liveAt)} 현재가 (어제 종가 대비)"` : ''}>${r.close != null ? r.close.toLocaleString() : '-'}</span>
        <span class="t-rate">${rate}</span>${spark}
        <span class="tc-meta"><span class="tc-trend">${trend.length ? trend.map(txt).join(' ') : dash}</span>
        <span class="tc-sig">${sigHtml || dash}</span>
        <span class="tc-chk">${chk || dash}</span></span></div>${detail}</li>`;
  }

  // 첫 번째 핵심 테마 묶음 (2026-12-25, 예전 섹터 → 업종). 카드 하나 = 테마(소제목 없음).
  // 묶음 순서 = 초관심이 많은 테마 → 판정이 무거운 종목이 있는 테마 → 종목 수. 핵심 테마 없으면 첫 관련 테마, 테마가 아예 없으면 맨 뒤 '테마 없음'.
  const NOCLS = '테마 없음';
  function groups(rows, order) {
    const sec = new Map();
    for (const r of rows) {
      const sn = r.cls_theme || NOCLS, inn = '';   // 한 단계(테마)만 — 업종 소제목 없음
      if (!sec.has(sn)) sec.set(sn, new Map());
      const m = sec.get(sn);
      if (!m.has(inn)) m.set(inn, []);
      m.get(inn).push(r);
    }
    const gpos = new Map(((data && data.group_order) || []).map((n, i) => [n, i]));
    const gp = (n) => gpos.has(n) ? gpos.get(n) : 1e9;
    const best = (list) => Math.min(...list.map(order));
    const nf = (list) => list.filter(r => r.tier === 'focus').length;
    return [...sec.entries()].map(([name, m]) => {
      const inds = [...m.entries()].map(([n, list]) => ({ name: n, rows: [...list].sort((a, b) => order(a) - order(b)) }))
        .sort((a, b) => best(a.rows) - best(b.rows) || nf(b.rows) - nf(a.rows) || b.rows.length - a.rows.length);
      const all = inds.flatMap(i => i.rows);
      return { name, inds, all, focus: nf(all) };
    }).sort((a, b) => gp(a.name) - gp(b.name) || (a.name === NOCLS) - (b.name === NOCLS) || b.focus - a.focus
      || best(a.all) - best(b.all) || b.all.length - a.all.length);
  }
  function sectorCard(g) {
    const wait = g.all.filter(r => r.tier === 'wait').length, chk = g.all.filter(r => r.tier === 'check').length;
    const body = g.inds.map(i => (i.name ? `<li class="t-ind">${esc(i.name)} <small>${i.rows.length}</small></li>` : '')
      + i.rows.map(item).join('')).join('');
    return `<div class="tier-col sec${g.name === NOCLS ? ' nocls' : ''}" data-group="${esc(g.name)}"><div class="tier-col-head"><span>${editing ? '<i class="t-grip">⠿</i>' : ''}${esc(g.name)}</span>
      <span class="t-cnt-tier">${g.focus ? `<b class="f">★ ${g.focus}</b>` : ''}${wait ? `<b class="w">☆ ${wait}</b>` : ''}${chk ? `<b class="c">○ ${chk}</b>` : ''}</span></div><ul>${body}</ul></div>`;
  }

  function render() {
    if (!data) return;
    // 최신 기준일이 아닌 점검은 순위에 안 씀
    const rank = (c) => { const k = checks[c]; return k && k.base_date === checkBase ? (RANK[k.verdict] ?? 9) : 9; };
    // 묶음 안 순서: 판정 무거운 순 → 초관심 → 관심 → 체크 → 원래 순서(최근에 지정한 순)
    const pos = new Map(rowsAll().map((r, i) => [r.code, i]));
    const order = (r) => (r.pos != null ? r.pos : 1e6) * 1e5 + rank(r.code) * 10000 + (TRANK[r.tier] ?? 5000) + pos.get(r.code);
    const vkey = (c) => { const k = checks[c]; return k && k.base_date === checkBase ? k.verdict : 'nocheck'; };
    const all = rowsAll();
    const cnt = {};
    all.forEach(r => { const v = vkey(r.code); cnt[v] = (cnt[v] || 0) + 1; });
    if (filter && !cnt[filter]) filter = null;
    if (strip) {
      strip.hidden = !checkBase || !all.length;
      strip.innerHTML = `<span class="ts-date">매일 점검 ${esc((checkBase || '').slice(5).replace('-', '.'))}</span>` +
        ['review', 'care', 'brk', 'near', 'wait', 'nocheck'].filter(v => cnt[v]).map(v =>
          `<button type="button" class="ts-v v-${v}${filter === v ? ' on' : ''}" data-filter="${v}" aria-pressed="${filter === v}">
            <i></i>${VLABEL[v]} <b>${cnt[v]}</b></button>`).join('') +
        (filter ? '<button type="button" class="ts-clear" data-filter="">전부 보기</button>' : '') +
        '<a class="ts-help" href="/settings?tab=daily" title="알림·신호 설명 (설정 → 매일 점검)">?</a>';
    }
    if (editing) filter = null;                          // 순서는 전부 보일 때만 바꿈
    const pick = (rows) => filter ? rows.filter(r => vkey(r.code) === filter) : rows;
    const none = filter ? `'${VLABEL[filter]}' 종목이 없습니다.` : null;
    const rows = pick(all);
    const colHead = `<div class="t-grid t-colhead"><span></span><span>종목</span><span class="r">${liveAt ? `현재가 <b class="t-live">${esc(liveAt)}</b>` : '종가'}</span><span class="r">등락</span><span>20일</span>
      <span class="tc-meta"><span>추세</span><span>신호</span><span>매일 점검</span></span></div>`;
    el.classList.toggle('t-edit', editing);
    if (sortBtn) { sortBtn.textContent = editing ? '완료' : '순서 바꾸기'; sortBtn.classList.toggle('on', editing); }
    // 목록에 보이는 순서를 아침 판·주간 판이 같이 쓴다 (2026-12-26, window.__trpOrder + 'trp-order' 이벤트, 거르기 없을 때만)
    if (!filter) {
      const seq = groups(all, order).flatMap(g => g.all.map(r => r.code));
      if (String(seq) !== String(window.__trpOrder || '')) {
        window.__trpOrder = seq;
        window.dispatchEvent(new CustomEvent('trp-order'));
      }
    }
    el.innerHTML = rows.length ? colHead + groups(rows, order).map(sectorCard).join('')
      : `<div class="condition-placeholder">${none || '종목이 없습니다. 종목상세 헤더의 [초관심 | 관심 | 체크]로 정합니다.'}</div>`;
  }

  strip && strip.addEventListener('click', (e) => {
    const b = e.target.closest('[data-filter]');
    if (!b) return;
    filter = b.dataset.filter && b.dataset.filter !== filter ? b.dataset.filter : null;
    render();
  });
  // ---- 순서 바꾸기: 묶음 머리 또는 종목 줄을 잡고 끌기 (마우스·터치 모두 pointer 이벤트) ----
  const sortBtn = document.getElementById('tier-sort');
  sortBtn && sortBtn.addEventListener('click', () => { editing = !editing; render(); });
  let drag = null;   // {node, sel, moved}
  el.addEventListener('pointerdown', (e) => {
    if (!editing || e.button > 0) return;
    const head = e.target.closest('.tier-col-head');
    const node = head ? head.closest('.tier-col.sec') : e.target.closest('li[data-code]');
    if (!node) return;
    e.preventDefault();
    drag = { node, sel: head ? '.tier-col.sec' : 'li[data-code]', moved: false };
    node.classList.add('dragging');
    el.setPointerCapture(e.pointerId);
  });
  el.addEventListener('pointermove', (e) => {
    if (!drag) return;
    const box = drag.node.parentElement;
    const sibs = [...box.children].filter(n => n !== drag.node && n.matches(drag.sel));
    const after = sibs.find(n => { const r = n.getBoundingClientRect(); return e.clientY < r.top + r.height / 2; });
    const ref = after || null;
    if (drag.node.nextElementSibling !== ref || (!ref && box.lastElementChild !== drag.node)) {
      box.insertBefore(drag.node, ref);
      drag.moved = true;
    }
  });
  const endDrag = async () => {
    if (!drag) return;
    const { node, moved } = drag;
    drag = null;
    node.classList.remove('dragging');
    if (!moved) return;
    const groups = [...el.querySelectorAll('.tier-col.sec')].map(n => n.dataset.group);
    const codes = [...el.querySelectorAll('li[data-code]')].map(n => n.dataset.code);
    data.group_order = groups;
    const at = new Map(codes.map((c, i) => [c, i]));
    rowsAll().forEach(r => { if (at.has(r.code)) r.pos = at.get(r.code); });
    const ok = await fetch('/api/tiers/order', { method: 'PUT', headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify({ groups, codes }) }).then(r => r.ok).catch(() => false);
    if (!ok) alert('순서를 저장하지 못했습니다. 새로 고침 뒤 다시 해 주세요.');
  };
  el.addEventListener('pointerup', endDrag);
  el.addEventListener('pointercancel', endDrag);

  el.addEventListener('click', (e) => {
    if (editing) return;                                 // 순서 바꾸는 중엔 종목 열기·펼치기 안 함
    if (e.target.closest('.t-detail')) return;          // 상세 안(뉴스 링크 등)은 그대로
    const ck = e.target.closest('[data-check]');
    if (ck) {                                            // 점검 줄 → 상세 펼치기/접기
      const c = ck.dataset.check;
      open.has(c) ? open.delete(c) : open.add(c);
      render();
      return;
    }
    const li = e.target.closest('li[data-code]');
    if (li) onStockSelect(li.dataset.code);
  });

  // 현재가 받은 시각 배지 (2026-12-29): 화면 열 때 한 번 받은 값 — 'HH:MM 받음 · n분 전', 장 시간 밖이면 종가
  const showLive = (lv) => {
    const b = document.getElementById('tier-live');
    if (!b) return;
    b.hidden = false;
    if (!lv || !lv.live) {
      b.className = 't-livebadge off';
      b.textContent = lv && lv.error ? '현재가 못 받음 · 종가 기준' : '종가 기준 (장 시간 아님)';
      b.title = '평일 08:00~20:00 에만 현재가를 받습니다';
      return;
    }
    const opened = Date.now();
    const paint = () => {
      const m = Math.floor((Date.now() - opened) / 60000);
      b.className = 't-livebadge' + (m >= 5 ? ' old' : '');
      b.innerHTML = `<i></i>현재가 <b>${esc(lv.at)}</b> 받음${m >= 1 ? ` · ${m}분 전` : ''}`;
    };
    b.title = '화면을 열 때 한 번 받은 값입니다. 새로고침하면 새로 받습니다 (서버는 1분 동안 같은 값을 줍니다).';
    paint();
    setInterval(paint, 30000);
  };

  (async () => {
    const [t, c, sg] = await Promise.all([
      fetch('/api/tiers').then(r => r.ok ? r.json() : null).catch(() => null),
      fetch('/api/daily-checks/latest').then(r => r.ok ? r.json() : null).catch(() => null),
      fetch('/api/signals/tiers').then(r => r.ok ? r.json() : null).catch(() => null)]);
    sigs = (sg && sg.items) || {};
    data = t || { focus: [], wait: [], check: [] };
    if (c) { checks = c.items || {}; checkBase = c.base_date; prevBase = c.prev_base_date || null; }
    const h = document.getElementById('tier-check-date');
    const setHead = () => { if (h) h.textContent = (checkBase ? `매일 점검 ${checkBase} 장 마감 기준 · 한 줄을 누르면 상세 · 위 판정을 누르면 그 종목만` : ''); };
    setHead();
    render();
    // 장중이면 현재가·등락만 덮어씀 (서버가 키움 한 번에, 1분 보관 — 장 밖이면 live=false)
    const lv = await fetch('/api/tiers/live').then(r => r.ok ? r.json() : null).catch(() => null);
    showLive(lv);
    if (lv && lv.live) {
      liveAt = lv.at;
      rowsAll().forEach(r => {
        const q = lv.items[r.code];
        if (q) { r.close = q.price; r.change_rate = q.change_rate; r.live = true; }
      });
      setHead();
      render();
    }
  })();
}
