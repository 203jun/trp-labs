// 종목분석 페이지 진입점
// 상세 패널(차트~AI)은 공용 모듈(common/detail.js)로 분리됨.
// 이 파일은 종목분석 고유 UI(검색창, 조건검색 카드)만 담당.
import { initSearch } from './search.js?v=19';
import { initConditions } from './conditions.js?v=19';
import { initDetail } from '../common/detail.js?v=19';

const detail = initDetail();

// 검색창에서 종목 선택
const search = initSearch((stock) => detail.selectStock(stock.code, stock.name));
window.__search = search;

// 조건식 카드에서 종목 클릭 → 이름 조회 후 상세 표시
initConditions(async (code) => {
  const res = await fetch(`/api/stocks/search?q=${code}&limit=1`);
  const arr = await res.json();
  const st = arr[0];
  if (st) {
    search.setCurrent(st);
    detail.selectStock(code, st.name);
  } else {
    detail.selectStock(code);
  }
});
