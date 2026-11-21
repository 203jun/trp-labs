// AI 투자판단 (요구사항 12: 규칙 기반 신호 + AI에 물어볼 복사용 프롬프트)
export function initAiReport() {
  const section = document.getElementById('ai-section');
  const body = document.getElementById('ai-body');
  let reqSeq = 0;

  const chip = (v) => v > 0
    ? '<span class="ai-chip ai-pos">긍정</span>'
    : v < 0 ? '<span class="ai-chip ai-neg">부정</span>'
            : '<span class="ai-chip ai-neu">중립</span>';

  function render(d) {
    const overallCls = d.overall.startsWith('긍정') ? 'ai-pos'
                     : d.overall.startsWith('부정') ? 'ai-neg' : 'ai-neu';
    let html = `
      <div class="ai-overall">종합: <span class="ai-chip ${overallCls}">${d.overall}</span>
        <span class="info-date">긍정 ${d.positive} / 부정 ${d.negative} · 기준일 ${d.date}</span>
      </div>
      <table class="ai-table"><tbody>` +
      d.signals.map(s => `<tr>
        <th>${s.label}</th><td>${chip(s.verdict)}</td><td>${s.detail}</td>
      </tr>`).join('') +
      `</tbody></table>
      <div class="ai-disclaimer">⚠ 수집 데이터 기반 자동 신호로 참고용입니다. 투자 판단과 책임은 본인에게 있습니다.</div>
      <div class="ai-prompt-box">
        <div class="ai-prompt-head">
          <b>AI 투자판단 프롬프트</b>
          <span class="info-date">복사해서 ChatGPT/Claude 등에 붙여넣으면 상세 분석을 받을 수 있습니다</span>
          <button class="primary" id="ai-copy-btn" type="button">프롬프트 복사</button>
        </div>
        <textarea id="ai-prompt-text" class="ai-prompt-text" readonly rows="8"></textarea>
      </div>`;
    body.innerHTML = html;
    document.getElementById('ai-prompt-text').value = d.prompt;
    document.getElementById('ai-copy-btn').addEventListener('click', async (e) => {
      const btn = e.target;
      try {
        await navigator.clipboard.writeText(d.prompt);
      } catch {
        // 클립보드 API 실패(비HTTPS 등) → textarea 선택 복사
        const ta = document.getElementById('ai-prompt-text');
        ta.select(); document.execCommand('copy');
      }
      btn.textContent = '복사됨 ✓';
      setTimeout(() => { btn.textContent = '프롬프트 복사'; }, 1500);
    });
  }

  return {
    async loadStock(code) {
      const seq = ++reqSeq;
      section.style.display = '';
      body.innerHTML = '<div class="summary-loading">신호를 계산하는 중…</div>';
      try {
        const res = await fetch(`/api/stocks/${code}/aireport`);
        if (seq !== reqSeq) return;
        if (!res.ok) {
          body.innerHTML = '<div class="summary-loading">데이터가 부족해 신호를 계산할 수 없습니다.</div>';
          return;
        }
        render(await res.json());
      } catch {
        if (seq === reqSeq)
          body.innerHTML = '<div class="summary-loading">신호를 불러오지 못했습니다.</div>';
      }
    },
  };
}
