// 종목상세 페이지(/stock?code=005930) 진입점.
// 검색창 + 공용 상세 패널(common/detail.js, 차트~AI). 키움 조건식은 종목찾기(/sector, 첫 탭) 탭에 있다.
import { initSearch } from './search.js?v=21';
import { initDetail } from '../common/detail.js?v=103';

// 차트만 보기 (2026-12-26, 매일 점검 '차트 풀이' 📈 팝업): ?view=chart → 머리·검색·다른 섹션 숨김 (stock.css body.chart-only)
if (new URLSearchParams(location.search).get('view') === 'chart') document.body.classList.add('chart-only');

const detail = initDetail();

// 종목 표시 + 주소 갱신(새로고침·공유해도 같은 종목)
function show(code, name) {
  const url = new URL(location.href);
  if (url.searchParams.get('code') !== code) {
    url.searchParams.set('code', code);
    history.pushState({ code }, '', url);
  }
  if (name) document.title = `TRP Labs - ${name}`;
  detail.selectStock(code, name);
}

const search = initSearch((st) => show(st.code, st.name));
window.__search = search;

// 주소의 ?code= 로 열기: 이름 조회 → 검색창 옆 표시 + 상세
async function openByCode(code) {
  const res = await fetch(`/api/stocks/search?q=${encodeURIComponent(code)}&limit=5`);
  const arr = res.ok ? await res.json() : [];
  const st = arr.find(s => s.code === code);
  if (st) search.setCurrent(st);
  show(code, st && st.name);
}

function fromUrl() {
  const code = new URLSearchParams(location.search).get('code');
  if (code && /^[0-9A-Z]{6}$/.test(code)) openByCode(code);
}
window.addEventListener('popstate', fromUrl);  // 뒤로/앞으로 가기
fromUrl();
