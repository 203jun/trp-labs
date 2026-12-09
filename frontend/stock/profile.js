// 기업정보: '종목 요약' 카드 안의 섹션 버튼 7개 → 누르면 카드 안에서 그 섹션 본문이 펼쳐진다.
// 본문은 claude.ai(MCP)가 프롬프트 '기업정보 공통 + 섹션'으로 쓰고 "저장"한 것(stock_profiles, 판 보관).
// 만든 섹션 = ✓, 오래된 섹션(STALE_DAYS 초과) = 흐리게. [만들기]/[다시 만들기] = claude.ai 새 대화를 시작 문구로 연다.
import { mdHtml } from '../common/md.js?v=1';
import { confirmDelete } from '../common/confirm_delete.js?v=1';

const esc = (s) => String(s ?? '').replace(/[&<>"']/g, c =>
  ({ '&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;', "'": '&#39;' }[c]));
const day = (iso) => !iso ? '' : new Date(iso).toLocaleDateString('sv-SE', { timeZone: 'Asia/Seoul' });

// 본문 끝의 '## 출처'(또는 참고 자료)는 접어 둔다 — 평소엔 안 보고, 숫자가 의심될 때 펼쳐 확인
function bodyHtml(md) {
  const lines = (md || '').replace(/\r\n/g, '\n').split('\n');
  const i = lines.findIndex(l => /^#{1,3}\s*(출처|참고\s*자료|자료\s*출처)\s*$/.test(l.trim()));
  if (i < 0) return `<div class="lg-md pf-body">${mdHtml(md)}</div>`;
  const rest = lines.slice(i + 1).join('\n');
  return `<div class="lg-md pf-body">${mdHtml(lines.slice(0, i).join('\n'))}</div>`
    + (rest.trim() ? `<details class="pf-src"><summary>출처</summary><div class="lg-md pf-body">${mdHtml(rest)}</div></details>` : '');
}

export function initProfile() {
  const box = document.getElementById('profile-box');
  let cur = { code: null, name: null, sections: [], open: null, staleDays: 180 };
  let reqSeq = 0;

  const sec = (key) => cur.sections.find(s => s.key === key);

  function renderChips() {
    box.innerHTML = `
      <div class="pf-row">
        <span class="pf-label">기업정보</span>
        <div class="pf-chips">${cur.sections.map(s => `
          <button type="button" class="pf-chip${s.latest ? ' has' : ''}${s.latest?.stale ? ' stale' : ''}${cur.open === s.key ? ' active' : ''}"
            data-key="${s.key}" title="${s.latest ? `${day(s.latest.created_at)} · ${esc(s.latest.created_by || '')}${s.latest.stale ? ` (${cur.staleDays}일 지남)` : ''}` : '아직 없음'}">
            ${s.latest ? '<span class="pf-ok">✓</span>' : ''}${esc(s.title)}</button>`).join('')}
        </div>
      </div>
      <div class="pf-panel" id="pf-panel" hidden></div>`;
  }

  async function renderPanel(key, versionId = null) {
    const panel = document.getElementById('pf-panel');
    const s = sec(key);
    if (!s) { panel.hidden = true; return; }
    panel.hidden = false;
    let v = s.latest;
    if (versionId && v && versionId !== v.id) {
      try {
        const r = await fetch(`/api/profiles/${versionId}`);
        if (r.ok) v = { ...(await r.json()), old: true };
      } catch { /* 최신 판 그대로 */ }
    }
    const make = s.latest ? '다시 만들기' : '만들기';
    const head = `
      <div class="pf-head">
        <h4>${esc(s.title)}</h4>
        ${v ? `<span class="pf-meta${s.latest.stale && !v.old ? ' stale' : ''}">${day(v.created_at)} · ${esc(v.created_by || '')}${
          s.latest.stale && !v.old ? ` · ${cur.staleDays}일 넘음` : ''}</span>` : ''}
        ${s.versions.length > 1 ? `<select class="pf-ver" aria-label="판">${s.versions.map((x, i) => `
          <option value="${x.id}"${x.id === v.id ? ' selected' : ''}>${i === 0 ? '최신' : `이전 ${i}`} · ${day(x.created_at)}</option>`).join('')}
        </select>` : ''}
        <span class="pf-sp"></span>
        <button type="button" class="broker-chip pf-make" title="claude.ai 를 열어 이 섹션을 작성 (TRP Labs 커넥터 필요)">${make}</button>
        ${v ? '<button type="button" class="broker-chip pf-del" title="보고 있는 판 삭제">삭제</button>' : ''}
        <button type="button" class="broker-chip pf-close">접기</button>
      </div>`;
    const body = v
      ? `${v.old ? '<div class="pf-old">이전 판을 보고 있습니다.</div>' : ''}${bodyHtml(v.body)}`
      : `<div class="summary-loading">아직 없습니다. <b>만들기</b>를 누르면 claude.ai 가 열립니다 —
           작성된 내용을 보고 "저장"이라고 하면 여기에 들어옵니다.</div>`;
    panel.innerHTML = head + body;
    panel.dataset.vid = v ? v.id : '';
  }

  function openSection(key) {
    cur.open = cur.open === key ? null : key;
    box.querySelectorAll('.pf-chip').forEach(b => b.classList.toggle('active', b.dataset.key === cur.open));
    if (cur.open) renderPanel(cur.open);
    else document.getElementById('pf-panel').hidden = true;
  }

  box.addEventListener('click', async (e) => {
    const chip = e.target.closest('.pf-chip');
    if (chip) { openSection(chip.dataset.key); return; }
    if (e.target.closest('.pf-close')) { openSection(cur.open); return; }
    const mk = e.target.closest('.pf-make');
    if (mk) {
      const s = sec(cur.open);
      const heroName = document.querySelector('#stock-hero h2')?.firstChild?.textContent?.trim();
      const name = cur.name || heroName || cur.code;
      // 짧은 시작 문구만. 프롬프트(공통 + 섹션)와 종목 자료는 Claude 가 MCP 로 받아 간다.
      const text = `TRP 기업정보: ${s.title} — ${name}(${cur.code})`;
      window.open('https://claude.ai/new?q=' + encodeURIComponent(text), '_blank', 'noopener');
      try { await navigator.clipboard.writeText(text); } catch { /* 열기는 됨 */ }
      const t = mk.textContent;
      mk.textContent = '열림 (문구 복사됨)';
      setTimeout(() => { mk.textContent = t; }, 2500);
      return;
    }
    if (e.target.closest('.pf-del')) {
      const panel = document.getElementById('pf-panel');
      const vid = +panel.dataset.vid;
      const s = sec(cur.open);
      if (!vid || !(await confirmDelete('기업정보 삭제',
        `'${s.title}' 의 이 판(${day(s.versions.find(x => x.id === vid)?.created_at)})이 지워집니다.`))) return;
      const r = await fetch(`/api/profiles/${vid}`, { method: 'DELETE' });
      if (!r.ok) { alert('삭제하지 못했습니다'); return; }
      const keep = cur.open;
      await load(cur.code, cur.name);
      cur.open = null;
      openSection(keep);
    }
  });
  box.addEventListener('change', (e) => {
    if (e.target.classList.contains('pf-ver')) renderPanel(cur.open, +e.target.value);
  });

  async function load(code, name) {
    const seq = ++reqSeq;
    cur = { ...cur, code, name: name || null, sections: [], open: null };
    box.innerHTML = '';
    let d = null;
    try {
      const r = await fetch(`/api/stocks/${code}/profiles`);
      d = r.ok ? await r.json() : null;
    } catch { d = null; }
    if (seq !== reqSeq || !d) return;
    cur.sections = d.sections;
    cur.staleDays = d.stale_days;
    renderChips();
  }

  return { loadStock: load };
}
