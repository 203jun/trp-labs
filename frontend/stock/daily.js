// 종목상세 '매일 점검' (핵심사항 아래): 새벽 예약 작업(claude.ai → MCP save_daily)이 남긴 이 종목 점검 기록.
// 기록마다 한 줄(날짜·판정·위치·한 줄, 기본은 모두 접힘 — 누르면 펼침). 기록이 없으면 칸을 숨긴다.
import { esc, verdictChip, dailyBody, posLine } from '../common/daily_view.js?v=14';
import { confirmDelete } from '../common/confirm_delete.js?v=1';

const when = (iso) => {
  const d = new Date(iso || '');
  if (isNaN(d)) return '';
  const p = (n) => String(n).padStart(2, '0');
  return `${d.getFullYear()}-${p(d.getMonth() + 1)}-${p(d.getDate())} ${p(d.getHours())}:${p(d.getMinutes())}`;
};

export function initDaily() {
  const section = document.getElementById('daily-section');
  const body = document.getElementById('daily-body');
  let reqSeq = 0, curCode = null;

  async function loadStock(code) {
    curCode = code;
    const seq = ++reqSeq;
    section.style.display = 'none';
    let items = [];
    try {
      const r = await fetch(`/api/stocks/${code}/daily-checks?limit=20`);
      items = r.ok ? (await r.json()).items : [];
    } catch { items = []; }
    if (seq !== reqSeq || !items.length) return;
    section.style.display = '';
    body.innerHTML = items.map((it, i) => `
      <details class="dc-item">
        <summary><span class="dc-date">${esc(it.base_date)}</span>${verdictChip(it.verdict, it.verdict_label, it.verdict_effect)}
          <span class="dc-sum">${posLine(it.data || {}, { next: false }) ? `<span class="dc-sum-pos">${posLine(it.data || {}, { next: false })}</span>` : ''}${esc(it.summary)}</span></summary>
        ${dailyBody(it)}
        <div class="dc-foot">${esc(it.reason || '')} · 저장 ${esc(when(it.saved_at))}
          <button type="button" class="dc-del" data-id="${it.id}">이 기록 삭제</button></div>
      </details>`).join('');
  }

  body.addEventListener('click', async (e) => {
    const b = e.target.closest('.dc-del');
    if (!b) return;
    if (!(await confirmDelete('점검 기록 삭제', '이 날의 매일 점검 기록을 지웁니다. 다음 새벽 점검은 그대로 돕니다.'))) return;
    const r = await fetch(`/api/daily-checks/${b.dataset.id}`, { method: 'DELETE' });
    if (r.ok && curCode) loadStock(curCode);
  });

  return { loadStock };
}
