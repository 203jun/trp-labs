// 공시 (DART 웹, 서버 배치 수집 — 최신 20건, 제목 클릭 시 DART 원문)
// 제목 키워드로 호재·악재·검토 배지 (서버 disclosure_signal.py, jstocks 규칙) + 필터 칩
export function initDisclosures() {
  const section = document.getElementById('disc-section');
  const list = document.getElementById('disc-list');
  const countEl = document.getElementById('disc-count');
  const chipsEl = document.getElementById('disc-filters');
  let reqSeq = 0;
  let data = { disclosures: [] };
  let filter = null;  // null = 전체, '호재' | '악재' | '검토'

  const SIGNALS = ['호재', '악재', '검토'];
  const SIG_CLASS = { '호재': 'buy', '악재': 'sell', '검토': '' };
  const esc = (s) => String(s ?? '').replace(/[&<>"']/g, c =>
    ({ '&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;', "'": '&#39;' }[c]));
  const ymd = (d) => d ? `${d.slice(0, 4)}-${d.slice(4, 6)}-${d.slice(6, 8)}` : '';

  // [전체 N] [호재 n] [악재 n] [검토 n] — 배지 붙은 공시가 있을 때만, 0건 항목은 숨김
  function renderChips(all) {
    const n = (s) => all.filter(d => d.signal === s).length;
    const have = SIGNALS.filter(s => n(s) > 0);
    if (!have.length) { chipsEl.innerHTML = ''; return; }
    const chip = (key, label, cnt) =>
      `<button type="button" class="broker-chip sig-chip ${key ? 'sig-' + (SIG_CLASS[key] || 'review') : ''}` +
      `${filter === key ? ' active' : ''}" data-signal="${key ?? ''}" aria-pressed="${filter === key}">` +
      `${label} <span class="n">${cnt}</span></button>`;
    chipsEl.innerHTML = chip(null, '전체', all.length) +
      have.map(s => chip(s, s, n(s))).join('');
  }

  function render() {
    const all = data.disclosures || [];
    const through = data.collected_through;
    if (filter && !all.some(d => d.signal === filter)) filter = null;
    renderChips(all);
    const rows = filter ? all.filter(d => d.signal === filter) : all;
    const cnt = filter ? `${filter} ${rows.length}건 / 전체 ${all.length}건` : `${rows.length}건`;
    countEl.textContent = rows.length
      ? `(${cnt}${through ? ` · ${ymd(through)} 기준` : ''})` : '';
    if (!rows.length) {
      list.innerHTML = through
        ? '<div class="summary-loading">공시가 없습니다.</div>'
        : '<div class="summary-loading">데이터 수집 전입니다. (서버 배치 수집 후 표시됩니다)</div>';
      return;
    }
    list.innerHTML = rows.map(d => `
      <div class="news-item">
        <div class="news-head">
          ${d.signal ? `<span class="op-badge ${SIG_CLASS[d.signal] || ''}">${esc(d.signal)}</span>` : ''}
          <a class="news-title" href="${esc(d.link)}" target="_blank" rel="noopener">${esc(d.title)}</a>
          ${d.rm ? `<span class="news-related">${esc(d.rm)}</span>` : ''}
          <span class="news-date">${esc(d.submitter)} · ${esc(d.date)}</span>
        </div>
      </div>`).join('');
  }

  // 칩 클릭 → 그 분류만 / 같은 칩 다시 또는 '전체' → 원래대로
  chipsEl.addEventListener('click', (e) => {
    const b = e.target.closest('.sig-chip');
    if (!b) return;
    const key = b.dataset.signal || null;
    filter = (key == null || key === filter) ? null : key;
    render();
  });

  return {
    async loadStock(code) {
      const seq = ++reqSeq;
      filter = null;
      section.style.display = '';
      countEl.textContent = '';
      chipsEl.innerHTML = '';
      list.innerHTML = '<div class="summary-loading">공시를 불러오는 중…</div>';
      try {
        const res = await fetch(`/api/stocks/${code}/disclosures`);
        if (seq !== reqSeq) return;
        data = res.ok ? await res.json() : { disclosures: [] };
        render();
      } catch {
        if (seq === reqSeq)
          list.innerHTML = '<div class="summary-loading">공시를 불러오지 못했습니다.</div>';
      }
    },
  };
}
