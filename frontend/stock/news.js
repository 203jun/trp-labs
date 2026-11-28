// 종목 뉴스 (요구사항 11: 최근 6개월 내 최신 20건 — 제목/언론사/요약, 클릭 시 기사 이동)
export function initNews() {
  const section = document.getElementById('news-section');
  const list = document.getElementById('news-list');
  const countEl = document.getElementById('news-count');
  let reqSeq = 0;

  function fmtDt(dt) {
    // YYYYMMDDHHmm → MM/DD HH:mm
    if (!dt || dt.length < 12) return '';
    return `${dt.slice(4, 6)}/${dt.slice(6, 8)} ${dt.slice(8, 10)}:${dt.slice(10, 12)}`;
  }

  function render(news) {
    countEl.textContent = news.length ? `(${news.length}건)` : '';
    if (!news.length) {
      list.innerHTML = '<div class="summary-loading">최근 6개월간 뉴스가 없습니다.</div>';
      return;
    }
    list.innerHTML = news.map(n => `
      <div class="news-item">
        <div class="news-head">
          <a class="news-title" href="${n.link}" target="_blank" rel="noopener">${n.title}</a>
          ${n.related ? `<span class="news-related">+${n.related}</span>` : ''}
          <span class="news-date">${n.office || ''} · ${fmtDt(n.datetime)}</span>
        </div>
        ${n.summary ? `<div class="news-summary">${n.summary}</div>` : ''}
      </div>`).join('');
  }

  return {
    async loadStock(code) {
      const seq = ++reqSeq;
      section.style.display = '';
      countEl.textContent = '';
      list.innerHTML = '<div class="summary-loading">뉴스를 불러오는 중…</div>';
      try {
        const res = await fetch(`/api/stocks/${code}/news`);
        if (seq !== reqSeq) return;
        const data = res.ok ? await res.json() : { news: [] };
        render(data.news || []);
      } catch {
        if (seq === reqSeq)
          list.innerHTML = '<div class="summary-loading">뉴스를 불러오지 못했습니다.</div>';
      }
    },
  };
}
