// 재무상태 표 (요구사항 9: 키움 HTS 0663 형태 — 연간/분기 주요재무정보)
export function initFinancials() {
  const section = document.getElementById('fin-section');
  const wrap = document.getElementById('fin-table-wrap');
  let reqSeq = 0;
  // 폰(≤768px): [연간]/[분기] 탭으로 한쪽만 표시 (PC 는 한 표에 둘 다). 종목 이동해도 유지
  let showQ = false;
  const pc = (i, an) => (i < an ? 'fin-a' : 'fin-qq');  // 열 구분 클래스

  wrap.addEventListener('click', (e) => {
    const t = e.target.closest('.fin-tab');
    if (!t) return;
    showQ = t.dataset.tab === 'q';
    section.classList.toggle('fin-show-q', showQ);
    wrap.querySelectorAll('.fin-tab').forEach(b => {
      const on = (b.dataset.tab === 'q') === showQ;
      b.classList.toggle('active', on); b.setAttribute('aria-pressed', on);
    });
    wrap.scrollLeft = wrap.scrollWidth;
  });

  function render(d) {
    if (!d.periods || !d.periods.length || !d.rows.length) {
      wrap.innerHTML = '<div class="summary-loading">재무정보가 없습니다. (ETF/신규상장 등)</div>';
      return;
    }
    const an = d.annual_count;                  // 연간 컬럼 수
    const qn = d.periods.length - an;           // 분기 컬럼 수
    const isEst = (p) => p.includes('(E)');     // 컨센서스(추정) 컬럼

    const tab = (k, label) => {
      const on = (k === 'q') === showQ;
      return `<button type="button" class="broker-chip fin-tab${on ? ' active' : ''}"` +
             ` data-tab="${k}" aria-pressed="${on}">${label}</button>`;
    };
    let html = `<div class="fin-tabs">${tab('a', '연간')}${tab('q', '분기')}</div>`;
    html += '<table class="fin-table"><thead>';
    html += `<tr><th rowspan="2" class="fin-label-col">주요재무정보</th>` +
            `<th colspan="${an}" class="fin-group fin-a">최근 연간 실적</th>` +
            `<th colspan="${qn}" class="fin-group fin-q fin-qq">최근 분기 실적</th></tr>`;
    html += '<tr>' + d.periods.map((p, i) =>
      `<th class="${pc(i, an)}${isEst(p) ? ' fin-est' : ''}${i === an - 1 ? ' fin-sep' : ''}">${p}</th>`
    ).join('') + '</tr></thead><tbody>';

    for (const r of d.rows) {
      html += `<tr><th class="fin-label-col">${r.label}</th>` +
        r.values.map((v, i) => {
          const neg = v.startsWith('-');
          const cls = [
            pc(i, an),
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
    // 폰처럼 가로가 넘칠 때: 최근 기간이 먼저 보이게 오른쪽 끝으로 (항목 열은 CSS로 고정)
    requestAnimationFrame(() => { wrap.scrollLeft = wrap.scrollWidth; });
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
