// 핵심사항: 이 종목에 연결된 장부의 최신 카드(claude.ai → MCP save_card)를 보여 준다.
// 카드가 없으면 안내 문구. 이전 판·근거 대응은 보여 주지 않는다(장부 화면 [카드] 탭에서 본다).
// [카드 만들기] = claude.ai 새 대화 'TRP 카드 만들기: 종목(코드)' (장부가 있어야 함 — 없으면 MCP 가 알려 줌)
// 계획 칸은 [카드 만들기]가 한 번에 만든다(2026-12-18 계획 채우기 따로 만들기는 뺌).
// 계획 선(2026-12-25): [다시 고르기] = POST /api/stocks/{code}/plan/auto (서버가 지금 후보로 위 2·위 1·아래 1·아래 2)
//   [직접 고르기] = 후보 목록(/api/stocks/{code}/plan-zones)에서 칸마다 선을 골라 PUT /api/stocks/{code}/plan (mode manual) → 새 판.
import { reviewStockBox } from '../common/card_review.js?v=3';
import { cardHtml, eventsHtml } from '../common/card_view.js?v=24';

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

  // ---------- 계획 선 (2026-12-25): [다시 고르기] = 서버가 지금 후보로 · [직접 고르기] = 후보 목록에서 사람이 ----------
  const ORDER = ['위 2', '위 1', '아래 1', '아래 2'];
  const fmt = (n) => Number(n).toLocaleString();
  async function openPicker(host, card) {
    const plan = card.data?.plan || {};
    host.innerHTML = '<div class="pl-ed">후보 구간 불러오는 중…</div>';
    let zd;
    try { const r = await fetch(`/api/stocks/${cur.code}/plan-zones`); zd = r.ok ? await r.json() : null; } catch { zd = null; }
    if (!zd || !zd.zones.length) { host.innerHTML = '<div class="pl-ed">가격대 후보가 없어 선을 고를 수 없습니다.</div>'; return; }
    const zones = [...zd.zones].sort((a, b) => b.hi - a.hi);
    const pick = zones.map(() => '');
    const alert = zones.map(() => false), watch = zones.map(() => ''), reason = zones.map(() => '');   // 알림 선 (2026-12-31)
    (plan.levels || []).forEach(x => {
      const i = zones.findIndex(z => x.lo >= z.lo * 0.98 && x.hi <= z.hi * 1.02);
      if (i >= 0 && ORDER.includes(x.role)) {
        pick[i] = x.role; alert[i] = !!x.alert; watch[i] = x.watch || ''; reason[i] = x.reason || '';
      }
    });
    if (!pick.some(Boolean)) zones.forEach((z, i) => { pick[i] = z.auto || ''; });   // 예전 계획이면 자동 선택으로 시작
    const draw = () => {
      let nowDone = false;
      const rows = [];
      zones.forEach((z, i) => {
        if (!nowDone && z.line_side === 'below') { rows.push(`<div class="pl-pick-now">── 현재가 ${fmt(zd.close)} ──</div>`); nowDone = true; }
        const opts = z.line_side === 'above' ? ['위 2', '위 1'] : ['아래 1', '아래 2'];
        rows.push(`<div class="pl-pick-row${pick[i] ? ' on' : ''}" data-i="${i}">
          <select data-f="role"><option value="">안 씀</option>${opts.map(o => `<option${pick[i] === o ? ' selected' : ''}>${o}</option>`).join('')}</select>
          <span class="rng">${z.lo === z.hi ? fmt(z.lo) : `${fmt(z.lo)}~${fmt(z.hi)}`}</span>
          <span class="dist">${z.side === 'at' ? '지금 걸침' : `${z.dist > 0 ? '+' : ''}${z.dist}%`}</span>
          <span class="sc" title="겹친 근거 ${z.score}가지${z.families ? ': ' + z.families.join('·') : ''}">${z.ref ? '<span class="ref">참고</span>' : '●'.repeat(Math.min(z.score, 5))}</span>
          <span class="why">${esc(z.why)}${z.auto ? ` <small title="[서버로 다시 고르기]를 누르면 서버가 고를 선">· 자동이면 ${esc(z.auto)}</small>` : ''}</span>
          ${pick[i] ? `<span class="pl-alert"><label title="알림 선 — 그날 고가·저가가 닿으면 매일 점검·아침 판·텔레그램 맨 위 (최대 2개)"><input type="checkbox" data-f="alert"${alert[i] ? ' checked' : ''}> ◆ 알림</label>
            ${alert[i] ? `<input type="text" data-f="watch" maxlength="160" placeholder="닿으면 볼 것 (한 문장)" value="${esc(watch[i])}">` : ''}</span>` : ''}</div>`);
      });
      if (!nowDone) rows.push(`<div class="pl-pick-now">── 현재가 ${fmt(zd.close)} ──</div>`);
      host.innerHTML = `<div class="pl-ed">
        <div class="pl-ed-help">기준 ${esc(zd.base_date)} 종가 <b>${fmt(zd.close)}원</b> · 서버 가격대 후보에서 위 2·위 1(현재가 위), 아래 1·아래 2(현재가 아래)를 고릅니다.
          순서는 위 2 > 위 1 > 현재가 > 아래 1 > 아래 2. ◆ 알림을 켜면 그 선에 닿은 날 매일 점검이 봅니다(최대 2개). 직접 고른 선은 주간 갱신 때 가격이 넘었을 때만 다시 맞춰집니다.</div>
        <div class="pl-pick">${rows.join('')}</div>
        <div class="pl-ed-btns"><button type="button" class="primary" data-act="save">저장 (새 판)</button>
          <button type="button" data-act="auto-fill" title="서버가 고를 선으로 채우기 (저장은 따로)">자동 선택으로 채우기</button>
          <button type="button" data-act="cancel">취소</button><span class="pl-ed-err"></span></div></div>`;
    };
    draw();
    host.onchange = (e) => {
      const row = e.target.closest('.pl-pick-row');
      if (!row) return;
      const i = +row.dataset.i;
      if (e.target.dataset.f === 'alert') { alert[i] = e.target.checked; draw(); return; }
      if (e.target.dataset.f === 'watch') { watch[i] = e.target.value; return; }
      const v = e.target.value;
      if (v) pick.forEach((r, k) => { if (r === v && k !== i) pick[k] = ''; });   // 같은 선은 한 곳만
      pick[i] = v;
      draw();
    };
    host.oninput = (e) => {
      const row = e.target.closest('.pl-pick-row');
      if (row && e.target.dataset.f === 'watch') watch[+row.dataset.i] = e.target.value;
    };
    host.onclick = async (e) => {
      const act = e.target.closest('[data-act]')?.dataset.act;
      if (!act) return;
      if (act === 'cancel') { host.innerHTML = ''; host.onclick = host.onchange = host.oninput = null; return; }
      if (act === 'auto-fill') { zones.forEach((z, i) => { pick[i] = z.auto || ''; }); draw(); return; }
      if (act === 'save') {
        const err = host.querySelector('.pl-ed-err');
        const levels = zones.map((z, i) => pick[i] ? { role: pick[i], lo: z.lo, hi: z.hi, alert: alert[i],
          watch: alert[i] ? watch[i].trim() : '', reason: reason[i] } : null).filter(Boolean);
        if (!levels.length) { err.textContent = '선을 하나 이상 고르세요.'; return; }
        if (levels.filter(x => x.alert).length > 2) { err.textContent = '알림 선은 최대 2개입니다.'; return; }
        const res = await fetch(`/api/stocks/${cur.code}/plan`, { method: 'PUT', headers: { 'Content-Type': 'application/json' },
          body: JSON.stringify({ plan: { levels } }) });
        if (!res.ok) { const j = await res.json().catch(() => ({})); err.textContent = j.detail || '저장 실패'; return; }
        host.onclick = host.onchange = host.oninput = null;
        loadStock(cur.code, cur.name);
      }
    };
  }

  body.addEventListener('click', async (e) => {
    const auto = e.target.closest('[data-act=plan-auto]');
    if (auto) {
      // AI 가 고른 선이면 지워진다는 것을 먼저 확인 (2026-12-31 — 실수로 눌러 AI 선·이유·알림이 사라짐)
      const pc = rowsNow[+(auto.closest('[data-card]')?.dataset.card ?? 0)]?.data?.plan || {};
      const hasAi = pc.mode === 'ai' || (pc.levels || []).some(x => x.src === 'ai' || x.alert || x.reason);
      if (hasAi && !confirm('AI 가 고른 선과 선마다 이유·◆ 알림 선이 모두 지워지고 서버 자동 선으로 바뀝니다.\n'
        + '(되돌리려면 장부 화면 [카드] 탭에서 새로 생긴 판을 지우면 됩니다)\n\n계속할까요?')) return;
      auto.disabled = true;
      auto.textContent = '고르는 중…';
      const res = await fetch(`/api/stocks/${cur.code}/plan/auto`, { method: 'POST' }).catch(() => null);
      if (!res || !res.ok) {
        const j = res ? await res.json().catch(() => ({})) : {};
        auto.textContent = '실패';
        auto.title = j.detail || '다시 고르지 못했습니다';
        setTimeout(() => { auto.disabled = false; auto.textContent = '서버로 다시 고르기'; }, 2500);
        return;
      }
      loadStock(cur.code, cur.name);
      return;
    }
    const b = e.target.closest('[data-act=plan-edit]');
    if (!b) return;
    const wrap = b.closest('[data-card]');
    const c = rowsNow[+wrap.dataset.card];
    let host = wrap.querySelector('.pl-ed-host');
    if (!host) { host = document.createElement('div'); host.className = 'pl-ed-host'; b.closest('.cd-plan').after(host); }
    if (host.innerHTML) { host.innerHTML = ''; host.onclick = host.onchange = host.oninput = null; return; }
    openPicker(host, c);
  });

  async function loadStock(code, name) {
    cur = { code, name: name || null };
    const seq = ++reqSeq;
    section.style.display = 'none';
    evSection.style.display = 'none';
    let rows = [];
    let rv = null;
    try {
      const [r, r2] = await Promise.all([fetch(`/api/stocks/${code}/cards`), fetch(`/api/stocks/${code}/card-review`).catch(() => null)]);
      rows = r.ok ? await r.json() : [];
      rv = r2 && r2.ok ? await r2.json() : null;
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
    body.innerHTML = reviewStockBox(rv) + rows.map((c, i) => `<div data-card="${i}">` + (rows.length > 1 ? `<div class="card-panel-head">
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
