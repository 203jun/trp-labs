// 카드: 이 종목에 연결된 장부의 최신 카드(장부 메뉴 카드 탭에서 저장한 것)를 보여 준다.
// 카드가 없으면 패널을 숨긴다. 이전 판·변경 기록은 보여 주지 않는다(장부 화면에서 본다).
import { cardHtml } from '../common/card_view.js?v=1';

export function initCards() {
  const section = document.getElementById('card-section');
  const body = document.getElementById('card-body');
  let reqSeq = 0;
  const esc = (s) => String(s ?? '').replace(/[&<>"']/g, c =>
    ({ '&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;', "'": '&#39;' }[c]));

  async function loadStock(code) {
    const seq = ++reqSeq;
    section.style.display = 'none';
    let rows = [];
    try {
      const r = await fetch(`/api/stocks/${code}/cards`);
      rows = r.ok ? await r.json() : [];
    } catch { rows = []; }
    if (seq !== reqSeq || !rows.length) return;
    // 카드가 여럿(종목 + 섹터 장부)이면 장부 이름을 위에 붙여 구분
    body.innerHTML = rows.map(c => (rows.length > 1 ? `<div class="card-panel-head">
        <span class="led-kind k-${esc(c.kind)}">${esc(c.kind)}</span>
        <a href="/ledger?id=${c.ledger_id}&tab=card">${esc(c.target)}</a></div>` : '')
      + cardHtml(c, { skip: ['변경 기록'] })).join('');
    section.style.display = '';
  }

  return { loadStock };
}
