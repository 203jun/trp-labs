// 장부 패널 (종목상세, 핵심사항 아래): 이 종목 장부(스터디로 만든 것)의 본문과 HTML 자료를 이 자리에서 본다.
// 본문 그리기는 장부 화면과 같은 ledger/render.js. 이전 판·카드 판 관리·연결 종목은 [장부 화면 →] 에서.
// 장부가 없으면 안내만 (만들기 = 핵심사항의 [스터디]).
import { renderLedger } from '../ledger/render.js?v=1';

export function initLedgerPanel() {
  const section = document.getElementById('ledger-section');
  const metaEl = document.getElementById('ledger-meta');
  const openA = document.getElementById('ledger-open');
  const tabs = document.getElementById('ledger-tabs');
  const bodyEl = document.getElementById('ledger-body');
  const htmlBox = document.getElementById('ledger-html');
  const frame = document.getElementById('ledger-frame');
  const htmlEmpty = document.getElementById('ledger-html-empty');
  const htmlBtn = document.getElementById('ledger-html-make');
  const expandBtn = document.getElementById('ledger-expand');
  let reqSeq = 0;
  let cur = null;            // {id, raw, html, …} — 이 종목 장부
  let code = null, name = null;

  const esc = (s) => String(s ?? '').replace(/[&<>"']/g, c =>
    ({ '&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;', "'": '&#39;' }[c]));
  const when = (iso) => !iso ? '' : new Date(iso).toLocaleString('sv-SE',
    { timeZone: 'Asia/Seoul', year: 'numeric', month: '2-digit', day: '2-digit', hour: '2-digit', minute: '2-digit' });

  function showTab(t) {
    tabs.querySelectorAll('button').forEach(b => b.classList.toggle('on', b.dataset.t === t));
    bodyEl.hidden = t !== 'body';
    expandBtn.hidden = t !== 'body' || !bodyEl.querySelector('.lg-qa-box');
    htmlBox.hidden = t !== 'html';
    if (t === 'html') {
      htmlEmpty.hidden = !!(cur && cur.html);
      frame.hidden = !(cur && cur.html);
      if (cur && cur.html && !frame.dataset.loaded) {   // 처음 열 때만 불러온다 (격리 sandbox)
        frame.src = `/api/ledgers/${cur.id}/html?t=${Date.now()}`;
        frame.dataset.loaded = '1';
      }
    }
  }
  tabs.addEventListener('click', (e) => {
    const b = e.target.closest('button[data-t]');
    if (b) showTab(b.dataset.t);
  });

  // 목차의 이슈 링크: 이 패널 안에서 그 이슈로 이동하고 문답을 펼친다
  bodyEl.addEventListener('click', (e) => {
    const a = e.target.closest('a[data-issue]');
    if (!a) return;
    e.preventDefault();
    const el = bodyEl.querySelector(`#issue-${CSS.escape(a.dataset.issue)}`);
    if (!el) return;
    const d = el.querySelector('.lg-qa-box');
    if (d) d.open = true;
    el.scrollIntoView({ behavior: 'smooth', block: 'start' });
  });
  expandBtn.addEventListener('click', () => {
    const all = [...bodyEl.querySelectorAll('.lg-qa-box')];
    const open = !all.every(d => d.open);
    all.forEach(d => { d.open = open; });
    expandBtn.textContent = open ? '문답 모두 접기' : '문답 모두 펼치기';
  });

  // [HTML 만들기]: 장부 화면과 같은 방식 — claude.ai 새 대화를 시작 문구로 연다 (MCP html_start → save_html)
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
    code = c; name = n || null; cur = null;
    section.style.display = '';
    metaEl.textContent = '';
    openA.hidden = true;
    tabs.hidden = true;
    htmlBox.hidden = true;
    expandBtn.hidden = true;
    frame.removeAttribute('src'); delete frame.dataset.loaded;
    bodyEl.hidden = false;
    bodyEl.innerHTML = '<div class="summary-loading">불러오는 중…</div>';
    try {
      const list = await (await fetch('/api/ledgers')).json();
      const lg = list.find(l => (l.codes || []).includes(c));
      if (seq !== reqSeq) return;
      if (!lg) {
        bodyEl.innerHTML = '<div class="summary-loading">아직 장부가 없습니다. 위 핵심사항의 [스터디]로 만듭니다.</div>';
        return;
      }
      const d = await (await fetch(`/api/ledgers/${lg.id}`)).json();
      if (seq !== reqSeq) return;
      cur = d;
    } catch {
      if (seq === reqSeq) bodyEl.innerHTML = '<div class="summary-loading">장부를 불러오지 못했습니다.</div>';
      return;
    }
    const r = renderLedger(cur.raw);
    metaEl.textContent = [r.issues ? `이슈 ${r.issues}` : '',
      cur.updated_at ? `저장 ${when(cur.updated_at)}${cur.updated_by ? ` (${cur.updated_by})` : ''}` : ''].filter(Boolean).join(' · ');
    openA.href = `/ledger?id=${cur.id}`;
    openA.hidden = false;
    tabs.hidden = false;
    tabs.querySelector('[data-t="html"] .lp-dot').textContent = cur.html ? '●' : '';
    bodyEl.innerHTML = `<div class="lp-ledger">${r.html}</div>`;
    expandBtn.textContent = '문답 모두 펼치기';
    showTab('body');
  }

  return { loadStock };
}
