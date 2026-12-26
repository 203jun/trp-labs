// '카드 다시 볼 것' (2026-12-26, backend/web/refresh.py review_items·review_list) — 카드(판단 판)를 만든 뒤 쌓인
// 주간 갱신 판단 대조(투자포인트·리스크·섹터·한 줄이 어떻게 바뀌었나) + 예전 '판단 확인' 메모 + 매일 점검 재점검.
// 카드를 새로 만들면 비워짐. 주간 판 맨 위 · 아침 판 · 종목상세 카드 위가 같이 쓴다 (CSS = stock/stock.css .cr-*).
const esc = (s) => String(s ?? '').replace(/[&<>"']/g, c =>
  ({ '&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;', "'": '&#39;' }[c]));
const md = (d) => (d || '').slice(5).replace('-', '.');
const TONE = { good: 'cr-good', bad: 'cr-bad' };

// 한 종목의 줄들. opt.head = 종목 이름 줄을 붙일지(목록용)
export function reviewRows(x, opt = {}) {
  const judge = (x.judge || []).map(j => `<div class="cr-row"><span class="cr-part">${esc(j.part)}</span>
      <b class="cr-name">${j.part === '섹터' || j.part === '한 줄' ? '' : `'${esc(j.name)}'`}</b>
      <span class="cr-ch ${TONE[j.tone] || ''}">${esc(j.change)}</span>
      <span class="cr-why">${esc(j.why)}${j.date ? `<small>${esc(md(j.date))}</small>` : ''}${j.source ? `<small>${esc(j.source)}</small>` : ''}</span></div>`).join('');
  const notes = (x.notes || []).map(n => `<div class="cr-row"><span class="cr-part">판단 확인</span>
      <span class="cr-why">${esc(n.text)}<small>${esc(md(n.date))} 주간 갱신</small></span></div>`).join('');
  const rv = (x.reviews || []).map(r => `<div class="cr-row"><span class="cr-part">주중 재점검</span>
      ${r.effect ? `<span class="cr-ch ${r.effect === '호재' ? 'cr-good' : 'cr-bad'}">${esc(r.effect)}</span>` : ''}
      <span class="cr-why">${esc(r.text)}<small>${esc(md(r.date))}</small></span></div>`).join('');
  const head = opt.head ? `<div class="cr-head"><a href="/stock?code=${esc(x.code)}"><b data-tc="${esc(x.code)}">${esc(x.name)}</b></a>
      <small>카드 ${esc(md(x.card_as_of))} · 다시 볼 것 ${x.count}</small></div>` : '';
  return `${head}${judge}${notes}${rv}`;
}

// 목록 상자 (주간 판 맨 위·아침 판). opt.empty = 비었을 때도 상자를 보이고 그 안에 쓸 글 (주간 판)
export function reviewBox(list, opt = {}) {
  if (!list || !list.length) {
    return opt.empty ? `<div class="cr-box cr-none"><div class="cr-t">⚠ 카드 다시 볼 종목 <b>0</b></div><div class="cr-empty">${opt.empty}</div></div>` : '';
  }
  const body = opt.compact
    ? `<div class="cr-compact">${list.map(x => `<a href="/stock?code=${esc(x.code)}"><b data-tc="${esc(x.code)}">${esc(x.name)}</b> <small>${x.count}</small></a>`).join('<i> · </i>')}</div>`
    : list.map(x => `<div class="cr-stock">${reviewRows(x, { head: true })}</div>`).join('');
  return `<div class="cr-box"><div class="cr-t">⚠ 카드 다시 볼 종목 <b>${list.length}</b>
      <small>카드를 만든 뒤 투자포인트·리스크가 바뀐 종목 — 보고 카드를 다시 만드세요 (만들면 빠짐)</small></div>${body}</div>`;
}

// 종목상세 카드 위 (한 종목)
export function reviewStockBox(x) {
  if (!x || !x.count) return '';
  return `<div class="cr-box"><div class="cr-t">⚠ 카드 다시 볼 것 <b>${x.count}</b>
      <small>카드(${esc(md(x.card_as_of))}) 뒤 바뀐 것 — 장부 화면 [카드 만들기]로 다시 만들면 빠집니다</small></div>${reviewRows(x)}</div>`;
}
