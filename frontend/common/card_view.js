// 카드 보기 공용 (장부 화면 카드 탭 · 종목상세 핵심사항). 스타일은 common/card.css.
// d = /api/ledgers/{id}/card 또는 /api/stocks/{code}/cards 의 한 항목 {data, raw, as_of, saved_by, saved_at}
//   data = save_card 가 저장한 칸별 내용(backend/web/card.py). 없으면(2026-12-10 이전 붙여넣기 카드) raw 를 글로.
// 7칸: 한 줄 · 시장과 다른 점 · 핵심 동인 · 리스크 · 일정 · 행동 조건(살·접을) · 장부 밖 점검.
// opts.compact = 종목상세: 장부 밖 점검은 접어 둔다.
import { mdHtml } from './md.js?v=2';

const esc = (s) => String(s ?? '').replace(/[&<>"']/g, c =>
  ({ '&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;', "'": '&#39;' }[c]));
const dash = (s) => (s && s !== '-' ? esc(s) : '<span class="cd-none">-</span>');
const when = (iso) => !iso ? '' : new Date(iso).toLocaleString('sv-SE',
  { timeZone: 'Asia/Seoul', year: 'numeric', month: '2-digit', day: '2-digit' });

function items(list, cls, label, fields) {
  if (!list.length) return '';
  return `<div class="cd-sec"><div class="cd-s-title">${label}</div><div class="cd-items">
    ${list.map((x, i) => `<div class="cd-item ${cls}">
      <div class="cd-i-head"><span class="cd-no">${i + 1}</span><span class="cd-what">${esc(x.what)}</span>
        ${x.basis ? `<span class="cd-basis">${esc(x.basis)}</span>` : ''}</div>
      <dl>${fields.map(([k, t, hl]) => `<div class="${hl ? 'hl' : ''}"><dt>${t}</dt><dd>${dash(x[k])}</dd></div>`).join('')}</dl>
    </div>`).join('')}</div></div>`;
}

function table(heads, rows, cls = '') {
  return `<div class="cd-tw"><table class="cd-tbl ${cls}"><thead><tr>${heads.map(h => `<th>${h}</th>`).join('')}</tr></thead>
    <tbody>${rows.map(r => `<tr>${r.map((c, i) => `<td class="${i === 0 ? 'v' : ''}">${dash(c)}</td>`).join('')}</tr>`).join('')}</tbody></table></div>`;
}

function fold(title, n, body, open = false) {
  return `<details class="cd-sec cd-fold-sec"${open ? ' open' : ''}><summary>${title}
    ${n != null ? `<span class="cd-n">${n}</span>` : ''}</summary>${body}</details>`;
}

export function cardHtml(c, opts = {}) {
  const meta = `기준일 ${esc(c.as_of || when(c.saved_at) || '-')}${c.saved_by ? ` · ${esc(c.saved_by)}` : ''}`;
  const d = c.data;
  if (!d) {
    return `<div class="cd-head"><div class="cd-asof">${meta} · 예전 형식 카드</div></div>
      <div class="cd-old">${mdHtml(c.raw || '')}</div>`;
  }
  const r = d.rules || {};
  // 살·접을 조건 목록 (2026-12-10 첫 시험판의 enter/exit 글도 읽어 줌)
  const list = (v) => (Array.isArray(v) ? v : (v && v !== '미정' ? [v] : []));
  const ruleBox = (t, conds, cls) => `<div class="cd-rule ${cls}${conds.length ? '' : ' undecided'}"><b>${t}</b>
    ${conds.length ? `<ol>${conds.map((c, i) => `<li><span class="cd-abc">${String.fromCharCode(65 + i)}</span>${esc(c)}</li>`).join('')}</ol>`
      : '<span>미정</span>'}</div>`;
  return `
    <div class="cd-head">
      <div class="cd-asof">${meta}</div>
      <div class="cd-one">${esc(d.oneline)}</div>
    </div>
    <div class="cd-view">
      <div class="cd-v market"><b>시장이 보는 것</b><span>${dash(d.view.market)}</span></div>
      <div class="cd-v ours"><b>우리가 보는 것</b><span>${dash(d.view.ours)}</span></div>
    </div>
    ${items(d.drivers, 'drv', '핵심 동인', [['now', '지금'], ['watch', '볼 지표'], ['breaks', '깨지는 조건', true]])}
    ${items(d.risks, 'rsk', '리스크', [['signal', '먼저 오는 신호'], ['trigger', '현실이 되는 조건', true]])}
    <div class="cd-sec"><div class="cd-s-title">행동 조건 <span class="cd-n">사람이 고름 · 하나라도 맞으면</span></div>
      <div class="cd-rules">${ruleBox('살 조건', list(r.buy || r.enter), 'in')}${ruleBox('접을 조건', list(r.sell || r.exit), 'out')}</div></div>
    ${d.events.length ? `<div class="cd-sec"><div class="cd-s-title">일정</div><div class="cd-events">
      ${d.events.map(x => `<div class="cd-ev"><span class="cd-date">${esc(x.date)}</span><span class="cd-ev-t">${esc(x.event)}</span>
        ${x.watch ? `<span class="cd-ev-w">${esc(x.watch)}</span>` : ''}</div>`).join('')}</div></div>` : ''}
    ${(d.outside || []).length ? fold('장부 밖 점검', d.outside.length,
      table(['무엇', '출처', '다음 스터디 질문'], d.outside.map(x => [x.what, x.source, x.question])), !opts.compact) : ''}`;
}
