// 설정 '행동 규칙' 탭 (2026-12-25, backend/web/actions.py): 모든 종목에 적용하는 '이런 일이 나면 이렇게 한다'.
// 규칙은 코드(DEFAULT_RULES)가 정하고, 여기서는 켜기/끄기만. 맞으면 매일 점검 알림 아래 '⚑'.
const esc = (s) => String(s ?? '').replace(/[&<>"']/g, c =>
  ({ '&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;', "'": '&#39;' }[c]));
const el = document.getElementById('act-list');

function draw(rules) {
  el.innerHTML = `<ul class="act-list">${rules.map(r => `<li class="act-row${r.enabled ? '' : ' off'}" data-id="${r.id}">
    <div class="act-h"><b>⚑ ${esc(r.name)}</b>
      <label class="sig-switch" title="끄면 매일 점검에서 안 봄"><input type="checkbox" data-act="toggle" ${r.enabled ? 'checked' : ''}>
        <span class="sig-track"><span class="sig-knob"></span></span><span class="sig-switch-t">${r.enabled ? '켜짐' : '꺼짐'}</span></label></div>
    <div class="act-c">조건: ${r.conds_text.map(esc).join(' <i>그리고</i> ')}</div>
    <div class="act-a">${r.hold ? `가지고 있다면: <b>${esc(r.hold)}</b>` : ''}${r.hold && r.nohold ? ' · ' : ''}${r.nohold ? `없다면: <b>${esc(r.nohold)}</b>` : ''}</div>
  </li>`).join('') || '<li class="muted">규칙 없음</li>'}</ul>`;
}

export async function load() {
  const r = await fetch('/api/action-rules');
  if (!r.ok) { el.innerHTML = `<div class="empty">불러오지 못했습니다 (${r.status})</div>`; return; }
  draw((await r.json()).rules);
}

el.addEventListener('change', async (e) => {
  const t = e.target;
  if (t.dataset.act !== 'toggle') return;
  const id = t.closest('.act-row').dataset.id;
  const r = await fetch(`/api/action-rules/${id}`, { method: 'PUT', headers: { 'Content-Type': 'application/json' },
    body: JSON.stringify({ enabled: t.checked }) });
  if (!r.ok) alert(`저장 실패 (${r.status})`);
  load();
});
