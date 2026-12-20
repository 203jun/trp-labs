// 프롬프트 (설정 → 프롬프트 탭) — 읽기 전용 (2026-12-19).
// 본문은 코드 backend/prompts/<key>.md, 고치려면 코드로 (커밋 → 서버 trp-update). 예전 편집·버전·변수 설정은 없앰.
// 왼쪽 = 묶음별 프롬프트 + '변수' + '고정 지시'(서버가 프롬프트 뒤에 붙이는 규칙), 오른쪽 = 본문.
const listEl = document.getElementById('pr-list');
const editor = document.getElementById('pr-editor');
const esc = (s) => String(s ?? '').replace(/[&<>"']/g, c => ({ '&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;', "'": '&#39;' }[c]));

const GROUPS = [
  ['study', '장부 생성', '종목상세 [스터디] → 문답 → "장부 마감" → "저장"'],
  ['result', '읽기', '[HTML 만들기]'],
  ['card', '카드 · 매일 점검', '[카드 만들기] · 새벽 예약 작업'],
  ['profile', '기업정보', '종목상세 종목 요약 [기업정보] 섹션'],
  ['market', '시장', '평일 07:00 아침 시황 · 14:47 마감 전 점검 — 시장분석 맨 위'],
];
let data = null, curKey = null;

function show(key) {
  curKey = key;
  listEl.querySelectorAll('.pr-item').forEach(b => b.classList.toggle('active', b.dataset.key === key));
  const p = data.items.find(x => x.key === key);
  const g = data.guides.find(x => x.key === key);
  editor.hidden = false;
  const t = (id) => document.getElementById(id);
  if (key === '_vars') {
    t('pr-title').textContent = '변수';
    t('pr-usage').textContent = '본문의 {이름} 중 아래 이름만 MCP 가 프롬프트를 줄 때 채웁니다. 등록 안 된 {이름}은 그대로 남습니다.';
    t('pr-file').textContent = 'backend/prompts/__init__.py VARS';
    t('pr-body').innerHTML = data.vars.map(v => `<b>{${esc(v.name)}}</b>  ${esc(v.desc)}`).join('\n');
  } else if (g) {
    t('pr-title').textContent = `고정 지시 · ${g.title}`;
    t('pr-usage').textContent = `'${g.after}' 프롬프트 뒤에 서버가 붙임 — 서버 계산(판정·가격대 후보)과 맞물린 규칙. 실제로는 그 종목 데이터가 뒤에 더 붙습니다.`;
    t('pr-file').textContent = { plan_study: 'backend/web/plan.py STUDY_GUIDE', plan_card: 'backend/web/plan.py GUIDE',
      daily_guide: 'backend/web/daily.py GUIDE', daily_no_ledger: 'backend/web/daily.py NO_LEDGER_GUIDE', market_guide: 'backend/web/market_brief.py GUIDE', close_guide: 'backend/web/market_close.py GUIDE' }[key] || '';
    t('pr-body').textContent = g.body;
  } else if (p) {
    t('pr-title').textContent = p.title;
    t('pr-usage').textContent = p.usage || '';
    t('pr-file').textContent = `backend/prompts/${p.key}.md`;
    t('pr-body').textContent = p.body || '(본문 없음)';
  }
  const url = new URL(location.href); url.searchParams.set('p', key); history.replaceState(null, '', url);
}

function renderList() {
  const item = (key, title, sub) => `<button type="button" class="pr-item" data-key="${esc(key)}"><div class="t">${esc(title)}</div>${sub ? `<div class="u">${esc(sub)}</div>` : ''}</button>`;
  listEl.innerHTML = GROUPS.map(([k, label, how]) => {
    const rows = data.items.filter(p => p.kind === k);
    if (!rows.length) return '';
    return `<div class="pr-group pr-group-${k}"><div class="pr-group-head">${esc(label)}<span>${esc(how)}</span></div>${
      rows.map(p => item(p.key, p.title)).join('')}</div>`;
  }).join('') + `<div class="pr-group pr-group-fixed"><div class="pr-group-head">고정 지시<span>서버가 프롬프트 뒤에 붙이는 규칙</span></div>${
      data.guides.map(g => item(g.key, g.title, `→ ${g.after}`)).join('')}${item('_vars', '변수', '{장부} {카드} … 무엇으로 채우나')}</div>`;
}

listEl.addEventListener('click', (e) => {
  const b = e.target.closest('.pr-item');
  if (b) show(b.dataset.key);
});
document.getElementById('pr-copy').addEventListener('click', async (e) => {
  try { await navigator.clipboard.writeText(document.getElementById('pr-body').textContent); e.target.textContent = '복사됨'; }
  catch { e.target.textContent = '복사 실패'; }
  setTimeout(() => { e.target.textContent = '복사'; }, 1500);
});

(async () => {
  try { data = await (await fetch('/api/prompts')).json(); }
  catch { listEl.innerHTML = '<div class="pr-empty">불러오지 못했습니다.</div>'; return; }
  renderList();
  const want = new URLSearchParams(location.search).get('p');
  show(want && (data.items.some(p => p.key === want) || data.guides.some(g => g.key === want) || want === '_vars') ? want : data.items[0].key);
})();
