// 종목 요약 (요구사항 7: 네이버 기업개요 수준의 간단 설명)
export function initSummary() {
  const section = document.getElementById('summary-section');
  const body = document.getElementById('summary-body');
  let reqSeq = 0;  // 연속 선택 시 늦게 온 응답 무시

  return {
    async loadStock(code) {
      const seq = ++reqSeq;
      section.style.display = '';
      body.innerHTML = '<div class="summary-loading">요약을 불러오는 중…</div>';
      try {
        const res = await fetch(`/api/stocks/${code}/summary`);
        if (seq !== reqSeq) return;  // 다른 종목으로 이미 이동
        const data = res.ok ? await res.json() : null;
        if (data && data.summary) {
          body.innerHTML = data.summary.split('\n')
            .map(l => `<p>${l}</p>`).join('') +
            `<div class="summary-source"><a href="${data.source}" target="_blank" rel="noopener">네이버 금융에서 보기 ↗</a></div>`;
        } else {
          body.innerHTML = '<div class="summary-loading">요약 정보가 없습니다.</div>';
        }
      } catch {
        if (seq === reqSeq)
          body.innerHTML = '<div class="summary-loading">요약을 불러오지 못했습니다.</div>';
      }
    },
  };
}
