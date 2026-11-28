// 종목 헤더 카드 (상세 맨 위): 종목명·코드·시장/업종 + 최근 종가·전일대비 + 핵심 지표.
// 기존 '종목 기본정보' 섹션(시가총액/PER/주식수, 서버 배치)을 흡수했다.
export function initHero() {
  const el = document.getElementById('stock-hero');
  let reqSeq = 0;
  const esc = (s) => String(s ?? '').replace(/[&<>"']/g, c =>
    ({ '&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;', "'": '&#39;' }[c]));
  const ymd = (d) => d ? `${d.slice(0, 4)}-${d.slice(4, 6)}-${d.slice(6, 8)}` : '';

  // 시가총액(억원) → "7조 9,058억"
  function fmtCap(eok) {
    if (eok == null) return '-';
    const jo = Math.floor(eok / 10000), rest = eok % 10000;
    return jo > 0 ? `${jo.toLocaleString()}조 ${rest.toLocaleString()}억` : `${eok.toLocaleString()}억`;
  }
  // 주식수(천주) → "4,310만주"
  function fmtShares(th) {
    if (th == null) return '-';
    const man = th / 10;  // 천주 → 만주
    return man >= 10000 ? `${(man / 10000).toFixed(2)}억주` : `${Math.round(man).toLocaleString()}만주`;
  }
  const num = (v, unit = '', dec = 2) => v == null ? '-' :
    `${Number(v).toLocaleString('ko-KR', { maximumFractionDigits: dec })}${unit}`;
  const metric = (label, value) =>
    `<div class="hero-metric"><span>${label}</span><b>${value}</b></div>`;

  function render(p, info, name) {
    const up = (p.change || 0) > 0, down = (p.change || 0) < 0;
    const cls = up ? 'plus' : down ? 'minus' : '';
    const sign = up ? '▲' : down ? '▼' : '';
    const tags = [p.market, p.sector, p.size_class].filter(Boolean)
      .map(t => `<span class="hero-tag">${esc(t)}</span>`).join('') +
      (p.is_suspended ? '<span class="hero-tag warn">거래정지</span>' : '') +
      (p.is_managed ? '<span class="hero-tag warn">관리종목</span>' : '');
    const price = p.close == null ? '<div class="hero-price muted">일봉 수집 전</div>' :
      `<div class="hero-price ${cls}">${p.close.toLocaleString()}<small>원</small></div>
       <div class="hero-chg ${cls}">${sign} ${Math.abs(p.change || 0).toLocaleString()}
         (${p.change_rate != null ? (p.change_rate > 0 ? '+' : '') + p.change_rate.toFixed(2) : '-'}%)</div>
       <div class="hero-asof">${ymd(p.date)} ${p.is_final ? '종가' : '잠정'}</div>`;
    // 기본정보는 5일 주기로 받으므로 가격에 따라 매일 바뀌는 시총·PER·PBR 은 최신 종가로 다시 계산
    let cap = info && info.market_cap, per = info && info.per, pbr = info && info.pbr;
    if (info && p.close) {
      if (info.listed_shares) cap = Math.round(p.close * info.listed_shares * 1000 / 1e8);
      if (info.eps > 0) per = p.close / info.eps;
      if (info.bps > 0) pbr = p.close / info.bps;
    }
    const metrics = info ? [
      metric('시가총액', fmtCap(cap)),
      metric('PER', num(per, '배')),
      metric('PBR', num(pbr, '배')),
      metric('ROE', num(info.roe, '%')),
      metric('상장주식', fmtShares(info.listed_shares)),
      metric('유통비율', num(info.float_rate, '%', 1)),
    ].join('') : '<div class="hero-metric muted">기본정보 수집 전 (서버 배치 후 표시)</div>';
    el.innerHTML = `
      <div class="hero-main">
        <div class="hero-id">
          <h2>${esc(p.name || name || p.code)} <span class="hero-code">${esc(p.code)}</span></h2>
          <div class="hero-tags">${tags}</div>
        </div>
        <div class="hero-quote">${price}</div>
      </div>
      <div class="hero-metrics">${metrics}
        ${info && info.date ? `<div class="hero-asof">재무 기준일 ${ymd(info.date)} · 시총·PER·PBR 은 종가 기준</div>` : ''}</div>`;
  }

  return {
    async loadStock(code, name) {
      const seq = ++reqSeq;
      el.style.display = '';
      el.innerHTML = `<div class="hero-main"><h2>${esc(name || code)} <span class="hero-code">${esc(code)}</span></h2></div>`;
      const get = (u) => fetch(u).then(r => r.ok ? r.json() : null).catch(() => null);
      const [p, info] = await Promise.all([get(`/api/stocks/${code}/profile`), get(`/api/stocks/${code}/info`)]);
      if (seq !== reqSeq) return;
      render(p || { code }, info, name);
    },
  };
}
