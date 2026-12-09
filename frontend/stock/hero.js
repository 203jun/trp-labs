// 종목 헤더 카드 (상세 맨 위): 종목명·코드·시장/업종 + 최근 종가·전일대비 + 핵심 지표.
// 기존 '종목 기본정보' 섹션(시가총액/PER/주식수, 서버 배치)을 흡수했다.
export function initHero() {
  const el = document.getElementById('stock-hero');
  let reqSeq = 0;
  let curCode = null;
  // 종목 등급 (두 사람 공용): 관심 = 매일 트래킹, 대기 = 신호 뜨면 확인. 하나만 선택.
  const TIERS = [['focus', '★ 관심'], ['wait', '☆ 대기'], ['none', '없음']];
  const tierHtml = (t, by) => `<div class="tier-seg" role="radiogroup" aria-label="종목 등급"` +
    `${by ? ` title="마지막 변경: ${esc(by)}"` : ''}>` +
    TIERS.map(([k, label]) => {
      const on = (t || 'none') === k;
      return `<button type="button" role="radio" aria-checked="${on}" data-tier="${k}"` +
             ` class="tier-${k}${on ? ' active' : ''}">${label}</button>`;
    }).join('') + '</div>';

  // 등급 변경: 관심·대기 → 리포트·컨센서스 수집 on, 없음 → off (서버가 처리)
  el.addEventListener('click', async (e) => {
    const b = e.target.closest('.tier-seg button');
    if (!b || b.classList.contains('active') || !curCode) return;
    const seg = b.parentElement, code = curCode;
    seg.classList.add('busy');
    try {
      const res = await fetch(`/api/stocks/${code}/tier`, {
        method: 'POST', headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify({ tier: b.dataset.tier }) });
      if (!res.ok) throw new Error(res.status);
      const d = await res.json();
      if (code !== curCode) return;
      seg.querySelectorAll('button').forEach(x => {
        const on = x === b; x.classList.toggle('active', on); x.setAttribute('aria-checked', on);
      });
      // 리포트·재무(컨센서스) 패널이 토글 상태·데이터를 다시 읽게 알림
      window.dispatchEvent(new CustomEvent('trp-watch-changed', { detail: { code } }));
      window.dispatchEvent(new CustomEvent('trp-tier-changed', { detail: { code } }));
      if (d.errors && d.errors.length) seg.title = d.errors.join('\n');
    } catch {
      seg.classList.add('err'); setTimeout(() => seg.classList.remove('err'), 1500);
    } finally {
      seg.classList.remove('busy');
    }
  });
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
          <div class="hero-title">
            <h2>${esc(p.name || name || p.code)} <span class="hero-code">${esc(p.code)}</span></h2>
            ${p.name ? tierHtml(p.tier, p.tier_by) : ''}
          </div>
          <div class="hero-tags">${tags}</div>
        </div>
        <div class="hero-quote">${price}</div>
        ${p.name ? `<button type="button" class="hero-ledger-btn" data-code="${esc(p.code)}"
           data-name="${esc(p.name)}" title="claude.ai 를 열어 이 종목 장부로 대화 시작 (TRP Labs 커넥터 필요)">장부</button>` : ''}
      </div>
      <div class="hero-metrics">${metrics}
        ${info && info.date ? `<div class="hero-asof">재무 기준일 ${ymd(info.date)} · 시총·PER·PBR 은 종가 기준</div>` : ''}</div>`;
  }

  // [장부]: claude.ai 새 대화를 시작 문구가 채워진 채로 연다. Claude 가 TRP Labs 커넥터(MCP)로
  // 이 종목 장부·데이터를 읽는다. 주소로 문구가 안 채워질 때를 대비해 클립보드에도 복사.
  el.addEventListener('click', async (e) => {
    const b = e.target.closest('.hero-ledger-btn');
    if (!b) return;
    const text = `TRP Labs 커넥터로 ${b.dataset.name}(${b.dataset.code}) 장부를 먼저 읽어 줘(get_ledger). `
      + '장부가 없으면 없다고 알려 주고 새로 시작하자. 그다음 이 종목에 대해 이어서 질문할게.';
    window.open('https://claude.ai/new?q=' + encodeURIComponent(text), '_blank', 'noopener');
    try { await navigator.clipboard.writeText(text); } catch { /* 복사 실패해도 열기는 됨 */ }
    const old = b.textContent;
    b.textContent = '열림 (문구 복사됨)';
    setTimeout(() => { b.textContent = old; }, 2500);
  });

  return {
    async loadStock(code, name) {
      curCode = code;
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
