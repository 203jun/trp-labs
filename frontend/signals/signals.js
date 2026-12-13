// 설정 '신호' 탭: 신호마다 칩 글자 · 기준(계산 방식) · 설명(두 사람이 씀) · 점검 대상 켜기.
// 신호는 일봉으로 그때그때 계산 (backend/web/signals.py). 여기서 바꾸는 건 기준 숫자·설명·켜기뿐.
const esc = (s) => String(s ?? '').replace(/[&<>"']/g, c =>
  ({ '&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;', "'": '&#39;' }[c]));
const when = (t) => t ? new Date(t).toLocaleString('ko-KR', { month: '2-digit', day: '2-digit', hour: '2-digit', minute: '2-digit' }) : '';

const el = document.getElementById('sig-list');

async function put(key, body) {
  const r = await fetch(`/api/signals/settings/${key}`, {
    method: 'PUT', headers: { 'Content-Type': 'application/json' }, body: JSON.stringify(body) });
  if (!r.ok) {
    const e = await r.json().catch(() => ({}));
    throw new Error(e.detail || `저장 실패 (${r.status})`);
  }
}

function paramInputs(g) {
  return Object.entries(g.params).map(([k, v]) => {
    let input;
    if (Array.isArray(v) && typeof v[0] === 'string') {   // 단어 목록 (공시)
      return `<label class="sig-param sig-kw"><span>${esc(g.param_labels[k] || k)}</span>
        <textarea rows="2" data-p="${k}" data-kw="1">${esc(v.join(', '))}</textarea></label>`;
    }
    input = Array.isArray(v)
      ? v.map((x, i) => `<input type="number" data-p="${k}" data-i="${i}" value="${x}">`).join('')
      : `<input type="number" data-p="${k}" value="${v}">`;
    return `<label class="sig-param"><span>${esc(g.param_labels[k] || k)}</span><div>${input}</div></label>`;
  }).join('');
}

function render(d) {
  el.innerHTML = d.groups.map(g => `<section class="sig-group" data-group="${esc(g.key)}">
    <h3>${esc(g.title)}</h3>
    ${Object.keys(g.params).length ? `<div class="sig-params">${paramInputs(g)}
      <button type="button" class="sig-save-params">기준 저장</button>
      <span class="sig-msg muted">${g.updated_by ? `${esc(g.updated_by)} · ${when(g.updated_at)}` : '기본값'}</span></div>` : ''}
    ${g.signals.length ? `<div class="tbl-wrap"><table class="sig-tbl"><thead><tr><th>칩</th><th>기준</th><th>설명 (칩에 마우스를 올리면 보임)</th>${g.signals.some(s => s.rank != null) ? '<th class="sig-rank-h" title="목록에는 추세 + 순위가 가장 높은 사건 하나만 보입니다">대표 순위</th>' : ''}<th></th></tr></thead><tbody>
    ${g.signals.map(s => `<tr data-key="${esc(s.key)}">
      <td class="sig-chip"><span class="t-sig ${esc(s.tone || 'mid')}">${esc(s.chip)}${s.when ? `<small>${esc(s.when)}</small>` : ''}</span></td>
      <td class="sig-rule">${esc(s.rule)}</td>
      <td><textarea rows="2" class="sig-note">${esc(s.note)}</textarea></td>
      ${g.signals.some(x => x.rank != null) ? `<td class="sig-rank">${s.rank != null ? `<input type="number" min="1" max="99" value="${s.rank}">` : ''}</td>` : ''}
      <td class="sig-act">
        ${s.switch ? `<label class="sig-on"><input type="checkbox" ${s.enabled ? 'checked' : ''}> 대기 종목 점검</label>` : ''}
        <button type="button" class="sig-save">저장</button>
        <div class="sig-msg muted">${s.updated_by ? `${esc(s.updated_by)} · ${when(s.updated_at)}` : ''}</div></td></tr>`).join('')}
    </tbody></table></div>` : ''}</section>`).join('');
}

el.addEventListener('click', async (e) => {
  const btn = e.target.closest('button');
  if (!btn) return;
  const msg = (btn.parentElement.querySelector('.sig-msg'));
  try {
    if (btn.classList.contains('sig-save')) {
      const tr = btn.closest('tr');
      const body = { note: tr.querySelector('.sig-note').value };
      const on = tr.querySelector('.sig-on input');
      const rk = tr.querySelector('.sig-rank input');
      if (rk) body.rank = parseInt(rk.value, 10);
      if (on) body.enabled = on.checked;
      await put(tr.dataset.key, body);
    } else if (btn.classList.contains('sig-save-params')) {
      const sec = btn.closest('.sig-group'), params = {};
      sec.querySelectorAll('.sig-params textarea[data-kw]').forEach(t => { params[t.dataset.p] = t.value; });
      sec.querySelectorAll('.sig-params input').forEach(i => {
        const v = parseInt(i.value, 10);
        if (i.dataset.i != null) (params[i.dataset.p] ||= [])[+i.dataset.i] = v;
        else params[i.dataset.p] = v;
      });
      await put(sec.dataset.group, { params });
    } else return;
    await load();
  } catch (err) {
    if (msg) { msg.textContent = err.message; msg.classList.add('err'); }
  }
});

export async function load() {
  const r = await fetch('/api/signals/settings');
  if (!r.ok) { el.innerHTML = '<div class="empty">불러오지 못했습니다.</div>'; return; }
  render(await r.json());
}
