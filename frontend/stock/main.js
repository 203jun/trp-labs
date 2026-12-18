// 종목분석 페이지(/) 진입점: 관심·대기 종목(위 아침 판) + 종목 검색 + 키움 조건검색 실시간 포착 카드.
// 종목을 고르면(검색·카드 클릭) 종목상세 페이지(/stock?code=)로 이동한다.
import { initSearch } from './search.js?v=21';
import { initConditions } from './conditions.js?v=21';
import { initTiers } from './tiers.js?v=38';
import { initMorning } from './morning.js?v=2';

const goDetail = (code) => { location.href = `/stock?code=${encodeURIComponent(code)}`; };

initSearch((st) => goDetail(st.code));
initMorning(goDetail);
initTiers(goDetail);
initConditions(goDetail);

// 예전 링크(/?code=005930) 호환 → 종목상세로
const qCode = new URLSearchParams(location.search).get('code');
if (qCode && /^[0-9A-Z]{6}$/.test(qCode)) location.replace(`/stock?code=${encodeURIComponent(qCode)}`);
