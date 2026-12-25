// 캔들차트 모듈 (lightweight-charts v5)
// M2: 캔들 + 이평(5/10/20/60) + 최고/최저 마커 + 거래대금/ATR14 패널 + 캔들개수↔줌
// M3: 십자선 툴팁(N/2N 손절) + 추세선 3종
// M4: 전체추세 배경색 (trend110 기반 구간 배경)
import { TrendBackground } from './trend_bg.js?v=21';
import { LevelBands } from './level_bands.js?v=4';

const LWC = window.LightweightCharts;

// 전체추세 배경 색상 (테마별, 반투명 — 캔들 가리지 않게)
function trendBgColors() {
  const dark = document.documentElement.dataset.theme === 'dark';
  return dark
    ? { up: 'rgba(255,82,82,0.14)', down: 'rgba(46,158,79,0.16)' }
    : { up: 'rgba(229,46,46,0.10)', down: 'rgba(46,158,79,0.10)' };
}

const MA_DEFS = [
  { period: 5,  color: '#ff66a3', width: 1 },
  { period: 10, color: '#448aff', width: 1 },
  { period: 20, color: '#e6a700', width: 2 },
  { period: 60, color: '#2e9e4f', width: 1 },
];

function cssVar(name) {
  return getComputedStyle(document.documentElement).getPropertyValue(name).trim();
}

export function initChart(container) {
  let chart = null;
  let candleSeries = null, volumeSeries = null, atrSeries = null;
  let maSeries = {};          // period -> series
  let markersApi = null;
  let bars = [];              // 서버 응답 (시간순)
  let totalBars = 0;          // 서버 보유 전체 개수
  let maVisible = { 5: true, 10: true, 20: true, 60: true };
  // 볼린저 밴드 (2026-12-25): 봉 20개 이평 ± 2 표준편차, 위·아래 띠만 (중심선 = 20 이평). 켜기 상태는 브라우저에 기억
  const BB_N = 20, BB_K = 2;
  let bbSeries = [];
  let bbVisible = localStorage.getItem('trp-bb') === '1';
  const barIndexByTime = new Map();  // time 문자열 → bars 인덱스 (툴팁용)
  let trendSeries = [];              // 추세선 3종 LineSeries
  let trendVisible = false;
  let trendBg = null;                // 전체추세 배경 프리미티브
  let fullTrendVisible = false;
  let hiLine = null, loLine = null;  // 고점/저점 수평선 (priceLine)
  let extremeVisible = { hi: false, lo: false };
  let mode = 'daily';  // 'daily' | 'weekly' | 'monthly' | 'minute'
  let volInEok = false;  // 거래대금 패널 값 단위: true=억 단위, false=주식수
  let pctBadgeEl = null;  // Y축 배지(종가+전일대비%) HTML 오버레이
  // 가격대 후보에서 체크한 선·띠 (stock/levels.js → setLevels). 모드(일·주·월·분봉)를 바꿔도 유지
  let levelDefs = [];          // [{ lo, hi, color, band, title }]
  let levelBands = null, levelLineObjs = [];

  const countInput = document.getElementById('candle-count');

  function toTime(dateStr) {
    if (mode === 'minute') {
      // YYYYMMDDHHMM → UTCTimestamp(초). 단일 시간대 가정, 표시값 그대로 사용.
      const y = +dateStr.slice(0, 4), mo = +dateStr.slice(4, 6) - 1,
            d = +dateStr.slice(6, 8);
      const h = +dateStr.slice(8, 10), mi = +dateStr.slice(10, 12);
      return Math.floor(Date.UTC(y, mo, d, h, mi) / 1000);
    }
    // YYYYMMDD → 'YYYY-MM-DD'
    return `${dateStr.slice(0, 4)}-${dateStr.slice(4, 6)}-${dateStr.slice(6, 8)}`;
  }

  // 툴팁용 표시 문자열 (분봉: 'YYYY-MM-DD HH:mm', 일봉: 'YYYY-MM-DD')
  // 팁 날짜 = yyyy-mm-dd (분봉은 시각까지) (2026-12-26)
  function displayTime(dateStr) {
    const ymd = `${dateStr.slice(0, 4)}-${dateStr.slice(4, 6)}-${dateStr.slice(6, 8)}`;
    if (mode === 'minute') return `${ymd} ${dateStr.slice(8, 10)}:${dateStr.slice(10, 12)}`;
    return ymd;
  }

  // 차트 높이: 보통 860px, '차트만 보기'(매일 점검 📈 창, body.chart-only)는 창 높이에 맞춤 — 거래대금·ATR 칸까지 보이게
  function fitHeight() {
    if (!document.body.classList.contains('chart-only')) return '860px';
    const top = container.getBoundingClientRect().top;
    return `${Math.max(420, Math.floor(window.innerHeight - top - 12))}px`;
  }
  if (document.body.classList.contains('chart-only')) {
    window.addEventListener('resize', () => { container.style.height = fitHeight(); });
  }

  function colors() {
    return {
      up: cssVar('--up'), down: cssVar('--down'),
      text: cssVar('--text2'), border: cssVar('--border'),
      panel: cssVar('--panel'), accent: cssVar('--accent'),
    };
  }

  function build() {
    const c = colors();
    // 이전 차트 인스턴스를 명시적으로 폐기 (안 하면 내부 이벤트 리스너가
    // 남아서 새 차트의 휠/드래그 줌·팬과 충돌 — 분봉 전환 시 줌이 안 먹히던 원인)
    if (chart) { chart.remove(); chart = null; }
    container.innerHTML = '';
    hiLine = null; loLine = null;  // 재빌드 시 이전 수평선 참조 초기화
    livePill = null;               // innerHTML 비우기로 DOM이 날아갔으므로 재생성
    container.style.height = fitHeight();
    // autoSize 사용. 단, 반드시 컨테이너가 "보이는 상태"에서만 build()를
    // 호출해야 한다 (숨김 상태에서 만들면 내부 캔버스가 300px 고정으로
    // 태어나 이후 resize로도 안 늘어나 오른쪽에 빈 공간이 생김 —
    // 그래서 차트는 페이지 로드 시가 아니라 첫 종목 선택 시 생성).
    chart = LWC.createChart(container, {
      autoSize: true,
      layout: { background: { color: c.panel }, textColor: c.text,
                panes: { separatorColor: '#000000',
                         separatorHoverColor: '#000000' } },
      grid: { vertLines: { color: c.border }, horzLines: { color: c.border } },
      // 십자선 날짜는 아래 시간축 라벨 대신 봉 옆 설명 팁에 (2026-12-26)
      crosshair: { mode: LWC.CrosshairMode.Normal, vertLine: { labelVisible: false } },
      timeScale: { borderColor: c.border, rightOffset: 0,
                   timeVisible: mode === 'minute', secondsVisible: false },
      rightPriceScale: { borderColor: c.border },
      // 세로 터치드래그는 차트가 먹지 않고 페이지 스크롤로 넘어가게.
      // (모바일에서 차트 아래 투자자별 매매동향을 보려고 스크롤할 때
      //  차트 Y축 스케일이 바뀌며 안 넘어가던 문제 — 사양상 상하는 자동스케일)
      handleScroll: { vertTouchDrag: false },
    });

    const wonFormat = {
      type: 'custom', minMove: 1,
      formatter: (p) => Math.round(p).toLocaleString('ko-KR'),
    };

    candleSeries = chart.addSeries(LWC.CandlestickSeries, {
      upColor: c.up, downColor: c.down,
      borderUpColor: c.up, borderDownColor: c.down,
      wickUpColor: c.up, wickDownColor: c.down,
      priceFormat: wonFormat,
      // 마지막값 가격 배지는 끔 (아래 변동% 배지와 같은 자리에 겹침).
      // 가격 점선(빨간 dotted)은 유지.
      lastValueVisible: false,
    }, 0);

    // Y축 배지: 화면 오른쪽 끝봉의 종가(위, 박스) + 전일 종가 대비 변동%(아래).
    // 키움 HTS와 동일한 형태. HTML 오버레이로 그려 updatePctBadge가 위치/값 갱신.
    container.style.position = 'relative';
    pctBadgeEl = document.createElement('div');
    pctBadgeEl.className = 'lastbar-badge';
    pctBadgeEl.style.display = 'none';
    container.appendChild(pctBadgeEl);

    // 전체추세 배경 프리미티브 (캔들 뒤에 구간 배경)
    trendBg = new TrendBackground(trendBgColors);
    candleSeries.attachPrimitive(trendBg);
    levelBands = new LevelBands();
    candleSeries.attachPrimitive(levelBands);
    levelLineObjs = [];
    trendBg.setVisible(fullTrendVisible);

    for (const def of MA_DEFS) {
      maSeries[def.period] = chart.addSeries(LWC.LineSeries, {
        color: def.color, lineWidth: def.width,
        priceLineVisible: false, lastValueVisible: false,
        crosshairMarkerVisible: false,
      }, 0);
    }

    bbSeries = [0, 1].map(() => chart.addSeries(LWC.LineSeries, {
      color: 'rgba(124, 92, 214, 0.75)', lineWidth: 2, lineStyle: 2,
      priceLineVisible: false, lastValueVisible: false, crosshairMarkerVisible: false,
    }, 0));

    volumeSeries = chart.addSeries(LWC.HistogramSeries, {
      // 거래대금 값은 "억 단위로 나눠서" 시리즈에 넣는다 (setData 참조).
      // lightweight-charts 는 가격축 폭을 표시 문자열이 아니라 원시 숫자의
      // 자릿수 기준으로 잡아서, 400억을 40,000,000,000 그대로 넣으면 축이
      // 11자리 폭으로 벌어져 캔들 패널 오른쪽에 빈 공간이 생긴다(일봉 여백
      // 문제의 원인 — ?debug=1 변인테스트 B1(108px) vs B3(52px)로 확인).
      priceFormat: {
        type: 'custom', minMove: 0.01,
        formatter: (v) => {
          if (!volInEok) return Math.round(v).toLocaleString('ko-KR');  // 주식수
          if (v >= 10000) return (v / 10000).toFixed(1) + '조';
          if (v >= 1) return Math.round(v).toLocaleString('ko-KR') + '억';
          return v.toFixed(1) + '억';
        },
      },
      priceLineVisible: false, lastValueVisible: false,
    }, 1);

    atrSeries = chart.addSeries(LWC.LineSeries, {
      color: '#ff8c00', lineWidth: 1,
      priceLineVisible: false, lastValueVisible: false,
      priceFormat: wonFormat,
    }, 2);

    // 추세선 3종 (메인 pane, 실선)
    //  라인1=짙은 파랑, 라인2=연한 파랑, 라인3(추세선)=빨강
    const TREND_STYLES = [
      { color: '#0d3b8f' },  // 라인1
      { color: '#7fb3ff' },  // 라인2
      { color: '#e52e2e' },  // 라인3 (추세)
    ];
    trendSeries = TREND_STYLES.map((st) => chart.addSeries(LWC.LineSeries, {
      color: st.color, lineWidth: 2, lineStyle: LWC.LineStyle.Solid,
      priceLineVisible: false, lastValueVisible: false,
      crosshairMarkerVisible: false,
    }, 0));

    // pane 높이는 stretchFactor(상대 비율)로 분배됨. setHeight는 무시되므로 사용 안 함.
    // 캔들 : 거래대금 : ATR = 5 : 1 : 1
    const panes = chart.panes();
    if (panes[0]) panes[0].setStretchFactor(5);
    if (panes[1]) panes[1].setStretchFactor(1);
    if (panes[2]) panes[2].setStretchFactor(1);
    

    chart.timeScale().subscribeVisibleLogicalRangeChange(onRangeChanged);
    chart.subscribeCrosshairMove(onCrosshairMove);
  }

  // ---- 십자선 툴팁 (날짜/OHLC/ATR14 N/ 손절가 N·2N) ----

  function ensureTooltip() {
    let tip = container.querySelector('.chart-tooltip');
    if (!tip) {
      tip = document.createElement('div');
      tip.className = 'chart-tooltip';
      container.appendChild(tip);
    }
    return tip;
  }

  function onCrosshairMove(param) {
    const tip = ensureTooltip();
    if (!param.point || !param.time || param.point.x < 0 || param.point.y < 0) {
      tip.style.display = 'none';
      return;
    }
    const idx = barIndexByTime.get(param.time);
    if (idx == null) { tip.style.display = 'none'; return; }
    const b = bars[idx];
    const cur = bars[bars.length - 1].close;  // 현재가 = 최신 종가
    const n = b.atr14;
    const c = colors();

    const pct = (price) => ((price - cur) / cur * 100).toFixed(2);
    let stopHtml = '<div class="tt-muted">ATR14(N): 데이터 부족</div>';
    if (n != null) {
      const s1 = Math.round(cur - n), s2 = Math.round(cur - 2 * n);
      stopHtml =
        `<div>ATR14 [N]: <b>${Math.round(n).toLocaleString()}</b></div>` +
        `<div class="tt-accent">-1N 손절: ${s1.toLocaleString()} (${pct(s1)}%)</div>` +
        `<div class="tt-accent">-2N 손절: ${s2.toLocaleString()} (${pct(s2)}%)</div>`;
    }
    // 변동%: 전일(직전 봉) 종가 대비. 시/고/저/종 모두 표시 (첫 봉은 '-')
    const prevClose = idx > 0 ? bars[idx - 1].close : null;
    const chg = (price) => {
      if (!prevClose) return '-';
      const p = ((price - prevClose) / prevClose * 100).toFixed(2);
      return `${p > 0 ? '+' : ''}${p}%`;
    };
    // 종가 등락%: 굵게 + 상승 빨강 / 하락 파랑
    const chgStrong = (price) => {
      if (!prevClose) return '-';
      const p = (price - prevClose) / prevClose * 100;
      const cls = p > 0 ? 'tt-up' : p < 0 ? 'tt-down' : '';
      return `<b class="${cls}">${p > 0 ? '+' : ''}${p.toFixed(2)}%</b>`;
    };
    // 거래대금 (분봉 등 거래대금 없는 데이터는 거래량으로 대체)
    const tv = b.trade_value || 0;
    const volHtml = tv > 0
      ? `<div>거래대금 <b>${tv >= 1e12 ? (tv / 1e12).toFixed(1) + '조'
          : Math.round(tv / 1e8).toLocaleString() + '억'}</b></div>`
      : `<div>거래량 <b>${(b.volume || 0).toLocaleString()}</b></div>`;
    tip.innerHTML =
      `<div class="tt-date">${displayTime(b.date)}</div>` +
      `<div>시 ${b.open.toLocaleString()} (${chg(b.open)}) ` +
      `고 ${b.high.toLocaleString()} (${chg(b.high)})</div>` +
      `<div>저 ${b.low.toLocaleString()} (${chg(b.low)}) ` +
      `종 <b>${b.close.toLocaleString()}</b> (${chgStrong(b.close)})</div>` +
      volHtml +
      stopHtml;
    tip.style.display = 'block';
    // 봉 바로 옆에 (2026-12-26): 커서 오른쪽 16px, 화면 오른쪽 절반이면 왼쪽으로. 위아래는 커서 높이, 차트 밖으로 안 나가게
    const w = container.clientWidth, h = container.clientHeight;
    let axisW = 60;
    try { axisW = chart.priceScale('right').width() || 60; } catch {}
    const tw = tip.offsetWidth, th = tip.offsetHeight;
    let x = param.point.x > (w - axisW) / 2 ? param.point.x - tw - 16 : param.point.x + 16;
    x = Math.max(4, Math.min(x, w - axisW - tw - 4));
    const y = Math.max(4, Math.min(param.point.y - th / 2, h - th - 4));
    tip.style.left = `${x}px`;
    tip.style.right = 'auto';
    tip.style.top = `${y}px`;
  }

  // ---- 데이터 ----

  function setData(newBars, total) {
    bars = newBars;
    totalBars = total;
    const c = colors();

    barIndexByTime.clear();
    bars.forEach((b, i) => barIndexByTime.set(toTime(b.date), i));

    candleSeries.setData(bars.map(b => ({
      time: toTime(b.date), open: b.open, high: b.high,
      low: b.low, close: b.close,
    })));

    // 거래대금이 있으면 억 단위로 축소해서 사용 (축 폭이 자릿수로 벌어지는 것 방지),
    // 없으면(분봉 등) 주식수 그대로. 포맷터가 volInEok 로 단위를 구분해 표시.
    volInEok = bars.some(b => b.trade_value > 0);
    volumeSeries.setData(bars.map(b => ({
      time: toTime(b.date),
      value: volInEok ? (b.trade_value || 0) / 1e8 : b.volume,
      color: b.close >= b.open ? c.up : c.down,
    })));

    atrSeries.setData(bars.filter(b => b.atr14 != null).map(b => ({
      time: toTime(b.date), value: b.atr14,
    })));

    if (trendBg) trendBg.setBars(bars, toTime);  // 전체추세 배경 밴드 갱신

    for (const def of MA_DEFS) {
      maSeries[def.period].setData(
        maVisible[def.period] ? movingAverage(bars, def.period) : []);
    }

    drawBollinger();

    // setData 직후 onRangeChanged 가 칸 값을 화면 폭 기준 개수(기본 봉 간격 — 넓은 화면 약 212)로 채움 → 그 개수 유지
    const desired = parseInt(countInput.value, 10) || 120;
    applyCandleCount(desired);
    // autoSize가 표시 직후 비동기로 크기를 잡으므로 한 번 더 보정
    setTimeout(() => {
      applyCandleCount(desired);
      updateExtremeMarkers();
      updateExtremeLines();
      updatePctBadge();
      updateTrendLines();
      if (location.search.includes('debug')) _debugOverlay();  // ?debug=1
    }, 600);
    updateExtremeMarkers();
    updateExtremeLines();
    updatePctBadge();
    updateTrendLines();
    applyLevels();
  }

  // [임시] ?debug=1 로 열면 실제 레이아웃 수치를 화면에 표시 (원인 확인 후 제거)
  function _debugOverlay() {
    // 구조를 눈으로 볼 수 있게 색 테두리 표시:
    // 파랑=컨테이너, 초록점선=차트테이블, 빨강=셀(축·pane), 주황=캔버스
    if (!document.getElementById('trp-dbg-css')) {
      const s = document.createElement('style');
      s.id = 'trp-dbg-css';
      s.textContent = `
        #chart-container { outline: 3px solid blue; }
        #chart-container table { outline: 3px dashed green; }
        #chart-container td { outline: 2px solid red; }
        #chart-container canvas { outline: 1px solid orange; }
      `;
      document.head.appendChild(s);
    }
    let b = document.getElementById('trp-dbg2');
    if (!b) {
      b = document.createElement('div');
      b.id = 'trp-dbg2';
      b.style.cssText = 'position:fixed;top:60px;left:4px;right:4px;z-index:9999;' +
        'background:#000;color:#0f0;font-size:11px;padding:6px;border-radius:4px;' +
        'opacity:.92;font-family:monospace;white-space:pre-wrap;word-break:break-all;';
      document.body.appendChild(b);
    }
    const sec = container.closest('section');
    const root = container.querySelector('.tv-lightweight-charts');
    const table = root && root.querySelector('table');
    const rows = table ? [...table.querySelectorAll('tr')].map(tr =>
      [...tr.children].map(td => Math.round(td.getBoundingClientRect().width)).join(',')
    ) : [];
    const cvs = root ? [...root.querySelectorAll('canvas')].map(c =>
      `${c.width}/${Math.round(c.getBoundingClientRect().width)}`) : [];
    // 뷰포트(device-width)보다 넓은 "최소폭 범인" 후보 찾기
    const devW = Math.round(screen.width);
    const offenders = [];
    document.querySelectorAll('body *').forEach(el => {
      if (el.closest('#trp-dbg2') || el.closest('.tv-lightweight-charts')) return;
      const w = Math.max(el.scrollWidth, Math.round(el.getBoundingClientRect().width));
      if (w > devW + 30) {
        const name = el.tagName.toLowerCase() +
          (el.id ? '#' + el.id : '') +
          (el.className && typeof el.className === 'string'
            ? '.' + el.className.split(' ')[0] : '');
        offenders.push({ name, w, depth: (function d(e){let n=0;while(e.parentElement){n++;e=e.parentElement;}return n;})(el) });
      }
    });
    offenders.sort((a, b) => b.depth - a.depth);  // 깊은(구체적) 요소 우선
    const offTxt = offenders.slice(0, 8).map(o => `${o.name}:${o.w}`).join('\n  ');
    b.textContent =
      `vw:${window.innerWidth} doc:${document.documentElement.scrollWidth} ` +
      `devW:${devW} dpr:${devicePixelRatio}\n` +
      `viewportMeta:${document.querySelector('meta[name=viewport]')?.content || '없음'}\n` +
      `sec:${sec ? Math.round(sec.getBoundingClientRect().width) : '-'} ` +
      `cont:${container.clientWidth} root:${root ? Math.round(root.getBoundingClientRect().width) : '-'} ` +
      `tbl:${table ? Math.round(table.getBoundingClientRect().width) : '-'}\n` +
      `rows:[${rows.join(' | ')}]\n` +
      `canvas(attr/css): ${cvs.join('  ')}\n` +
      `넓은요소(>${devW + 30}px):\n  ${offTxt || '없음'}`;
    _debugVariants(b);
  }

  // [임시] 실제 데이터로 구성요소를 하나씩 추가한 미니차트 4개를 만들어
  // 각각의 축 폭을 비교 → 축을 넓히는 범인 특정 (?debug=1 전용)
  async function _debugVariants(box) {
    if (document.getElementById('trp-dbg-var') || !bars.length) return;
    const host = document.createElement('div');
    host.id = 'trp-dbg-var';
    host.style.cssText = 'position:relative;';
    container.parentElement.appendChild(host);

    const range = chart ? chart.timeScale().getVisibleLogicalRange() : null;
    const axisW = (div) => {
      const tr = div.querySelector('table tr');
      return tr ? Math.round(tr.lastElementChild.getBoundingClientRect().width) : -1;
    };
    const wonF = { type: 'custom', minMove: 1,
      formatter: (p) => Math.round(p).toLocaleString('ko-KR') };
    const eokF = { type: 'custom', minMove: 1,
      formatter: (v) => v >= 1e12
        ? ((v / 1e12 >= 10 ? Math.round(v / 1e12).toLocaleString('ko-KR')
                           : (v / 1e12).toFixed(1)) + '조')
        : v >= 1e8 ? `${Math.round(v / 1e8).toLocaleString('ko-KR')}억`
                   : Math.round(v).toLocaleString('ko-KR') };
    const candleData = bars.map(bb => ({ time: toTime(bb.date), open: bb.open,
      high: bb.high, low: bb.low, close: bb.close }));
    const volData = bars.map(bb => ({ time: toTime(bb.date),
      value: bb.trade_value || bb.volume }));
    const atrData = bars.filter(bb => bb.atr14 != null)
      .map(bb => ({ time: toTime(bb.date), value: bb.atr14 }));

    async function variant(name, setup) {
      const div = document.createElement('div');
      div.style.cssText = 'height:120px;margin-top:4px;border:1px solid #999;';
      host.appendChild(div);
      const ch = LWC.createChart(div, { autoSize: true });
      setup(ch);
      if (range) ch.timeScale().setVisibleLogicalRange(range);
      await new Promise(r => setTimeout(r, 350));
      return `${name}:${axisW(div)}px`;
    }

    const out = [];
    out.push(await variant('A캔들만', (ch) => {
      ch.addSeries(LWC.CandlestickSeries, { priceFormat: wonF }, 0)
        .setData(candleData);
    }));
    // B 계열: 거래대금 패널이 축을 넓히는 원인을 세분화
    out.push(await variant('B1기본포맷', (ch) => {
      ch.addSeries(LWC.CandlestickSeries, { priceFormat: wonF }, 0)
        .setData(candleData);
      ch.addSeries(LWC.HistogramSeries, {
        priceLineVisible: false, lastValueVisible: false }, 1).setData(volData);
    }));
    out.push(await variant('B2억포맷(현재)', (ch) => {
      ch.addSeries(LWC.CandlestickSeries, { priceFormat: wonF }, 0)
        .setData(candleData);
      ch.addSeries(LWC.HistogramSeries, { priceFormat: eokF,
        priceLineVisible: false, lastValueVisible: false }, 1).setData(volData);
    }));
    out.push(await variant('B3값을÷1e8', (ch) => {
      ch.addSeries(LWC.CandlestickSeries, { priceFormat: wonF }, 0)
        .setData(candleData);
      ch.addSeries(LWC.HistogramSeries, {
        priceFormat: { type: 'custom', minMove: 0.01,
          formatter: (v) => v >= 10000
            ? (v / 10000).toFixed(1) + '조'
            : Math.round(v).toLocaleString('ko-KR') + '억' },
        priceLineVisible: false, lastValueVisible: false }, 1)
        .setData(volData.map(d => ({ time: d.time, value: d.value / 1e8 })));
    }));
    out.push(await variant('B4라인시리즈', (ch) => {
      ch.addSeries(LWC.CandlestickSeries, { priceFormat: wonF }, 0)
        .setData(candleData);
      ch.addSeries(LWC.LineSeries, { priceFormat: eokF,
        priceLineVisible: false, lastValueVisible: false }, 1).setData(volData);
    }));
    out.push(await variant('D+MA·추세·배경', (ch) => {
      const s = ch.addSeries(LWC.CandlestickSeries, { priceFormat: wonF }, 0);
      s.setData(candleData);
      const bg = new TrendBackground(trendBgColors);
      s.attachPrimitive(bg); bg.setBars(bars, toTime); bg.setVisible(true);
      for (const def of MA_DEFS) {
        ch.addSeries(LWC.LineSeries, { color: def.color, lineWidth: def.width,
          priceLineVisible: false, lastValueVisible: false,
          crosshairMarkerVisible: false }, 0)
          .setData(movingAverage(bars, def.period));
      }
      ch.addSeries(LWC.HistogramSeries, { priceFormat: eokF,
        priceLineVisible: false, lastValueVisible: false }, 1).setData(volData);
      ch.addSeries(LWC.LineSeries, { priceFormat: wonF,
        priceLineVisible: false, lastValueVisible: false }, 2).setData(atrData);
      const panes = ch.panes();
      if (panes[0]) panes[0].setStretchFactor(5);
      if (panes[1]) panes[1].setStretchFactor(1);
      if (panes[2]) panes[2].setStretchFactor(1);
      LWC.createSeriesMarkers(s, [{ time: candleData[Math.floor(candleData.length/2)].time,
        position: 'aboveBar', color: 'red', shape: 'arrowDown',
        text: '최고 999,999 (-99.99%)' }]);
    }));
    box.textContent += `\n미니차트 축폭 비교(본차트 rows의 축과 비교):\n  ${out.join('  ')}`;
  }

  function bollinger(data) {
    const up = [], dn = [];
    for (let i = BB_N - 1; i < data.length; i++) {
      let s = 0, s2 = 0;
      for (let k = i - BB_N + 1; k <= i; k++) { s += data[k].close; s2 += data[k].close * data[k].close; }
      const m = s / BB_N, sd = Math.sqrt(Math.max(0, s2 / BB_N - m * m));
      const time = toTime(data[i].date);
      up.push({ time, value: m + BB_K * sd });
      dn.push({ time, value: m - BB_K * sd });
    }
    return [up, dn];
  }

  function drawBollinger() {
    if (bbSeries.length !== 2) return;
    const [up, dn] = bbVisible && bars.length ? bollinger(bars) : [[], []];
    bbSeries[0].setData(up);
    bbSeries[1].setData(dn);
  }

  function movingAverage(data, period) {
    const out = [];
    let sum = 0;
    for (let i = 0; i < data.length; i++) {
      sum += data[i].close;
      if (i >= period) sum -= data[i - period].close;
      if (i >= period - 1) {
        out.push({ time: toTime(data[i].date), value: sum / period });
      }
    }
    return out;
  }

  // ---- Y축 변동% 배지 (화면 오른쪽 끝봉 종가, 전일 종가 대비) ----

  function updatePctBadge() {
    if (!pctBadgeEl || !bars.length) return;
    const hide = () => { pctBadgeEl.style.display = 'none'; };
    const range = chart.timeScale().getVisibleLogicalRange();
    if (!range) return hide();
    // 화면 오른쪽 끝봉(가장 오른쪽 보이는 봉)
    const to = Math.min(bars.length - 1, Math.floor(range.to));
    if (to < 1) return hide();
    const b = bars[to], prev = bars[to - 1];
    const y = candleSeries.priceToCoordinate(b.close);
    if (y == null) return hide();
    const p = (b.close - prev.close) / prev.close * 100;
    const col = p >= 0 ? colors().up : colors().down;
    pctBadgeEl.innerHTML =
      `<div class="lbb-price" style="background:${col}">` +
      `${Math.round(b.close).toLocaleString('ko-KR')}</div>` +
      `<div class="lbb-pct" style="color:${col}">` +
      `${p >= 0 ? '+' : ''}${p.toFixed(2)}%</div>`;
    pctBadgeEl.style.top = y + 'px';
    pctBadgeEl.style.display = 'block';
  }

  // ---- 최고/최저 마커 (보이는 범위 기준, 현재가 대비 %) ----

  function updateExtremeMarkers() {
    if (!bars.length) return;
    const range = chart.timeScale().getVisibleLogicalRange();
    if (!range) return;
    const from = Math.max(0, Math.ceil(range.from));
    const to = Math.min(bars.length - 1, Math.floor(range.to));
    if (from > to) return;

    let hiIdx = from, loIdx = from;
    for (let i = from; i <= to; i++) {
      if (bars[i].high > bars[hiIdx].high) hiIdx = i;
      if (bars[i].low < bars[loIdx].low) loIdx = i;
    }
    // 기준가 = 현재 화면의 가장 오른쪽 봉 종가 (팬/줌 시 함께 갱신)
    const cur = bars[to].close;
    const hi = bars[hiIdx].high, lo = bars[loIdx].low;
    const hiPct = ((cur - hi) / hi * 100).toFixed(2);
    const loPct = ((cur - lo) / lo * 100).toFixed(2);
    const c = colors();

    const markers = [
      { time: toTime(bars[hiIdx].date), position: 'aboveBar', color: c.up,
        shape: 'arrowDown',
        text: `최고 ${hi.toLocaleString()} (${hiPct}%)` },
      { time: toTime(bars[loIdx].date), position: 'belowBar', color: c.down,
        shape: 'arrowUp',
        text: `최저 ${lo.toLocaleString()} (${loPct}%)` },
    ];
    if (hiIdx === loIdx) markers.pop();  // 같은 봉이면 하나만

    if (markersApi) markersApi.setMarkers(markers);
    else markersApi = LWC.createSeriesMarkers(candleSeries, markers);
  }

  // ---- 가격대 후보 선·띠 ----
  function applyLevels() {
    if (!candleSeries) return;
    for (const l of levelLineObjs) candleSeries.removePriceLine(l);
    levelLineObjs = [];
    if (levelBands) levelBands.setBands(levelDefs.filter(d => d.band && d.hi > d.lo)
      .map(d => ({ lo: d.lo, hi: d.hi, color: d.band })));
    // 이름표는 왼쪽 끝(level_bands.js) — 오른쪽 최신 캔들을 가리지 않게. 오른쪽 축엔 가격만 (2026-12-19)
    if (levelBands) levelBands.setLabels(levelDefs.filter(d => d.title).map(d => ({ price: d.hi, text: d.title, color: d.color, desc: d.desc })));
    for (const d of levelDefs) {
      const one = d.hi === d.lo;
      levelLineObjs.push(candleSeries.createPriceLine({
        price: d.hi, color: d.color, lineWidth: one ? 2 : 1, lineStyle: LWC.LineStyle.Dashed,
        axisLabelVisible: true, title: '' }));
      if (!one) levelLineObjs.push(candleSeries.createPriceLine({
        price: d.lo, color: d.color, lineWidth: 1, lineStyle: LWC.LineStyle.Dashed,
        axisLabelVisible: false, title: '' }));
    }
  }

  // ---- 고점/저점 수평선 (보이는 범위 기준, 최고=빨강 / 최저=파랑) ----

  function updateExtremeLines() {
    if (!candleSeries) return;
    if (hiLine) { candleSeries.removePriceLine(hiLine); hiLine = null; }
    if (loLine) { candleSeries.removePriceLine(loLine); loLine = null; }
    if (!bars.length) return;
    const range = chart.timeScale().getVisibleLogicalRange();
    if (!range) return;
    const from = Math.max(0, Math.ceil(range.from));
    const to = Math.min(bars.length - 1, Math.floor(range.to));
    if (from > to) return;

    let hi = -Infinity, lo = Infinity;
    for (let i = from; i <= to; i++) {
      if (bars[i].high > hi) hi = bars[i].high;
      if (bars[i].low < lo) lo = bars[i].low;
    }
    if (extremeVisible.hi && hi > -Infinity) {
      hiLine = candleSeries.createPriceLine({
        price: hi, color: cssVar('--up') || '#e52e2e', lineWidth: 1,
        lineStyle: LWC.LineStyle.Solid, axisLabelVisible: true,
        title: `최고 ${Math.round(hi).toLocaleString()}`,
      });
    }
    if (extremeVisible.lo && lo < Infinity) {
      loLine = candleSeries.createPriceLine({
        price: lo, color: cssVar('--down') || '#0066cc', lineWidth: 1,
        lineStyle: LWC.LineStyle.Solid, axisLabelVisible: true,
        title: `최저 ${Math.round(lo).toLocaleString()}`,
      });
    }
  }

  // ---- 캔들 개수 ↔ 보이는 범위 동기화 ----

  let rangeDebounce = null;
  function onRangeChanged(range) {
    if (!range || !bars.length) return;
    // 실제 화면에 들어온 캔들 개수만 센다 (좌우 여백 제외)
    const from = Math.max(0, Math.ceil(range.from));
    const to = Math.min(bars.length - 1, Math.floor(range.to));
    countInput.value = Math.max(1, to - from + 1);
    clearTimeout(rangeDebounce);
    rangeDebounce = setTimeout(() => {
      updateExtremeMarkers();
      updateExtremeLines();
      updatePctBadge();
      updateTrendLines();
    }, 120);
  }

  // ---- 추세선 3종 (화면에 보이는 구간 기준) ----
  // 라인1: 첫봉 시가 → 끝봉 종가 (화면 양 끝)
  // 라인2: 화면의 최고점 ↔ 최저점을 각자의 실제 위치에 연결
  // 라인3: 라인1·2의 각 끝점 평균 연결 → 기울기로 상승/하락 판정, 항상 빨강

  function updateTrendLines() {
    if (!trendVisible || !bars.length) { clearTrend(); return; }
    const range = chart.timeScale().getVisibleLogicalRange();
    if (!range) return;
    const from = Math.max(0, Math.ceil(range.from));
    const to = Math.min(bars.length - 1, Math.floor(range.to));
    if (to - from < 1) { clearTrend(); return; }

    const t0 = toTime(bars[from].date), t1 = toTime(bars[to].date);
    // 라인1: 첫봉 시가 → 끝봉 종가
    const l1s = bars[from].open, l1e = bars[to].close;

    // 라인2: 화면 구간의 실제 최고점/최저점을 그 위치에서 연결
    let hiIdx = from, loIdx = from;
    for (let i = from; i <= to; i++) {
      if (bars[i].high > bars[hiIdx].high) hiIdx = i;
      if (bars[i].low < bars[loIdx].low) loIdx = i;
    }
    const hiPt = { time: toTime(bars[hiIdx].date), value: bars[hiIdx].high };
    const loPt = { time: toTime(bars[loIdx].date), value: bars[loIdx].low };
    // lightweight-charts 는 시간 오름차순 필요 → 인덱스 작은 쪽을 앞에
    const line2Data = hiIdx === loIdx ? []
      : (hiIdx < loIdx ? [hiPt, loPt] : [loPt, hiPt]);

    // 라인3: 라인1·2의 끝점 평균(스칼라)으로 추세 판정. 위치가 아니라 값 기준.
    const l2sVal = hiIdx <= loIdx ? hiPt.value : loPt.value;  // t0쪽 끝값
    const l2eVal = hiIdx <= loIdx ? loPt.value : hiPt.value;  // t1쪽 끝값
    const l3s = (l1s + l2sVal) / 2, l3e = (l1e + l2eVal) / 2;
    const up = l3e > l3s;

    trendSeries[0].setData([{ time: t0, value: l1s }, { time: t1, value: l1e }]);
    trendSeries[1].setData(line2Data);
    trendSeries[2].setData([{ time: t0, value: l3s }, { time: t1, value: l3e }]);

    const label = document.getElementById('trend-label');
    if (label) {
      label.textContent = up ? '(상승추세)' : '(하락추세)';
      label.style.color = up ? colors().up : colors().down;
    }
  }

  function clearTrend() {
    trendSeries.forEach(s => s.setData([]));
    const label = document.getElementById('trend-label');
    if (label) label.textContent = '';
  }

  function setTrendVisible(v) {
    trendVisible = v;
    if (v) updateTrendLines(); else clearTrend();
  }

  function setFullTrendVisible(v) {
    fullTrendVisible = v;
    if (trendBg) trendBg.setVisible(v);
  }

  function applyCandleCount(count) {
    if (!bars.length) return;
    const max = bars.length;
    count = Math.min(Math.max(2, count), max);
    countInput.value = count;
    countInput.max = totalBars;
    chart.timeScale().setVisibleLogicalRange({
      from: bars.length - count - 0.5, to: bars.length - 0.5,
    });
  }

  // 캔들 개수 입력(Enter): 현재 화면의 중심봉을 유지한 채 확대/축소
  function applyCandleCountCentered(count) {
    if (!bars.length) return;
    const max = bars.length;
    count = Math.min(Math.max(2, count), max);
    const range = chart.timeScale().getVisibleLogicalRange();
    const center = range ? (range.from + range.to) / 2 : bars.length - 1;
    let from = center - count / 2;
    let to = center + count / 2;
    if (from < -0.5) { from = -0.5; to = from + count; }
    if (to > max - 0.5) { to = max - 0.5; from = to - count; }
    countInput.value = count;
    countInput.max = totalBars;
    chart.timeScale().setVisibleLogicalRange({ from, to });
  }

  // ---- 이름표 누르면 설명 (2026-12-19): 가격대 이름표(왼쪽 끝)를 누르면 그 자리에 근거 상자 ----
  let lvPop = null;
  function closeLvPop() { if (lvPop) { lvPop.remove(); lvPop = null; } }
  container.addEventListener('click', (e) => {
    if (e.target.closest('.lv-pop')) return;
    closeLvPop();
    if (!levelBands) return;
    const r = container.getBoundingClientRect();
    const x = e.clientX - r.left, y = e.clientY - r.top;
    const l = levelBands.hitLabel(x, y);
    if (!l || !l.desc) return;
    lvPop = document.createElement('div');
    lvPop.className = 'lv-pop';
    const esc2 = (t) => String(t ?? '').replace(/[&<>"']/g, ch => ({ '&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;', "'": '&#39;' }[ch]));
    lvPop.innerHTML = `<button type="button" class="lv-pop-x" aria-label="닫기">×</button><b style="color:${esc2(l.color)}">${esc2(l.desc.head)}</b>`
      + l.desc.lines.filter(Boolean).map(t => `<p>${esc2(t)}</p>`).join('');
    lvPop.style.left = `${Math.min(x + 6, r.width - 340)}px`;
    lvPop.style.top = `${y + 10}px`;
    lvPop.querySelector('.lv-pop-x').onclick = (ev) => { ev.stopPropagation(); closeLvPop(); };
    container.appendChild(lvPop);
  });

  // ---- 더블클릭 = 최근 6개월로 확대 ↔ 원래 캔들 개수 (2026-12-19). 일 125 · 주 26 · 월 6 · 분봉은 그대로 ----
  const ZOOM6 = { daily: 125, weekly: 26, monthly: 6 };
  let zoomBack = null;                              // 확대 전 캔들 개수 (null = 확대 안 함)
  container.addEventListener('dblclick', (e) => {
    if (e.target.closest('.lv-pop') || !bars.length || !ZOOM6[mode]) return;
    if (zoomBack == null) {
      zoomBack = parseInt(countInput.value, 10) || 120;
      applyCandleCount(ZOOM6[mode]);
    } else {
      applyCandleCount(zoomBack);
      zoomBack = null;
    }
    updateExtremeMarkers(); updateExtremeLines(); updatePctBadge();
  });

  countInput.addEventListener('change', () => {
    zoomBack = null;
    applyCandleCountCentered(parseInt(countInput.value, 10) || 2);
    updateExtremeMarkers();
    updateExtremeLines();
    updatePctBadge();
  });

  // ---- 고점/저점 체크박스 ----
  document.querySelectorAll('#extreme-toggles input[type=checkbox]').forEach(cb => {
    cb.addEventListener('change', () => {
      extremeVisible[cb.dataset.ext] = cb.checked;
      updateExtremeLines();
      updatePctBadge();
    });
  });

  // ---- 이평 체크박스 ----

  document.querySelectorAll('#ma-toggles input[type=checkbox]').forEach(cb => {
    cb.addEventListener('change', () => {
      const period = parseInt(cb.dataset.ma, 10);
      maVisible[period] = cb.checked;
      if (!maSeries[period]) return;  // 차트 생성 전(종목 선택 전)엔 상태만 기억
      maSeries[period].setData(cb.checked ? movingAverage(bars, period) : []);
    });
  });

  // ---- 볼린저 밴드 체크박스 ----
  const bbCheck = document.getElementById('bb-check');
  if (bbCheck) {
    bbCheck.checked = bbVisible;
    bbCheck.addEventListener('change', () => {
      bbVisible = bbCheck.checked;
      localStorage.setItem('trp-bb', bbVisible ? '1' : '0');
      drawBollinger();
    });
  }

  // ---- 테마 전환 시 색 갱신 ----

  window.addEventListener('trp-theme-changed', () => {
    if (!bars.length) return;
    const saved = { bars, totalBars };
    markersApi = null;
    build();
    setData(saved.bars, saved.totalBars);
  });

  // ---- 실시간 시세 (SSE) ----
  // 서버가 키움 WebSocket 체결을 SSE로 중계한다. 오늘(또는 현재 분) 봉만
  // 갱신하며, 확정 종가는 마감 후 수집기가 덮어쓴다.
  let es = null;          // EventSource
  let liveCode = null;    // 지금 구독 중인 종목
  let livePill = null;    // '실시간' 표시

  function ensurePill() {
    if (livePill) return livePill;
    livePill = document.createElement('div');
    livePill.className = 'live-pill';
    livePill.style.cssText =
      'position:absolute;top:8px;left:8px;z-index:5;display:none;' +
      'padding:2px 8px;border-radius:10px;font-size:11px;font-weight:600;' +
      'background:rgba(229,46,46,0.14);color:#e52e2e;pointer-events:none';
    container.appendChild(livePill);
    return livePill;
  }

  function setPill(text) {
    const el = ensurePill();
    if (!text) { el.style.display = 'none'; return; }
    el.textContent = text;
    el.style.display = 'block';
  }

  function stopLive() {
    if (es) { es.close(); es = null; }
    liveCode = null;
    setPill('');
  }

  function startLive(code) {
    stopLive();
    liveCode = code;
    es = new EventSource(`/api/stocks/${code}/stream`);
    es.onmessage = (ev) => {
      if (liveCode !== code) return;   // 종목이 바뀐 뒤 도착한 늦은 이벤트 무시
      let t;
      try { t = JSON.parse(ev.data); } catch { return; }
      if (t.code !== code) return;
      applyTick(t);
      window.dispatchEvent(new CustomEvent('trp-tick', { detail: t }));   // 맨 위 가격(hero.js)도 같이 갱신
    };
    // onerror 는 두지 않는다 — EventSource 가 알아서 재접속한다
  }

  // 마지막 봉의 이동평균 점만 갱신 (전체 재계산 없이)
  function updateLastMaPoints() {
    const t = toTime(bars[bars.length - 1].date);
    for (const def of MA_DEFS) {
      if (!maVisible[def.period] || bars.length < def.period) continue;
      let sum = 0;
      for (let i = bars.length - def.period; i < bars.length; i++) {
        sum += bars[i].close;
      }
      maSeries[def.period].update({ time: t, value: sum / def.period });
    }
  }

  // 주봉·월봉: 같은 주(월요일 기준)·같은 달인지 판정용 키
  function periodKey(d) {
    if (mode === 'monthly') return d.slice(0, 6);
    const dt = new Date(Date.UTC(+d.slice(0, 4), +d.slice(4, 6) - 1, +d.slice(6, 8)));
    dt.setUTCDate(dt.getUTCDate() - ((dt.getUTCDay() + 6) % 7));
    return dt.toISOString().slice(0, 10);
  }

  function applyTick(t) {
    if (!candleSeries || !bars.length || !t.price) return;
    const isPeriod = mode === 'weekly' || mode === 'monthly';
    // 갱신 대상 봉의 키: 일봉=YYYYMMDD, 분봉=YYYYMMDDHHMM
    const key = mode === 'minute'
      ? t.date + String(t.time || '').padStart(6, '0').slice(0, 4)
      : t.date;
    const last = bars[bars.length - 1];
    if (key < last.date) return;  // 지난 봉은 건드리지 않는다
    const samePeriod = isPeriod
      ? periodKey(key) === periodKey(last.date) : key === last.date;

    let b;
    if (samePeriod) {
      b = last;
      b.high = Math.max(b.high, t.price, t.high || 0);
      b.low = Math.min(b.low || t.price, t.price, t.low || t.price);
      b.close = t.price;
    } else {
      // 새 봉 시작 (장 시작 직후, 또는 분이 바뀜)
      const o = mode === 'minute' ? t.price : (t.open || t.price);
      b = { date: key, open: o, high: Math.max(o, t.price),
            low: Math.min(o, t.price), close: t.price, volume: 0,
            trade_value: 0, atr14: null, trend110: null, is_final: 0 };
      bars.push(b);
      barIndexByTime.set(toTime(key), bars.length - 1);
    }
    if (mode === 'minute' || isPeriod) {
      // 분봉: 누적거래량이 일중 누적이라 못 씀. 주봉·월봉: 체결의 누적거래량은
      // 오늘 하루치라 주·월 합계에 더할 기준이 없다 → 배치가 계산한 값 유지
    } else {
      b.volume = t.volume || b.volume;
      b.trade_value = (t.amount || 0) * 1e6;
    }
    b.is_final = 0;

    const time = toTime(b.date);
    candleSeries.update({ time, open: b.open, high: b.high, low: b.low,
                          close: b.close });
    const c = colors();
    volumeSeries.update({
      time,
      value: volInEok ? (b.trade_value || 0) / 1e8 : b.volume,
      color: b.close >= b.open ? c.up : c.down,
    });
    updateLastMaPoints();
    updatePctBadge();
    setPill(`실시간 ${String(t.time || '').padStart(6, '0')
      .replace(/(\d\d)(\d\d)(\d\d)/, '$1:$2:$3')} · 잠정`);
  }

  // 주의: 여기서 build()를 호출하지 않는다. 차트는 첫 종목 선택 시
  // 컨테이너를 표시한 "뒤에" 생성해야 autoSize가 올바른 폭으로 태어난다.
  // (숨김 상태에서 생성하면 내부 캔버스가 기본 300px로 굳는 문제)

  // 컨테이너를 표시하고, 필요하면(첫 로드/모드 전환) 차트를 생성
  function ensureChart(newMode) {
    document.getElementById('chart-empty').style.display = 'none';
    container.style.display = '';
    if (chart && mode === newMode) return;
    mode = newMode;
    markersApi = null;
    build();
  }

  // 빠르게 연속으로 토글/재선택 시, 늦게 도착한 이전 요청이 이미 바뀐
  // 차트에 데이터를 덮어쓰지 않도록 최신 요청 번호만 반영한다.
  let loadSeq = 0;

  return {
    async loadStock(code) {
      ensureChart('daily');
      const seq = ++loadSeq;
      // 보유 일봉 전체를 가져온다 (사양: 캔들 최대 = 보유 데이터 전부)
      const res = await fetch(`/api/stocks/${code}/daily?limit=1000000`);
      if (!res.ok) throw new Error(`일봉 조회 실패 (${res.status})`);
      const data = await res.json();
      if (seq !== loadSeq) return;
      setData(data.bars, data.total);
      startLive(code);
    },
    async loadPeriod(code, tf) {
      // 주봉(W)·월봉(M): 배치가 일봉에서 계산해 둔 값
      ensureChart(tf === 'M' ? 'monthly' : 'weekly');
      const seq = ++loadSeq;
      const res = await fetch(`/api/stocks/${code}/period?tf=${tf}`);
      if (!res.ok) throw new Error(`${tf === 'M' ? '월봉' : '주봉'} 조회 실패 (${res.status})`);
      const data = await res.json();
      if (seq !== loadSeq) return;
      setData(data.bars, data.total);
      startLive(code);
    },
    async loadMinute(code) {
      // M5: 1분봉. 조회 시 서버가 온디맨드 수집(과거분 캐시+증분) 후 응답.
      ensureChart('minute');
      const seq = ++loadSeq;
      const res = await fetch(`/api/stocks/${code}/minute?limit=3000`);
      if (!res.ok) throw new Error(`분봉 조회 실패 (${res.status})`);
      const data = await res.json();
      if (seq !== loadSeq) return;
      // 백엔드 컬럼명 dt → 기존 로직이 쓰는 date 필드로 통일
      const bars2 = data.bars.map(b => ({ ...b, date: b.dt }));
      setData(bars2, data.total);
      startLive(code);
    },
    stopLive,
    // 장이 닫힌 시간에 실시간 갱신 경로를 확인하기 위한 훅
    // (콘솔에서 window.trpChart._tick({...}) 로 가짜 체결 주입)
    _tick: applyTick,
    setTrendVisible,
    setFullTrendVisible,
    // 가격대 후보 선·띠: [{ lo, hi, color, band(rgba|null), title }] — 빈 배열이면 모두 지움
    setLevels(defs) { levelDefs = defs || []; applyLevels(); },
  };
}
