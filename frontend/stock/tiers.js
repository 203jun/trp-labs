// 종목분석: 관심 · 대기 종목 목록 (stock_tier, 두 사람 공용)
// - 종목 클릭 → 종목상세. 키움 조건검색 결과에 걸린 종목은 '포착 n' 배지 (대기 종목의 신호 확인용)
export function initTiers(onStockSelect) {
  const el = document.getElementById('tier-lists');
  let data = null;
  let caught = new Map();  // code → [조건식 이름, ...]
  const esc = (s) => String(s ?? '').replace(/[&<>"']/g, c =>
    ({ '&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;', "'": '&#39;' }[c]));

  function list(title, cls, rows, emptyMsg) {
    const items = rows.length ? rows.map(r => {
      const rate = r.change_rate == null ? '' :
        `<span class="${r.change_rate > 0 ? 'plus' : r.change_rate < 0 ? 'minus' : ''}">` +
        `${r.change_rate > 0 ? '+' : ''}${r.change_rate.toFixed(2)}%</span>`;
      const hit = caught.get(r.code);
      return `<li data-code="${esc(r.code)}">
        <span class="t-name">${esc(r.name)}</span>
        ${hit ? `<span class="t-hit" title="${esc(hit.join(', '))}">포착 ${hit.length}</span>` : ''}
        <span class="t-px">${r.close != null ? r.close.toLocaleString() : '-'}</span>
        <span class="t-rate">${rate}</span></li>`;
    }).join('') : `<li class="empty">${emptyMsg}</li>`;
    return `<div class="tier-col ${cls}"><div class="tier-col-head">${title}
      <span class="card-count">${rows.length}</span></div><ul>${items}</ul></div>`;
  }

  function render() {
    if (!data) return;
    // 포착된 종목을 위로 (그 안에서는 원래 순서 = 최근에 지정한 순)
    const sortHit = (rows) => [...rows].sort((a, b) => (caught.has(b.code) ? 1 : 0) - (caught.has(a.code) ? 1 : 0));
    el.innerHTML = list('★ 관심', 'focus', sortHit(data.focus), '관심 종목이 없습니다.') +
                   list('☆ 대기', 'wait', sortHit(data.wait), '대기 종목이 없습니다.');
  }

  el.addEventListener('click', (e) => {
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
    try {
      const r = await fetch('/api/tiers');
      data = r.ok ? await r.json() : { focus: [], wait: [] };
    } catch { data = { focus: [], wait: [] }; }
    render();
  })();
}
