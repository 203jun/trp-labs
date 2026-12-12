// 종목분석 첫 화면 '오늘 점검': 가장 최근 기준일의 매일 점검(새벽 예약 작업이 저장).
// 판정 무거운 순(카드 다시 보기 → 조건 발생 → 주목 → 참고), '특이 없음'은 한 줄로 묶음. 날짜를 골라 지난 점검도 본다.
import { esc, verdictChip, dailyBody } from '../common/daily_view.js?v=1';

const section = document.getElementById('daily-today');
const body = document.getElementById('daily-today-body');
const sel = document.getElementById('daily-today-date');

async function load(date) {
  let r;
  try {
    const res = await fetch('/api/daily-checks' + (date ? `?date=${encodeURIComponent(date)}` : ''));
    r = res.ok ? await res.json() : null;
  } catch { r = null; }
  if (!r || !r.base_date) { section.hidden = true; return; }
  section.hidden = false;
  if (!sel.options.length) {
    sel.innerHTML = r.dates.map(d => `<option value="${esc(d)}">${esc(d)} 장 마감 기준</option>`).join('');
  }
  sel.value = r.base_date;
  const main = r.items.filter(x => x.verdict !== 'none');
  const quiet = r.items.filter(x => x.verdict === 'none');
  body.innerHTML = (main.length ? main.map(it => `
      <details class="dc-item">
        <summary>${verdictChip(it.verdict, it.verdict_label)}
          <a class="dc-name" href="/stock?code=${esc(it.code)}" data-tc="${esc(it.code)}">${esc(it.name)}</a>
          <span class="dc-sum">${esc(it.summary)}</span></summary>
        ${dailyBody(it)}
      </details>`).join('') : '<div class="dc-empty">눈에 띄는 일이 있는 종목이 없습니다.</div>')
    + (quiet.length ? `<div class="dc-quiet">${verdictChip('none', '특이 없음')} ${quiet.map(it =>
      `<a href="/stock?code=${esc(it.code)}" data-tc="${esc(it.code)}">${esc(it.name)}</a>`).join(', ')}</div>` : '');
}

sel.addEventListener('change', () => load(sel.value));
load();
