// 키움 조건검색식 카드 (사양 3-2) — 종목찾기(sector.html) '키움 조건식' 탭 (2026-12-19, 예전엔 종목분석)
// [조건식 선택] → 전체 조건식 목록 + 체크박스 → 체크된 조건식 결과를 카드로 표시.
// 포착된 조건식만 카드, 빈 조건식은 한 줄 요약, 중복포착 카드는 맨 앞. 종목 클릭 → 종목상세.

export function initConditions(onStockSelect) {
  const adminBtn = document.getElementById('admin-btn');
  const adminPanel = document.getElementById('admin-panel');
  const cardGrid = document.getElementById('condition-cards');
  let listLoaded = false;

  const timeEl = document.getElementById('cond-time');
  const refreshBtn = document.getElementById('cond-refresh');
  const SHOW = 10;  // 카드당 처음 보여줄 종목 수 (나머지는 '+N 더보기')
  const esc = (t) => String(t ?? '').replace(/[&<>"']/g, c =>
    ({ '&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;', "'": '&#39;' }[c]));

  function stockItems(items) {  // items: [{code, html}]
    const li = (it, hidden) =>
      `<li data-code="${esc(it.code)}"${hidden ? ' class="more-item" hidden' : ''}>${it.html}</li>`;
    const head = items.slice(0, SHOW).map(it => li(it, false)).join('');
    const rest = items.slice(SHOW);
    return head + rest.map(it => li(it, true)).join('') +
      (rest.length ? `<li class="more-btn"><button type="button">+${rest.length} 더보기</button></li>` : '');
  }

  function card(name, count, items, cls = '', note = '') {
    return `<div class="condition-card ${cls}">
      <div class="card-title"><span class="card-name" title="${esc(name)}">${esc(name)}</span>
        <span class="card-count">${count}</span></div>${note}
      <ul class="stock-list">${stockItems(items)}</ul></div>`;
  }

  // 조회 실패 카드: 이전 결과가 있으면 그대로 보여주고 '갱신 실패' 표시, 없으면 '조회 실패'
  function errorCard(c, named) {
    const retry = `<button type="button" class="cond-retry" data-retry="${esc(c.cond_id)}">다시 시도</button>`;
    if (c.stale && c.stocks.length)
      return card(c.name, c.stocks.length, c.stocks.map(named), 'cond-err',
        `<div class="cond-err-note">최근 갱신 실패 — 이전 결과 · ${retry}</div>`);
    return `<div class="condition-card cond-err">
      <div class="card-title"><span class="card-name" title="${esc(c.name)}">${esc(c.name)}</span>
        <span class="card-count">!</span></div>
      <div class="cond-err-note" title="${esc(c.error)}">조회 실패 (키움 연결) · ${retry}</div></div>`;
  }

  // params: '' = 캐시 사용(30초), '?refresh=1' = 전부 새로, '?refresh_id=X' = 그 조건식만 새로
  async function loadCards(params = '') {
    refreshBtn.disabled = true;
    if (!cardGrid.querySelector('.condition-card'))
      cardGrid.innerHTML = '<div class="condition-placeholder">조건검색 결과 조회 중…</div>';
    let data;
    try {
      const res = await fetch(`/api/conditions/results${params}`);
      data = await res.json();
    } catch {
      cardGrid.innerHTML = '<div class="condition-placeholder">조건검색 결과를 불러오지 못했습니다.</div>';
      return;
    } finally {
      refreshBtn.disabled = false;
    }
    // 조회 시각 = 화면에 보이는 결과 중 가장 오래된 조회 시각 (캐시 포함)
    const ts = data.cards.map(c => c.fetched_at).filter(Boolean);
    timeEl.textContent = ts.length ? `조회 ${new Date(Math.min(...ts) * 1000)
      .toLocaleTimeString('ko-KR', { hour: '2-digit', minute: '2-digit', hour12: false })}` : '';
    if (!data.cards || !data.cards.length) {
      cardGrid.innerHTML = '<div class="condition-placeholder">' +
        '표시할 조건식이 없습니다. [조건식 선택]에서 카드로 볼 조건식을 체크하세요.</div>';
      return;
    }
    // 관심·대기 목록이 '포착' 표시를 하도록 결과를 알림 (tiers.js)
    window.dispatchEvent(new CustomEvent('trp-cond-results', { detail: { cards: data.cards } }));
    // 포착된 조건식만 카드로, 빈 조건식은 맨 아래 한 줄로. 중복포착 카드는 맨 앞.
    const err = data.cards.filter(c => c.error);
    const ok = data.cards.filter(c => !c.error);
    const hit = ok.filter(c => c.stocks.length);
    const empty = ok.filter(c => !c.stocks.length);   // 실패는 '포착 없음'에 넣지 않는다
    const named = (s) => ({ code: s.code, html: `<span data-tc="${esc(s.code)}">${esc(s.name || s.code)}</span>` });
    cardGrid.innerHTML = dupCardHtml([...hit, ...err.filter(c => c.stale)]) +
      hit.map(c => card(c.name, c.stocks.length, c.stocks.map(named))).join('') +
      err.map(c => errorCard(c, named)).join('') +
      (!hit.length && !err.length ? '<div class="condition-placeholder">지금 포착된 종목이 없습니다.</div>' : '') +
      (empty.length ? `<div class="cond-empty-row"><b>포착 없음</b> ${empty.map(c => esc(c.name)).join(' · ')}</div>` : '');
  }

  // 카드 안 클릭: 종목 → 상세, '+N 더보기' → 펼치기/접기
  cardGrid.addEventListener('click', (e) => {
    const retry = e.target.closest('.cond-retry');
    if (retry) { loadCards(`?refresh_id=${encodeURIComponent(retry.dataset.retry)}`); return; }
    const more = e.target.closest('.more-btn button');
    if (more) {
      const ul = more.closest('ul');
      const items = ul.querySelectorAll('.more-item');
      const open = items[0] && items[0].hidden;
      items.forEach(li => { li.hidden = !open; });
      more.textContent = open ? '접기' : `+${items.length} 더보기`;
      return;
    }
    const li = e.target.closest('li[data-code]');
    if (li) onStockSelect(li.dataset.code);
  });
  refreshBtn.addEventListener('click', () => loadCards('?refresh=1'));

  // 여러 조건식에 중복 검출된 종목 → "중복포착종목" 카드 (중복 횟수 내림차순). 없으면 생략
  function dupCardHtml(cards) {
    const freq = new Map();  // code → {count, name}
    for (const c of cards) {
      for (const s of c.stocks) {
        const e = freq.get(s.code) || { count: 0, name: s.name || s.code };
        e.count += 1;
        if (s.name) e.name = s.name;
        freq.set(s.code, e);
      }
    }
    const dups = [...freq.entries()]
      .filter(([, v]) => v.count >= 2)
      .sort((a, b) => b[1].count - a[1].count || a[1].name.localeCompare(b[1].name));
    if (!dups.length) return '';
    return card('중복포착종목', dups.length,
      dups.map(([code, v]) => ({ code, html: `<span class="dup-n">${v.count}</span> <span data-tc="${esc(code)}">${esc(v.name)}</span>` })),
      'dup-card');
  }

  async function loadAdminList() {
    adminPanel.innerHTML = '불러오는 중…';
    const conditions = await (await fetch('/api/conditions')).json();
    // locked = '터틀'(포착 기록 대상): 항상 켜짐, 끌 수 없음
    adminPanel.innerHTML = conditions.map(c => `
      <label class="cond-check${c.locked ? ' cond-locked' : ''}"${c.locked ? ' title="포착 기록 대상이라 고정 (끌 수 없음)"' : ''}>
        <input type="checkbox" data-cond="${c.cond_id}" ${c.enabled ? 'checked' : ''} ${c.locked ? 'disabled' : ''}>
        ${esc(c.name)}${c.locked ? ' <span class="cond-lock">고정</span>' : ''}
      </label>`).join('');
    adminPanel.querySelectorAll('input[data-cond]').forEach(cb => {
      cb.addEventListener('change', async () => {
        await fetch('/api/conditions/enable', {
          method: 'POST', headers: {'Content-Type': 'application/json'},
          body: JSON.stringify({cond_id: cb.dataset.cond, enabled: cb.checked}),
        });
        loadCards(cb.checked ? `?refresh_id=${encodeURIComponent(cb.dataset.cond)}` : '');  // 켠 조건식만 새로 조회
      });
    });
    listLoaded = true;
  }

  adminBtn.addEventListener('click', async () => {
    const visible = adminPanel.style.display === 'flex';
    adminPanel.style.display = visible ? 'none' : 'flex';
    if (!visible && !listLoaded) await loadAdminList();
  });

  loadCards();  // 시작 시 이미 켜둔 조건식 카드 표시
}
