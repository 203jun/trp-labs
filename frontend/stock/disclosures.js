// 공시 (DART 오픈API, 서버 배치 수집 — 최신 20건, 제목 클릭 시 DART 원문)
export function initDisclosures() {
  const section = document.getElementById('disc-section');
  const list = document.getElementById('disc-list');
  const countEl = document.getElementById('disc-count');
  let reqSeq = 0;

  const esc = (s) => String(s ?? '').replace(/[&<>"']/g, c =>
    ({ '&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;', "'": '&#39;' }[c]));
  const ymd = (d) => d ? `${d.slice(0, 4)}-${d.slice(4, 6)}-${d.slice(6, 8)}` : '';

  function render(data) {
    const rows = data.disclosures || [];
    const through = data.collected_through;
    countEl.textContent = rows.length
      ? `(${rows.length}건${through ? ` · ${ymd(through)} 기준` : ''})` : '';
    if (!rows.length) {
      list.innerHTML = through
        ? '<div class="summary-loading">공시가 없습니다.</div>'
        : '<div class="summary-loading">데이터 수집 전입니다. (서버 배치 수집 후 표시됩니다)</div>';
      return;
    }
    list.innerHTML = rows.map(d => `
      <div class="news-item">
        <div class="news-head">
          <a class="news-title" href="${esc(d.link)}" target="_blank" rel="noopener">${esc(d.title)}</a>
          ${d.rm ? `<span class="news-related">${esc(d.rm)}</span>` : ''}
        </div>
        <div class="news-meta">${esc(d.submitter)} · ${esc(d.date)}</div>
      </div>`).join('');
  }

  return {
    async loadStock(code) {
      const seq = ++reqSeq;
      section.style.display = '';
      countEl.textContent = '';
      list.innerHTML = '<div class="summary-loading">공시를 불러오는 중…</div>';
      try {
        const res = await fetch(`/api/stocks/${code}/disclosures`);
        if (seq !== reqSeq) return;
        render(res.ok ? await res.json() : { disclosures: [] });
      } catch {
        if (seq === reqSeq)
          list.innerHTML = '<div class="summary-loading">공시를 불러오지 못했습니다.</div>';
      }
    },
  };
}
