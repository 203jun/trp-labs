// 매일 점검 한 건 그리기 (종목상세 '매일 점검', 종목분석 관심·대기 목록 공용). 데이터 = /api/*/daily-checks 의 item.
// item.data = { verdict, summary, happened, news[], card_links[], conditions[], pos[], next }
// 카드와 대조·매매 체크 표시는 호재·악재·무관 셋 (2026-12-12). 무관은 접어 두고 호재·악재만 먼저 보인다.
// pos = 서버가 정한 기준으로 계산한 자리 [{key, label, tone, basis, rule}].

export const esc = (s) => String(s ?? '').replace(/[&<>"']/g, c =>
  ({ '&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;', "'": '&#39;' }[c]));

export function verdictChip(v, label) {
  return `<span class="dc-v v-${esc(v)}">${esc(label || v)}</span>`;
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

// 펼친 내용. opt.summary = 한 줄도 맨 위에 다시 보여줄지 (목록에서는 한 줄이 잘려 보이므로)
export function dailyBody(it, opt = {}) {
  const d = it.data || {};
  const news = d.news || [];
  const links = (d.card_links || []).map(x => ({ label: tag(x.effect), head: `<span class="dc-part">${esc(x.part)}</span>`, note: x.note }));
  const conds = (d.conditions || []).map(x => ({ label: tag(x.status), head: esc(x.cond), note: x.note }));
  return `<div class="dc-body">
    ${opt.summary && d.summary ? `<p class="dc-lead">${esc(d.summary)}</p>` : ''}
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
