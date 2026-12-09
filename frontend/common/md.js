// 마크다운 → HTML (장부·기업정보 공용). AI 가 쓴 글이라 HTML 은 모두 이스케이프하고,
// <details><summary> 접기만 되살린다. 제목(lg-md-h)·목록·표(md-tbl)·구분선·자동 링크.
const esc = (s) => String(s ?? '').replace(/[&<>"']/g, c =>
  ({ '&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;', "'": '&#39;' }[c]));
export const inline = (t) => esc(t)
  .replace(/\*\*(.+?)\*\*/g, '<b>$1</b>')
  .replace(/`([^`]+)`/g, '<code>$1</code>')
  .replace(/(https?:\/\/[^\s<]+[^\s<.,)])/g, '<a href="$1" target="_blank" rel="noopener noreferrer">$1</a>');

// 숫자 칸(1,234 / -12.3% / 3.2배 / 1,200억 원 / ▲5%) → 오른쪽 정렬. 첫 칸(연도·항목 이름)은 그대로 왼쪽
const RE_NUM = /^[-+−▲▼△▽~약\s]*[\d][\d,.]*\s*(%p?|%|배|x|원|억\s*원?|조\s*원?|만\s*원?|백만\s*원?|천\s*원?|억\s*달러|달러|개|명|년)?$/;

export function mdHtml(md) {
  const out = [];
  const list = [];        // 열린 목록 [{depth, tag}]
  let para = [];
  let tbl = null;         // 표 [[칸…]…], 첫 줄 = 머리
  const flushTable = () => {
    if (!tbl) return;
    const [head, ...rows] = tbl;
    out.push(`<div class="md-tbl"><table><thead><tr>${head.map(c => `<th>${inline(c)}</th>`).join('')}</tr></thead>`
      + `<tbody>${rows.map(r => `<tr>${r.map((c, j) => `<td${j && RE_NUM.test(c) ? ' class="num"' : ''}>${inline(c)}</td>`).join('')}</tr>`).join('')}</tbody></table></div>`);
    tbl = null;
  };
  const flushPara = () => { if (para.length) { out.push(`<p>${para.join('<br>')}</p>`); para = []; } };
  const closeLists = (depth = -1) => {
    while (list.length && list[list.length - 1].depth > depth) out.push(`</li></${list.pop().tag}>`);
  };
  for (const raw of (md || '').replace(/\r\n/g, '\n').split('\n')) {
    const line = raw.replace(/\s+$/, '');
    if (tbl && !/^\s*\|.*\|\s*$/.test(line)) flushTable();
    const det = line.trim().match(/^<details>\s*<summary>(.*?)<\/summary>(.*)$/i);
    if (det) {
      flushPara(); closeLists();
      out.push(`<details class="lg-md-det"><summary>${inline(det[1])}</summary>`);
      const body = det[2].replace(/<\/details>\s*$/i, '');
      if (body.trim()) out.push(`<p>${inline(body)}</p>`);
      if (/<\/details>\s*$/i.test(det[2])) out.push('</details>');
      continue;
    }
    if (/^\s*<\/details>\s*$/i.test(line)) { flushPara(); closeLists(); out.push('</details>'); continue; }
    if (!line.trim()) { flushPara(); continue; }
    const h = line.match(/^(#{1,4})\s+(.*)$/);
    if (h) { flushPara(); closeLists(); const n = Math.min(h[1].length + 2, 6);
             out.push(`<h${n} class="lg-md-h">${inline(h[2])}</h${n}>`); continue; }
    if (/^\s*(---|\*\*\*)\s*$/.test(line)) { flushPara(); closeLists(); out.push('<hr>'); continue; }
    // 표: | a | b | 줄이 이어지고 둘째 줄이 |---|
    if (/^\s*\|.*\|\s*$/.test(line)) {
      flushPara(); closeLists();
      const row = (l) => l.trim().replace(/^\||\|$/g, '').split('|').map(c => c.trim());
      if (tbl && !/^[\s|:-]+$/.test(line)) { tbl.push(row(line)); continue; }
      if (tbl) continue;                                  // 구분선 |---|
      tbl = [row(line)]; continue;
    }
    flushTable();
    const li = line.match(/^(\s*)(?:([-*])|(\d+)[.)])\s+(.*)$/);
    if (li) {
      flushPara();
      const depth = li[1].length, tag = li[2] ? 'ul' : 'ol';
      const top = list[list.length - 1];
      if (!top || depth > top.depth) {
        out.push(`<${tag}${tag === 'ol' ? ` start="${li[3]}"` : ''}><li>`); list.push({ depth, tag });
      } else {
        closeLists(depth);
        const t = list[list.length - 1];
        if (t && t.depth === depth && t.tag === tag) out.push('</li><li>');
        else { closeLists(depth - 1); out.push(`<${tag}><li>`); list.push({ depth, tag }); }
      }
      out.push(inline(li[4]));
      continue;
    }
    if (list.length && /^\s+/.test(line)) { out.push(`<br>${inline(line.trim())}`); continue; }
    closeLists(); para.push(inline(line.trim()));
  }
  flushTable(); flushPara(); closeLists();
  return out.join('');
}
