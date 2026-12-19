// 차트 가격대 띠 (가격대 후보에서 체크한 구간을 캔들 뒤에 가로 띠로) — lightweight-charts series primitive.
// 띠 = [{ lo, hi, color }] (color 는 rgba). 이름표 = [{ price, text, color }] — 차트 왼쪽 끝에 그린다(2026-12-19:
// 예전엔 priceLine 제목이 오른쪽 최신 캔들을 가렸음). 오른쪽 축엔 가격 숫자만.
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

// 이름표: 왼쪽 끝에 작은 글자 + 옅은 바탕 (선 바로 위). 가까운 이름표끼리 겹치면 아래로 비켜 그린다
class LabelsRenderer {
  constructor(p) { this._p = p; }
  draw(target) {
    const p = this._p;
    if (!p._series || !p._labels.length) return;
    target.useMediaCoordinateSpace((scope) => {
      const ctx = scope.context;
      ctx.font = '11px -apple-system, BlinkMacSystemFont, "Segoe UI", sans-serif';
      ctx.textBaseline = 'bottom';
      const bg = getComputedStyle(document.documentElement).getPropertyValue('--panel').trim() || '#fff';
      const items = p._labels.map(l => ({ ...l, y: p._series.priceToCoordinate(l.price) }))
        .filter(l => l.y != null).sort((a, b) => a.y - b.y);
      let lastY = -1e9;
      p._hits = [];
      for (const l of items) {
        let y = l.y - 2;
        if (y - lastY < 14) y = lastY + 14;              // 겹치면 아래로
        lastY = y;
        const w = ctx.measureText(l.text).width + 8;
        ctx.globalAlpha = 0.85;
        ctx.fillStyle = bg;                              // 화면 테마 바탕색 (어둡게 모드에서도 맞게)
        ctx.fillRect(4, y - 13, w, 14);
        ctx.globalAlpha = 1;
        ctx.fillStyle = l.color;
        ctx.fillText(l.text, 8, y);
        p._hits.push({ x: 4, y: y - 13, w, h: 14, label: l });   // 클릭 판정용 (chart.js)
      }
    });
  }
}

class LabelsPaneView {
  constructor(p) { this._r = new LabelsRenderer(p); }
  zOrder() { return 'top'; }
  renderer() { return this._r; }
}

class BandsPaneView {
  constructor(p) { this._r = new BandsRenderer(p); }
  zOrder() { return 'bottom'; }
  renderer() { return this._r; }
}

export class LevelBands {
  constructor() { this._bands = []; this._labels = []; this._hits = []; this._series = null; this._views = [new BandsPaneView(this), new LabelsPaneView(this)]; }
  attached(param) { this._series = param.series; this._requestUpdate = param.requestUpdate; }
  detached() { this._series = null; }
  updateAllViews() {}
  paneViews() { return this._views; }
  setBands(bands) { this._bands = bands || []; if (this._requestUpdate) this._requestUpdate(); }
  setLabels(labels) { this._labels = labels || []; if (this._requestUpdate) this._requestUpdate(); }
  hitLabel(x, y) { return (this._hits || []).find(h => x >= h.x && x <= h.x + h.w && y >= h.y && y <= h.y + h.h)?.label || null; }
}
