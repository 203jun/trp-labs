// 관심종목 페이지(/) 진입점: 종목 검색 + 관심·대기 종목(위 아침 판).
// 키움 조건식 카드는 종목찾기(/sector#cond)로 옮김(2026-12-19) — 여기선 결과만 받아 관심·대기 '포착' 표시(tiers.js)에 씀.
// 종목을 고르면(검색·카드 클릭) 종목상세 페이지(/stock?code=)로 이동한다.
import { initSearch } from './search.js?v=21';
import { initTiers } from './tiers.js?v=41';
import { initMorning } from './morning.js?v=2';

const goDetail = (code) => { location.href = `/stock?code=${encodeURIComponent(code)}`; };

initSearch((st) => goDetail(st.code));
initMorning(goDetail);
initTiers(goDetail);
fetch('/api/conditions/results').then(r => r.ok ? r.json() : null).then(d => {
  if (d && d.cards) window.dispatchEvent(new CustomEvent('trp-cond-results', { detail: { cards: d.cards } }));
}).catch(() => {});

// 예전 링크(/?code=005930) 호환 → 종목상세로
const qCode = new URLSearchParams(location.search).get('code');
if (qCode && /^[0-9A-Z]{6}$/.test(qCode)) location.replace(`/stock?code=${encodeURIComponent(qCode)}`);
