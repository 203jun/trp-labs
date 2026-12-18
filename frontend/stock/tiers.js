// 종목분석: 관심 · 대기 종목 목록 (stock_tier, 두 사람 공용)
// - 관심 종목에 카드·계획이 없으면 이름 옆 '카드 없음'·'계획 없음'·'장부 없음' 칩 (가격 판정이 안 나오는 종목, /api/tiers card)
// - 종목 클릭 → 종목상세. 키움 조건검색 결과에 걸린 종목은 '포착 n' 배지 (대기 종목의 신호 확인용)
// - 종목 이름 아래 = 추세 줄·신호 줄(추세·사건, 설정 '신호' 탭 기준·설명 — 마우스를 올리면 설명)
// - 매일 점검(새벽 예약 작업, backend/web/daily.py)이 있으면 종목 아래에 판정 + 한 줄. 그 줄을 누르면 상세가 펼쳐짐.
//   판정이 무거운 종목(재점검 → 이탈 → 도달 → 근접 → 관망)이 위로.
//   판정 줄 = 판정 + 계획 자리(서버: 관심까지 -2.1% · 다음: 실적 D-12) + 칩(저항 돌파·소식 호재/악재), 그 아래 AI 한 줄.
import { verdictChip, dailyBody, posLine, alertChips } from '../common/daily_view.js?v=5';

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

  // 칩 두 줄: 추세 줄 / 신호 줄(대표 사건 하나 = 서버가 순위 순으로 줌, 나머지는 '+N' — 마우스를 올리면 전부)
  const chip = (c) => `<span class="t-sig ${esc(c.tone || 'mid')}" title="${esc(c.note)}&#10;${esc(c.basis)}">${esc(c.chip)}${c.when ? `<small>${esc(c.when)}</small>` : ''}</span>`;
  // 없으면 '-' (줄은 늘 둘 다). PC 는 한 줄에 나란히, 좁은 화면은 두 줄 (stock.css .t-lines)
  const sigLine = (label, html) => `<div class="t-line"><span class="t-rl">${label}</span><span class="t-sigs">${html || '<span class="t-none">-</span>'}</span></div>`;
  function sigLines(chips) {
    const trend = chips.filter(c => c.key.startsWith('stage'));
    const ev = chips.filter(c => !c.key.startsWith('stage'));
    const rest = ev.slice(1);
    const evHtml = ev.slice(0, 1).map(chip).join('') + (rest.length
      ? `<span class="t-sig mid t-sig-more" title="${esc(rest.map(c => c.chip + (c.when ? ' ' + c.when : '') + ' — ' + c.basis.split('\n')[0]).join('\n'))}">+${rest.length}</span>` : '');
    return `<div class="t-lines">${sigLine('추세', trend.map(chip).join(''))}${sigLine('신호', evHtml)}</div>`;
  }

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

  function list(title, cls, rows, emptyMsg, total) {
    const items = rows.length ? rows.map(r => {
      const rate = r.change_rate == null ? '' :
        `<span class="${r.change_rate > 0 ? 'plus' : r.change_rate < 0 ? 'minus' : ''}">` +
        `${r.change_rate > 0 ? '+' : ''}${r.change_rate.toFixed(2)}%</span>`;
      const fmt = (v) => v == null ? '-' : `${v > 0 ? '+' : ''}${v.toFixed(1)}%`;
      const spark = sparkSvg(r.spark, `20일 ${fmt(r.chg20)} · 10일 ${fmt(r.chg10)}`);
      const hit = caught.get(r.code);
      // 오늘(최신 기준일) 점검 = 그대로, 어제(전 거래일) = 흐리게 '어제', 그 전 = 목록에서 숨김 (종목상세엔 남음)
      const ck0 = checks[r.code];
      const old = ck0 && checkBase && ck0.base_date !== checkBase;
      const ck = ck0 && (!old || (prevBase && ck0.base_date === prevBase)) ? ck0 : null;
      const line = ck ? `<div class="t-check${old ? ' old' : ''}${open.has(r.code) ? ' open' : ''}" data-check="${esc(r.code)}">
          ${old ? '<span class="t-yday" title="' + esc(ck.base_date) + ' 장 마감 기준 (전 거래일)">어제</span>' : ''}
          ${verdictChip(ck.verdict, ck.verdict_label)}${(() => { const pl = posLine(ck.data || {}, { alerts: false }); return pl
            ? `<span class="t-pos">${pl}</span></div><div class="t-sum2${old ? ' old' : ''}" data-check="${esc(r.code)}">${alertChips(ck.data || {}).join('')}<span>${esc(ck.summary)}</span>`
            : `<span class="t-sum">${esc(ck.summary)}</span>`; })()}</div>
        ${open.has(r.code) ? `<div class="t-detail">${dailyBody(ck, { summary: true })}
          <div class="t-more">${esc(ck.base_date)} 장 마감 기준 · <a href="/stock?code=${esc(r.code)}">종목상세에서 지난 점검 보기 →</a></div></div>` : ''}` : '';
      const band = ck && !old ? ` class="vb v-${esc(ck.verdict)}"` : '';
      return `<li data-code="${esc(r.code)}"${band}><div class="t-row">
        <span class="t-name">${esc(r.name)}</span>
        ${r.card ? `<span class="t-nocard k-${esc(r.card.key)}" title="${esc(r.card.tip)}">${esc(r.card.label)}</span>` : ''}
        ${hit ? `<span class="t-hit" title="${esc(hit.join(', '))}">포착 ${hit.length}</span>` : ''}
        <span class="t-px">${r.close != null ? r.close.toLocaleString() : '-'}</span>
        <span class="t-rate">${rate}</span>${spark}</div>${sigLines((sigs[r.code] || {}).chips || [])}${line}</li>`;
    }).join('') : `<li class="empty">${emptyMsg}</li>`;
    return `<div class="tier-col ${cls}"><div class="tier-col-head"><span>${title} <b class="t-cnt">${total}</b><small>종목</small></span>
      ${filter ? `<span class="t-cnt-f">${esc(VLABEL[filter])} ${rows.length}</span>` : ''}</div><ul>${items}</ul></div>`;
  }

  function render() {
    if (!data) return;
    // 포착된 종목을 위로 (그 안에서는 원래 순서 = 최근에 지정한 순)
    // 판정 무거운 순 → 포착 → 원래 순서(최근에 지정한 순). 최신 기준일이 아닌 점검은 순위에 안 씀
    const rank = (c) => { const k = checks[c]; return k && k.base_date === checkBase ? (RANK[k.verdict] ?? 9) : 9; };
    const sortHit = (rows) => [...rows].sort((a, b) => (rank(a.code) - rank(b.code))
      || ((caught.has(b.code) ? 1 : 0) - (caught.has(a.code) ? 1 : 0)));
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
    el.innerHTML = list('★ 관심', 'focus', sortHit(pick(data.focus)), none || '관심 종목이 없습니다.', data.focus.length) +
                   list('☆ 대기', 'wait', sortHit(pick(data.wait)), none || '대기 종목이 없습니다.', data.wait.length);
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
