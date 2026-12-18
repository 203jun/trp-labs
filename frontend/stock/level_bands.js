// 차트 가격대 띠 (가격대 후보에서 체크한 구간을 캔들 뒤에 가로 띠로) — lightweight-charts series primitive.
// 띠 = [{ lo, hi, color }] (color 는 rgba). 이름표는 chart.js 가 priceLine 으로 따로 붙인다.
class BandsRenderer {
  constructor(p) { this._p = p; }
  draw(target) {
    const p = this._p;
    if (!p._series || !p._bands.length) return;
    target.useBitmapCoordinateSpace((scope) => {
      const ctx = scope.context;
      const vr = scope.verticalPixelRatio;
      const w = scope.bitmapSize.width;
      for (const b of p._bands) {
        const y1 = p._series.priceToCoordinate(b.hi);
        const y2 = p._series.priceToCoordinate(b.lo);
        if (y1 == null || y2 == null) continue;
        const top = Math.round(Math.min(y1, y2) * vr);
        const h = Math.max(Math.round(Math.abs(y2 - y1) * vr), Math.round(2 * vr));
        ctx.fillStyle = b.color;
        ctx.fillRect(0, top, w, h);
      }
    });
  }
}

class BandsPaneView {
  constructor(p) { this._r = new BandsRenderer(p); }
  zOrder() { return 'bottom'; }
  renderer() { return this._r; }
}

export class LevelBands {
  constructor() { this._bands = []; this._series = null; this._views = [new BandsPaneView(this)]; }
  attached(param) { this._series = param.series; this._requestUpdate = param.requestUpdate; }
  detached() { this._series = null; }
  updateAllViews() {}
  paneViews() { return this._views; }
  setBands(bands) { this._bands = bands || []; if (this._requestUpdate) this._requestUpdate(); }
}
