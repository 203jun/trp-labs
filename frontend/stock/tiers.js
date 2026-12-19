// 관심종목: 관심 · 대기 종목 목록 (stock_tier, 두 사람 공용) — 섹터 → 업종으로 묶어 보여 줌(2026-12-19, 종목 분류 classify.py).
// 관심 ★ = 진하게, 대기 ☆ = 흐리게. 묶음 안은 판정 무거운 순 → 관심 먼저.
// - 관심 종목에 카드·계획이 없으면 이름 옆 '카드 없음'·'계획 없음'·'장부 없음' 칩 (가격 판정이 안 나오는 종목, /api/tiers card)
// - 종목 클릭 → 종목상세. 키움 조건검색 결과에 걸린 종목은 '포착 n' 배지 (대기 종목의 신호 확인용)
// - 종목 이름 아래 = 추세 줄·신호 줄(추세·사건, 설정 '신호' 탭 기준·설명 — 마우스를 올리면 설명)
// - 매일 점검(새벽 예약 작업, backend/web/daily.py)이 있으면 종목 아래에 판정 + 한 줄. 그 줄을 누르면 상세가 펼쳐짐.
//   판정이 무거운 종목(재점검 → 이탈 → 도달 → 근접 → 관망)이 위로.
//   판정 줄 = 판정 + 계획 자리(서버: 관심까지 -2.1% · 다음: 실적 D-12) + 칩(저항 돌파·소식 호재/악재), 그 아래 AI 한 줄.
import { dailyBody } from '../common/daily_view.js?v=5';

const RANK = { review: 0, care: 1, zone: 2, near: 3, wait: 4 };
const VLABEL = { review: '재점검', care: '이탈', zone: '도달', near: '근접', wait: '관망', nocheck: '점검 없음' };

export function initTiers(onStockSelect) {
  const el = document.getElementById('tier-lists');
  let data = null;
  let caught = new Map();  // code → [조건식 이름, ...]
  let checks = {}, checkBase = null, prevBase = null;   // code → 최근 매일 점검, 최신 기준일(오늘), 전 거래일(어제)
  let sigs = {};                       // code → 신호 칩 (추세·사건, /api/signals/tiers)
  const open = new Set();              // 상세를 펼친 종목
  let filter = null;                   // 요약 줄에서 고른 판정 (null = 전부)
  const strip = document.getElementById('tier-strip');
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

  // 종목 한 줄. 관심(★) = 진하게, 대기(☆) = 흐리게·작게 (stock.css .t-focus / .t-wait)
  function item(r) {
    // 한 줄 칸 나누기 (2026-12-19): ★ 이름 · 종가 · 등락 · 20일 선을 붙여 앞에, 추세 | 신호 | 매일 점검은 뒤에 흐리게.
    // 점검 칸을 누르면 아래로 상세(AI 한 줄·소식·무슨 일…)가 펼쳐짐. 좁은 화면은 추세·신호·점검을 이름 아래 한 줄로.
    const rate = r.change_rate == null ? '-' :
      `<span class="${r.change_rate > 0 ? 'plus' : r.change_rate < 0 ? 'minus' : ''}">` +
      `${r.change_rate > 0 ? '+' : ''}${r.change_rate.toFixed(2)}%</span>`;
    const fmt = (v) => v == null ? '-' : `${v > 0 ? '+' : ''}${v.toFixed(1)}%`;
    const spark = sparkSvg(r.spark, `20일 ${fmt(r.chg20)} · 10일 ${fmt(r.chg10)}`);
    const hit = caught.get(r.code);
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
    const nAlert = ck ? ((ck.data || {}).alerts || []).length : 0;
    const chk = ck ? `<span class="tc-check${old ? ' old' : ''}${open.has(r.code) ? ' open' : ''}" data-check="${esc(r.code)}"
        title="${esc((old ? '어제 · ' : '') + (ck.summary || ''))}&#10;누르면 상세">
        <i class="tc-dot v-${esc(ck.verdict)}"></i><b>${esc(ck.verdict_label)}</b>${old ? '<small>어제</small>' : ''}
        ${pp.line ? `<span class="tc-pos">${esc(pp.line)}</span>` : ''}${nAlert ? `<small class="tc-n">소식 ${nAlert}</small>` : ''}</span>` : '';
    const detail = ck && open.has(r.code) ? `<div class="t-detail">${dailyBody(ck, { summary: true })}
        <div class="t-more">${esc(ck.base_date)} 장 마감 기준 · <a href="/stock?code=${esc(r.code)}">종목상세에서 지난 점검 보기 →</a></div></div>` : '';
    const tier = r.tier === 'focus' ? 'focus' : 'wait';
    const dash = '<span class="tt none">-</span>';
    return `<li data-code="${esc(r.code)}" class="t-${tier}${ck && !old ? ' vb v-' + esc(ck.verdict) : ''}"><div class="t-grid">
        <span class="t-star" title="${tier === 'focus' ? '관심' : '대기'}">${tier === 'focus' ? '★' : '☆'}</span>
        <span class="tc-name"><span class="t-name">${esc(r.name)}</span>${r.card ? `<small class="t-nocard k-${esc(r.card.key)}" title="${esc(r.card.tip)}">${esc(r.card.label)}</small>` : ''}${hit ? `<small class="t-hit" title="${esc(hit.join(', '))}">포착 ${hit.length}</small>` : ''}</span>
        <span class="t-px">${r.close != null ? r.close.toLocaleString() : '-'}</span>
        <span class="t-rate">${rate}</span>${spark}
        <span class="tc-meta"><span class="tc-trend">${trend.length ? trend.map(txt).join(' ') : dash}</span>
        <span class="tc-sig">${sigHtml || dash}</span>
        <span class="tc-chk">${chk || dash}</span></span></div>${detail}</li>`;
  }

  // 섹터 → 업종 묶음 (2026-12-19). 섹터 카드 하나 = 섹터, 안에 업종 소제목 + 종목.
  // 묶음 순서 = 관심이 많은 섹터 → 판정이 무거운 종목이 있는 섹터 → 종목 수. 분류 없는 종목은 맨 뒤 '분류 없음'.
  const NOCLS = '분류 없음';
  function groups(rows, order) {
    const sec = new Map();
    for (const r of rows) {
      const sn = r.cls_sector || NOCLS, inn = r.cls_sector ? (r.cls_industry || '-') : '';
      if (!sec.has(sn)) sec.set(sn, new Map());
      const m = sec.get(sn);
      if (!m.has(inn)) m.set(inn, []);
      m.get(inn).push(r);
    }
    const best = (list) => Math.min(...list.map(order));
    const nf = (list) => list.filter(r => r.tier === 'focus').length;
    return [...sec.entries()].map(([name, m]) => {
      const inds = [...m.entries()].map(([n, list]) => ({ name: n, rows: [...list].sort((a, b) => order(a) - order(b)) }))
        .sort((a, b) => best(a.rows) - best(b.rows) || nf(b.rows) - nf(a.rows) || b.rows.length - a.rows.length);
      const all = inds.flatMap(i => i.rows);
      return { name, inds, all, focus: nf(all) };
    }).sort((a, b) => (a.name === NOCLS) - (b.name === NOCLS) || b.focus - a.focus
      || best(a.all) - best(b.all) || b.all.length - a.all.length);
  }
  function sectorCard(g) {
    const wait = g.all.length - g.focus;
    const body = g.inds.map(i => (i.name ? `<li class="t-ind">${esc(i.name)} <small>${i.rows.length}</small></li>` : '')
      + i.rows.map(item).join('')).join('');
    return `<div class="tier-col sec${g.name === NOCLS ? ' nocls' : ''}"><div class="tier-col-head"><span>${esc(g.name)}</span>
      <span class="t-cnt-tier">${g.focus ? `<b class="f">★ ${g.focus}</b>` : ''}${wait ? `<b class="w">☆ ${wait}</b>` : ''}</span></div><ul>${body}</ul></div>`;
  }

  function render() {
    if (!data) return;
    // 포착된 종목을 위로 (그 안에서는 원래 순서 = 최근에 지정한 순)
    // 판정 무거운 순 → 포착 → 원래 순서(최근에 지정한 순). 최신 기준일이 아닌 점검은 순위에 안 씀
    const rank = (c) => { const k = checks[c]; return k && k.base_date === checkBase ? (RANK[k.verdict] ?? 9) : 9; };
    // 묶음 안 순서: 판정 무거운 순 → 관심 먼저 → 포착 → 원래 순서(최근에 지정한 순)
    const pos = new Map([...data.focus, ...data.wait].map((r, i) => [r.code, i]));
    const order = (r) => rank(r.code) * 10000 + (r.tier === 'focus' ? 0 : 5000) + (caught.has(r.code) ? 0 : 2500) + pos.get(r.code);
    const vkey = (c) => { const k = checks[c]; return k && k.base_date === checkBase ? k.verdict : 'nocheck'; };
    const all = [...data.focus, ...data.wait];
    const cnt = {};
    all.forEach(r => { const v = vkey(r.code); cnt[v] = (cnt[v] || 0) + 1; });
    if (filter && !cnt[filter]) filter = null;
    if (strip) {
      strip.hidden = !checkBase || !all.length;
      strip.innerHTML = `<span class="ts-date">매일 점검 ${esc((checkBase || '').slice(5).replace('-', '.'))}</span>` +
        ['review', 'care', 'zone', 'near', 'wait', 'nocheck'].filter(v => cnt[v]).map(v =>
          `<button type="button" class="ts-v v-${v}${filter === v ? ' on' : ''}" data-filter="${v}" aria-pressed="${filter === v}">
            <i></i>${VLABEL[v]} <b>${cnt[v]}</b></button>`).join('') +
        (filter ? '<button type="button" class="ts-clear" data-filter="">전부 보기</button>' : '');
    }
    const pick = (rows) => filter ? rows.filter(r => vkey(r.code) === filter) : rows;
    const none = filter ? `'${VLABEL[filter]}' 종목이 없습니다.` : null;
    const rows = pick(all);
    const colHead = `<div class="t-grid t-colhead"><span></span><span>종목</span><span class="r">종가</span><span class="r">등락</span><span>20일</span>
      <span class="tc-meta"><span>추세</span><span>신호</span><span>매일 점검</span></span></div>`;
    el.innerHTML = rows.length ? colHead + groups(rows, order).map(sectorCard).join('')
      : `<div class="condition-placeholder">${none || '관심·대기 종목이 없습니다. 종목상세 헤더의 [관심 | 대기]로 정합니다.'}</div>`;
  }

  strip && strip.addEventListener('click', (e) => {
    const b = e.target.closest('[data-filter]');
    if (!b) return;
    filter = b.dataset.filter && b.dataset.filter !== filter ? b.dataset.filter : null;
    render();
  });
  el.addEventListener('click', (e) => {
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
  // 조건검색 결과가 갱신될 때마다 포착 표시 갱신 (conditions.js 가 보냄)
  window.addEventListener('trp-cond-results', (e) => {
    caught = new Map();
    for (const c of e.detail.cards || []) {
      if (c.error && !c.stale) continue;
      for (const s of c.stocks) {
        if (!caught.has(s.code)) caught.set(s.code, []);
        caught.get(s.code).push(c.name);
      }
    }
    render();
  });

  (async () => {
    const [t, c, sg] = await Promise.all([
      fetch('/api/tiers').then(r => r.ok ? r.json() : null).catch(() => null),
      fetch('/api/daily-checks/latest').then(r => r.ok ? r.json() : null).catch(() => null),
      fetch('/api/signals/tiers').then(r => r.ok ? r.json() : null).catch(() => null)]);
    sigs = (sg && sg.items) || {};
    data = t || { focus: [], wait: [] };
    if (c) { checks = c.items || {}; checkBase = c.base_date; prevBase = c.prev_base_date || null; }
    const h = document.getElementById('tier-check-date');
    if (h) h.textContent = checkBase ? `매일 점검 ${checkBase} 장 마감 기준 · 한 줄을 누르면 상세 · 위 판정을 누르면 그 종목만` : '';
    render();
  })();
}
