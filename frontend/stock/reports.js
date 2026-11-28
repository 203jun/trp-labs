// 증권사 리포트 (요구사항 10: 최신 20건 — 증권사/제목/목표가/발행당시 주가/요약)
export function initReports() {
  const section = document.getElementById('report-section');
  const wrap = document.getElementById('report-table-wrap');
  const countEl = document.getElementById('report-count');
  const watchEl = document.getElementById('report-watch');
  let reqSeq = 0;
  let curCode = null;

  const won = (v) => v == null ? '-' : v.toLocaleString('ko-KR');
  const esc = (s) => String(s ?? '').replace(/[&<>"']/g, c =>
    ({ '&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;', "'": '&#39;' }[c]));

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
      // 출처(WISEreport 최근리포트)는 원문 PDF를 주지 않는다 → 제목은 출처 화면으로 링크
      const author = r.author ? `<div class="report-author">${esc(r.author)}</div>` : '';
      const pages = r.pages ? ` <span class="report-pages">${esc(r.pages)}</span>` : '';
      html += `<tr>
        <td class="text-center">${esc(r.date) || '-'}</td>
        <td class="text-center">${esc(r.broker) || '-'}${author}</td>
        <td class="report-title"><a href="${esc(r.link)}" target="_blank" rel="noopener">${esc(r.title) || '-'}</a>${pages}</td>
        <td class="text-center">${esc(r.opinion) || '-'}</td>
        <td>${won(r.target_price)}</td>
        <td>${won(r.price_at)}</td>
        <td>${gap}</td>
        <td class="report-summary">${esc(r.summary).replace(/\n/g, '<br>')}</td>
      </tr>`;
    }
    wrap.innerHTML = html + '</tbody></table>';
  }

  function apply(data) {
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
