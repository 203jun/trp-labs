// 종목상세 '가격대 후보' (매일 점검 아래): 서버가 데이터로 계산한 가격대 후보(backend/web/levels.py, 저장 없음).
// 가까운 후보를 묶은 구간을 높은 가격부터, 현재가 줄을 사이에 끼워 보여 준다. 구간을 누르면 후보와 근거.
// 겹침 = 서로 다른 근거 묶음(차트·매물대·수급·밸류·리포트) 수 — 이평은 세지 않음. 카드 '계획' 칸은 이 후보에서 고른다.
const esc = (s) => String(s ?? '').replace(/[&<>"']/g, c =>
  ({ '&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;', "'": '&#39;' }[c]));
const NEAR = 30;          // 처음엔 현재가 ±30% 안 구간만, 나머지는 [모두 보기]

export function initLevels() {
  const section = document.getElementById('levels-section');
  const body = document.getElementById('levels-body');
  const meta = document.getElementById('levels-meta');
  let reqSeq = 0, data = null, all = false;
  const open = new Set();

  function range(z) { return z.lo === z.hi ? `${z.lo.toLocaleString()}` : `${z.lo.toLocaleString()} ~ ${z.hi.toLocaleString()}`; }

  function render() {
    const by = Object.fromEntries(data.candidates.map(c => [c.id, c]));
    const zs = data.zones.filter(z => all || Math.abs(z.dist) <= NEAR || z.side === 'at');
    const hidden = data.zones.length - zs.length;
    let nowDone = false;
    const nowRow = `<div class="lv-now"><span>현재가 ${data.close.toLocaleString()}</span></div>`;
    const rows = [];
    for (const z of zs) {
      if (!nowDone && z.side !== 'above') { rows.push(nowRow); nowDone = true; }
      const k = `${z.lo}-${z.hi}`;
      const dots = '●'.repeat(Math.min(z.score, 5)) + '○'.repeat(Math.max(0, 3 - z.score));
      rows.push(`<div class="lv-z ${z.side}${z.score >= 3 ? ' strong' : ''}${open.has(k) ? ' open' : ''}" data-k="${k}">
        <div class="lv-row"><span class="lv-rng">${range(z)}</span>
          <span class="lv-dist ${z.side === 'at' ? 'at' : ''}">${z.side === 'at' ? '지금 여기' : `${z.dist > 0 ? '+' : ''}${z.dist}%`}</span>
          <span class="lv-dots" title="겹친 근거 ${z.score}가지">${dots}</span>
          <span class="lv-fams">${z.families.map(f => `<i class="lv-f f-${esc(f)}">${esc(f)}</i>`).join('')}</span>
          <span class="lv-names">${z.ids.map(id => esc(by[id].label)).join(' · ')}</span></div>
        ${open.has(k) ? `<ul class="lv-ev">${z.ids.map(id => `<li><b>${esc(by[id].label)}</b>
            <span>${by[id].lo === by[id].hi ? by[id].price.toLocaleString() : `${by[id].lo.toLocaleString()}~${by[id].hi.toLocaleString()}`}원</span>
            <small>${esc(by[id].evidence)}</small></li>`).join('')}</ul>` : ''}</div>`);
    }
    if (!nowDone) rows.push(nowRow);
    body.innerHTML = `<div class="lv-list">${rows.join('')}</div>` +
      (hidden || all ? `<button type="button" class="lv-all">${all ? `현재가 ±${NEAR}%만 보기` : `멀리 있는 구간 ${hidden}개 더 보기`}</button>` : '') +
      (data.notes.length ? `<div class="lv-notes">${data.notes.map(esc).join('<br>')}</div>` : '');
  }

  async function loadStock(code) {
    const seq = ++reqSeq;
    section.style.display = 'none';
    open.clear(); all = false;
    let d = null;
    try {
      const r = await fetch(`/api/stocks/${code}/levels`);
      d = r.ok ? await r.json() : null;
    } catch { d = null; }
    if (seq !== reqSeq || !d) return;
    data = d;
    section.style.display = '';
    meta.textContent = d.base_date ? `${d.base_date} 종가 기준 · 서버가 데이터로 계산 · 누르면 근거` : '';
    if (!d.candidates.length) {
      body.innerHTML = `<div class="lv-notes">${(d.notes || []).map(esc).join('<br>') || '후보 없음'}</div>`;
      return;
    }
    render();
  }

  body.addEventListener('click', (e) => {
    if (e.target.closest('.lv-all')) { all = !all; render(); return; }
    const z = e.target.closest('.lv-z');
    if (!z) return;
    open.has(z.dataset.k) ? open.delete(z.dataset.k) : open.add(z.dataset.k);
    render();
  });

  return { loadStock };
}
