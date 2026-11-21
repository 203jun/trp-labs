// 전체추세 배경색 프리미티브 (lightweight-charts v5 커스텀 시리즈 프리미티브)
// 캔들 뒤에 구간 배경을 칠한다. 상승추세(trend110=1)=빨강, 하락추세(-1)=녹색.
// 판정값(trend110)은 서버에서 110봉 기준으로 이미 계산·저장된 값을 그대로 사용.

// toTimeFn: chart.js의 toTime(dateStr) — 일봉은 'YYYY-MM-DD' 문자열,
// 분봉은 UTCTimestamp(숫자)를 반환. 캔들 시리즈와 동일한 시간 형식을
// 써야 밴드 좌표가 timeToCoordinate로 정확히 변환된다.
function buildBands(bars, toTimeFn) {
  // 연속된 같은 추세 봉을 하나의 밴드로 병합
  const bands = [];
  let cur = null;
  for (const b of bars) {
    const t = b.trend110;
    if (t !== 1 && t !== -1) { cur = null; continue; }  // 미계산 구간은 색 없음
    const time = toTimeFn(b.date);
    if (cur && cur.trend === t) {
      cur.toTime = time;
    } else {
      cur = { trend: t, fromTime: time, toTime: time };
      bands.push(cur);
    }
  }
  return bands;
}

class TrendBackgroundRenderer {
  constructor(primitive) { this._p = primitive; }
  draw(target) {
    const p = this._p;
    if (!p._visible || !p._bands.length || !p._chart) return;
    const ts = p._chart.timeScale();
    const half = (ts.options().barSpacing || 6) / 2;
    const colors = p._colorFn();
    target.useBitmapCoordinateSpace((scope) => {
      const ctx = scope.context;
      const hr = scope.horizontalPixelRatio;
      const vr = scope.verticalPixelRatio;
      const h = scope.bitmapSize.height;
      const w = scope.bitmapSize.width;
      for (const band of p._bands) {
        let x1 = ts.timeToCoordinate(band.fromTime);
        let x2 = ts.timeToCoordinate(band.toTime);
        if (x1 === null && x2 === null) continue;      // 완전히 화면 밖
        if (x1 === null) x1 = -half;                    // 왼쪽으로 벗어남
        if (x2 === null) x2 = (w / hr) + half;          // 오른쪽으로 벗어남
        const left = Math.round((x1 - half) * hr);
        const right = Math.round((x2 + half) * hr);
        if (right < 0 || left > w) continue;
        ctx.fillStyle = band.trend === 1 ? colors.up : colors.down;
        ctx.fillRect(Math.max(left, 0), 0,
                     Math.min(right, w) - Math.max(left, 0), h);
      }
    });
  }
}

class TrendBackgroundPaneView {
  constructor(primitive) { this._renderer = new TrendBackgroundRenderer(primitive); }
  zOrder() { return 'bottom'; }          // 캔들보다 뒤에 그림
  renderer() { return this._renderer; }
}

export class TrendBackground {
  constructor(colorFn) {
    this._colorFn = colorFn;             // () => {up, down} (rgba 문자열)
    this._bands = [];
    this._visible = false;
    this._chart = null;
    this._paneViews = [new TrendBackgroundPaneView(this)];
  }
  attached(param) { this._chart = param.chart; this._requestUpdate = param.requestUpdate; }
  detached() { this._chart = null; }
  updateAllViews() {}
  paneViews() { return this._paneViews; }

  setBars(bars, toTimeFn) { this._bands = buildBands(bars, toTimeFn); this._redraw(); }
  setVisible(v) { this._visible = v; this._redraw(); }
  _redraw() { if (this._requestUpdate) this._requestUpdate(); }
}
