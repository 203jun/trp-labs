// 20일 신고가 분석 카드(화면 제목, 예전 이름 터틀 분석) (2027-01-02) — 종목찾기(sector.html) '키움 조건식' 탭, 실시간 포착 아래.
// GET /api/turtle/analysis → '터틀' 조건식 종목을 섹터별로 묶어 표시 (backend/web/turtle_view.py).
// 섹터 순서: 포착 종목 수 → 최고 점수 / 종목 순서: 수급(프로그램 순매수 금액)·상승률 순위 합.
// 섹터 옆: 섹터 평균 등락·연속 상승일, 그 아래 '오늘 왜 올랐나'(claude.ai 가 MCP 로 씀 — [이유 쓰기]).
// 장중(평일 09~20시)에 오늘을 보고 있으면 60초마다 다시 불러옴.

export function initTurtle(onStockSelect) {
  const body = document.getElementById('turtle-body');
  const timeEl = document.getElementById('turtle-time');
  const dateSel = document.getElementById('turtle-date');
  const refreshBtn = document.getElementById('turtle-refresh');
  const reasonBtn = document.getElementById('turtle-reason');
  if (!body) return;
  const esc = (t) => String(t ?? '').replace(/[&<>"']/g, c =>
    ({ '&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;', "'": '&#39;' }[c]));
  const pct = (v) => v == null ? '–' : `${v > 0 ? '+' : ''}${Number(v).toFixed(2)}%`;
  const cls = (v) => v == null || v === 0 ? '' : (v > 0 ? 'tt-up' : 'tt-down');
  const won = (v) => {               // 원 → 억/조
    if (v == null) return '–';
    const e = v / 1e8;
    return Math.abs(e) >= 10000 ? `${(e / 10000).toFixed(1)}조` : `${Math.round(e).toLocaleString()}억`;
  };
  let cur = null;      // 마지막 응답
  let timer = null;

  function sectorCard(s) {
    const streak = s.streak == null ? '' : (s.streak > 0
      ? `<span class="tt-streak">${s.streak}일 연속 상승</span>` : '<span class="tt-streak tt-none">연속 상승 없음</span>');
    const chg = s.sector_change == null ? '' : `<span class="tt-sec-chg ${cls(s.sector_change)}" title="섹터 평균 등락(분류된 전 종목)">섹터 ${pct(s.sector_change)}</span>`;
    const reason = s.reason
      ? `<p class="tt-reason" title="${esc((s.reason.by || '') + ' ' + (s.reason.at || '').slice(0, 16).replace('T', ' '))}">${esc(s.reason.text)}</p>`
      : (s.sector === 'ETF·기타' ? '' : '<p class="tt-reason tt-none">오른 이유 아직 없음 — [이유 쓰기]</p>');
    const rows = s.stocks.map(x => `
      <tr data-code="${esc(x.code)}" title="${esc(`포착 ${x.captured_at || '시각 모름'} · 포착가 ${x.price?.toLocaleString() ?? '–'}원 · 프로그램 순매수 ${won(x.program_net_amt)}${x.program_net_qty != null ? ` (${x.program_net_qty.toLocaleString()}주)` : ''}`)}">
        <td class="tt-name">${esc(x.name)}</td>
        <td class="tt-num ${cls(x.change_rate)}">${pct(x.change_rate)}</td>
        <td class="tt-num">${won(x.trade_value)}</td>
      </tr>`).join('');
    return `
      <div class="condition-card tt-card">
        <div class="card-title"><span class="card-name">${esc(s.sector)}</span><span class="card-count">${s.count}</span></div>
        <div class="tt-meta">${chg}${streak}</div>
        ${reason}
        <table class="tt-tbl"><thead><tr><th>종목명</th><th>상승률</th><th>거래대금</th></tr></thead><tbody>${rows}</tbody></table>
      </div>`;
  }

  function render(d) {
    cur = d;
    const opts = d.dates.length ? d.dates : (d.date ? [d.date] : []);
    if (d.date && !opts.includes(d.date)) opts.unshift(d.date);
    dateSel.innerHTML = opts.map(x => `<option${x === d.date ? ' selected' : ''}>${x}</option>`).join('');
    const upd = d.updated_at ? ` · 갱신 ${d.updated_at.slice(11, 16)}` : '';
    timeEl.textContent = d.date ? `${d.date} · ${d.basis}${upd}` : '';
    if (!d.count) {
      body.innerHTML = `<div class="condition-placeholder">${d.date ? `${esc(d.date)} 터틀 종목 없음` : '아직 기록 없음 (평일 09:01부터 쌓임)'}</div>`;
      return;
    }
    body.innerHTML = `<div class="tt-note">${esc(d.note)} · 종목에 마우스를 올리면 포착 시각·프로그램 순매수</div>
      <div class="card-grid tt-grid">${d.sectors.map(sectorCard).join('')}</div>`;
  }

  async function load(date) {
    refreshBtn.disabled = true;
    try {
      const r = await fetch('/api/turtle/analysis' + (date ? `?date=${encodeURIComponent(date)}` : ''));
      if (!r.ok) throw new Error(`HTTP ${r.status}`);
      render(await r.json());
    } catch (e) {
      body.innerHTML = `<div class="condition-placeholder">20일 신고가 분석을 불러오지 못했습니다 (${esc(e.message)})</div>`;
    } finally {
      refreshBtn.disabled = false;
    }
    schedule();
  }

  function schedule() {    // 장중 오늘이면 60초마다
    clearTimeout(timer);
    if (cur && cur.basis && cur.basis.startsWith('장중') && dateSel.value === cur.date) {
      timer = setTimeout(() => {
        const tab = document.getElementById('tab-cond');
        if (document.visibilityState === 'visible' && tab && !tab.hidden) load(cur.date);
        else schedule();
      }, 60000);
    }
  }

  body.addEventListener('click', (e) => {
    const tr = e.target.closest('tr[data-code]');
    if (tr) onStockSelect(tr.dataset.code);
  });
  dateSel.addEventListener('change', () => load(dateSel.value));
  refreshBtn.addEventListener('click', () => load(dateSel.value));
  // [이유 쓰기]: claude.ai 새 대화를 시작 문구로 연다 → MCP turtle_reason_start → 웹 검색 → save_turtle_reason
  reasonBtn.addEventListener('click', async () => {
    const text = `TRP 터틀 이유: ${dateSel.value || (cur && cur.date) || ''}`;
    window.open('https://claude.ai/new?q=' + encodeURIComponent(text), '_blank', 'noopener');
    try { await navigator.clipboard.writeText(text); } catch { /* 열기는 됨 */ }
    reasonBtn.textContent = '열림 (문구 복사됨)';
    setTimeout(() => { reasonBtn.textContent = '이유 쓰기'; }, 2500);
  });

  load('');
}
