// 설정 '신호' 탭: ① 대표 순위·점검 기준(순위 바꾸기 + '몇 위까지 혼자서도 점검') ② 묶음별 신호 표(칩 · 기준 · 설명 · 대기 종목 점검 켜기).
// 신호는 일봉으로 그때그때 계산 (backend/web/signals.py). 여기서 바꾸는 건 순위·기준선·점검 켜기뿐 — 기준 숫자·설명은 보기만.
const esc = (s) => String(s ?? '').replace(/[&<>"']/g, c =>
  ({ '&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;', "'": '&#39;' }[c]));

const el = document.getElementById('sig-list');

// 순위는 짝(상향·하향 등)을 한 줄로 묶어 같이 바꾼다
// 짝은 순위를 함께 — 2026-12-30 백테스트로 신고가·신저가·최대거래 양봉/음봉은 순위가 달라져 따로
const PAIRS = [['disc_bad'], ['disc_good'], ['disc_mid'], ['op_up', 'op_down'], ['high_long'], ['near_high'], ['low_long'],
  ['vol_up'], ['vol_down'], ['pullback'], ['tp_up', 'tp_down'], ['duo_buy', 'duo_sell'], ['high_short'], ['low_short'],
  ['vol_mid'], ['rp_new'], ['tp_keep']];

let data = null;

async function put(key, body) {
  const r = await fetch(`/api/signals/settings/${key}`, {
    method: 'PUT', headers: { 'Content-Type': 'application/json' }, body: JSON.stringify(body) });
  if (!r.ok) {
    const e = await r.json().catch(() => ({}));
    throw new Error(e.detail || `저장 실패 (${r.status})`);
  }
}

const chip = (s) => `<span class="t-sig ${esc(s.tone || 'mid')}">${esc(s.chip)}${s.when ? `<small>${esc(s.when)}</small>` : ''}</span>`;
const toggle = (key, on) => `<label class="sig-switch" title="이 신호가 난 관심(☆) 종목도 새벽 매일 점검">
  <input type="checkbox" data-key="${esc(key)}" ${on ? 'checked' : ''}><span class="sig-track"><span class="sig-knob"></span></span>
  <span class="sig-switch-t">${on ? '점검' : '꺼짐'}</span></label>`;

function fmtVal(v) {
  if (Array.isArray(v)) return typeof v[0] === 'string' ? v.map(esc).join(', ') : v.join(' · ');
  return esc(v);
}

function paramView(g) {
  const kw = [], num = [];
  for (const [k, v] of Object.entries(g.params)) {
    const row = `<div class="sig-pv${k.startsWith('kw_') ? ' kw' : ''}"><span>${esc((g.param_labels[k] || k).replace(' (쉼표로 구분)', ''))}</span><b>${fmtVal(v) || '-'}</b></div>`;
    (k.startsWith('kw_') ? kw : num).push(row);
  }
  return `<div class="sig-pvs">${num.join('')}${kw.join('')}</div>`;
}

function rankSection(d) {
  const all = Object.fromEntries(d.groups.flatMap(g => g.signals.map(s => [s.key, { ...s, group: g.title }])));
  const common = d.groups.find(g => g.key === 'common').params;
  const strong = common.strong;
  const rows = PAIRS.filter(p => p.every(k => all[k])).map(p => ({
    keys: p, sigs: p.map(k => all[k]), rank: Math.min(...p.map(k => all[k].rank ?? 99)),
  })).sort((a, b) => a.rank - b.rank);
  const st = all.stage_change;
  const row = (r) => {
    const off = r.sigs.every(s => !s.enabled);
    return `<li class="sig-rk${off ? ' off' : ''}" data-keys="${r.keys.join(',')}">
      <span class="sig-step"><button type="button" data-d="-1" title="순위 올리기" ${r.rank <= 1 ? 'disabled' : ''}>▲</button>
        <input type="number" min="1" max="99" value="${r.rank}"><button type="button" data-d="1" title="순위 내리기" ${r.rank >= 99 ? 'disabled' : ''}>▼</button></span>
      <span class="sig-rk-chips">${r.sigs.map(chip).join('')}</span>
      <span class="sig-rk-g muted">${esc(r.sigs[0].group)}${off ? ' · 점검 꺼짐' : ''}</span></li>`;
  };
  const strongRows = rows.filter(r => r.rank <= strong), weakRows = rows.filter(r => r.rank > strong);
  return `<section class="sig-rank-box">
    <div class="sig-rank-head">
      <h3>대표 순위 · 점검 기준</h3>
      <div class="sig-cut">혼자서도 점검:
        <span class="sig-step"><button type="button" data-cut="-1" ${strong <= 0 ? 'disabled' : ''}>−</button>
          <b>${strong}위</b><button type="button" data-cut="1" ${strong >= 99 ? 'disabled' : ''}>+</button></span>까지</div>
      <span class="sig-rank-msg muted"></span>
    </div>
    <p class="muted sig-rank-desc">숫자가 작을수록 먼저. 목록의 신호 줄에는 순위가 가장 높은 사건 하나가 대표로 보입니다.
      관심(☆) 종목은 기준선 위 신호가 하나만 나도, 아래 신호는 같은 날 둘 이상 나야 새벽 매일 점검을 합니다
      (하루 상한 ${common.max ? `${common.max}개` : '없음'} — 넘으면 순위 높은 종목부터).</p>
    <ol class="sig-rks">
      ${st ? `<li class="sig-rk fixed${st.enabled ? '' : ' off'}"><span class="sig-step fixed">고정</span>
        <span class="sig-rk-chips">${chip(st)}</span><span class="sig-rk-g muted">추세 전환은 늘 혼자서도 점검 (바닥 → 상승은 빼고 — 백테스트로 약함)${st.enabled ? '' : ' · 점검 꺼짐'}</span></li>` : ''}
      ${strongRows.map(row).join('')}
      <li class="sig-cutline"><span>↑ 하나만 나도 점검 · ↓ 같은 날 둘 이상일 때만</span></li>
      ${weakRows.map(row).join('')}
    </ol>
  </section>`;
}

function render(d) {
  data = d;
  el.innerHTML = rankSection(d) + d.groups.filter(g => g.key !== 'common').map(g => `<section class="sig-group" data-group="${esc(g.key)}">
    <h3>${esc(g.title)}</h3>
    ${Object.keys(g.params).length ? paramView(g) : ''}
    ${g.signals.length ? `<div class="tbl-wrap"><table class="sig-tbl"><thead><tr><th>칩</th><th>기준</th><th>설명</th><th>관심 종목 점검</th></tr></thead><tbody>
    ${g.signals.map(s => `<tr>
      <td class="sig-chip">${chip(s)}</td>
      <td class="sig-rule">${esc(s.rule)}</td>
      <td class="sig-note">${s.note ? esc(s.note) : '<span class="muted">-</span>'}</td>
      <td class="sig-act">${s.switch ? toggle(s.key, s.enabled) : '<span class="muted">상태 칩</span>'}</td></tr>`).join('')}
    </tbody></table></div>` : ''}</section>`).join('');
}

function flash(text, err) {
  const m = el.querySelector('.sig-rank-msg');
  if (!m) return;
  m.textContent = text;
  m.classList.toggle('err', !!err);
}

async function setRank(li, rank) {
  rank = Math.max(1, Math.min(99, rank));
  await Promise.all(li.dataset.keys.split(',').map(k => put(k, { rank })));
}

el.addEventListener('click', async (e) => {
  const btn = e.target.closest('button');
  if (!btn || btn.disabled) return;
  try {
    if (btn.dataset.cut) {
      const cur = data.groups.find(g => g.key === 'common').params.strong;
      await put('common', { params: { strong: cur + Number(btn.dataset.cut) } });
    } else if (btn.dataset.d) {
      const li = btn.closest('.sig-rk');
      await setRank(li, Number(li.querySelector('input').value) + Number(btn.dataset.d));
    } else return;
    await load();
    flash('저장됨');
  } catch (err) { flash(err.message, true); }
});

el.addEventListener('change', async (e) => {
  const t = e.target;
  try {
    if (t.matches('.sig-rk input[type=number]')) {
      await setRank(t.closest('.sig-rk'), parseInt(t.value, 10) || 1);
      await load();
      flash('저장됨');
    } else if (t.matches('.sig-switch input')) {
      t.disabled = true;
      await put(t.dataset.key, { enabled: t.checked });
      await load();
    }
  } catch (err) {
    if (t.matches('.sig-switch input')) { t.checked = !t.checked; t.disabled = false; }
    flash(err.message, true);
  }
});

export async function load() {
  const r = await fetch('/api/signals/settings');
  if (!r.ok) { el.innerHTML = '<div class="empty">불러오지 못했습니다.</div>'; return; }
  const y = window.scrollY;
  render(await r.json());
  window.scrollTo(0, y);
}
