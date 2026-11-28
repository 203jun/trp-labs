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
          // 기본은 2줄로 접고, 넘치면 '더보기'로 펼친다 (헤더 바로 아래라 짧게)
          body.innerHTML = `<div class="summary-text clamped">` +
            data.summary.split('\n').map(l => `<p>${l}</p>`).join('') + `</div>` +
            `<div class="summary-source"><button type="button" class="summary-more" hidden>더보기</button>` +
            `<a href="${data.source}" target="_blank" rel="noopener">네이버 금융에서 보기 ↗</a></div>`;
          const text = body.querySelector('.summary-text');
          const more = body.querySelector('.summary-more');
          if (text.scrollHeight > text.clientHeight + 2) more.hidden = false;
          more.addEventListener('click', () => {
            const open = text.classList.toggle('clamped') === false;
            more.textContent = open ? '접기' : '더보기';
          });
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
