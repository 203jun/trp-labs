// 종목분석 페이지 진입점
// 상세 패널(차트~AI)은 공용 모듈(common/detail.js)로 분리됨.
// 이 파일은 종목분석 고유 UI(검색창, 조건검색 카드)만 담당.
import { initSearch } from './search.js?v=21';
import { initConditions } from './conditions.js?v=21';
import { initDetail } from '../common/detail.js?v=21';

const detail = initDetail();

// 검색창에서 종목 선택
const search = initSearch((stock) => detail.selectStock(stock.code, stock.name));
window.__search = search;

// 종목코드로 열기: 이름 조회 → 검색창 표시 + 상세 표시
async function openByCode(code) {
  const res = await fetch(`/api/stocks/search?q=${encodeURIComponent(code)}&limit=5`);
  const arr = res.ok ? await res.json() : [];
  const st = arr.find(s => s.code === code) || arr[0];
  if (st && st.code === code) {
    search.setCurrent(st);
    detail.selectStock(code, st.name);
  } else {
    detail.selectStock(code);
  }
}

// 조건식 카드에서 종목 클릭
initConditions(openByCode);

// 주소의 ?code=005930 → 그 종목을 바로 연다 (시장분석 종목명 링크 등)
const qCode = new URLSearchParams(location.search).get('code');
if (qCode && /^[0-9A-Z]{6}$/.test(qCode)) openByCode(qCode);
