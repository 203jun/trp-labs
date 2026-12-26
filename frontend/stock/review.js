// 관심종목 '카드 다시 볼 종목' 카드 (2026-12-26) — 아침 판·주간 판과 따로, 맨 위 강조 카드. /api/card-review (backend/web/refresh.py review_state)
// 주간 갱신의 판단 대조(투자포인트·리스크·섹터·한 줄이 어떻게 바뀌었나) + 예전 판단 확인 메모 + 카드 뒤 매일 점검 재점검. 카드를 다시 만들면 빠짐.
// 비었으면 흐린 한 줄(아직 대조 전 / 흔들린 카드 없음 · 마지막 주간 갱신).
import { reviewRows } from '../common/card_review.js?v=3';

const esc = (s) => String(s ?? '').replace(/[&<>"']/g, c =>
  ({ '&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;', "'": '&#39;' }[c]));
const when = (iso) => !iso ? '' : new Date(iso).toLocaleString('ko-KR', { timeZone: 'Asia/Seoul', month: 'numeric', day: 'numeric', weekday: 'short', hour: '2-digit', minute: '2-digit', hour12: false });

export async function initReview() {
  const el = document.getElementById('review-section');
  if (!el) return;
  const r = await fetch('/api/card-review').then(x => x.ok ? x.json() : null).catch(() => null);
  if (!r) return;
  const items = r.items || [];
  el.hidden = false;
  if (!items.length) {
    el.classList.add('empty');
    el.innerHTML = `<div class="rv-t">⚠ 카드 다시 볼 종목 <b>0</b><small>${r.started
      ? `판단이 흔들린 카드 없음 · 마지막 주간 갱신 ${esc(when(r.last))} · 최근 7일 갱신한 카드 ${r.cards || 0}개`
      : '아직 판단 대조 전 — 다음 카드 주간 갱신(일 08:00)부터 카드의 투자포인트·리스크·섹터·한 줄을 대조해 바뀐 것을 올립니다'}</small></div>`;
    return;
  }
  el.classList.remove('empty');
  el.innerHTML = `<div class="rv-t">⚠ 카드 다시 볼 종목 <b>${items.length}</b>
      <small>카드를 만든 뒤 판단이 흔들린 종목 — 판단이 바뀌었으면 스터디로 장부를 고친 뒤 카드를 다시 만드세요 (만들면 빠짐)</small></div>
    <div class="rv-list">${items.map(x => `<div class="cr-stock">${reviewRows(x, { head: true })}</div>`).join('')}</div>`;
}
