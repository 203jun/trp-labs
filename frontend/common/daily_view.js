// 매일 점검 한 건 그리기 (종목상세 '매일 점검', 종목분석 관심·대기 목록 공용). 데이터 = /api/*/daily-checks 의 item.
// item.data (2026-12-19 5칸) = { summary, happened, items[], hits[], next, plan_pos{…levels[]}, pos[], alerts[](서버가 items 에서 뽑음) }
// 예전 기록 = { summary, happened, news[], card_links[], conditions[], pos[], next } — 예전 모양 그대로 그림
// 카드와 대조·매매 체크 표시는 호재·악재·무관 셋 (2026-12-12). 무관은 접어 두고 호재·악재만 먼저 보인다.
// pos = 서버가 정한 기준으로 계산한 자리 [{key, label, tone, basis, rule}].
// 알림(2026-12-25, 예전 판정) verdict = 재점검 review · 이탈 care · 돌파 brk · 근접 near · 관망 wait, 화면 이름 verdict_label = '아래 1 이탈'처럼 (예전 기록은 서버가 새 이름으로).
// plan_pos = 서버가 카드 계획 + 종가로 계산한 {verdict, line, next, chips[]}, alerts = AI 소식 칩 [{effect, text, part, kind}].

export const esc = (s) => String(s ?? '').replace(/[&<>"']/g, c =>
  ({ '&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;', "'": '&#39;' }[c]));

// 알림 배지 + 재점검이면 호재·악재 배지를 따로 (2026-12-25, 한 배지에 길게 쓰지 않음)
export function verdictChip(v, label, effect) {
  return `<span class="dc-v v-${esc(v)}">${esc(label || v)}</span>${effectChip(effect)}`;
}
export function effectChip(effect) {
  return effect === '호재' || effect === '악재' ? `<span class="dc-v ${effect === '호재' ? 'v-good' : 'v-bad'}">${effect}</span>` : '';
}

// 자리 줄(서버) + 신호(서버: 일정 D-n, 예전 기록은 저항 돌파·과열) · 소식 호재·악재(AI). 계획 자리가 없는 예전 점검이면 ''.
export function posLine(d, opt = {}) {
  const pp = d.plan_pos;
  const chips = (pp?.chips || []).map(c => `<span class="dc-chip c-${esc(c.tone)}" title="${esc(c.basis)}">${esc(c.label)}</span>`);
  if (d.no_ledger) chips.unshift('<span class="dc-chip c-none" title="장부·카드가 없는 종목 — 카드 대조 없이 신호·공시·리포트·뉴스만 점검. 관심으로 볼 종목이면 스터디로 장부를 만드세요">장부 없음</span>');
  const alerts = opt.alerts === false ? [] : alertChips(d);
  if (!pp?.line && !pp?.next && !chips.length && !alerts.length) return '';
  const pos = [pp?.line, opt.next === false ? '' : pp?.next].filter(Boolean).map(esc).join('<i> · </i>');
  return `${pos ? `<span class="dc-pos-line"${pp?.rule ? ` title="${esc(pp.rule)}"` : ''}>${pos}</span>` : ''}${chips.join('')}${alerts.join('')}`;
}

export function alertChips(d) {
  return (d.alerts || []).map(a => `<span class="dc-chip ${a.effect === '악재' ? 'c-bad' : 'c-good'}" title="${esc([a.kind, a.part].filter(Boolean).join(' · '))}">${a.effect === '악재' ? '▼' : '▲'} ${esc(a.text)}</span>`);
}

// 예전 기록(강화·약화·닿음…)도 셋으로 읽는다. 뜻을 정할 수 없는 예전 표시는 그대로 두고 회색.
const OLD = { '강화': '호재', '약화': '악재', '변화 없음': '무관' };
const TONE = { '호재': 'ef-good', '악재': 'ef-bad', '무관': 'ef-none' };
const tag = (v) => OLD[v] || v;

function safeUrl(u) {
  return /^https?:\/\//i.test(u || '') ? u : '';
}

function itemLi(label, head, note) {
  return `<li><span class="dc-ef ${TONE[label] || 'ef-old'}">${esc(label)}</span>
    <span class="dc-li-t">${head}${note ? `<span class="dc-note"> — ${esc(note)}</span>` : ''}</span></li>`;
}

// 의미 있는 것(호재·악재)은 펼쳐 두고, 무관은 "변화 없음 N개" 안에 접는다
function splitSection(title, rows) {
  if (!rows.length) return '';
  const quiet = rows.filter(r => r.label === '무관');
  const loud = rows.filter(r => r.label !== '무관');
  const li = (r) => itemLi(r.label, r.head, r.note);
  return `<div class="dc-row"><b>${title}</b>
    ${loud.length ? `<ul class="dc-list">${loud.map(li).join('')}</ul>` : ''}
    ${quiet.length ? `<details class="dc-quiet-fold"><summary>${loud.length ? '' : '오늘 닿은 것 없음 · '}변화 없음 ${quiet.length}개 보기</summary>
      <ul class="dc-list">${quiet.map(li).join('')}</ul></details>` : ''}
  </div>`;
}

function posRow(d) {
  const pos = d.pos || [];
  if (!pos.length) return d.position ? `<div class="dc-row"><b>자리</b><p>${esc(d.position)}</p></div>` : '';
  return `<div class="dc-row"><b>자리</b>
    <div class="dc-pos">${pos.map(t => `<span class="dc-pc pc-${esc(t.tone)}" title="${esc(t.basis)}&#10;기준: ${esc(t.rule)}">
      <i>${esc(t.key)}</i>${esc(t.label)}</span>`).join('')}</div>
    <details class="dc-quiet-fold"><summary>자리 기준 보기</summary><ul class="dc-rules">${pos.map(t =>
      `<li><b>${esc(t.key)} ${esc(t.label)}</b> — ${esc(t.basis)}<div class="dc-note">기준: ${esc(t.rule)}</div></li>`).join('')}</ul></details>
  </div>`;
}

function planRow(d) {
  const pp = d.plan_pos;
  if (!pp) return '';
  const chips = (pp.chips || []).map(c => `<span class="dc-chip c-${esc(c.tone)}" title="${esc(c.basis)}">${esc(c.label)}</span>`).join('');
  return `<div class="dc-row"><b>계획 자리</b><p>${esc(pp.line)}${pp.close ? ` <span class="dc-note">(종가 ${Number(pp.close).toLocaleString()}, ${esc(pp.base_date || '')})</span>` : ''} ${chips}</p>
    ${pp.next ? `<p class="dc-note">${esc(pp.next)}</p>` : ''}
    <details class="dc-quiet-fold"><summary>알림 기준 보기</summary><ul class="dc-rules"><li>${esc(pp.rule || '')}</li>
      ${d.ai_verdict ? `<li>AI 판단: ${d.ai_verdict === 'review' ? '재점검' : '재점검 아님'} · 최종 알림 = 가격 알림과 AI 판단 중 무거운 쪽</li>` : ''}</ul></details></div>`;
}

// ---- 5칸 (2026-12-19): 한 줄 · 가격 자리(사다리) · 오늘 일 · 카드에 닿은 것 · 다음에 볼 것 (+ 흐름 한 줄) ----
const ROLE_C = { '과열': 'r-hot', '저항': 'r-res', '관심': 'r-watch', '조심': 'r-care', '위 2': 'r-hot', '위 1': 'r-res', '아래 1': 'r-watch', '아래 2': 'r-care' };
const won = (v) => Number(v).toLocaleString();

// 가격 자리 (2026-12-25): 설명 없이 위 선 · 오늘 종가 · 아래 선만 (높은 가격부터), 오늘 넘거나 깨진 선은 '돌파'·'이탈'.
// 넘거나 깨진 날은 아래에 그 자리가 어떤 곳이었는지(AI level_note, 없으면 서버 근거). 예전 점검·계획 없는 종목은 한 줄만.
export function ladderHtml(pp, note) {
  if (!pp) return '';
  const lv = pp.levels || [];
  if (!lv.length || pp.close == null) return pp.line ? `<div class="dc-lad-line">${esc(pp.line)}</div>` : '';
  const c = pp.close;
  const rows = [];
  let put = false;
  const chg = pp.close_chg != null ? ` <small>(${pp.close_chg > 0 ? '+' : ''}${pp.close_chg.toFixed(1)}%)</small>` : '';
  const nowRow = `<div class="dc-lad-row now"><span class="dc-lad-role">오늘</span><span class="dc-lad-px">${won(c)}${chg}</span>
    <span class="dc-lad-pct">${esc((pp.base_date || '').slice(5).replace('-', '.'))}</span></div>`;
  for (const x of lv) {
    if (!put && x.hi < c) { rows.push(nowRow); put = true; }
    const inZone = x.pct === 0;
    const st = x.state ? `<b class="dc-lad-st ${x.state === '돌파' ? '' : 'down'}">${esc(x.state)}</b>` : '';
    rows.push(`<div class="dc-lad-row ${ROLE_C[x.role] || ''}${x.focus || x.state ? ' focus' : ''}${inZone ? ' in' : ''}">
      <span class="dc-lad-role">${esc(x.role)}</span>
      <span class="dc-lad-px">${x.lo === x.hi ? won(x.lo) : `${won(x.lo)} ~ ${won(x.hi)}`}</span>
      <span class="dc-lad-pct">${st || (inZone ? '지금 여기' : `${x.pct > 0 ? '+' : ''}${x.pct.toFixed(1)}%`)}</span></div>`);
    if (inZone) put = true;
  }
  if (!put) rows.push(nowRow);
  const cr = (pp.crossed || []);
  const notes = cr.length ? `<div class="dc-cross">${cr.slice(0, 1).map(x => `<b>${x.kind === '돌파' ? '넘은' : '깨진'} 자리 — ${esc(x.role)}
      (${x.lo === x.hi ? won(x.lo) : `${won(x.lo)}~${won(x.hi)}`})</b><p>${esc(note || x.why || '')}</p>`).join('')}</div>` : '';
  return `<div class="dc-lad">${rows.join('')}</div>${notes}`;
}

// 행동 규칙 (2026-12-25, backend/web/actions.py): 맞은 규칙 → '⚑ 이름 — 가지고 있다면: …' (알림 바로 아래)
export function actionsHtml(acts) {
  if (!acts || !acts.length) return '';
  return `<div class="dc-acts">${acts.map(a => `<div class="dc-act" title="${esc(a.why || '')}"><b>⚑ ${esc(a.name)}</b>
    ${a.hold ? `<span>가지고 있다면: <em>${esc(a.hold)}</em></span>` : ''}${a.nohold ? `<span>없다면: <em>${esc(a.nohold)}</em></span>` : ''}
    ${a.why ? `<small>${esc(a.why)}</small>` : ''}</div>`).join('')}</div>`;
}

// 차트 풀이 (2026-12-26): AI 글(chart_note) + 서버가 본 사실(chart_facts, 접힘). AI 글이 없는 날(조용한 날)은 사실 목록만
function chartSec(d, code) {
  const fs = d.chart_facts || [];
  if (!d.chart_note && !fs.length) return '';
  const icon = code ? ` <button type="button" class="dc-chart-pop" data-chart-pop="${esc(code)}" title="종목상세의 일·주·월봉 차트를 창으로">차트 보기</button>` : '';
  const list = fs.length ? `<ul class="dc-cf">${fs.map(f => `<li>${esc(f.text)}</li>`).join('')}</ul>` : '';
  const body = d.chart_note
    ? `<p>${esc(d.chart_note)}</p>${list ? `<details class="dc-cf-more"><summary>서버가 본 차트 사실 ${fs.length}개</summary>${list}</details>` : ''}`
    : list;
  return sec('차트 풀이' + icon, body, 's-chart');
}

// 차트 팝업 (2026-12-26): 📈 → 창 안에 종목상세 차트만 (/stock?code=…&view=chart 를 iframe 으로 — 종목상세와 같은 차트 그대로)
if (!window.__dcChartPop) {
  window.__dcChartPop = true;
  document.addEventListener('click', (e) => {
    const b = e.target.closest('[data-chart-pop]');
    if (!b) return;
    e.preventDefault();
    e.stopPropagation();
    const code = b.dataset.chartPop;
    const dlg = document.createElement('dialog');
    dlg.className = 'dc-chart-dlg';
    dlg.innerHTML = `<div class="dc-chart-head"><b data-tc="${esc(code)}">${esc(code)}</b>
      <a href="/stock?code=${encodeURIComponent(code)}" target="_blank" rel="noopener">종목상세 →</a>
      <button type="button" class="dc-chart-x" title="닫기">✕</button></div>
      <iframe src="/stock?code=${encodeURIComponent(code)}&view=chart" title="차트"></iframe>`;
    document.body.appendChild(dlg);
    const close = () => { dlg.close(); dlg.remove(); };
    dlg.querySelector('.dc-chart-x').addEventListener('click', close);
    dlg.addEventListener('click', (ev) => { if (ev.target === dlg) close(); });
    dlg.addEventListener('cancel', () => setTimeout(() => dlg.remove(), 0));
    fetch(`/api/stocks/search?q=${encodeURIComponent(code)}&limit=5`).then(r => r.ok ? r.json() : [])
      .then(a => { const s = a.find(x => x.code === code); if (s) dlg.querySelector('b').textContent = `${s.name} (${code})`; }).catch(() => {});
    dlg.showModal();
  }, true);
}

// 신호 칸 (2026-12-25): 칩 한 줄 + 칩마다 자세한 설명(서버 계산 — 숫자 그대로) + 수급 현황. 저장 때 붙은 data.signals
const SIG_TONE = { good: 'pc-up', bad: 'pc-down', mid: '' };
function signalSec(sg) {
  const chips = (sg.chips || []).map(c => `<span class="dc-sg ${SIG_TONE[c.tone] || ''}">${esc(c.label)}${c.when ? `<small>${esc(c.when)}</small>` : ''}</span>`).join('');
  const rows = (sg.details || []).map(x => `<li><b class="${SIG_TONE[x.tone] || ''}">${esc(x.label)}</b><span>${esc(x.text)}</span></li>`).join('');
  return `${chips ? `<div class="dc-sg-row">${chips}</div>` : ''}${rows ? `<ul class="dc-sg-list">${rows}</ul>` : ''}`;
}

// 신호 줄 (2026-12-25, 예전 '흐름' — 신호 칸이 없는 예전 기록용): 서버 계산 — 자리(가격 구간·추세·수급·거래) + 계획 신호(일정 D-n)
function flowLine(d) {
  const pos = d.pos || [];
  const chips = (d.plan_pos?.chips || []);
  if (!pos.length && !chips.length) return '';
  const parts = pos.map(t => `<span class="pc-${esc(t.tone)}"><i>${esc(t.key)}</i> ${esc(t.label)}</span>`)
    .concat(chips.map(c => `<span class="pc-${esc(c.tone)}" title="${esc(c.basis)}">${esc(c.label)}</span>`));
  return `<div class="dc-flow" title="${esc(pos.map(t => `${t.key} ${t.label} — ${t.basis}\n기준: ${t.rule}`).join('\n\n'))}"><b>신호</b>${parts.join('<span class="dc-dot">·</span>')}</div>`;
}

const EF = { '호재': 'ef-good', '악재': 'ef-bad', '중립': 'ef-none' };
function itemsList(items) {
  if (!items.length) return '';
  return `<ul class="dc-list dc-items">${items.map(x => {
    const u = safeUrl(x.url);
    const t = u ? `<a href="${esc(u)}" target="_blank" rel="noopener noreferrer">${esc(x.text)}</a>` : esc(x.text);
    const src = [x.source, x.date].filter(Boolean).join(' · ');
    return `<li><span class="dc-ef ${EF[x.effect] || 'ef-none'}">${esc(x.effect)}</span><span class="dc-kind">${esc(x.kind)}</span>
      <span class="dc-li-t">${t}${x.part ? ` <span class="dc-part-s">${esc(x.part)}</span>` : ''}${src ? ` <span class="dc-src">${esc(src)}</span>` : ''}</span></li>`;
  }).join('')}</ul>`;
}

// 알림 선 도달 (2026-12-31): 카드가 정한 '닿으면 볼 것' — 이 점검의 이유
const man = (v) => v >= 1e6 ? `${Math.round(v / 1e4).toLocaleString()}만` : v >= 1e4 ? `${(v / 1e4).toFixed(1).replace('.0', '')}만` : Number(v).toLocaleString();
export function touchHtml(pp) {
  const t = pp?.touch || [];
  if (!t.length) return '';
  return t.map(x => `<div class="dc-touch"><b>◆ ${esc(x.role)} ${man(x.dir === '내려와' ? x.hi : x.lo)} 도달</b>
    <span class="dc-touch-rng">${x.lo === x.hi ? Number(x.lo).toLocaleString() : `${Number(x.lo).toLocaleString()}~${Number(x.hi).toLocaleString()}`}${x.dir ? ` · ${esc(x.dir)} 닿음` : ''}</span>
    ${x.watch ? `<div class="dc-touch-w">닿으면 볼 것: ${esc(x.watch)}</div>` : ''}</div>`).join('');
}

// 순서: 한 줄 → 흐름 → 가격 자리 → 오늘 일 → 투자포인트·리스크와 연결 → 다음에 볼 것 (2026-12-19)
const sec = (title, body, cls = '') => `<div class="dc-row dc-sec ${cls}"><h5>${title}</h5>${body}</div>`;
function newBody(it, d, opt) {
  const hits = d.hits || [];
  const pp = d.plan_pos;
  return `<div class="dc-body dc-v5">
    ${opt.summary && d.summary ? `<p class="dc-lead">${esc(d.summary)}</p>` : ''}
    ${d.quiet ? '<p class="dc-quiet-note">조용한 날 — AI 점검(뉴스 검색) 없이 서버가 판단했습니다. 공시·리포트·신호가 없고 주가·거래가 평소 범위일 때. 3일 연속이면 다음 날은 AI 가 뉴스까지 확인합니다.</p>' : ''}
    ${touchHtml(pp)}
    ${actionsHtml(d.actions)}
    ${d.signals ? '' : flowLine(d)}
    ${pp ? sec('가격 자리', ladderHtml(pp, d.level_note), 's-price') : ''}
    ${d.signals && ((d.signals.chips || []).length || (d.signals.details || []).length) ? sec('신호', signalSec(d.signals), 's-sig') : ''}
    ${chartSec(d, it.code)}
    ${sec('오늘 일', `<p>${esc(d.happened)}</p>${itemsList(d.items || [])}`, 's-today')}
    ${sec('투자포인트 · 리스크와 연결', hits.length ? `<ul class="dc-list">${hits.map(x => itemLi(x.effect, `<span class="dc-part">${esc(x.part)}</span>`, x.note)).join('')}</ul>`
      : `<p class="dc-note">${d.no_ledger ? '장부·카드 없음 — 카드 대조 없이 소식만 점검' : '오늘 닿은 일 없음'}</p>`, 's-link')}
    ${d.next ? sec('다음에 볼 것', `<p>${esc(d.next)}</p>`, 's-next') : ''}
  </div>`;
}

// 펼친 내용. opt.summary = 한 줄도 맨 위에 다시 보여줄지 (목록에서는 한 줄이 잘려 보이므로)
// 새 기록(items 칸이 있음) = 5칸, 예전 기록 = 예전 칸 그대로
export function dailyBody(it, opt = {}) {
  const d = it.data || {};
  if (Array.isArray(d.items)) return newBody(it, d, opt);
  const news = d.news || [];
  const links = (d.card_links || []).map(x => ({ label: tag(x.effect), head: `<span class="dc-part">${esc(x.part)}</span>`, note: x.note }));
  const conds = (d.conditions || []).map(x => ({ label: tag(x.status), head: esc(x.cond), note: x.note }));
  return `<div class="dc-body">
    ${opt.summary && d.summary ? `<p class="dc-lead">${esc(d.summary)}</p>` : ''}
    ${planRow(d)}
    ${(d.alerts || []).length ? `<div class="dc-row"><b>소식</b><ul class="dc-list">${d.alerts.map(a =>
      itemLi(a.effect, `${a.part ? `<span class="dc-part">${esc(a.part)}</span> ` : ''}${esc(a.text)}`, a.kind)).join('')}</ul></div>` : ''}
    <div class="dc-row"><b>무슨 일</b><p>${esc(d.happened)}</p></div>
    ${posRow(d)}
    ${splitSection('카드와 대조', links)}
    ${splitSection('매매 체크', conds)}
    ${d.next ? `<div class="dc-row"><b>다음에 볼 것</b><p>${esc(d.next)}</p></div>` : ''}
    ${news.length ? `<div class="dc-row"><b>뉴스</b><ul class="dc-news">${news.map(x => {
      const u = safeUrl(x.url);
      const t = u ? `<a href="${esc(u)}" target="_blank" rel="noopener noreferrer">${esc(x.title)}</a>` : esc(x.title);
      return `<li>${t} <span class="dc-src">${esc([x.source, x.date].filter(Boolean).join(' · '))}</span>
        ${x.note ? `<div class="dc-note">${esc(x.note)}</div>` : ''}</li>`;
    }).join('')}</ul></div>` : ''}
  </div>`;
}
