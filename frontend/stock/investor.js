// 투자자별 매매동향 표 (사양 4 + HTS 그림3 형식)
// 기간 선택 + 누적순매수 토글. 양수=빨강(+), 음수=파랑(-).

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

  let currentCode = null;
  let rows = [];  // 서버 응답 (최신순)
  let latest = null;  // 이 종목의 최신 수집일 (null = 배치 수집 전)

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
      const res = await fetch(`/api/stocks/${currentCode}/investor?${q}`);
      const d = res.ok ? await res.json() : { rows: [], latest: null };
      rows = d.rows || [];
      latest = d.latest || null;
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
      emptyMsg.style.display = '';
      emptyMsg.textContent = latest
        ? '해당 기간의 매매동향 데이터가 없습니다.'
        : '데이터 수집 전입니다. (서버 배치 수집 후 표시됩니다)';
      return;
    }
    emptyMsg.style.display = 'none';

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
