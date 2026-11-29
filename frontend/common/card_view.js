// 카드 보기 공용 (장부 화면 카드 탭 · 종목상세 카드 패널). 스타일은 common/card.css.
// d = /api/ledgers/{id}/card 또는 /api/stocks/{code}/cards 의 한 항목 {head, sections}
// opts.skip = 그리지 않을 절 제목 (예: 종목상세는 ['변경 기록'])
const esc = (s) => String(s ?? '').replace(/[&<>"']/g, c =>
  ({ '&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;', "'": '&#39;' }[c]));

function cardSection(sec) {
  const rows = sec.rows;
  if (sec.reason) {
    const byKey = (k) => rows.filter(r => r.key === k);
    const other = rows.filter(r => !['왜 보나', '근거', '언제 접나', '다음 확인'].includes(r.key));
    const basis = byKey('근거');
    return `<div class="cd-reason">
      <div class="cd-r-title">${esc(sec.title)}</div>
      ${byKey('왜 보나').map(r => `<div class="cd-why">${esc(r.val)}</div>`).join('')}
      ${basis.length ? `<div class="cd-tw"><table class="cd-tbl cd-basis"><thead><tr><th>근거</th><th>기준일</th><th>출처</th></tr></thead><tbody>
        ${basis.map(r => `<tr><td class="v">${esc(r.cells[0])}</td><td class="nw">${esc(r.cells[1] || '')}</td><td>${esc(r.cells.slice(2).join(' | '))}</td></tr>`).join('')}
      </tbody></table></div>` : ''}
      ${byKey('언제 접나').map(r => `<div class="cd-fold"><b>언제 접나</b>${esc(r.val)}</div>`).join('')}
      ${byKey('다음 확인').map(r => `<div class="cd-next"><span class="cd-date">${esc(r.cells[0])}</span>${esc(r.cells.slice(1).join(' | '))}</div>`).join('')}
      ${other.map(r => `<div class="cd-f"><b>${esc(r.key || '')}</b>${esc(r.val)}</div>`).join('')}
    </div>`;
  }
  const t = sec.title;
  const table = (heads, open) => {
    const body = `<div class="cd-tw"><table class="cd-tbl"><thead><tr>${heads.map(h => `<th>${h}</th>`).join('')}</tr></thead><tbody>
      ${rows.map(r => `<tr>${heads.map((_, i) => {
        const c = i === heads.length - 1 ? r.cells.slice(i).join(' | ') : (r.cells[i] || '');
        return `<td class="${i === 0 ? 'v' : ''}">${esc(c)}</td>`;
      }).join('')}</tr>`).join('')}</tbody></table></div>`;
    return open ? `<div class="cd-sec"><div class="cd-s-title">${esc(t)} <span class="cd-n">${rows.length}</span></div>${body}</div>`
      : `<details class="cd-sec cd-fold-sec"><summary>${esc(t)} <span class="cd-n">${rows.length}</span></summary>${body}</details>`;
  };
  if (t === '리스크' || t === '따로 조심할 것') return table(['무엇이 위험한가', '근거', '출처', '다음 확인'], true);
  if (t === '장부와 달라진 것') return table(['장부 내용', '지금 자료', '출처'], false);
  if (t === '넣지 않은 것') return table(['후보', '뺀 이유'], false);
  if (t === '변경 기록') return table(['날짜', '내용'], false);
  return `<details class="cd-sec cd-fold-sec" open><summary>${esc(t)}</summary><ul class="cd-list">
    ${rows.map(r => `<li>${esc(r.key ? `${r.key}: ${r.val}` : r.val)}</li>`).join('')}</ul></details>`;
}

export function cardHtml(d, opts = {}) {
  const h = d.head || {};
  const skip = new Set(opts.skip || []);
  return `
    <div class="cd-head">
      <div class="cd-asof">기준일 ${esc(h.as_of || '-')}${h.code ? ` · ${esc(h.code)}` : ''}</div>
      ${h.oneline ? `<div class="cd-one">${esc(h.oneline)}</div>` : ''}
    </div>
    ${d.sections.filter(s => !skip.has(s.title)).map(cardSection).join('')}`;
}
