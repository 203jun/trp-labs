// 장부 패널 (종목상세, 핵심사항 아래): 이 종목 장부(스터디로 만든 것)를 간단히 본다.
// 기본은 현황 + 이슈 목차만 보이고 이슈 내용·그 밖의 절은 접어 둔다. 목차의 이슈를 누르면 그 이슈 내용이 열리고,
// [이슈 내용 모두 보기]로 전부 펼친다. 본문 그리기는 장부 화면과 같은 ledger/render.js.
// [HTML 자료] = 새 창 (서버가 CSP sandbox 헤더로 격리해 보냄), 없으면 [HTML 만들기] (claude.ai → MCP html_start).
// 이전 판·카드 판 관리·연결 종목은 [장부 화면 →]. 장부가 없으면 안내만. [스터디](이 패널 제목 옆, 동작은 stock/cards.js)로 만들고 이어 쓴다.
import { renderLedger } from '../ledger/render.js?v=1';

export function initLedgerPanel() {
  const section = document.getElementById('ledger-section');
  const metaEl = document.getElementById('ledger-meta');
  const openA = document.getElementById('ledger-open');
  const htmlA = document.getElementById('ledger-html-open');
  const htmlBtn = document.getElementById('ledger-html-make');
  const bodyEl = document.getElementById('ledger-body');
  const expandBtn = document.getElementById('ledger-expand');
  let reqSeq = 0;
  let code = null, name = null;

  const when = (iso) => !iso ? '' : new Date(iso).toLocaleString('sv-SE',
    { timeZone: 'Asia/Seoul', year: 'numeric', month: '2-digit', day: '2-digit', hour: '2-digit', minute: '2-digit' });

  const box = () => bodyEl.querySelector('.lp-ledger');
  function setAll(open) {
    const b = box();
    if (!b) return;
    b.classList.toggle('lp-all', open);
    b.querySelectorAll('.lg-issue').forEach(el => el.classList.toggle('lp-show', open));
    b.querySelectorAll('.lg-toc a[data-issue]').forEach(a => a.classList.toggle('on', open));
    expandBtn.textContent = open ? '이슈 내용 접기' : '이슈 내용 모두 보기';
  }

  // 목차의 이슈: 누르면 그 이슈 내용을 열고(다시 누르면 닫음) 그 자리로 이동
  bodyEl.addEventListener('click', (e) => {
    const a = e.target.closest('a[data-issue]');
    if (!a) return;
    e.preventDefault();
    const el = bodyEl.querySelector(`#issue-${CSS.escape(a.dataset.issue)}`);
    if (!el) return;
    const show = !el.classList.contains('lp-show');
    el.classList.toggle('lp-show', show);
    a.classList.toggle('on', show);
    if (show) {
      const d = el.querySelector('.lg-qa-box');
      if (d) d.open = true;
      el.scrollIntoView({ behavior: 'smooth', block: 'start' });
    }
  });
  expandBtn.addEventListener('click', () => setAll(!box()?.classList.contains('lp-all')));

  // [HTML 만들기]: 장부 화면과 같은 방식 — claude.ai 새 대화를 시작 문구로 연다
  htmlBtn.addEventListener('click', async () => {
    if (!code) return;
    const text = `TRP HTML 만들기: ${name || code}(${code})`;
    window.open('https://claude.ai/new?q=' + encodeURIComponent(text), '_blank', 'noopener');
    try { await navigator.clipboard.writeText(text); } catch { /* 열기는 됨 */ }
    const old = htmlBtn.textContent;
    htmlBtn.textContent = '열림 (문구 복사됨)';
    setTimeout(() => { htmlBtn.textContent = old; }, 2500);
  });

  async function loadStock(c, n) {
    const seq = ++reqSeq;
    code = c; name = n || null;
    section.style.display = '';
    metaEl.textContent = '';
    openA.hidden = htmlA.hidden = htmlBtn.hidden = expandBtn.hidden = true;
    bodyEl.innerHTML = '<div class="summary-loading">불러오는 중…</div>';
    let cur;
    try {
      const list = await (await fetch('/api/ledgers')).json();
      const lg = list.find(l => (l.codes || []).includes(c));
      if (seq !== reqSeq) return;
      if (!lg) {
        bodyEl.innerHTML = '<div class="summary-loading">아직 장부가 없습니다. 오른쪽 위 [스터디]로 만듭니다.</div>';
        return;
      }
      cur = await (await fetch(`/api/ledgers/${lg.id}`)).json();
      if (seq !== reqSeq) return;
    } catch {
      if (seq === reqSeq) bodyEl.innerHTML = '<div class="summary-loading">장부를 불러오지 못했습니다.</div>';
      return;
    }
    const r = renderLedger(cur.raw);
    metaEl.textContent = [r.issues ? `이슈 ${r.issues}` : '',
      cur.updated_at ? `저장 ${when(cur.updated_at)}${cur.updated_by ? ` (${cur.updated_by})` : ''}` : ''].filter(Boolean).join(' · ');
    openA.href = `/ledger?id=${cur.id}`;
    openA.hidden = false;
    if (cur.html) { htmlA.href = `/api/ledgers/${cur.id}/html`; htmlA.hidden = false; }
    else htmlBtn.hidden = false;
    // 이슈 형식을 못 알아본 장부(일반 글)는 접지 않고 그대로 보여 준다
    bodyEl.innerHTML = `<div class="lp-ledger${r.issues ? ' lp-fold' : ''}">${r.html}</div>`;
    expandBtn.hidden = !r.issues;
    setAll(false);
  }

  return { loadStock };
}
