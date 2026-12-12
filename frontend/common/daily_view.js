// 매일 점검 한 건 그리기 (종목상세 '매일 점검', 종목분석 '오늘 점검' 공용). 데이터 = /api/*/daily-checks 의 item.
// item.data = { verdict, summary, happened, news[], card_links[], conditions[], position, next }

export const esc = (s) => String(s ?? '').replace(/[&<>"']/g, c =>
  ({ '&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;', "'": '&#39;' }[c]));

export function verdictChip(v, label) {
  return `<span class="dc-v v-${esc(v)}">${esc(label || v)}</span>`;
}

const STATUS_CLS = { '닿음': 'st-hit', '가까워짐': 'st-near', '변화 없음': 'st-same', '멀어짐': 'st-far' };
const EFFECT_CLS = { '강화': 'ef-up', '약화': 'ef-down', '발생': 'ef-hit', '무관': 'ef-none' };

function safeUrl(u) {
  return /^https?:\/\//i.test(u || '') ? u : '';
}

// 펼친 내용 (무슨 일 · 카드와 대조 · 매매 체크 · 자리 · 다음에 볼 것 · 뉴스)
export function dailyBody(it) {
  const d = it.data || {};
  const links = d.card_links || [], conds = d.conditions || [], news = d.news || [];
  return `<div class="dc-body">
    <div class="dc-row"><b>무슨 일</b><p>${esc(d.happened)}</p></div>
    ${links.length ? `<div class="dc-row"><b>카드와 대조</b><ul class="dc-list">${links.map(x =>
      `<li><span class="dc-part">${esc(x.part)}</span><span class="dc-ef ${EFFECT_CLS[x.effect] || ''}">${esc(x.effect)}</span>
        ${esc(x.note)}</li>`).join('')}</ul></div>` : ''}
    ${conds.length ? `<div class="dc-row"><b>매매 체크</b><ul class="dc-list">${conds.map(x =>
      `<li><span class="dc-st ${STATUS_CLS[x.status] || ''}">${esc(x.status)}</span>${esc(x.cond)}
        ${x.note ? `<span class="dc-note">— ${esc(x.note)}</span>` : ''}</li>`).join('')}</ul></div>` : ''}
    ${d.position ? `<div class="dc-row"><b>자리</b><p>${esc(d.position)}</p></div>` : ''}
    ${d.next ? `<div class="dc-row"><b>다음에 볼 것</b><p>${esc(d.next)}</p></div>` : ''}
    ${news.length ? `<div class="dc-row"><b>뉴스</b><ul class="dc-news">${news.map(x => {
      const u = safeUrl(x.url);
      const t = u ? `<a href="${esc(u)}" target="_blank" rel="noopener noreferrer">${esc(x.title)}</a>` : esc(x.title);
      return `<li>${t} <span class="dc-src">${esc([x.source, x.date].filter(Boolean).join(' · '))}</span>
        ${x.note ? `<div class="dc-note">${esc(x.note)}</div>` : ''}</li>`;
    }).join('')}</ul></div>` : ''}
  </div>`;
}
