// 종목 헤더 카드 (상세 맨 위): 종목명·코드·시장/업종 + 최근 종가·전일대비 + 핵심 지표.
// 기존 '종목 기본정보' 섹션(시가총액/PER/주식수, 서버 배치)을 흡수했다.
import { initClassRow } from './classbox.js?v=3';

export function initHero() {
  const el = document.getElementById('stock-hero');
  let reqSeq = 0;
  let curCode = null;
  // 종목 등급 (두 사람 공용, 2026-12-25 이름 바뀜): 초관심(focus) = 매일 트래킹, 관심(wait) = 신호 뜨면 확인,
  // 체크(check) = 관심종목 목록에서 주가만 (점검·신호·수집 없음). 하나만 선택.
  const TIERS = [['focus', '★ 초관심'], ['wait', '☆ 관심'], ['check', '○ 체크'], ['none', '없음']];
  const tierHtml = (t, by) => `<div class="tier-seg" role="radiogroup" aria-label="종목 등급"` +
    `${by ? ` title="마지막 변경: ${esc(by)}"` : ''}>` +
    TIERS.map(([k, label]) => {
      const on = (t || 'none') === k;
      return `<button type="button" role="radio" aria-checked="${on}" data-tier="${k}"` +
             ` class="tier-${k}${on ? ' active' : ''}">${label}</button>`;
    }).join('') + '</div>';

  // 등급 변경: 초관심·관심 → 리포트·컨센서스 수집 on, 체크·없음 → off (서버가 처리)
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
    const tags = [p.market, p.sector, p.size_class].filter(Boolean)
      .map(t => `<span class="hero-tag">${esc(t)}</span>`).join('') +
      (p.is_suspended ? '<span class="hero-tag warn">거래정지</span>' : '') +
      (p.is_managed ? '<span class="hero-tag warn">관리종목</span>' : '');
    const price = priceHtml(p);
    const metrics = metricsHtml(p, info);
    el.innerHTML = `
      <div class="hero-main">
        <div class="hero-id">
          <div class="hero-title">
            <h2>${esc(p.name || name || p.code)} <span class="hero-code">${esc(p.code)}</span></h2>
            ${p.name ? tierHtml(p.tier, p.tier_by) : ''}
          </div>
          <div class="hero-rows">
            <div class="hero-row"><span class="hero-rl">기본</span><div class="hero-tags">${tags}</div></div>
            <div class="hero-row" data-row="class"><span class="hero-rl">분류</span><div class="hero-tags"></div></div>
            <div class="cls-box" hidden></div>
            <div class="hero-row" data-row="trend" hidden><span class="hero-rl">추세</span><div class="hero-tags"></div></div>
            <div class="hero-row" data-row="sig" hidden><span class="hero-rl">신호</span><div class="hero-tags"></div></div>
          </div>
        </div>
        <div class="hero-quote">${price}</div>
      </div>
      <div class="hero-metrics">${metrics}</div>`;
  }

  function priceHtml(p) {
    const up = (p.change || 0) > 0, down = (p.change || 0) < 0;
    const cls = up ? 'plus' : down ? 'minus' : '';
    const sign = up ? '▲' : down ? '▼' : '';
    return p.close == null ? '<div class="hero-price muted">일봉 수집 전</div>' :
      `<div class="hero-price ${cls}">${p.close.toLocaleString()}<small>원</small></div>
       <div class="hero-chg ${cls}">${sign} ${Math.abs(p.change || 0).toLocaleString()}
         (${p.change_rate != null ? (p.change_rate > 0 ? '+' : '') + p.change_rate.toFixed(2) : '-'}%)</div>
       <div class="hero-asof">${p.live ? `${ymd(p.date)} 실시간` : `${ymd(p.date)} ${p.is_final ? '종가' : '잠정'}`}</div>`;
  }

  // 기본정보는 5일 주기로 받으므로 가격에 따라 매일 바뀌는 시총·PER·PBR 은 최신 가격으로 다시 계산
  function metricsHtml(p, info) {
    let cap = info && info.market_cap, per = info && info.per, pbr = info && info.pbr;
    if (info && p.close) {
      if (info.listed_shares) cap = Math.round(p.close * info.listed_shares * 1000 / 1e8);
      if (info.eps > 0) per = p.close / info.eps;
      if (info.bps > 0) pbr = p.close / info.bps;
    }
    return (info ? [
      metric('시가총액', fmtCap(cap)),
      metric('PER', num(per, '배')),
      metric('PBR', num(pbr, '배')),
      metric('ROE', num(info.roe, '%')),
      metric('상장주식', fmtShares(info.listed_shares)),
      metric('유통비율', num(info.float_rate, '%', 1)),
    ].join('') : '<div class="hero-metric muted">기본정보 수집 전 (서버 배치 후 표시)</div>') +
      (info && info.date ? `<div class="hero-asof">재무 기준일 ${ymd(info.date)} · 시총·PER·PBR 은 ${p.live ? '현재가' : '종가'} 기준</div>` : '');
  }

  // 실시간 체결(차트가 받는 SSE, chart.js 가 'trp-tick' 으로 알림) → 가격·전일대비·시총·PER·PBR 바로 갱신.
  // 전일 종가: DB 최신 일봉이 오늘이면 그 전 봉, 아니면 DB 최신 일봉
  let cur = null, lastTick = null;
  function applyTick(t) {
    if (!cur || !t || t.code !== cur.p.code || !t.price) return;
    const p = cur.p;
    if (cur.prev == null) cur.prev = p.date === t.date ? (p.change != null ? p.close - p.change : null) : p.close;
    if (t.date < (p.date || '')) return;
    p.close = t.price; p.date = t.date; p.live = true;
    if (cur.prev) { p.change = t.price - cur.prev; p.change_rate = Math.round(p.change / cur.prev * 10000) / 100; }
    const q = el.querySelector('.hero-quote'), m = el.querySelector('.hero-metrics');
    if (q) q.innerHTML = priceHtml(p);
    if (m) m.innerHTML = metricsHtml(p, cur.info);
  }
  window.addEventListener('trp-tick', (e) => {
    lastTick = e.detail;
    if (cur && e.detail.code === cur.p.code) applyTick(e.detail);
  });

  return {
    async loadStock(code, name) {
      curCode = code;
      cur = null;
      if (lastTick && lastTick.code !== code) lastTick = null;
      const seq = ++reqSeq;
      el.style.display = '';
      el.innerHTML = `<div class="hero-main"><h2>${esc(name || code)} <span class="hero-code">${esc(code)}</span></h2></div>`;
      const get = (u) => fetch(u).then(r => r.ok ? r.json() : null).catch(() => null);
      const [p, info] = await Promise.all([get(`/api/stocks/${code}/profile`), get(`/api/stocks/${code}/info`)]);
      if (seq !== reqSeq) return;
      cur = { p: p || { code }, info, prev: null };
      render(cur.p, info, name);
      initClassRow(el.querySelector('.hero-row[data-row="class"]'), el.querySelector('.cls-box'), code);
      if (lastTick && lastTick.code === code) applyTick(lastTick);   // 정보보다 체결이 먼저 왔으면
      // 장중(평일 08~20시)이면 관심종목 목록과 같은 통합(KRX+NXT) 현재가로 먼저 맞춤 — 그 뒤는 실시간 체결
      get(`/api/stocks/${code}/now`).then(n => {
        if (seq !== reqSeq || !n || !n.live || !n.price) return;
        if (lastTick && lastTick.code === code) return;   // 실시간 체결이 이미 왔으면 그게 더 새것
        applyTick({ code, price: n.price, date: n.date });
      });
      // 추세 칩·신호 칩 — 기본정보 아래 줄에 하나씩 (늦게 와도 그 줄에 채운다, 없으면 줄을 숨김)
      get(`/api/stocks/${code}/signals`).then(sg => {
        if (seq !== reqSeq || !sg) return;
        const chip = (c) => `<span class="hero-tag sig ${esc(c.tone || 'mid')}" title="${esc(c.note)}&#10;${esc(c.basis)}">${esc(c.chip)}${c.when ? `<small>${esc(c.when)}</small>` : ''}</span>`;
        const fill = (row, list) => {
          const r = el.querySelector(`.hero-row[data-row="${row}"]`);
          if (!r || !list.length) return;
          r.querySelector('.hero-tags').innerHTML = list.map(chip).join('');
          r.hidden = false;
        };
        const chips = sg.chips || [];
        fill('trend', chips.filter(c => c.key.startsWith('stage')));
        fill('sig', chips.filter(c => !c.key.startsWith('stage')));
      });
    },
  };
}
