// 증권사 리포트 (요구사항 10: 최근 1년 — 증권사/제목/목표가/발행당시 주가/요약)
export function initReports() {
  const section = document.getElementById('report-section');
  const wrap = document.getElementById('report-table-wrap');
  const countEl = document.getElementById('report-count');
  let reqSeq = 0;

  const won = (v) => v == null ? '-' : v.toLocaleString('ko-KR');

  function render(reports) {
    countEl.textContent = reports.length ? `(${reports.length}건)` : '';
    if (!reports.length) {
      wrap.innerHTML = '<div class="summary-loading">최근 1년간 발행된 리포트가 없습니다.</div>';
      return;
    }
    let html = '<table class="report-table"><thead><tr>' +
      '<th>발행일</th><th>증권사</th><th>제목</th><th>의견</th>' +
      '<th>목표가</th><th>발행당시 주가</th><th>괴리</th><th>요약</th>' +
      '</tr></thead><tbody>';
    for (const r of reports) {
      // 목표가 대비 발행당시 주가 괴리율 (상승여력)
      let gap = '';
      if (r.target_price && r.price_at) {
        const g = ((r.target_price - r.price_at) / r.price_at * 100).toFixed(1);
        gap = `<span class="${g > 0 ? 'plus' : 'minus'}">${g > 0 ? '+' : ''}${g}%</span>`;
      }
      const pdf = r.pdf
        ? ` <a class="report-pdf" href="${r.pdf}" target="_blank" rel="noopener" title="PDF 원문">📄</a>`
        : '';
      html += `<tr>
        <td class="text-center">${r.date || '-'}</td>
        <td class="text-center">${r.broker || '-'}</td>
        <td class="report-title"><a href="${r.link}" target="_blank" rel="noopener">${r.title || '-'}</a>${pdf}</td>
        <td class="text-center">${r.opinion || '-'}</td>
        <td>${won(r.target_price)}</td>
        <td>${won(r.price_at)}</td>
        <td>${gap}</td>
        <td class="report-summary">${r.summary || ''}</td>
      </tr>`;
    }
    wrap.innerHTML = html + '</tbody></table>';
  }

  return {
    async loadStock(code) {
      const seq = ++reqSeq;
      section.style.display = '';
      countEl.textContent = '';
      wrap.innerHTML = '<div class="summary-loading">리포트를 검색하는 중… ' +
        '(처음 조회하는 종목은 목표가 수집 때문에 시간이 걸릴 수 있습니다)</div>';
      try {
        const res = await fetch(`/api/stocks/${code}/reports`);
        if (seq !== reqSeq) return;
        const data = res.ok ? await res.json() : { reports: [] };
        render(data.reports || []);
      } catch {
        if (seq === reqSeq)
          wrap.innerHTML = '<div class="summary-loading">리포트를 불러오지 못했습니다.</div>';
      }
    },
  };
}
