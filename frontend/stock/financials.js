// 재무상태 (요구사항 9: 키움 HTS 0663 형태 — 연간/분기 주요재무정보)
// [실적] = 네이버 재무(조회 시 수집, 1일 캐시) / [컨센서스] = WiseReport 추정치(토글 on 종목만 배치 수집)
export function initFinancials() {
  const section = document.getElementById('fin-section');
  const wrap = document.getElementById('fin-table-wrap');
  const srcTabsEl = document.getElementById('fin-src-tabs');
  const watchEl = document.getElementById('cons-watch');
  let reqSeq = 0;
  let curCode = null;
  let src = 'perf';        // 'perf' | 'cons' — 종목을 옮겨도 유지
  let cache = {};          // { perf, cons } — 현재 종목 응답
  // 폰(≤768px): [연간]/[분기] 탭으로 한쪽만 표시 (PC 는 한 표에 둘 다). 종목 이동해도 유지
  let showQ = false;
  const pc = (i, an) => (i < an ? 'fin-a' : 'fin-qq');  // 열 구분 클래스
  const msg = (t) => { wrap.innerHTML = `<div class="summary-loading">${t}</div>`; };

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

  // 공용 표: periods(연간 an개 + 분기), rows=[{label, values:[문자열]}]
  function renderTable({ periods, an, rows, groupA, groupQ, note }) {
    const qn = periods.length - an;
    const isEst = (p) => p.includes('(E)');     // 추정 컬럼
    const tab = (k, label) => {
      const on = (k === 'q') === showQ;
      return `<button type="button" class="broker-chip fin-tab${on ? ' active' : ''}"` +
             ` data-tab="${k}" aria-pressed="${on}">${label}</button>`;
    };
    let html = `<div class="fin-tabs">${tab('a', '연간')}${tab('q', '분기')}</div>`;
    html += '<table class="fin-table"><thead>';
    html += `<tr><th rowspan="2" class="fin-label-col">주요재무정보</th>` +
            (an ? `<th colspan="${an}" class="fin-group fin-a">${groupA}</th>` : '') +
            (qn ? `<th colspan="${qn}" class="fin-group fin-q fin-qq">${groupQ}</th>` : '') + '</tr>';
    html += '<tr>' + periods.map((p, i) =>
      `<th class="${pc(i, an)}${isEst(p) ? ' fin-est' : ''}${i === an - 1 ? ' fin-sep' : ''}">${p}</th>`
    ).join('') + '</tr></thead><tbody>';
    for (const r of rows) {
      html += `<tr><th class="fin-label-col">${r.label}</th>` +
        r.values.map((v, i) => {
          const cls = [
            pc(i, an),
            isEst(periods[i] || '') ? 'fin-est' : '',
            i === an - 1 ? 'fin-sep' : '',
            String(v).startsWith('-') ? 'minus' : '',
          ].filter(Boolean).join(' ');
          return `<td class="${cls}">${v || '-'}</td>`;
        }).join('') + '</tr>';
    }
    wrap.innerHTML = html + '</tbody></table>' + `<div class="fin-note">${note}</div>`;
    // 폰처럼 가로가 넘칠 때: 최근 기간이 먼저 보이게 오른쪽 끝으로 (항목 열은 CSS로 고정)
    requestAnimationFrame(() => { wrap.scrollLeft = wrap.scrollWidth; });
  }

  function renderPerf(d) {
    if (!d || !d.periods || !d.periods.length || !d.rows.length)
      return msg('재무정보가 없습니다. (ETF/신규상장 등)');
    renderTable({
      periods: d.periods, an: d.annual_count, rows: d.rows,
      groupA: '최근 연간 실적', groupQ: '최근 분기 실적',
      note: `단위: 억원, %, 배, 원 · (E)는 컨센서스 추정치 · ` +
            `<a href="${d.source}" target="_blank" rel="noopener">네이버 금융 원본 ↗</a>`,
    });
  }

  // 컨센서스: 연간(실적 4년 + 추정 3년) · 분기(실적 4분기 + 추정 3분기)
  const CONS_ROWS = [
    ['revenue', '매출액', 0], ['yoy', '매출 YoY(%)', 2], ['op', '영업이익', 0],
    ['np', '당기순이익', 0], ['eps', 'EPS(원)', 0], ['bps', 'BPS(원)', 0],
    ['per', 'PER(배)', 2], ['pbr', 'PBR(배)', 2], ['roe', 'ROE(%)', 2],
    ['ev_ebitda', 'EV/EBITDA(배)', 2],
  ];
  function renderCons(c) {
    watchEl.checked = !!(c && c.watch);
    const cols = [...(c?.annual || []), ...(c?.quarter || [])];
    if (!cols.length) {
      return msg(c && c.fetched_at ? '컨센서스가 없는 종목입니다. (우선주·소형주 등)'
        : c && c.watch ? '데이터 수집 전입니다. (저녁 배치 수집 후 표시됩니다)'
        : '수집하지 않는 종목입니다. 오른쪽 위 토글을 켜면 바로 받아옵니다.');
    }
    const label = (r) => `${r.period.slice(0, 4)}.${r.period.slice(4, 6)}${r.is_est ? '(E)' : ''}`;
    const fmt = (v, dec) => v == null ? '' :
      v.toLocaleString('ko-KR', { minimumFractionDigits: dec, maximumFractionDigits: dec });
    const asOf = c.fetched_at
      ? new Date(c.fetched_at).toLocaleDateString('sv-SE', { timeZone: 'Asia/Seoul' }) : '';
    renderTable({
      periods: cols.map(label), an: (c.annual || []).length,
      rows: CONS_ROWS.map(([k, name, dec]) => ({ label: name, values: cols.map(r => fmt(r[k], dec)) })),
      groupA: '연간 (실적·추정)', groupQ: '분기 (실적·추정)',
      note: `단위: 억원(매출·이익) · (E)는 증권사 컨센서스 추정치` +
            `${asOf ? ` · ${asOf} 기준` : ''} · ` +
            `<a href="${c.source}" target="_blank" rel="noopener">WiseReport 원본 ↗</a>`,
    });
  }

  async function load(kind) {
    if (!curCode) return;
    if (cache[kind] !== undefined) return kind === src && (kind === 'perf' ? renderPerf : renderCons)(cache[kind]);
    const seq = ++reqSeq, code = curCode;
    msg(kind === 'perf' ? '재무정보를 불러오는 중…' : '컨센서스를 불러오는 중…');
    try {
      const res = await fetch(`/api/stocks/${code}/${kind === 'perf' ? 'financials' : 'consensus'}`);
      if (seq !== reqSeq || code !== curCode) return;
      if (!res.ok) return msg(kind === 'perf' ? '재무정보를 불러오지 못했습니다.' : '컨센서스를 불러오지 못했습니다.');
      cache[kind] = await res.json();
      if (kind === src) (kind === 'perf' ? renderPerf : renderCons)(cache[kind]);
    } catch {
      if (seq === reqSeq) msg('불러오지 못했습니다.');
    }
  }

  function setSrc(k) {
    src = k;
    section.classList.toggle('src-cons', k === 'cons');
    srcTabsEl.querySelectorAll('.fin-src-tab').forEach(b => {
      const on = b.dataset.src === k;
      b.classList.toggle('active', on); b.setAttribute('aria-pressed', on);
    });
    load(k);
  }
  srcTabsEl.addEventListener('click', (e) => {
    const b = e.target.closest('.fin-src-tab');
    if (b && b.dataset.src !== src) setSrc(b.dataset.src);
  });

  // 컨센서스 토글: on = 대상 추가 + 즉시 수집(컨센서스 탭으로 전환), off = 배치 대상에서만 제외
  watchEl.addEventListener('change', async () => {
    if (!curCode) return;
    const code = curCode, on = watchEl.checked;
    watchEl.disabled = true;
    if (on && src !== 'cons') setSrc('cons');
    ++reqSeq;  // 탭 전환으로 시작된 조회 응답이 아래 결과를 덮지 않게
    if (on) msg('컨센서스를 받아오는 중…');
    try {
      const res = await fetch(`/api/stocks/${code}/consensus/watch`, {
        method: 'POST', headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify({ on }) });
      if (!res.ok) throw new Error(res.status);
      const data = await res.json();
      if (code !== curCode) return;
      cache.cons = data;
      if (src === 'cons') renderCons(data);
      if (data.error) wrap.insertAdjacentHTML('afterbegin', `<div class="fin-note">${data.error}</div>`);
    } catch {
      watchEl.checked = !on;
      if (src === 'cons') wrap.insertAdjacentHTML('afterbegin', '<div class="fin-note">설정을 바꾸지 못했습니다.</div>');
    } finally {
      watchEl.disabled = false;
    }
  });

  // 종목 등급(관심·대기) 변경 → 컨센서스 토글·데이터 다시 읽기
  window.addEventListener('trp-watch-changed', async (e) => {
    if (!e.detail || e.detail.code !== curCode) return;
    const code = curCode;
    const c = await fetch(`/api/stocks/${code}/consensus`).then(r => r.ok ? r.json() : null).catch(() => null);
    if (code !== curCode || !c) return;
    cache.cons = c; watchEl.checked = !!c.watch;
    if (src === 'cons') renderCons(c);
  });

  return {
    async loadStock(code) {
      curCode = code; cache = {};
      section.style.display = '';
      // 토글 상태는 탭과 무관하게 표시 → 컨센서스 정보를 가볍게 미리 받는다
      fetch(`/api/stocks/${code}/consensus`).then(r => r.ok ? r.json() : null).then(c => {
        if (code !== curCode || !c) return;
        cache.cons = c; watchEl.checked = !!c.watch;
        if (src === 'cons') renderCons(c);
      }).catch(() => {});
      await load(src);
    },
  };
}
