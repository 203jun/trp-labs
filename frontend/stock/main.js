// 관심종목 페이지(/) 진입점: 종목 검색 + [아침 판 | 주간 판] 탭 + 초관심·관심·체크 종목.
// 키움 조건식 카드는 종목찾기(/sector, 첫 탭)로 옮김(2026-12-19), '포착' 표시도 뺌.
// 종목을 고르면(검색·카드 클릭) 종목상세 페이지(/stock?code=)로 이동한다.
import { initSearch } from './search.js?v=21';
import { initTiers } from './tiers.js?v=67';
import { initMorning } from './morning.js?v=33';
import { initReview } from './review.js?v=1';
import { initWeekly } from './weekly.js?v=25';

const goDetail = (code) => { location.href = `/stock?code=${encodeURIComponent(code)}`; };

initSearch((st) => goDetail(st.code));
initReview();
initMorning(goDetail);
initWeekly(goDetail);
initTiers(goDetail);

// 예전 링크(/?code=005930) 호환 → 종목상세로
const qCode = new URLSearchParams(location.search).get('code');
if (qCode && /^[0-9A-Z]{6}$/.test(qCode)) location.replace(`/stock?code=${encodeURIComponent(qCode)}`);
