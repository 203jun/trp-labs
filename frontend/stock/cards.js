// 핵심사항: 이 종목에 연결된 장부의 최신 카드(claude.ai → MCP save_card)를 보여 준다.
// 카드가 없으면 안내 문구. 이전 판·근거 대응은 보여 주지 않는다(장부 화면 [카드] 탭에서 본다).
// [카드 만들기] = claude.ai 새 대화 'TRP 카드 만들기: 종목(코드)' (장부가 있어야 함 — 없으면 MCP 가 알려 줌)
import { cardHtml } from '../common/card_view.js?v=5';

export function initCards() {
  const section = document.getElementById('card-section');
  const body = document.getElementById('card-body');
  const studyBtn = document.getElementById('study-btn');
  const cardBtn = document.getElementById('card-make-btn');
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

  // [카드 만들기]: 같은 방식으로 claude.ai 를 열고 MCP card_start 가 장부·기업정보·리포트·가격 위치를 받아 간다
  cardBtn.addEventListener('click', async () => {
    if (!cur.code) return;
    const heroName = document.querySelector('#stock-hero h2')?.firstChild?.textContent?.trim();
    const text = `TRP 카드 만들기: ${cur.name || heroName || cur.code}(${cur.code})`;
    window.open('https://claude.ai/new?q=' + encodeURIComponent(text), '_blank', 'noopener');
    try { await navigator.clipboard.writeText(text); } catch { /* 열기는 됨 */ }
    cardBtn.textContent = '열림 (문구 복사됨)';
    setTimeout(() => { cardBtn.textContent = '카드 만들기'; }, 2500);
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
        + '아래 장부의 <b>스터디</b>로 장부를 만든 뒤 오른쪽 위 <b>카드 만들기</b>로 이 종목의 결론(카드)을 정리하면 여기에 보입니다.</div>';
      return;
    }
    // 카드가 여럿(종목 + 섹터 장부)이면 장부 이름을 위에 붙여 구분
    body.innerHTML = rows.map(c => (rows.length > 1 ? `<div class="card-panel-head">
        <span class="led-kind k-${esc(c.kind)}">${esc(c.kind)}</span>
        <a href="/ledger?id=${c.ledger_id}&tab=card">${esc(c.target)}</a></div>` : '')
      + cardHtml(c, { compact: true })
      + `<div class="card-more"><a href="/ledger?id=${c.ledger_id}&tab=card">이전 판 보기 →</a></div>`).join('');
  }

  return { loadStock };
}
