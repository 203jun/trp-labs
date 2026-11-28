// 증권사 리포트 (요구사항 10: 최신 20건 — 증권사/제목/목표가/발행당시 주가/요약)
export function initReports() {
  const section = document.getElementById('report-section');
  const wrap = document.getElementById('report-table-wrap');
  const countEl = document.getElementById('report-count');
  const watchEl = document.getElementById('report-watch');
  let reqSeq = 0;
  let curCode = null;
  let stockName = '';  // 구글 검색어에 붙일 종목명

  const won = (v) => v == null ? '-' : v.toLocaleString('ko-KR');
  const esc = (s) => String(s ?? '').replace(/[&<>"']/g, c =>
    ({ '&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;', "'": '&#39;' }[c]));

  // 투자의견 → 배지 색 (매수=빨강, 매도=파랑, 그 외 중립)
  function opClass(op) {
    const o = String(op).toLowerCase();
    if (/sell|매도|underperform|underweight|reduce|비중축소/.test(o)) return 'sell';
    if (/buy|매수|outperform|overweight|비중확대/.test(o)) return 'buy';
    return '';
  }

  function render(reports, fetchedAt, watch) {
    // 서버 배치가 받은 시각 (KST 날짜로 표시)
    const asOf = fetchedAt
      ? new Date(fetchedAt).toLocaleDateString('sv-SE', { timeZone: 'Asia/Seoul' }) : '';
    countEl.textContent = reports.length
      ? `(${reports.length}건${asOf ? ` · ${asOf} 기준` : ''})` : '';
    if (!reports.length) {
      wrap.innerHTML = fetchedAt
        ? '<div class="summary-loading">발행된 리포트가 없습니다.</div>'
        : watch
          ? '<div class="summary-loading">데이터 수집 전입니다. (저녁 배치 수집 후 표시됩니다)</div>'
          : '<div class="summary-loading">수집하지 않는 종목입니다. \'매일 수집\'을 켜면 바로 받아옵니다.</div>';
      return;
    }
    let html = '<table class="report-table"><thead><tr>' +
      '<th class="c-date">발행일</th><th class="c-broker">증권사</th>' +
      '<th class="c-title">제목</th><th class="c-op">의견</th>' +
      '<th class="c-num">목표가</th><th class="c-num">발행당시 주가</th>' +
      '<th class="c-num c-gap">괴리</th><th>요약</th>' +
      '</tr></thead><tbody>';
    for (const r of reports) {
      // 목표가 대비 발행당시 주가 괴리율 (상승여력)
      let gap = '';
      if (r.target_price && r.price_at) {
        const g = ((r.target_price - r.price_at) / r.price_at * 100).toFixed(1);
        gap = `<span class="${g > 0 ? 'plus' : 'minus'}">${g > 0 ? '+' : ''}${g}%</span>`;
      }
      // 출처(WISEreport)는 원문 PDF를 주지 않는다 → 제목 클릭 시 '제목 pdf 종목명' 구글 검색
      const search = 'https://www.google.com/search?q=' +
        encodeURIComponent(`${r.title} pdf ${stockName}`.trim());
      const author = r.author ? `<div class="report-author">${esc(r.author)}</div>` : '';
      const pages = r.pages ? `<span class="report-pages">${esc(r.pages)}</span>` : '';
      const dash = '<span class="muted">-</span>';
      const op = r.opinion
        ? `<span class="op-badge ${opClass(r.opinion)}">${esc(r.opinion)}</span>` : dash;
      html += `<tr>
        <td class="c-date">${esc(r.date) || '-'}</td>
        <td class="c-broker"><div class="report-broker">${esc(r.broker) || '-'}</div>${author}</td>
        <td class="c-title report-title"><a href="${esc(search)}" target="_blank" rel="noopener" title="구글에서 PDF 검색">${esc(r.title) || '-'}</a>${pages}</td>
        <td class="c-op">${op}</td>
        <td class="c-num">${r.target_price == null ? dash : won(r.target_price)}</td>
        <td class="c-num">${r.price_at == null ? dash : won(r.price_at)}</td>
        <td class="c-num c-gap">${gap || dash}</td>
        <td class="report-summary">${esc(r.summary).replace(/\n/g, '<br>')}</td>
      </tr>`;
    }
    wrap.innerHTML = html + '</tbody></table>';
  }

  function apply(data) {
    stockName = data.name || '';
    watchEl.checked = !!data.watch;
    render(data.reports || [], data.fetched_at, data.watch);
  }

  watchEl.addEventListener('change', async () => {
    if (!curCode) return;
    const code = curCode, on = watchEl.checked;
    const seq = ++reqSeq;
    watchEl.disabled = true;
    if (on) wrap.innerHTML = '<div class="summary-loading">리포트를 받아오는 중…</div>';
    try {
      const res = await fetch(`/api/stocks/${code}/reports/watch`, {
        method: 'POST', headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify({ on }) });
      if (!res.ok) throw new Error(res.status);
      const data = await res.json();
      if (seq !== reqSeq) return;
      apply(data);
      if (data.error) countEl.textContent += ` · ${data.error}`;
    } catch {
      if (seq === reqSeq) { watchEl.checked = !on; countEl.textContent = ' · 설정을 바꾸지 못했습니다.'; }
    } finally {
      watchEl.disabled = false;
    }
  });

  return {
    async loadStock(code) {
      curCode = code;
      const seq = ++reqSeq;
      section.style.display = '';
      countEl.textContent = '';
      wrap.innerHTML = '<div class="summary-loading">리포트를 불러오는 중…</div>';
      try {
        const res = await fetch(`/api/stocks/${code}/reports`);
        if (seq !== reqSeq) return;
        const data = res.ok ? await res.json() : { reports: [] };
        apply(data);
      } catch {
        if (seq === reqSeq)
          wrap.innerHTML = '<div class="summary-loading">리포트를 불러오지 못했습니다.</div>';
      }
    },
  };
}
