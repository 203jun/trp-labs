// 시장분석 지수 차트: 코스피·코스닥 한 줄에 하나씩. /api/market/index-chart
// - 일봉 = 서버 DB(저녁 배치 '지수' 단계, 네이버), 오늘 장중 = 네이버에서 그때 받은 잠정 봉(흐린 표시 '장중')
// - 위 = 캔들 + 이동평균(20·60·120), 아래 = 시장 거래대금 합(우리 일봉을 시장별로 더함, 억·조)
// - [일·주·월] 버튼은 두 차트를 같이 바꿈. 처음 보이는 봉 = 종목상세와 같게 기본 봉 간격(화면 폭 따라, 넓은 화면 약 212개)
// - 차트마다 '캔들 개수' 칸: 보이는 개수가 따라 바뀌고, 숫자를 넣으면 가운데 기준으로 확대·축소 (종목상세와 같음)
// - 위 표 = 시장 수급(억원, 키움 ka10051 — 저녁 배치 '시장 수급') 날짜별(폭에 들어가는 만큼) + 누적 5·20·60일, 표 폭 100%, 맨 아래 칸 = 누적 순매수 선
// - 아래 [가격대 후보 ▾](접힘) = 종목 가격대 후보와 같은 계산을 지수에 (backend/web/levels.py index_compute) — 체크하면 이 차트에 띠, 체크는 저장(공용)
// - 더블클릭 = 최근 6개월로 확대(일 125 · 주 26 · 월 6) ↔ 원래 개수 (종목상세 차트와 같음)
import { LevelBands } from '../stock/level_bands.js?v=4';
import { initLevels } from '../stock/levels.js?v=7';
const LWC = window.LightweightCharts;
const MA_DEFS = [
  { period: 20, color: '#e6a700', width: 2 },
  { period: 60, color: '#2e9e4f', width: 1 },
  { period: 120, color: '#7048e8', width: 1 },
];
const ZOOM6 = { D: 125, W: 26, M: 6 };          // 더블클릭 = 최근 6개월
const cssVar = (n) => getComputedStyle(document.documentElement).getPropertyValue(n).trim();
const ymd = (d) => `${d.slice(0, 4)}-${d.slice(4, 6)}-${d.slice(6, 8)}`;
// 시장 수급(억원): 외국인·기관·개인 — 표(최근 10거래일 + 누적 5·20·60일) + 맨 아래 칸 누적 선(화면 첫날부터)
const FLOW = [{ k: 'f', name: '외국인', color: '#f08c00' }, { k: 'g', name: '기관', color: '#2f9e44' }, { k: 'i', name: '개인', color: '#7048e8' }];
const fmtEok = (v) => { const a = Math.abs(v); return (v < 0 ? '-' : v > 0 ? '+' : '') + (a >= 10000 ? (a / 10000).toFixed(1) + '조' : Math.round(a).toLocaleString('ko-KR') + '억'); };
const fmtTv = (v) => v >= 10000 ? (v / 10000).toFixed(1) + '조' : Math.round(v).toLocaleString('ko-KR') + '억';

function ma(bars, n) {
  const out = [];
  let sum = 0;
  bars.forEach((b, i) => {
    sum += b.close;
    if (i >= n) sum -= bars[i - n].close;
    if (i >= n - 1) out.push({ time: ymd(b.date), value: sum / n });
  });
  return out;
}

function makeChart(box, withVol, withFlow) {
  const c = { up: cssVar('--up'), down: cssVar('--down'), text: cssVar('--text2'),
              border: cssVar('--border'), panel: cssVar('--panel'), muted: cssVar('--muted') };
  const el = box.querySelector('.ix-chart');
  el.innerHTML = '';
  const chart = LWC.createChart(el, {
    autoSize: true,
    layout: { background: { color: c.panel }, textColor: c.text, panes: { separatorColor: c.border } },
    grid: { vertLines: { color: c.border }, horzLines: { color: c.border } },
    crosshair: { mode: LWC.CrosshairMode.Normal },
    timeScale: { borderColor: c.border, rightOffset: 0 },
    rightPriceScale: { borderColor: c.border },
    handleScroll: { vertTouchDrag: false },
  });
  const num = { type: 'custom', minMove: 0.01, formatter: (p) => p.toLocaleString('ko-KR', { maximumFractionDigits: 2 }) };
  const candle = chart.addSeries(LWC.CandlestickSeries, {
    upColor: c.up, downColor: c.down, borderUpColor: c.up, borderDownColor: c.down,
    wickUpColor: c.up, wickDownColor: c.down, priceFormat: num }, 0);
  const bands = new LevelBands();          // 가격대 후보 띠·이름표
  candle.attachPrimitive(bands);
  const mas = MA_DEFS.map(d => chart.addSeries(LWC.LineSeries, {
    color: d.color, lineWidth: d.width, priceLineVisible: false, lastValueVisible: false, crosshairMarkerVisible: false }, 0));
  const vol = withVol ? chart.addSeries(LWC.HistogramSeries, {
    priceFormat: { type: 'custom', minMove: 1, formatter: fmtTv }, priceLineVisible: false, lastValueVisible: false }, 1) : null;
  const fp = withVol ? 2 : 1;               // 누적 선 칸
  const flows = withFlow ? FLOW.map(f => chart.addSeries(LWC.LineSeries, {
    color: f.color, lineWidth: 2, priceLineVisible: false, crosshairMarkerVisible: false,
    priceFormat: { type: 'custom', minMove: 1, formatter: fmtEok } }, fp)) : null;
  const panes = chart.panes();
  if (withVol && panes[1]) panes[1].setHeight(70);
  if (withFlow && panes[fp]) panes[fp].setHeight(120);
  return { chart, candle, mas, vol, flows, c, bands, lines: [] };
}

export function initIndexCharts() {
  const wrap = document.getElementById('mkt-ix');
  if (!wrap || !LWC) return;
  let tf = 'D';
  const charts = {};
  const levelDefs = { KOSPI: [], KOSDAQ: [] };   // 가격대 후보에서 체크한 것 (차트를 다시 만들어도 유지)
  function applyLevels(code) {
    const ch = charts[code];
    if (!ch) return;
    for (const l of ch.lines) ch.candle.removePriceLine(l);
    ch.lines = [];
    const defs = levelDefs[code];
    ch.bands.setBands(defs.filter(d => d.band && d.hi > d.lo).map(d => ({ lo: d.lo, hi: d.hi, color: d.band })));
    ch.bands.setLabels(defs.filter(d => d.title).map(d => ({ price: d.hi, text: d.title, color: d.color, desc: d.desc })));
    for (const d of defs) {
      const one = d.hi === d.lo;
      ch.lines.push(ch.candle.createPriceLine({ price: d.hi, color: d.color, lineWidth: one ? 2 : 1,
        lineStyle: LWC.LineStyle.Dashed, axisLabelVisible: true, title: '' }));
      if (!one) ch.lines.push(ch.candle.createPriceLine({ price: d.lo, color: d.color, lineWidth: 1,
        lineStyle: LWC.LineStyle.Dashed, axisLabelVisible: false, title: '' }));
    }
  }

  async function load(code) {
    const box = wrap.querySelector(`[data-ix="${code}"]`);
    const info = box.querySelector('.ix-info');
    let d;
    try {
      const r = await fetch(`/api/market/index-chart?code=${code}&tf=${tf}`);
      d = r.ok ? await r.json() : null;
    } catch { d = null; }
    if (!d || !d.bars.length) {
      box.querySelector('.ix-chart').innerHTML = '<div class="ix-empty">지수 데이터가 아직 없습니다 — 저녁 배치 \'지수\' 단계(설정 › 배치·수집 [다시 받기])가 한 번 돌면 보입니다.</div>';
      info.textContent = '';
      return;
    }
    if (charts[code]) charts[code].chart.remove();
    const bars = d.bars;
    const hasFlow = bars.some(b => b.f != null);
    const ch = charts[code] = makeChart(box, bars.some(b => b.tv), hasFlow);   // 거래대금·수급이 아직 없으면 그 칸 없이
    box.querySelector('.ix-chart').classList.toggle('with-flow', hasFlow);
    renderFlowTable(box.querySelector('.ix-flow'), d.flow_table);
    ch.candle.setData(bars.map(b => {
      const x = { time: ymd(b.date), open: b.open, high: b.high, low: b.low, close: b.close };
      if (b.live) Object.assign(x, { color: ch.c.muted, wickColor: ch.c.muted, borderColor: ch.c.muted });   // 장중 잠정
      return x;
    }));
    MA_DEFS.forEach((m, i) => ch.mas[i].setData(ma(bars, m.period)));
    applyLevels(code);
    if (ch.vol) ch.vol.setData(bars.map((b, i) => b.tv ? {
      time: ymd(b.date), value: b.tv / 1e8,
      color: (b.close >= (i ? bars[i - 1].close : b.close) ? ch.c.up : ch.c.down) + '88' } : null).filter(Boolean));
    // 캔들 개수 칸 ↔ 보이는 범위 (종목상세 chart.js applyCandleCount·onRangeChanged 와 같은 식)
    const cnt = box.querySelector('.ix-count');
    const ts = ch.chart.timeScale();
    // 누적 선 = 화면에 보이는 첫 봉부터 더해 감 (그 앞은 음수로 이어짐) — 밀거나 개수를 바꾸면 다시 계산
    let cumFrom = -1, cumTimer = null;
    const setCum = (from) => {
      if (!ch.flows || from === cumFrom) return;
      cumFrom = from;
      FLOW.forEach((f, j) => {
        let acc = 0;
        const pts = bars.map(b => ({ time: ymd(b.date), v: b[f.k] }));
        const base = pts.slice(0, from).reduce((a, p) => a + (p.v || 0), 0);
        ch.flows[j].setData(pts.filter(p => p.v != null).map(p => ({ time: p.time, value: (acc += p.v) - base })));
      });
    };
    ts.subscribeVisibleLogicalRangeChange((r) => {
      if (!r) return;
      const from = Math.max(0, Math.ceil(r.from)), to = Math.min(bars.length - 1, Math.floor(r.to));
      cnt.value = Math.max(1, to - from + 1);
      clearTimeout(cumTimer);
      cumTimer = setTimeout(() => setCum(from), 80);
    });
    setCum(0);
    cnt.max = bars.length;
    const showLast = (n) => {               // 최근 n개
      n = Math.min(Math.max(2, n), bars.length);
      ts.setVisibleLogicalRange({ from: bars.length - n - 0.5, to: bars.length - 0.5 });
    };
    cnt.onchange = () => {                  // 숫자 넣기 = 지금 화면 가운데를 두고 확대·축소
      zoomBack = null;
      const n = Math.min(Math.max(2, parseInt(cnt.value, 10) || 2), bars.length);
      const r = ts.getVisibleLogicalRange();
      const mid = r ? (r.from + r.to) / 2 : bars.length - 1;
      let from = Math.round(mid - n / 2) - 0.5, to = from + n;   // 봉 경계에 맞춰 딱 n개
      if (from < -0.5) { from = -0.5; to = from + n; }
      if (to > bars.length - 0.5) { to = bars.length - 0.5; from = to - n; }
      ts.setVisibleLogicalRange({ from, to });
    };
    // 처음 = 기본 봉 간격으로 들어가는 개수, 데이터가 그보다 적으면(월봉 등) 있는 봉 전부를 화면 가득
    // (종목상세 applyCandleCount 가 개수를 봉 수로 자르는 것과 같음 — 왼쪽 빈 칸 없이)
    const fit = () => {
      const r = ts.getVisibleLogicalRange();
      showLast(r ? Math.round(r.to - r.from) : 120);
    };
    fit();
    setTimeout(fit, 600);                   // autoSize 가 크기를 늦게 잡으므로 한 번 더 (종목상세와 같이 600ms)
    let zoomBack = null;                    // 더블클릭 확대 전 개수
    box.querySelector('.ix-chart').ondblclick = () => {
      if (zoomBack == null) { zoomBack = parseInt(cnt.value, 10) || 120; showLast(ZOOM6[tf]); }
      else { showLast(zoomBack); zoomBack = null; }
    };
    const last = bars[bars.length - 1], prev = bars[bars.length - 2];
    const chg = prev ? (last.close / prev.close - 1) * 100 : null;
    info.innerHTML = `<b class="${chg > 0 ? 'plus' : chg < 0 ? 'minus' : ''}">${last.close.toLocaleString('ko-KR', { maximumFractionDigits: 2 })}`
      + (chg != null ? ` ${chg > 0 ? '+' : ''}${chg.toFixed(2)}%` : '') + '</b>'
      + `<span>${d.live ? '장중(잠정) · ' : ''}확정 ${ymd(d.last_final || last.date)}</span>`
      + (hasFlow ? '' : '<span class="ix-warn" title="시장 수급(index_flows)이 비어 있음 — 설정 › 배치·수집 \'시장 수급\' [다시 받기] 또는 cli index-flow-batch (처음 20~30분)">수급 아직 없음 — 시장 수급 배치 필요</span>')
      + (ch.vol ? '' : '<span class="ix-warn" title="시장별 거래대금 합(index_tv)이 비어 있음 — 설정 › 배치·수집 \'지수\' [다시 받기] 또는 cli index-batch 를 한 번 돌리면 아래 막대가 생김">거래대금 아직 없음 — 지수 배치 필요</span>');
  }

  // 표: 주체 3줄 × (최근 10거래일 | 누적 5·20·60일). 좁은 화면은 표 안에서 옆으로 밀기, 처음엔 오른쪽(최근) 끝
  // 표: 주체 3줄 × (날짜별 — 폭에 들어가는 만큼, 최근이 오른쪽 | 누적 5·20·60일), 표 폭 = 칸 폭 100%
  const flowTables = new Map();          // el → 표 데이터 (폭이 바뀌면 다시 맞춤)
  function renderFlowTable(el, t) {
    if (!t || !t.days.length) { el.innerHTML = ''; flowTables.delete(el); return; }
    flowTables.set(el, t);
    const cell = (v) => `<td class="${v > 0 ? 'plus' : v < 0 ? 'minus' : ''}">${v > 0 ? '+' : ''}${Math.round(v).toLocaleString('ko-KR')}</td>`;
    const sum = (v, first) => v == null ? `<td class="ix-sum${first ? ' ix-sep' : ''}">-</td>`
      : `<td class="ix-sum${first ? ' ix-sep' : ''} ${v > 0 ? 'plus' : v < 0 ? 'minus' : ''}">${fmtEok(v)}</td>`;
    const ns = [5, 20, 60];
    const draw = (days) => {
      let h = '<table><thead><tr><th class="ix-who">억원</th>'
        + days.map(x => `<th>${x.date.slice(4, 6)}.${x.date.slice(6, 8)}</th>`).join('')
        + ns.map((n, j) => `<th class="ix-sum${j ? '' : ' ix-sep'}">${n}일</th>`).join('') + '</tr></thead><tbody>';
      FLOW.forEach((f, k) => {
        h += `<tr><td class="ix-who"><i style="background:${f.color}"></i>${f.name}</td>`
          + days.map(x => cell(x.v[k])).join('')
          + ns.map((n, j) => sum(t.sums[n] ? t.sums[n][k] : null, !j)).join('') + '</tr>';
      });
      el.innerHTML = h + '</tbody></table>';
    };
    // 날짜 칸 수 = 폭에 들어가는 만큼 (최소 1일, 그래도 넘치면 표 안에서 옆으로). 다 그려 보고 넘치면 오래된 날부터 뺌
    let n = t.days.length;
    draw(t.days);
    const tbl = el.querySelector('table');
    tbl.style.width = 'auto';
    if (tbl.scrollWidth > el.clientWidth) {
      const per = (tbl.scrollWidth - [...tbl.rows[0].cells].filter(c => c.classList.contains('ix-sum') || c.classList.contains('ix-who'))
        .reduce((a, c) => a + c.offsetWidth, 0)) / n;                       // 날짜 칸 하나 폭
      n = Math.max(1, n - Math.ceil((tbl.scrollWidth - el.clientWidth) / per));
      draw(t.days.slice(-n));
      const t2 = el.querySelector('table');
      while (n > 1 && t2.scrollWidth > el.clientWidth) {                    // 어림이 모자라면 하나씩 더
        n -= 1; draw(t.days.slice(-n));
        if (el.querySelector('table').scrollWidth <= el.clientWidth) break;
      }
    }
    el.scrollLeft = el.scrollWidth;
  }
  // 창 폭이 바뀌면 표 날짜 칸 수 다시 맞춤
  let rsTimer = null;
  window.addEventListener('resize', () => {
    clearTimeout(rsTimer);
    rsTimer = setTimeout(() => flowTables.forEach((t, el) => renderFlowTable(el, t)), 150);
  });

  const legend = MA_DEFS.map(m => `<i style="background:${m.color}"></i>${m.period}`).join('');
  wrap.querySelector('.ix-legend').innerHTML = `이동평균 ${legend}<em>아래 막대 = 시장 거래대금 합 · 맨 아래 선 = 외국인·기관·개인 누적 순매수(화면 첫날부터)</em>`;
  wrap.querySelector('.ix-tf').addEventListener('click', (e) => {
    const b = e.target.closest('[data-tf]');
    if (!b || b.dataset.tf === tf) return;
    tf = b.dataset.tf;
    wrap.querySelectorAll('.ix-tf [data-tf]').forEach(x => x.classList.toggle('active', x.dataset.tf === tf));
    ['KOSPI', 'KOSDAQ'].forEach(load);
  });
  window.addEventListener('trp-theme-changed', () => ['KOSPI', 'KOSDAQ'].forEach(load));
  ['KOSPI', 'KOSDAQ'].forEach(load);

  // 가격대 후보 (접힘) — 종목상세 stock/levels.js 를 그대로, 지수 주소·단위만 바꿔서
  for (const code of ['KOSPI', 'KOSDAQ']) {
    const box = wrap.querySelector(`[data-ix="${code}"]`);
    const sec = box.querySelector('.ix-lv');
    if (!sec) continue;
    const el = box.querySelector('.ix-chart');
    const lv = initLevels({ setLevels(defs) { levelDefs[code] = defs || []; applyLevels(code); } }, {
      section: sec, body: sec.querySelector('.ix-lv-body'), meta: sec.querySelector('.ix-lv-meta'),
      url: (c) => `/api/market/index-levels?code=${c}`, marksUrl: (c) => `/api/stocks/${c}/level-marks`,
      unit: '', nowLabel: '현재 지수', gotoEl: box });
    lv.loadStock(code);
    // 이름표 누르면 근거 상자 (종목상세 chart.js 와 같음)
    let pop = null;
    el.addEventListener('click', (e) => {
      if (e.target.closest('.lv-pop')) return;
      if (pop) { pop.remove(); pop = null; }
      const ch = charts[code];
      if (!ch) return;
      const r = el.getBoundingClientRect();
      const x = e.clientX - r.left, y = e.clientY - r.top;
      const l = ch.bands.hitLabel(x, y);
      if (!l || !l.desc) return;
      const esc = (t) => String(t ?? '').replace(/[&<>"']/g, k => ({ '&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;', "'": '&#39;' }[k]));
      pop = document.createElement('div');
      pop.className = 'lv-pop';
      pop.innerHTML = `<button type="button" class="lv-pop-x" aria-label="닫기">×</button><b style="color:${esc(l.color)}">${esc(l.desc.head)}</b>`
        + l.desc.lines.filter(Boolean).map(t => `<p>${esc(t)}</p>`).join('');
      pop.style.left = `${Math.min(x + 6, r.width - 340)}px`;
      pop.style.top = `${y + 10}px`;
      pop.querySelector('.lv-pop-x').onclick = (ev) => { ev.stopPropagation(); pop.remove(); pop = null; };
      el.appendChild(pop);
    });
  }
}
