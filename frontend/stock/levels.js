// 종목상세 '가격대 후보' (매일 점검 아래): 서버가 데이터로 계산한 가격대 후보(backend/web/levels.py, 저장 없음).
// 가까운 후보를 묶은 구간을 높은 가격부터, 현재가 줄을 사이에 끼워 보여 준다. 구간을 누르면 후보와 근거.
// 겹침 = 서로 다른 근거 묶음(차트·매물대·평균단가·수급·밸류·리포트) 수 — 이평·심리는 참고(안 셈). 카드 '계획' 칸은 이 후보에서 고른다.
// 지킴 N% = 성적표(levels_backtest.json)의 같은 방향·겹침·폭 구간 20거래일 지킴 비율(마우스 = 아무 가격 기준선과 비교). 아래 '돌파 감시' = 250일·3년 고저.
// 처음엔 서버가 고른 먼저 볼 구간(z.key = 겹침 2+·지금 걸친 구간·현재가 바로 위·아래)만, 나머지는 [약한·먼 구간 더 보기].
// 체크박스 = 위 차트(일·주·월·분봉 모두)에 그리기: 구간은 가로 띠 + 위·아래 점선, 후보 하나는 근거 묶음 색 점선(chart.setLevels).
// 체크는 바로 서버에 저장(두 사람 공용, /api/stocks/{code}/level-marks, 2026-12-19) → 다시 열면 그대로. 후보는 매일 다시 계산되니
// 저장한 값과 오늘 구간이 겹치면 같은 구간으로 보고 체크, 오늘 후보에서 사라진 것은 위에 알림.
const esc = (s) => String(s ?? '').replace(/[&<>"']/g, c =>
  ({ '&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;', "'": '&#39;' }[c]));
const SIDE_RGB = { above: '229,46,46', below: '0,102,204', at: '232,89,12' };
const FAM_COLOR = { 차트: '#495057', 매물대: '#e8590c', 평균단가: '#c2255c', 수급: '#2b8a3e', 밸류: '#7048e8', 리포트: '#0c8599', 이평: '#868e96', 심리: '#adb5bd' };
const num = (p) => (+p).toLocaleString('ko-KR', { maximumFractionDigits: 2 });   // 지수는 소수점 (종목은 정수)
const man = (p) => p >= 10000 ? `${+(p / 10000).toFixed(p >= 1e6 ? 0 : 1)}만` : num(p);

// opts (시장분석 지수 가격대가 같은 화면을 씀, 2026-12-20): section·body·meta 요소, url(code)·marksUrl(code), unit('원'|''),
// nowLabel('현재가'|'현재 지수'), gotoEl(차트 보기 ↑ 대상). 안 주면 종목상세 그대로.
export function initLevels(chart, opts = {}) {
  const section = opts.section || document.getElementById('levels-section');
  const body = opts.body || document.getElementById('levels-body');
  const meta = opts.meta || document.getElementById('levels-meta');
  const url = opts.url || ((c) => `/api/stocks/${c}/levels`);
  const marksUrl = opts.marksUrl || ((c) => `/api/stocks/${c}/level-marks`);
  const U = opts.unit ?? '원';
  const NOW = opts.nowLabel || '현재가';
  let reqSeq = 0, data = null, all = false, code = null, lost = 0, saveT = null;
  const open = new Set();
  const onZ = new Set(), onC = new Set();       // 차트에 그린 구간(lo-hi) · 후보(id)

  const key = (z) => `${z.lo}-${z.hi}`;
  function range(z) { return z.lo === z.hi ? `${num(z.lo)}` : `${num(z.lo)} ~ ${num(z.hi)}`; }

  function draw() {
    if (!chart || !chart.setLevels) return;
    const defs = [];
    if (data) {
      for (const z of data.zones) {
        if (!onZ.has(key(z))) continue;
        const rgb = SIDE_RGB[z.side];
        const by = Object.fromEntries(data.candidates.map(c => [c.id, c]));
        defs.push({ lo: z.lo, hi: z.hi, color: `rgba(${rgb},.85)`, band: `rgba(${rgb},${z.score >= 3 ? .16 : .09})`,
          title: `${'●'.repeat(Math.min(z.score, 5))} ${z.lo === z.hi ? man(z.lo) : `${man(z.lo)}~${man(z.hi)}`}`,
          desc: { head: `${range(z)}${U} · ${z.side === 'above' ? `${NOW} 위 (막힐 수 있는 자리)` : z.side === 'below' ? `${NOW} 아래 (받칠 수 있는 자리)` : '지금 걸친 구간'}`,
                  lines: [`${NOW} 대비 ${z.side === 'at' ? '지금 여기' : `${z.dist > 0 ? '+' : ''}${z.dist}%`} · 겹친 근거 ${z.score}가지(${z.families.join('·')})`
                          + (z.prob ? ` · 과거 20일 지킴 ${Math.round(z.prob.held20)}% (아무 가격 ${z.prob.base20}%)` : ''),
                          ...z.ids.map(id => by[id]).filter(Boolean).map(c => `${c.label} — ${c.evidence}`)] } });
      }
      for (const c of data.candidates) {
        if (!onC.has(c.id)) continue;
        defs.push({ lo: c.lo, hi: c.hi, color: FAM_COLOR[c.family] || '#495057', band: null, title: c.label,
          desc: { head: `${c.label} · ${c.lo === c.hi ? num(c.price) : `${num(c.lo)}~${num(c.hi)}`}${U} (${c.family})`,
                  lines: [c.evidence] } });
      }
    }
    chart.setLevels(defs);
  }

  // 성적표(과거 150종목 5년)에서 같은 방향·겹침·폭 구간이 닿은 뒤 20거래일 지켜진 비율
  function probHtml(z) {
    if (!z.prob) return '<span class="lv-prob"></span>';
    const p = z.prob, gap = p.held20 - p.base20;
    const tip = `과거 비슷한 구간(${z.side === 'above' ? '위 — 저항' : '아래 — 지지'} · 겹침 ${z.score} · 비슷한 폭)에 닿은 뒤 ` +
      `20거래일 동안 지켜진 비율 ${p.held20}% (${p.n.toLocaleString()}번). 같은 폭 아무 가격은 ${p.base20}%. ` +
      `5일 기준 ${p.held5 ?? '-'}%.${data.prob_info ? ' ' + data.prob_info : ''}`;
    return `<span class="lv-prob${gap >= 10 ? ' good' : ''}" title="${esc(tip)}">지킴 <b>${Math.round(p.held20)}%</b></span>`;
  }

  function render() {
    const by = Object.fromEntries(data.candidates.map(c => [c.id, c]));
    const zs = data.zones.filter(z => all || z.key || onZ.has(key(z)));
    const hidden = data.zones.length - zs.length;
    let nowDone = false;
    const nowRow = `<div class="lv-now"><span>${NOW} ${num(data.close)}</span></div>`;
    const rows = [];
    for (const z of zs) {
      if (!nowDone && z.side !== 'above') { rows.push(nowRow); nowDone = true; }
      const k = key(z);
      const dots = '●'.repeat(Math.min(z.score, 5)) + '○'.repeat(Math.max(0, 3 - z.score));
      rows.push(`<div class="lv-z ${z.side}${z.score >= 3 ? ' strong' : ''}${open.has(k) ? ' open' : ''}" data-k="${k}">
        <div class="lv-row"><input type="checkbox" class="lv-ck" data-z="${k}" title="차트에 띠로 그리기"${onZ.has(k) ? ' checked' : ''}>
          <span class="lv-rng">${range(z)}</span>
          <span class="lv-dist ${z.side === 'at' ? 'at' : ''}">${z.side === 'at' ? '지금 여기' : `${z.dist > 0 ? '+' : ''}${z.dist}%`}</span>
          <span class="lv-dots" title="겹친 근거 ${z.score}가지">${dots}</span>
          ${probHtml(z)}
          <span class="lv-fams">${z.families.map(f => `<i class="lv-f">${esc(f)}</i>`).join('')}</span>
          <span class="lv-names">${z.ids.map(id => esc(by[id].label)).join(' · ')}</span></div>
        ${open.has(k) ? `<ul class="lv-ev">${z.ids.map(id => `<li>
            <label><input type="checkbox" class="lv-ck" data-c="${id}" title="차트에 선으로 그리기"${onC.has(id) ? ' checked' : ''}>
            <i class="lv-sw" style="background:${FAM_COLOR[by[id].family] || '#495057'}"></i><b>${esc(by[id].label)}</b></label>
            <span>${by[id].lo === by[id].hi ? num(by[id].price) : `${num(by[id].lo)}~${num(by[id].hi)}`}${U}</span>
            <small>${esc(by[id].evidence)}</small></li>`).join('')}</ul>` : ''}</div>`);
    }
    if (!nowDone) rows.push(nowRow);
    const n = onZ.size + onC.size;
    body.innerHTML = (lost ? `<div class="lv-lost">저장해 둔 체크 중 ${lost}개는 오늘 후보에서 사라져 풀었습니다 (후보는 매일 다시 계산).</div>` : '') +
      `<div class="lv-tools"><span class="muted">차트에 그리기 <small>(체크는 바로 저장 · 두 사람 공용)</small></span>
        <button type="button" data-act="strong" title="근거 3가지 이상이 겹친 구간">강한 구간(●●●)</button>
        <button type="button" data-act="near">보이는 구간 모두</button>
        <button type="button" data-act="clear"${n ? '' : ' disabled'}>모두 지우기${n ? ` (${n})` : ''}</button>
        ${n ? '<button type="button" data-act="goto">차트 보기 ↑</button>' : ''}</div>` +
      `<div class="lv-list">${rows.join('')}</div>` +
      (hidden || all ? `<button type="button" class="lv-all">${all ? '먼저 볼 구간만' : `약한·먼 구간 ${hidden}개 더 보기`}</button>` : '') +
      (data.watch?.length ? `<div class="lv-watch"><b>돌파 감시</b> ${data.watch.map(w =>
        `<span title="${esc(w.date)} — 신고가·신저가는 막고 받치기보다 뚫리는 일이 많아 구간에서 뺌(성적표)">${esc(w.label)} ${num(w.price)} (${w.dist > 0 ? '+' : ''}${w.dist}%)</span>`).join('')}</div>` : '') +
      (data.notes.length ? `<div class="lv-notes">${data.notes.map(esc).join('<br>')}</div>` : '');
  }

  // 저장: 체크한 구간·후보를 값으로 (잠깐 모아서 한 번에)
  function save() {
    if (!code || !data) return;
    clearTimeout(saveT);
    const c = code;
    const zones = data.zones.filter(z => onZ.has(key(z))).map(z => ({ lo: z.lo, hi: z.hi }));
    const cands = data.candidates.filter(x => onC.has(x.id)).map(x => ({ lo: x.lo, hi: x.hi, label: x.label, family: x.family }));
    saveT = setTimeout(() => fetch(marksUrl(c), { method: 'PUT', headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify({ zones, cands }) }).catch(() => {}), 300);
  }
  // 저장한 체크 → 오늘 후보에 다시: 구간은 가장 많이 겹치는 오늘 구간, 후보는 같은 이름·근거 묶음(없으면 값이 겹치는 것)
  function restore(m) {
    lost = 0;
    const ov = (a, b) => Math.min(a.hi, b.hi) - Math.max(a.lo, b.lo) + Math.min(a.hi - a.lo, b.hi - b.lo, 1);
    for (const s of m.zones || []) {
      let best = null, bv = -1;
      for (const z of data.zones) { const v = ov(s, z); if (v > bv) { bv = v; best = z; } }
      if (best && bv > 0) onZ.add(key(best)); else lost++;
    }
    for (const s of m.cands || []) {
      const hit = data.candidates.find(x => x.label === s.label && x.family === s.family)
        || data.candidates.find(x => ov(s, x) > 0 && x.family === s.family);
      if (hit) onC.add(hit.id); else lost++;
    }
  }

  async function loadStock(c) {
    code = c;
    const seq = ++reqSeq;
    section.style.display = 'none';
    open.clear(); onZ.clear(); onC.clear(); all = false; data = null; lost = 0;
    draw();                                       // 다른 종목으로 바뀌면 차트 선도 지움
    let d = null, m = null;
    try {
      const [r, rm] = await Promise.all([fetch(url(c)), fetch(marksUrl(c))]);
      d = r.ok ? await r.json() : null;
      m = rm.ok ? await rm.json() : null;
    } catch { d = null; }
    if (seq !== reqSeq || !d) return;
    data = d;
    if (m) restore(m);
    section.style.display = '';
    meta.textContent = d.base_date ? `${d.base_date} 종가 기준 · 서버가 데이터로 계산 · 누르면 근거 · 체크하면 차트에 표시` : '';
    if (!d.candidates.length) {
      body.innerHTML = `<div class="lv-notes">${(d.notes || []).map(esc).join('<br>') || '후보 없음'}</div>`;
      return;
    }
    render();
    draw();
  }

  body.addEventListener('change', (e) => {
    const ck = e.target.closest('.lv-ck');
    if (!ck) return;
    const set = ck.dataset.z ? onZ : onC;
    const id = ck.dataset.z || ck.dataset.c;
    ck.checked ? set.add(id) : set.delete(id);
    lost = 0;
    draw(); render(); save();
  });
  body.addEventListener('click', (e) => {
    if (e.target.closest('.lv-ck') || e.target.closest('.lv-ev label')) return;   // 체크는 change 에서
    const act = e.target.closest('[data-act]');
    if (act) {
      const a = act.dataset.act;
      if (a === 'goto') { (opts.gotoEl || document.getElementById('chart-section'))?.scrollIntoView({ behavior: 'smooth', block: 'start' }); return; }
      if (a === 'clear') { onZ.clear(); onC.clear(); }
      if (a === 'strong') data.zones.filter(z => z.score >= 3).forEach(z => onZ.add(key(z)));
      if (a === 'near') data.zones.filter(z => all || z.key).forEach(z => onZ.add(key(z)));
      lost = 0;
      draw(); render(); save();
      return;
    }
    if (e.target.closest('.lv-all')) { all = !all; render(); return; }
    const z = e.target.closest('.lv-z');
    if (!z || e.target.closest('.lv-ev')) return;
    open.has(z.dataset.k) ? open.delete(z.dataset.k) : open.add(z.dataset.k);
    render();
  });

  return { loadStock };
}
