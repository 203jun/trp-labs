// 핵심사항: 이 종목에 연결된 장부의 최신 카드(claude.ai → MCP save_card)를 보여 준다.
// 카드가 없으면 안내 문구. 이전 판·근거 대응은 보여 주지 않는다(장부 화면 [카드] 탭에서 본다).
// [카드 만들기] = claude.ai 새 대화 'TRP 카드 만들기: 종목(코드)' (장부가 있어야 함 — 없으면 MCP 가 알려 줌)
// 계획 칸은 [카드 만들기]가 한 번에 만든다(2026-12-18 계획 채우기 따로 만들기는 뺌).
// [계획 고치기] = 사람이 직접: 서버 가격대 후보 구간(/api/stocks/{code}/plan-zones)에서 골라 역할·이유를 적고
//   PUT /api/stocks/{code}/plan → 최신 카드 + 새 계획 = 새 판 (서버가 구간·역할·조심 하나를 검사).
import { cardHtml, eventsHtml, ROLE_DESC } from '../common/card_view.js?v=17';

export function initCards() {
  const section = document.getElementById('card-section');
  const body = document.getElementById('card-body');
  const evSection = document.getElementById('events-section');
  const evMeta = document.getElementById('events-meta');
  const evBody = document.getElementById('events-body');
  const studyBtn = document.getElementById('study-btn');
  const cardBtn = document.getElementById('card-make-btn');
  let rowsNow = [];
  let reqSeq = 0;
  let cur = { code: null, name: null };
  const esc = (s) => String(s ?? '').replace(/[&<>"']/g, c =>
    ({ '&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;', "'": '&#39;' }[c]));

  // [스터디]: claude.ai 새 대화를 시작 문구가 채워진 채로 연다. Claude 가 TRP Labs 커넥터(MCP)의
  // study_start 로 프롬프트 '시작'(카드·장부 채움)을 받아 대화를 시작한다. 주소로 문구가 안 채워질 때를 대비해 클립보드에도 복사.
  studyBtn.addEventListener('click', async () => {
    if (!cur.code) return;
    const heroName = document.querySelector('#stock-hero h2')?.firstChild?.textContent?.trim();
    const name = cur.name || heroName || cur.code;
    // 짧은 시작 문구만 넣는다. 시작 프롬프트·카드·장부는 Claude 가 MCP study_start 로 받아 간다.
    const text = `TRP 스터디 시작: ${name}(${cur.code})`;
    window.open('https://claude.ai/new?q=' + encodeURIComponent(text), '_blank', 'noopener');
    try { await navigator.clipboard.writeText(text); } catch { /* 복사 실패해도 열기는 됨 */ }
    studyBtn.textContent = '열림 (문구 복사됨)';
    setTimeout(() => { studyBtn.textContent = '스터디'; }, 2500);
  });

  // [카드 만들기]: 같은 방식으로 claude.ai 를 열고 MCP card_start 가 장부·기업정보·리포트·가격 위치를 받아 간다
  cardBtn.addEventListener('click', async () => {
    if (!cur.code) return;
    const heroName = document.querySelector('#stock-hero h2')?.firstChild?.textContent?.trim();
    const text = `TRP 카드 만들기: ${cur.name || heroName || cur.code}(${cur.code})`;
    window.open('https://claude.ai/new?q=' + encodeURIComponent(text), '_blank', 'noopener');
    try { await navigator.clipboard.writeText(text); } catch { /* 열기는 됨 */ }
    cardBtn.textContent = '열림 (문구 복사됨)';
    setTimeout(() => { cardBtn.textContent = '카드 만들기'; }, 2500);
  });

  // ---------- 계획 고치기 (사람) ----------
  const ROLES = ['저항', '과열', '관심', '조심'];
  const fmt = (n) => Number(n).toLocaleString();
  function zoneLabel(z) {
    const rng = z.lo === z.hi ? fmt(z.lo) : `${fmt(z.lo)}~${fmt(z.hi)}`;
    return `${rng}  ${z.side === 'at' ? '지금' : `${z.dist > 0 ? '+' : ''}${z.dist}%`}  ${'●'.repeat(Math.min(z.score, 5))}${z.prob ? `  지킴 ${Math.round(z.prob.held20)}%` : ''}`;
  }
  function zoneOf(zones, x) {
    return zones.findIndex(z => x.lo >= z.lo * 0.98 && x.hi <= z.hi * 1.02);
  }
  async function openEditor(host, card) {
    const plan = card.data?.plan || {};
    host.innerHTML = '<div class="pl-ed">후보 구간 불러오는 중…</div>';
    let zd;
    try { const r = await fetch(`/api/stocks/${cur.code}/plan-zones`); zd = r.ok ? await r.json() : null; } catch { zd = null; }
    if (!zd || !zd.zones.length) { host.innerHTML = '<div class="pl-ed">가격대 후보가 없어 계획을 만들 수 없습니다.</div>'; return; }
    const zones = zd.zones;
    let rows = (plan.levels || []).map(x => ({ role: x.role, zi: zoneOf(zones, x), lo: x.lo, hi: x.hi, why: x.why, orig: true }));
    if (!rows.length) rows = [{ role: '조심', zi: -1, why: '' }];
    const draw = () => {
      host.innerHTML = `<div class="pl-ed">
        <div class="pl-ed-help">기준 ${esc(zd.base_date)} 종가 <b>${fmt(zd.close)}원</b> · 구간은 서버 가격대 후보에서만 고릅니다.
          관심·조심은 현재가 아래, 저항·과열은 위 구간이어야 하고 조심은 꼭 하나 넣습니다. ★ = 먼저 볼 구간, ● = 겹친 근거 수.</div>
        ${rows.map((r, i) => `<div class="pl-ed-row" data-i="${i}">
          <select data-f="role" title="${esc(ROLE_DESC[r.role] || '')}">${ROLES.map(x => `<option value="${x}"${x === r.role ? ' selected' : ''}>${x} ${x === '저항' || x === '과열' ? '↑' : '↓'}</option>`).join('')}</select>
          <select data-f="zi"><option value="-1">구간 고르기…</option>${zones.map((z, k) =>
            `<option value="${k}"${k === r.zi ? ' selected' : ''}>${z.key ? '★ ' : ''}${esc(zoneLabel(z))}</option>`).join('')}</select>
          <input data-f="why" placeholder="이유 — 무엇이 겹쳤나, 장부·카드와의 연결" value="${esc(r.why || '')}">
          <button type="button" data-act="del" title="빼기">✕</button></div>`).join('')}
        <button type="button" data-act="add"${rows.length >= 4 ? ' disabled' : ''}>+ 가격대 더하기 (최대 4)</button>
        <label>기다리는 것 (한 줄에 하나, '무엇 | 언제')</label>
        <textarea rows="3" data-f="waiting" placeholder="예) 4분기 실적 잠정 발표 | 1월 말">${esc((plan.waiting || []).map(w => w.what + (w.when ? ` | ${w.when}` : '')).join('\n'))}</textarea>
        <label>한 줄 (지금 무엇을 보고 기다리는지)</label>
        <input data-f="note" placeholder="예) 실적 확인 전까진 관심 자리까지 기다림" style="width:100%;box-sizing:border-box" value="${esc(plan.note || '')}">
        <div class="pl-ed-btns"><button type="button" class="primary" data-act="save">저장 (새 판)</button>
          <button type="button" data-act="cancel">취소</button><span class="pl-ed-err"></span></div></div>`;
    };
    const sync = () => {
      host.querySelectorAll('.pl-ed-row').forEach(el => {
        const r = rows[+el.dataset.i];
        r.role = el.querySelector('[data-f=role]').value;
        const zi = +el.querySelector('[data-f=zi]').value;
        if (zi !== r.zi) { r.zi = zi; r.orig = false; }
        r.why = el.querySelector('[data-f=why]').value.trim();
      });
    };
    draw();
    host.onclick = async (e) => {
      const act = e.target.closest('[data-act]')?.dataset.act;
      if (!act) return;
      sync();
      const wait = host.querySelector('[data-f=waiting]').value, note = host.querySelector('[data-f=note]').value;
      if (act === 'add') { rows.push({ role: '관심', zi: -1, why: '' }); draw(); restore(wait, note); return; }
      if (act === 'del') { rows.splice(+e.target.closest('.pl-ed-row').dataset.i, 1); draw(); restore(wait, note); return; }
      if (act === 'cancel') { host.innerHTML = ''; host.onclick = null; return; }
      if (act === 'save') {
        const err = host.querySelector('.pl-ed-err');
        const bad = rows.find(r => r.zi < 0 || !r.why);
        if (bad) { err.textContent = '모든 가격대에 구간과 이유를 넣으세요.'; return; }
        const levels = rows.map(r => {
          const z = zones[r.zi];
          return { role: r.role, lo: r.orig ? r.lo : z.lo, hi: r.orig ? r.hi : z.hi, why: r.why };
        });
        const waiting = wait.split('\n').map(l => l.trim()).filter(Boolean).map(l => {
          const [what, when] = l.split('|').map(x => x.trim()); return { what, when: when || '' };
        });
        const res = await fetch(`/api/stocks/${cur.code}/plan`, { method: 'PUT', headers: { 'Content-Type': 'application/json' },
          body: JSON.stringify({ plan: { levels, waiting, note: note.trim() } }) });
        if (!res.ok) { const j = await res.json().catch(() => ({})); err.textContent = j.detail || '저장 실패'; return; }
        host.onclick = null;
        loadStock(cur.code, cur.name);
      }
    };
    function restore(wait, note) {
      host.querySelector('[data-f=waiting]').value = wait;
      host.querySelector('[data-f=note]').value = note;
    }
  }

  body.addEventListener('click', (e) => {
    const b = e.target.closest('[data-act=plan-edit]');
    if (!b) return;
    const wrap = b.closest('[data-card]');
    const c = rowsNow[+wrap.dataset.card];
    let host = wrap.querySelector('.pl-ed-host');
    if (!host) { host = document.createElement('div'); host.className = 'pl-ed-host'; b.closest('.cd-plan').after(host); }
    if (host.innerHTML) { host.innerHTML = ''; host.onclick = null; return; }
    openEditor(host, c);
  });

  async function loadStock(code, name) {
    cur = { code, name: name || null };
    const seq = ++reqSeq;
    section.style.display = 'none';
    evSection.style.display = 'none';
    let rows = [];
    try {
      const r = await fetch(`/api/stocks/${code}/cards`);
      rows = r.ok ? await r.json() : [];
    } catch { rows = []; }
    if (seq !== reqSeq) return;
    section.style.display = '';
    if (!rows.length) {
      body.innerHTML = '<div class="summary-loading">아직 핵심사항이 없습니다. '
        + '아래 장부의 <b>스터디</b>로 장부를 만든 뒤 오른쪽 위 <b>카드 만들기</b>로 이 종목의 결론(카드)을 정리하면 여기에 보입니다.</div>';
      return;
    }
    rowsNow = rows;
    // 카드가 여럿(종목 + 섹터 장부)이면 장부 이름을 위에 붙여 구분. 계획 고치기는 종목 장부 카드만(데이터 카드)
    body.innerHTML = rows.map((c, i) => `<div data-card="${i}">` + (rows.length > 1 ? `<div class="card-panel-head">
        <span class="led-kind k-${esc(c.kind)}">${esc(c.kind)}</span>
        <a href="/ledger?id=${c.ledger_id}&tab=card">${esc(c.target)}</a></div>` : '')
      + cardHtml(c, { compact: true, noEvents: true, planEdit: c.kind === '종목' && !!c.data })
      + `<div class="card-more"><a href="/ledger?id=${c.ledger_id}&tab=card">이전 판 보기 →</a></div></div>`).join('');
    // 일정 = 종목 카드의 일정 (없으면 처음 데이터 카드)
    const ev = rows.find(c => c.kind === '종목' && c.data?.events?.length) || rows.find(c => c.data?.events?.length);
    if (ev) {
      const t = new Date();
      evMeta.textContent = `오늘 ${t.getMonth() + 1}.${String(t.getDate()).padStart(2, '0')} 기준 · 카드 기준일 ${ev.as_of || '-'}`;
      evBody.innerHTML = eventsHtml(ev.data.events, true);
      evSection.style.display = '';
    }
  }

  return { loadStock };
}
