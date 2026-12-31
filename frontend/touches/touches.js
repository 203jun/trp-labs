// 설정 '알림 선 기록' 탭 (2026-12-31, backend/web/touches.py): 카드 ◆ 알림 선에 닿은 날의 기록 + 5·20거래일 뒤 채점.
// 아래 선 = 받칠 자리(지킴/깨짐), 위 선 = 막힐 자리(막음/돌파). 시장 대비 = 같은 기간 코스피·코스닥 등락을 뺀 값.
const esc = (s) => String(s ?? '').replace(/[&<>"']/g, c =>
  ({ '&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;', "'": '&#39;' }[c]));
const el = document.getElementById('tch-list');
const d8 = (s) => s && s.length === 8 ? `${s.slice(2, 4)}.${s.slice(4, 6)}.${s.slice(6)}` : esc(s);
const man = (v) => v >= 10000 ? (Math.round(v / 1000) / 10).toLocaleString() + '만' : Math.round(v).toLocaleString();
const pct = (v) => v == null ? '-' : `<span class="${v > 0 ? 'up' : v < 0 ? 'down' : ''}">${v > 0 ? '+' : ''}${v}%</span>`;
const SRC = { ai: 'AI', manual: '직접', auto: '서버' };

function cell(s) {
  const cls = s.held == null ? 'tch-run' : s.held ? 'tch-ok' : 'tch-no';
  const res = s.held == null ? `진행 중 ${s.days}일` : s.result;
  return `<td class="${cls}"><b>${esc(res)}</b><br><small>${pct(s.ret)} · 시장 대비 ${pct(s.excess)}</small></td>`;
}

function sumRow(g, days) {
  return `<tr><td>${esc(g.name)}</td><td class="num">${g.d5.n}</td>${days.map(n => {
    const s = g['d' + n];
    return `<td class="num">${s.done ? `${s.held}/${s.done} (${s.held_pct}%)` : '-'}</td><td class="num">${pct(s.excess_avg)}</td>`;
  }).join('')}</tr>`;
}

export async function load() {
  const r = await fetch('/api/line-touches');
  if (!r.ok) { el.innerHTML = `<div class="empty">불러오지 못했습니다 (${r.status})</div>`; return; }
  const d = await r.json();
  if (!d.items.length) {
    el.innerHTML = '<div class="empty">아직 기록이 없습니다 — 카드의 ◆ 알림 선에 닿은 날 매일 점검이 저장되면 여기 쌓입니다.</div>';
    return;
  }
  const days = d.days;
  el.innerHTML = `
    <table class="tch-sum"><thead><tr><th>묶음</th><th>닿은 수</th>${days.map(n =>
      `<th>${n}일 지킴·막음</th><th>${n}일 시장 대비 평균</th>`).join('')}</tr></thead>
      <tbody>${d.summary.map(g => sumRow(g, days)).join('')}</tbody></table>
    <p class="muted tch-note">지킴·막음 = 그 사이 종가가 선 구간 밖으로 ${d.hold_pct}% 넘게 안 나감 (아래 선은 아래로, 위 선은 위로). 아무 선과 견준 값이 아니라서 건수가 적을 땐 경향만 보세요.</p>
    <table class="tch-tbl"><thead><tr><th>날짜</th><th>종목</th><th>선</th><th>볼 것 → 그날 점검</th>${days.map(n => `<th>${n}일 뒤</th>`).join('')}</tr></thead><tbody>
    ${d.items.map(x => `<tr>
      <td class="when">${d8(x.base_date)}</td>
      <td><a href="/stock?code=${esc(x.code)}" data-tc="${esc(x.code)}">${esc(x.name)}</a></td>
      <td>◆ ${esc(x.role)} ${man(x.lo)}${x.hi !== x.lo ? '~' + man(x.hi) : ''} <small class="muted">${esc(SRC[x.src] || x.src || '')}${x.dir ? ' · ' + esc(x.dir) : ''}</small>
        ${x.reason ? `<br><small class="muted">근거: ${esc(x.reason)}</small>` : ''}</td>
      <td>${x.watch ? `<small>볼 것: ${esc(x.watch)}</small><br>` : ''}${esc(x.answer || '')}</td>
      ${days.map(n => cell(x.score[n])).join('')}
    </tr>`).join('')}</tbody></table>`;
}
