// 관련 장부: 이 종목이 연결된 장부(종목 → 섹터 → 시황 순) 목록 + 장부 화면 바로가기.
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
    // HTML 자료가 있으면 제목 옆 배지 → 장부 화면의 HTML 자료 탭으로 이동(같은 창)
    list.innerHTML = rows.map(l => `
      <div class="led-row">
        <a class="led-main" href="/ledger?id=${l.id}">
          <span class="led-kind k-${esc(l.kind)}">${esc(l.kind)}</span>
          <span class="led-title">${esc(l.target)}</span>
        </a>
        ${l.has_html ? `<a class="led-html" href="/ledger?id=${l.id}&tab=html" title="HTML 자료 보기">📄 HTML</a>` : ''}
        <a class="led-main led-end" href="/ledger?id=${l.id}">
          <span class="led-meta">질문 ${l.items}${l.organized_at ? ` · ${esc(l.organized_at)}` : ''}</span>
          <span class="led-arrow">→</span>
        </a>
      </div>`).join('');
  }

  return { loadStock };
}
