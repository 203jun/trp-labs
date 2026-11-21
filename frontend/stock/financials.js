// 재무상태 표 (요구사항 9: 키움 HTS 0663 형태 — 연간/분기 주요재무정보)
export function initFinancials() {
  const section = document.getElementById('fin-section');
  const wrap = document.getElementById('fin-table-wrap');
  let reqSeq = 0;

  function render(d) {
    if (!d.periods || !d.periods.length || !d.rows.length) {
      wrap.innerHTML = '<div class="summary-loading">재무정보가 없습니다. (ETF/신규상장 등)</div>';
      return;
    }
    const an = d.annual_count;                  // 연간 컬럼 수
    const qn = d.periods.length - an;           // 분기 컬럼 수
    const isEst = (p) => p.includes('(E)');     // 컨센서스(추정) 컬럼

    let html = '<table class="fin-table"><thead>';
    html += `<tr><th rowspan="2" class="fin-label-col">주요재무정보</th>` +
            `<th colspan="${an}" class="fin-group">최근 연간 실적</th>` +
            `<th colspan="${qn}" class="fin-group fin-q">최근 분기 실적</th></tr>`;
    html += '<tr>' + d.periods.map((p, i) =>
      `<th class="${isEst(p) ? 'fin-est' : ''}${i === an - 1 ? ' fin-sep' : ''}">${p}</th>`
    ).join('') + '</tr></thead><tbody>';

    for (const r of d.rows) {
      html += `<tr><th class="fin-label-col">${r.label}</th>` +
        r.values.map((v, i) => {
          const neg = v.startsWith('-');
          const cls = [
            isEst(d.periods[i] || '') ? 'fin-est' : '',
            i === an - 1 ? 'fin-sep' : '',
            neg ? 'minus' : '',
          ].filter(Boolean).join(' ');
          return `<td class="${cls}">${v || '-'}</td>`;
        }).join('') + '</tr>';
    }
    html += '</tbody></table>';
    html += `<div class="fin-note">단위: 억원, %, 배, 원 · (E)는 컨센서스 추정치 · ` +
            `<a href="${d.source}" target="_blank" rel="noopener">네이버 금융 원본 ↗</a></div>`;
    wrap.innerHTML = html;
  }

  return {
    async loadStock(code) {
      const seq = ++reqSeq;
      section.style.display = '';
      wrap.innerHTML = '<div class="summary-loading">재무정보를 불러오는 중…</div>';
      try {
        const res = await fetch(`/api/stocks/${code}/financials`);
        if (seq !== reqSeq) return;
        if (!res.ok) {
          wrap.innerHTML = '<div class="summary-loading">재무정보를 불러오지 못했습니다.</div>';
          return;
        }
        render(await res.json());
      } catch {
        if (seq === reqSeq)
          wrap.innerHTML = '<div class="summary-loading">재무정보를 불러오지 못했습니다.</div>';
      }
    },
  };
}
