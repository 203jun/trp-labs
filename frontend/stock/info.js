// 종목 기본정보 (요구사항 8: 시가총액/PER/총주식수/유통주식수, 서버 배치로 매일 갱신)
export function initInfo() {
  const section = document.getElementById('info-section');
  const grid = document.getElementById('info-grid');
  const dateEl = document.getElementById('info-date');
  let reqSeq = 0;

  // 시가총액(억원) → "1,809조 4,232억" 형태
  function fmtMarketCap(eok) {
    if (eok == null) return '-';
    const jo = Math.floor(eok / 10000), rest = eok % 10000;
    if (jo > 0) return `${jo.toLocaleString()}조 ${rest.toLocaleString()}억원`;
    return `${eok.toLocaleString()}억원`;
  }

  // 주식수(천주) → "5,846,279천주 (58.5억주)" 형태
  function fmtShares(thousand) {
    if (thousand == null) return '-';
    const eokJu = thousand / 100000;  // 천주 → 억주
    return `${(thousand * 1000).toLocaleString()}주` +
           (eokJu >= 1 ? ` (${eokJu.toFixed(1)}억주)` : '');
  }

  function item(label, value) {
    return `<div class="info-item"><div class="info-label">${label}</div>` +
           `<div class="info-value">${value}</div></div>`;
  }

  return {
    async loadStock(code) {
      const seq = ++reqSeq;
      section.style.display = '';
      grid.innerHTML = '<div class="summary-loading">불러오는 중…</div>';
      dateEl.textContent = '';
      try {
        const res = await fetch(`/api/stocks/${code}/info`);
        if (seq !== reqSeq) return;
        if (!res.ok) {
          grid.innerHTML = '<div class="summary-loading">데이터 수집 전입니다. (서버 배치 수집 후 표시됩니다)</div>';
          return;
        }
        const d = await res.json();
        dateEl.textContent = d.date
          ? `기준일 ${d.date.slice(0,4)}-${d.date.slice(4,6)}-${d.date.slice(6,8)}` : '';
        const floatTxt = d.float_shares == null ? '-'
          : fmtShares(d.float_shares) +
            (d.float_rate != null ? ` · 유통비율 ${d.float_rate}%` : '');
        grid.innerHTML =
          item('시가총액', fmtMarketCap(d.market_cap)) +
          item('PER', d.per != null ? d.per.toLocaleString() + '배' : '-') +
          item('총주식수', fmtShares(d.listed_shares)) +
          item('유통주식수', floatTxt);
      } catch {
        if (seq === reqSeq)
          grid.innerHTML = '<div class="summary-loading">기본정보를 불러오지 못했습니다.</div>';
      }
    },
  };
}
