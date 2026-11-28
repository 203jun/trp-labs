// 투자자별 매매동향 표 (사양 4 + HTS 그림3 형식) + [공매도] 탭 (ka10014, 서버 배치)
// 기간 선택 + 누적순매수 토글. 양수=빨강(+), 음수=파랑(-). 기간은 두 탭이 공유.

// 폰(≤768px)에서는 앞 3개(개인·외국인·기관계)만 기본 표시, 나머지는 '전체 보기'
const CORE = 3;
const COLS = [
  ['individual', '개인'], ['foreign_', '외국인'], ['institution', '기관계'],
  ['fin_invest', '금융투자'], ['insurance', '보험'], ['trust', '투신'],
  ['etc_fin', '기타금융'], ['bank', '은행'], ['pension', '연기금등'],
  ['private_fund', '사모펀드'],
];

export function initInvestor() {
  const section = document.getElementById('investor-section');
  const tbody = document.getElementById('investor-tbody');
  const sumRow = document.getElementById('investor-sum');
  const fromInput = document.getElementById('inv-from');
  const toInput = document.getElementById('inv-to');
  const cumCheck = document.getElementById('inv-cumulative');
  const emptyMsg = document.getElementById('investor-empty');
  const dateEl = document.getElementById('investor-date');
  const fullBtn = document.getElementById('inv-full-btn');
  const xc = (i) => (i >= CORE ? ' class="inv-extra"' : '');  // 폰에서 숨길 열
  const shortTbody = document.getElementById('short-tbody');
  const shortSum = document.getElementById('short-sum');
  let tab = 'inv';  // 'inv' | 'short'

  let currentCode = null;
  let rows = [];  // 서버 응답 (최신순)
  let latest = null;  // 이 종목의 최신 수집일 (null = 배치 수집 전)
  let zInfo = { strong: 2, window: 60 };  // 공매도 강도 색칠 기준 (서버가 내려줌)

  // 기본 기간: 최근 1개월
  const today = new Date();
  const monthAgo = new Date(today); monthAgo.setMonth(today.getMonth() - 1);
  toInput.value = today.toISOString().slice(0, 10);
  fromInput.value = monthAgo.toISOString().slice(0, 10);

  async function load() {
    if (!currentCode) return;
    const q = new URLSearchParams({
      date_from: fromInput.value, date_to: toInput.value, limit: '120',
    });
    try {
      const api = tab === 'short' ? 'short' : 'investor';
      const res = await fetch(`/api/stocks/${currentCode}/${api}?${q}`);
      const d = res.ok ? await res.json() : { rows: [], latest: null };
      rows = d.rows || [];
      latest = d.latest || null;
      if (d.z_strong) zInfo = { strong: d.z_strong, window: d.z_window || 60 };
    } catch { rows = []; latest = null; }
    // 화면 값은 서버 배치 기준 (장중 실시간 아님) → 기준일 표시
    dateEl.textContent = latest
      ? `기준일 ${latest.slice(0,4)}-${latest.slice(4,6)}-${latest.slice(6,8)}` : '';
    render();
  }

  function fmt(v, signed = true) {
    if (v == null) return '';
    const cls = v > 0 ? 'plus' : v < 0 ? 'minus' : '';
    const txt = (signed && v > 0 ? '+' : '') + v.toLocaleString('ko-KR');
    return `<span class="${cls}">${txt}</span>`;
  }

  function render() {
    if (!rows.length) {
      tbody.innerHTML = ''; sumRow.innerHTML = '';
      shortTbody.innerHTML = ''; shortSum.innerHTML = '';
      emptyMsg.style.display = '';
      emptyMsg.textContent = latest
        ? `해당 기간의 ${tab === 'short' ? '공매도' : '매매동향'} 데이터가 없습니다.`
        : '데이터 수집 전입니다. (서버 배치 수집 후 표시됩니다)';
      return;
    }
    emptyMsg.style.display = 'none';
    if (tab === 'short') { renderShort(); return; }

    // 누적 합계 행 (기간 전체 순매수 합)
    const sums = {};
    for (const [k] of COLS) sums[k] = rows.reduce((a, r) => a + (r[k] || 0), 0);
    sumRow.innerHTML = `<td class="text-center">누적순매수</td><td></td>` +
      `<td class="inv-extra"></td><td class="inv-extra"></td>` +
      COLS.map(([k], i) => `<td${xc(i)}>${fmt(sums[k])}</td>`).join('');

    // 본문: 기본=일별, 누적체크=과거→현재 누적값
    let display = rows;
    if (cumCheck.checked) {
      const acc = {};
      for (const [k] of COLS) acc[k] = 0;
      // rows는 최신순 → 뒤(과거)부터 누적
      display = [...rows].reverse().map(r => {
        const o = { ...r };
        for (const [k] of COLS) { acc[k] += (r[k] || 0); o[k] = acc[k]; }
        return o;
      }).reverse();
    }

    tbody.innerHTML = display.map(r => {
      const d = `${r.date.slice(2, 4)}/${r.date.slice(4, 6)}/${r.date.slice(6, 8)}`;
      const rate = r.change_rate == null ? ''
        : fmt(Math.round(r.change_rate * 100) / 100) + '%';
      return `<tr>
        <td class="text-center">${d}</td>
        <td>${(r.close ?? 0).toLocaleString()}</td>
        <td class="inv-extra">${rate}</td>
        <td class="inv-extra">${(r.volume ?? 0).toLocaleString()}</td>
        ${COLS.map(([k], i) => `<td${xc(i)}>${fmt(r[k])}</td>`).join('')}
      </tr>`;
    }).join('');
  }

  // 공매도 탭: 일별 공매도량·비중·거래대금·평균가 + 기간 누적(과거→현재 합산)
  function renderShort() {
    const n = (v) => (v ?? 0).toLocaleString('ko-KR');
    const eok = (won) => won == null ? '' :
      (won / 1e8).toLocaleString('ko-KR', { maximumFractionDigits: 1 }) + '억';
    const pct = (v) => v == null ? '' : `${v.toFixed(2)}%`;
    const sumVol = rows.reduce((a, r) => a + (r.volume || 0), 0);
    const sumQty = rows.reduce((a, r) => a + (r.short_qty || 0), 0);
    const sumVal = rows.reduce((a, r) => a + (r.short_value || 0), 0);
    shortSum.innerHTML = `<td class="text-center">기간 합계</td><td></td>` +
      `<td class="inv-extra"></td><td class="inv-extra">${n(sumVol)}</td>` +
      `<td>${n(sumQty)}</td><td>${sumVol ? pct(sumQty / sumVol * 100) : ''}</td>` +
      `<td class="inv-extra">${eok(sumVal)}</td>` +
      `<td class="inv-extra">${sumQty ? n(Math.round(sumVal / sumQty)) : ''}</td>` +
      `<td class="inv-extra"></td>`;
    let acc = 0;
    const cum = new Map();  // rows 는 최신순 → 과거부터 누적
    for (const r of [...rows].reverse()) { acc += r.short_qty || 0; cum.set(r.date, acc); }
    // 공매도 강도: 평소(직전 N거래일) 대비 비중이 크게 늘면 파랑(부담), 크게 줄면 빨강(물러남)
    const zAttr = (z) => {
      if (z == null || Math.abs(z) < zInfo.strong) return '';
      const cls = z > 0 ? 'sz-more' : 'sz-less';
      const tip = `평소(직전 ${zInfo.window}거래일) 대비 ${z > 0 ? '+' : ''}${z.toFixed(1)}σ — ` +
                  (z > 0 ? '공매도 급증' : '공매도 급감');
      return ` class="${cls}" title="${tip}"`;
    };
    shortTbody.innerHTML = rows.map(r => {
      const d = `${r.date.slice(2, 4)}/${r.date.slice(4, 6)}/${r.date.slice(6, 8)}`;
      const za = zAttr(r.z);
      const rate = r.change_rate == null ? '' : fmt(Math.round(r.change_rate * 100) / 100) + '%';
      return `<tr>
        <td class="text-center">${d}</td>
        <td>${n(r.close)}</td>
        <td class="inv-extra">${rate}</td>
        <td class="inv-extra">${n(r.volume)}</td>
        <td${za}>${n(r.short_qty)}</td>
        <td${za}>${pct(r.short_weight)}</td>
        <td class="inv-extra">${eok(r.short_value)}</td>
        <td class="inv-extra">${n(r.short_avg)}</td>
        <td class="inv-extra">${n(cum.get(r.date))}</td>
      </tr>`;
    }).join('');
  }

  // [투자자] [공매도] 탭
  section.querySelectorAll('.inv-tab').forEach(b => b.addEventListener('click', () => {
    if (b.dataset.tab === tab) return;
    tab = b.dataset.tab;
    section.classList.toggle('tab-short', tab === 'short');
    section.querySelectorAll('.inv-tab').forEach(x => {
      const on = x === b; x.classList.toggle('active', on); x.setAttribute('aria-pressed', on);
    });
    load();
  }));

  fromInput.addEventListener('change', load);
  toInput.addEventListener('change', load);
  cumCheck.addEventListener('change', render);
  fullBtn.addEventListener('click', () => {
    const full = section.classList.toggle('inv-full');
    fullBtn.textContent = full ? '간단히 보기' : '전체 보기';
  });

  return {
    async loadStock(code) {
      currentCode = code; section.style.display = '';
      await load();
    },
  };
}
