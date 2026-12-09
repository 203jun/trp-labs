// 핵심사항 카드: 이 종목에 연결된 장부의 최신 카드(장부 메뉴 카드 탭에서 저장한 것)를 보여 준다.
// 카드가 없으면 안내 문구. 이전 판·변경 기록은 보여 주지 않는다(장부 화면에서 본다).
// (나중에 장부 → 핵심 1~2개 → 카드 구조로 바꿀 자리)
import { cardHtml } from '../common/card_view.js?v=1';

export function initCards() {
  const section = document.getElementById('card-section');
  const body = document.getElementById('card-body');
  const studyBtn = document.getElementById('study-btn');
  let reqSeq = 0;
  let cur = { code: null, name: null };
  const esc = (s) => String(s ?? '').replace(/[&<>"']/g, c =>
    ({ '&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;', "'": '&#39;' }[c]));

  // [스터디]: claude.ai 새 대화를 시작 문구가 채워진 채로 연다. Claude 가 TRP Labs 커넥터(MCP)의
  // study_start 로 프롬프트 '시작'(카드·장부 채움)을 받아 대화를 시작한다. 주소로 문구가 안 채워질 때를 대비해 클립보드에도 복사.
  studyBtn.addEventListener('click', async () => {
    if (!cur.code) return;
    const heroName = document.querySelector('#stock-hero h2')?.firstChild?.textContent?.trim();
    const name = cur.name || heroName || cur.code;
    // 짧은 시작 문구만 넣는다. 시작 프롬프트·카드·장부는 Claude 가 MCP study_start 로 받아 간다.
    const text = `TRP 스터디 시작: ${name}(${cur.code})`;
    window.open('https://claude.ai/new?q=' + encodeURIComponent(text), '_blank', 'noopener');
    try { await navigator.clipboard.writeText(text); } catch { /* 복사 실패해도 열기는 됨 */ }
    studyBtn.textContent = '열림 (문구 복사됨)';
    setTimeout(() => { studyBtn.textContent = '스터디'; }, 2500);
  });

  async function loadStock(code, name) {
    cur = { code, name: name || null };
    const seq = ++reqSeq;
    section.style.display = 'none';
    let rows = [];
    try {
      const r = await fetch(`/api/stocks/${code}/cards`);
      rows = r.ok ? await r.json() : [];
    } catch { rows = []; }
    if (seq !== reqSeq) return;
    section.style.display = '';
    if (!rows.length) {
      body.innerHTML = '<div class="summary-loading">아직 핵심사항이 없습니다. '
        + '오른쪽 위 <b>스터디</b> 버튼으로 claude.ai 에서 공부하고 정리하면 여기에 모입니다.</div>';
      return;
    }
    // 카드가 여럿(종목 + 섹터 장부)이면 장부 이름을 위에 붙여 구분
    body.innerHTML = rows.map(c => (rows.length > 1 ? `<div class="card-panel-head">
        <span class="led-kind k-${esc(c.kind)}">${esc(c.kind)}</span>
        <a href="/ledger?id=${c.ledger_id}&tab=card">${esc(c.target)}</a></div>` : '')
      + cardHtml(c, { skip: ['변경 기록'] })).join('');
  }

  return { loadStock };
}
