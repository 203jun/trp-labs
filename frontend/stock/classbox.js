// 종목상세 머리 '분류' 줄: 섹터 · 세부 업종 · 테마(핵심 = 채운 칩, 관련 = 테두리 칩) + [고치기].
// 고치기 = 사람이 직접 (manual → 매달 자동 분류가 덮어쓰지 않음). 테마·세부 업종은 목록에서 고르고,
// 없으면 새 이름을 쳐서 바로 추가(비슷한 이름이 있으면 한 번 묻는다). backend/web/classify.py
const esc = (s) => String(s ?? '').replace(/[&<>"']/g, c =>
  ({ '&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;', "'": '&#39;' }[c]));
const MAX = 3;
let termsCache = null;

async function getTerms(force) {
  if (!termsCache || force) {
    const r = await fetch('/api/class/terms');
    termsCache = r.ok ? await r.json() : { sectors: [], themes: [] };
  }
  return termsCache;
}

export function initClassRow(row, box, code) {
  if (!row || !box) return;
  let cls = null;
  let follows = null;
  let mg = { name: null, auto: null, names: [] };   // 관심종목 '내 묶음' (2026-12-27)   // 우선주면 {code, name} — 보통주 분류를 그대로 보여 주고 고치기도 보통주로

  function view() {
    const tags = row.querySelector('.hero-tags');
    const fl = follows ? `<span class="cls-follows" title="우선주는 보통주 분류를 따릅니다. 고치면 보통주 분류가 바뀝니다">보통주(<span data-tc="${esc(follows.code)}">${esc(follows.name)}</span>) 따름</span>` : '';
    if (!cls) {
      tags.innerHTML = `<span class="cls-none">아직 분류 전</span>${fl}<button type="button" class="cls-edit-btn">고치기</button>`;
      return;
    }
    const th = (cls.themes || []).map(t =>
      `<span class="hero-tag cls-th ${t.level === 'core' ? 'core' : ''}" title="${t.level === 'core' ? '핵심' : '관련'}${t.pct ? ` · 관련 매출 약 ${t.pct}%` : ''}">${esc(t.theme)}</span>`).join('');
    const by = cls.manual ? `사람이 고침 (${esc(cls.classified_by)})` : 'AI 분류';
    tags.innerHTML = `<span class="hero-tag cls-sec" title="${esc(cls.reason || '')}">${esc(cls.sector)}</span>` +
      `<span class="hero-tag cls-ind" title="${esc(cls.reason || '')}">${esc(cls.industry)}</span>${th}` +
      fl + (mg.name ? `<span class="hero-tag cls-mg" title="관심종목 목록에서 이 이름으로 묶음">묶음 ${esc(mg.name)}</span>` : '') + (cls.recheck ? '<span class="cls-recheck" title="사람이 고친 뒤 회사 개요가 바뀌었습니다">다시 보기</span>' : '') +
      `<button type="button" class="cls-edit-btn" title="${by} · ${esc((cls.classified_at || '').slice(0, 10))}">고치기</button>`;
  }

  async function load() {
    const r = await fetch(`/api/stocks/${code}/class`).catch(() => null);
    const j = r && r.ok ? await r.json() : {};
    cls = j.class || null;
    follows = j.follows || null;
    mg = j.my_group || mg;
    view();
  }

  async function openEdit() {
    const t = await getTerms(true);
    const c = cls || { sector: '', industry: '', themes: [], reason: '' };
    const secOpts = t.sectors.map(s => `<option ${s.name === c.sector ? 'selected' : ''}>${esc(s.name)}</option>`).join('');
    const themes = [...(c.themes || [])];
    while (themes.length < MAX) themes.push({ theme: '', level: 'related' });
    box.innerHTML = `<div class="cls-form">
      <datalist id="cls-themes-${code}">${t.themes.map(x => `<option value="${esc(x.name)}">${esc(x.description || '')}</option>`).join('')}</datalist>
      <label><span>섹터</span><select data-f="sector"><option value="">선택</option>${secOpts}</select></label>
      <label><span>세부 업종</span><input data-f="industry" list="cls-ind-${code}" value="${esc(c.industry)}" placeholder="고르거나 새로 입력">
        <datalist id="cls-ind-${code}"></datalist></label>
      <div class="cls-ths"><span>테마 (최대 ${MAX})</span>
        ${themes.slice(0, MAX).map((x, i) => `<div class="cls-th-row">
          <input data-th="${i}" list="cls-themes-${code}" value="${esc(x.theme)}" placeholder="고르거나 새로 입력">
          <select data-lv="${i}"><option value="core" ${x.level === 'core' ? 'selected' : ''}>핵심</option>
            <option value="related" ${x.level !== 'core' ? 'selected' : ''}>관련</option></select></div>`).join('')}
      </div>
      <label class="cls-mg-in"><span>관심종목 묶음</span><input data-f="mygroup" list="cls-mg-${code}" maxlength="30" value="${esc(mg.name || '')}"
          placeholder="${esc(mg.auto ? `비우면 '${mg.auto}'` : '비우면 테마 없음')}">
        <datalist id="cls-mg-${code}">${(mg.names || []).map(n => `<option value="${esc(n)}">`).join('')}</datalist></label>
      <label class="cls-reason"><span>한 줄 근거</span><input data-f="reason" maxlength="120" value="${esc(c.reason || '')}"></label>
      <div class="cls-acts"><button type="button" data-a="save" class="primary">저장</button>
        <button type="button" data-a="cancel">취소</button>
        ${cls && cls.manual ? '<button type="button" data-a="auto" title="사람 고침 표시를 풀고 다음 달 AI 분류에 맡깁니다">AI 분류로 되돌리기</button>' : ''}
        <span class="cls-msg muted">${follows ? `우선주라 보통주(${esc(follows.name)}) 분류를 고칩니다. ` : ''}목록에 없는 이름을 치면 사전에 새로 추가됩니다. 저장하면 매달 AI 분류가 이 종목을 덮어쓰지 않습니다.</span></div></div>`;
    box.hidden = false;
    const fillInd = () => {
      const s = t.sectors.find(x => x.name === box.querySelector('[data-f=sector]').value);
      box.querySelector(`#cls-ind-${code}`).innerHTML = (s ? s.industries : []).map(n => `<option value="${esc(n)}">`).join('');
    };
    fillInd();
    box.querySelector('[data-f=sector]').addEventListener('change', fillInd);
    orig = classKey();
  }

  // 분류 칸이 그대로면 분류는 저장 안 함(사람 고침 표시가 안 붙게) — 내 묶음만 따로 저장
  let orig = '';
  const classKey = () => {
    const q = (s) => box.querySelector(s);
    return JSON.stringify([q('[data-f=sector]').value, q('[data-f=industry]').value.trim(), q('[data-f=reason]').value.trim(),
      [...box.querySelectorAll('[data-th]')].map(i => [i.value.trim(), q(`[data-lv="${i.dataset.th}"]`).value]).filter(x => x[0])]);
  };

  async function saveGroup() {
    const v = box.querySelector('[data-f=mygroup]').value.trim();
    if (v === (mg.name || '')) return true;
    const r = await fetch(`/api/stocks/${code}/my-group`, { method: 'PUT', headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify({ name: v }) }).catch(() => null);
    return !!(r && r.ok);
  }

  async function save(force = []) {
    const t = termsCache;
    const q = (s) => box.querySelector(s);
    const msg = q('.cls-msg');
    if (!(await saveGroup())) { msg.textContent = '관심종목 묶음을 저장하지 못했습니다.'; msg.classList.add('err'); return; }
    if (classKey() === orig) { box.hidden = true; box.innerHTML = ''; await load(); return; }
    const sector = q('[data-f=sector]').value, industry = q('[data-f=industry]').value.trim();
    const sec = t.sectors.find(x => x.name === sector);
    const themes = [...box.querySelectorAll('[data-th]')].map(i => ({
      name: i.value.trim(), level: q(`[data-lv="${i.dataset.th}"]`).value })).filter(x => x.name);
    if (!sector || !industry) { msg.textContent = '섹터와 세부 업종을 고르세요.'; msg.classList.add('err'); return; }
    const names = new Set(t.themes.map(x => x.name));
    const newTerms = [];
    if (!sec || !sec.industries.includes(industry))
      newTerms.push({ kind: 'industry', name: industry, parent: sector, force: force.includes('industry:' + industry) });
    themes.filter(x => !names.has(x.name)).forEach(x =>
      newTerms.push({ kind: 'theme', name: x.name, force: force.includes('theme:' + x.name) }));
    const r = await fetch(`/api/stocks/${code}/class`, {
      method: 'PUT', headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify({ sector, industry, themes, reason: q('[data-f=reason]').value, new_terms: newTerms }) });
    if (r.status === 409) {
      const d = (await r.json()).detail || {};
      if (confirm(`${d.message}.\n그래도 '${d.name}'을(를) 새로 추가할까요?\n(취소하면 목록의 '${d.similar}'을(를) 고를 수 있게 돌아갑니다)`))
        return save([...force, `${d.kind}:${d.name}`]);
      msg.textContent = `'${d.similar}'을(를) 목록에서 고르세요.`; msg.classList.add('err');
      return;
    }
    if (!r.ok) {
      const d = await r.json().catch(() => ({}));
      msg.textContent = typeof d.detail === 'string' ? d.detail : `저장 실패 (${r.status})`; msg.classList.add('err');
      return;
    }
    box.hidden = true; box.innerHTML = '';
    await load();
  }

  row.addEventListener('click', (e) => { if (e.target.closest('.cls-edit-btn')) openEdit(); });
  box.addEventListener('click', async (e) => {
    const a = e.target.closest('[data-a]');
    if (!a) return;
    if (a.dataset.a === 'cancel') { box.hidden = true; box.innerHTML = ''; }
    else if (a.dataset.a === 'save') save();
    else if (a.dataset.a === 'auto') {
      await fetch(`/api/stocks/${code}/class`, { method: 'PUT', headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify({ auto: true }) });
      box.hidden = true; box.innerHTML = '';
      await load();
    }
  });
  load();
}
