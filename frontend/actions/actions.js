// 설정 '행동 규칙' 탭 (2026-12-25, backend/web/actions.py): 모든 종목에 적용하는 '이런 일이 나면 이렇게 한다'.
// 규칙 = 조건 몇 개(모두 맞아야, 서버가 계산하는 것 중에서 고름) + 문구(가지고 있다면 / 없다면). 맞으면 매일 점검 알림 아래 '⚑'.
import { confirmDelete } from '/static/common/confirm_delete.js';

const esc = (s) => String(s ?? '').replace(/[&<>"']/g, c =>
  ({ '&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;', "'": '&#39;' }[c]));
const el = document.getElementById('act-list');
let data = null;

async function api(method, url, body) {
  const r = await fetch(url, { method, headers: { 'Content-Type': 'application/json' }, body: body ? JSON.stringify(body) : undefined });
  if (!r.ok) { const e = await r.json().catch(() => ({})); throw new Error(e.detail || `실패 (${r.status})`); }
  return r.json();
}

function condEditor(cd, i) {
  const C = data.conds;
  const typeSel = `<select data-f="type">${Object.entries(C).map(([k, v]) =>
    `<option value="${k}"${k === cd.type ? ' selected' : ''}>${esc(v.label)}</option>`).join('')}</select>`;
  const spec = C[cd.type] || {};
  let val = '';
  if (spec.kind === 'signal') {
    val = `<select data-f="value">${data.signals.map(s => `<option value="${esc(s.key)}"${s.key === cd.value ? ' selected' : ''}>${esc(s.group)} · ${esc(s.chip)}</option>`).join('')}</select>`;
  } else if (spec.kind === 'list') {
    val = `<select data-f="value">${spec.values.map(v => `<option${v === cd.value ? ' selected' : ''}>${esc(v)}</option>`).join('')}</select>`;
  } else {
    val = `<input data-f="value" type="number" step="any" value="${esc(cd.value ?? '')}" style="width:80px"> ${esc(spec.unit || '')}
      <select data-f="op"><option value=">="${cd.op !== '<=' ? ' selected' : ''}>이상</option><option value="<="${cd.op === '<=' ? ' selected' : ''}>이하</option></select>`;
  }
  return `<div class="act-cd" data-i="${i}">${typeSel} ${val} <button type="button" data-act="cd-del" title="이 조건 빼기">×</button></div>`;
}

function editor(r) {
  const conds = r.conds.length ? r.conds : [{ type: 'signal', value: data.signals[0]?.key }];
  return `<div class="act-ed" data-id="${r.id || ''}">
    <label>이름 <input data-f="name" value="${esc(r.name || '')}" maxlength="40" placeholder="예: 고점 장대 음봉"></label>
    <div class="act-ed-t">조건 <small class="muted">(모두 맞아야 — 매일 점검 기준일 하루로 계산)</small></div>
    <div class="act-cds">${conds.map(condEditor).join('')}</div>
    <button type="button" data-act="cd-add">+ 조건</button>
    <label>가지고 있다면 <input data-f="hold" value="${esc(r.hold || '')}" maxlength="120" placeholder="예: 비중 50% 축소"></label>
    <label>없다면 <input data-f="nohold" value="${esc(r.nohold || '')}" maxlength="120" placeholder="비워도 됨"></label>
    <div class="act-btns"><button type="button" class="primary" data-act="save">저장</button><button type="button" data-act="cancel">취소</button>
      <span class="act-err"></span></div></div>`;
}

function readEditor(box) {
  const conds = [...box.querySelectorAll('.act-cd')].map(d => {
    const o = { type: d.querySelector('[data-f=type]').value, value: d.querySelector('[data-f=value]')?.value };
    const op = d.querySelector('[data-f=op]');
    if (op) o.op = op.value;
    return o;
  });
  const g = (f) => box.querySelector(`[data-f=${f}]`).value;
  return { name: g('name'), conds, hold: g('hold'), nohold: g('nohold') };
}

function draw() {
  const rows = data.rules.map(r => `<li class="act-row${r.enabled ? '' : ' off'}" data-id="${r.id}">
    <div class="act-h"><b>⚑ ${esc(r.name)}</b>
      <label class="sig-switch" title="끄면 매일 점검에서 안 봄"><input type="checkbox" data-act="toggle" ${r.enabled ? 'checked' : ''}>
        <span class="sig-track"><span class="sig-knob"></span></span><span class="sig-switch-t">${r.enabled ? '켜짐' : '꺼짐'}</span></label>
      <button type="button" data-act="edit">고치기</button><button type="button" data-act="del">삭제</button></div>
    <div class="act-c">조건: ${r.conds_text.map(esc).join(' <i>그리고</i> ')}</div>
    <div class="act-a">${r.hold ? `가지고 있다면: <b>${esc(r.hold)}</b>` : ''}${r.hold && r.nohold ? ' · ' : ''}${r.nohold ? `없다면: <b>${esc(r.nohold)}</b>` : ''}</div>
    <div class="act-m muted">${esc(r.updated_by || '')} ${esc((r.updated_at || '').slice(0, 10))}</div></li>`).join('');
  el.innerHTML = `<ul class="act-list">${rows || '<li class="muted">규칙 없음</li>'}</ul>
    <button type="button" data-act="new" class="act-new">+ 규칙 추가</button><div class="act-new-box"></div>`;
}

export async function load() {
  try { data = await api('GET', '/api/action-rules'); } catch (e) { el.innerHTML = `<div class="empty">${esc(e.message)}</div>`; return; }
  draw();
}

el.addEventListener('change', async (e) => {
  const t = e.target;
  if (t.dataset.act === 'toggle') {
    const id = t.closest('.act-row').dataset.id;
    try { await api('PUT', `/api/action-rules/${id}`, { enabled: t.checked }); } catch (err) { alert(err.message); }
    load();
    return;
  }
  if (t.dataset.f === 'type') {          // 조건 종류를 바꾸면 값 칸을 그 종류에 맞게
    const box = t.closest('.act-cd'), i = +box.dataset.i;
    const spec = data.conds[t.value];
    const cd = { type: t.value, value: spec.kind === 'signal' ? data.signals[0]?.key : spec.kind === 'list' ? spec.values[0] : '' , op: '>=' };
    box.outerHTML = condEditor(cd, i);
  }
});

el.addEventListener('click', async (e) => {
  const b = e.target.closest('[data-act]');
  if (!b || b.dataset.act === 'toggle') return;
  const act = b.dataset.act;
  const row = b.closest('.act-row');
  const rule = row ? data.rules.find(r => String(r.id) === row.dataset.id) : null;
  if (act === 'new') { el.querySelector('.act-new-box').innerHTML = editor({ conds: [] }); return; }
  if (act === 'edit') { row.insertAdjacentHTML('beforeend', editor(rule)); b.disabled = true; return; }
  if (act === 'del') {
    if (!(await confirmDelete('행동 규칙 삭제', `'${rule.name}' 규칙이 지워집니다. (지난 매일 점검에 붙은 표시는 남음)`))) return;
    try { await api('DELETE', `/api/action-rules/${rule.id}`); } catch (err) { alert(err.message); }
    load();
    return;
  }
  const box = b.closest('.act-ed');
  if (!box) return;
  if (act === 'cancel') { load(); return; }
  if (act === 'cd-add') {
    const cds = box.querySelector('.act-cds');
    cds.insertAdjacentHTML('beforeend', condEditor({ type: 'chg', op: '<=', value: '' }, cds.children.length));
    return;
  }
  if (act === 'cd-del') { b.closest('.act-cd').remove(); return; }
  if (act === 'save') {
    const id = box.dataset.id;
    try {
      await api(id ? 'PUT' : 'POST', id ? `/api/action-rules/${id}` : '/api/action-rules', readEditor(box));
      load();
    } catch (err) { box.querySelector('.act-err').textContent = err.message; }
  }
});
