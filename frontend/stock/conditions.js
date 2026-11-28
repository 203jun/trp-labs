// 키움 조건검색식 카드 (사양 3-2)
// 관리자 버튼 → 전체 조건식 목록 + 체크박스 → 체크된 조건식 결과를 카드로 표시.
// 카드의 종목 클릭 → 해당 종목 차트/표 로드.

export function initConditions(onStockSelect) {
  const adminBtn = document.getElementById('admin-btn');
  const adminPanel = document.getElementById('admin-panel');
  const cardGrid = document.getElementById('condition-cards');
  let listLoaded = false;

  async function loadCards() {
    cardGrid.innerHTML = '<div class="condition-placeholder">조건검색 결과 조회 중…</div>';
    let data;
    try {
      const res = await fetch('/api/conditions/results');
      data = await res.json();
    } catch {
      cardGrid.innerHTML = '<div class="condition-placeholder">조건검색 결과를 불러오지 못했습니다.</div>';
      return;
    }
    if (!data.cards || !data.cards.length) {
      cardGrid.innerHTML = '<div class="condition-placeholder">' +
        '표시할 조건식이 없습니다. [조건식 선택]에서 카드로 볼 조건식을 체크하세요.</div>';
      return;
    }
    const cardsHtml = data.cards.map(card => `
      <div class="condition-card">
        <div class="card-title">${card.name}
          <span class="card-count">${card.stocks.length}</span></div>
        <ul class="stock-list">
          ${card.stocks.length
            ? card.stocks.map(s =>
                `<li data-code="${s.code}">${s.name || s.code}</li>`).join('')
            : '<li class="empty">해당 종목 없음</li>'}
        </ul>
      </div>`).join('');

    cardGrid.innerHTML = cardsHtml + dupCardHtml(data.cards);
    cardGrid.querySelectorAll('li[data-code]').forEach(li => {
      li.addEventListener('click', () => onStockSelect(li.dataset.code));
    });
  }

  // 여러 조건식에 중복 검출된 종목 → "중복포착종목" 카드 (중복 횟수 내림차순)
  function dupCardHtml(cards) {
    const freq = new Map();  // code → {count, name}
    for (const card of cards) {
      for (const s of card.stocks) {
        const e = freq.get(s.code) || {count: 0, name: s.name || s.code};
        e.count += 1;
        if (s.name) e.name = s.name;
        freq.set(s.code, e);
      }
    }
    const dups = [...freq.entries()]
      .filter(([, v]) => v.count >= 2)
      .sort((a, b) => b[1].count - a[1].count || a[1].name.localeCompare(b[1].name));
    return `
      <div class="condition-card dup-card">
        <div class="card-title">중복포착종목
          <span class="card-count">${dups.length}</span></div>
        <ul class="stock-list">
          ${dups.length
            ? dups.map(([code, v]) =>
                `<li data-code="${code}"><span class="dup-n">${v.count}</span> ${v.name}</li>`).join('')
            : '<li class="empty">중복 종목 없음</li>'}
        </ul>
      </div>`;
  }

  async function loadAdminList() {
    adminPanel.innerHTML = '불러오는 중…';
    const conditions = await (await fetch('/api/conditions')).json();
    adminPanel.innerHTML = conditions.map(c => `
      <label class="cond-check">
        <input type="checkbox" data-cond="${c.cond_id}" ${c.enabled ? 'checked' : ''}>
        ${c.name}
      </label>`).join('');
    adminPanel.querySelectorAll('input[data-cond]').forEach(cb => {
      cb.addEventListener('change', async () => {
        await fetch('/api/conditions/enable', {
          method: 'POST', headers: {'Content-Type': 'application/json'},
          body: JSON.stringify({cond_id: cb.dataset.cond, enabled: cb.checked}),
        });
        loadCards();  // 카드 갱신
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
