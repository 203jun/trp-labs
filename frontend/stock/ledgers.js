// 관련 장부: 이 종목이 연결된 장부(종목 → 섹터 → 시황 순) 목록 + 장부 화면 바로가기.
// 카드가 있으면 카드의 한 줄과 가장 가까운 '다음 확인'을 같이 보여 준다.
// 연결은 장부 메뉴에서 한다(종목 장부는 대상의 6자리 코드로 자동 연결).
export function initLedgers() {
  const section = document.getElementById('ledger-section');
  const list = document.getElementById('ledger-list');
  const countEl = document.getElementById('ledger-count');
  let reqSeq = 0;

  const esc = (s) => String(s ?? '').replace(/[&<>"']/g, c =>
    ({ '&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;', "'": '&#39;' }[c]));

  async function loadStock(code) {
    const seq = ++reqSeq;
    section.style.display = '';
    countEl.textContent = '';
    list.innerHTML = '<div class="summary-loading">불러오는 중…</div>';
    let rows = [];
    try {
      const r = await fetch(`/api/stocks/${code}/ledgers`);
      rows = r.ok ? await r.json() : [];
    } catch { rows = []; }
    if (seq !== reqSeq) return;   // 그 사이 다른 종목을 골랐으면 버림
    countEl.textContent = rows.length ? `(${rows.length}개)` : '';
    if (!rows.length) {
      list.innerHTML = '<div class="summary-loading">연결된 장부가 없습니다. '
        + '<a class="led-go" href="/ledger">장부 메뉴로 →</a></div>';
      return;
    }
    // 카드가 있으면 한 줄 + 가장 가까운 다음 확인을 같이 (카드 탭으로 이동)
    list.innerHTML = rows.map(l => `
      <a class="led-row${l.card_oneline ? ' has-card' : ''}" href="/ledger?id=${l.id}${l.card_oneline ? '&tab=card' : ''}">
        <span class="led-line">
          <span class="led-kind k-${esc(l.kind)}">${esc(l.kind)}</span>
          <span class="led-title">${esc(l.target)}</span>
          <span class="led-meta">질문 ${l.items}${l.organized_at ? ` · ${esc(l.organized_at)}` : ''}</span>
          <span class="led-arrow">→</span>
        </span>
        ${l.card_oneline ? `<span class="led-card">
          <span class="led-one"><b>카드 ${esc(l.card_as_of || '')}</b> ${esc(l.card_oneline)}</span>
          ${l.card_next ? `<span class="led-next"><span class="led-date">${esc(l.card_next.date)}</span>${esc(l.card_next.what)}</span>` : ''}
        </span>` : ''}
      </a>`).join('');
  }

  return { loadStock };
}
