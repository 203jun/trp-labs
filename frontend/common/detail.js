// 종목 상세 패널 (차트 ~ 뉴스) 공용 모듈.
// 종목분석(index.html)·시장분석(market.html) 양쪽에서 재사용한다.
// - DETAIL_HTML: 상세 섹션 마크업 (#detail-root 에 주입)
// - initDetail(): 9개 하위 모듈을 init·와이어링하고 { selectStock } 반환
import { initChart } from '../stock/chart.js?v=30';
import { initInvestor } from '../stock/investor.js?v=21';
import { initSummary } from '../stock/summary.js?v=21';
import { initHero } from '../stock/hero.js?v=31';
import { initFinancials } from '../stock/financials.js?v=21';
import { initReports } from '../stock/reports.js?v=21';
import { initNews } from '../stock/news.js?v=21';
import { initDisclosures } from '../stock/disclosures.js?v=21';
import { initCards } from '../stock/cards.js?v=26';
import { initProfile } from '../stock/profile.js?v=3';
import { initLedgerPanel } from '../stock/ledger_panel.js?v=3';
import { initDaily } from '../stock/daily.js?v=18';
import { initLevels } from '../stock/levels.js?v=8';

export const DETAIL_HTML = `
  <!-- 종목 헤더 카드 (이름·현재가·핵심 지표) -->
  <section class="stock-hero" id="stock-hero" style="display:none"></section>

  <!-- 종목 요약 -->
  <section class="summary-section" id="summary-section" style="display:none">
    <h3>종목 요약</h3>
    <div id="summary-body" class="summary-body"></div>
    <!-- 기업정보 섹션 버튼 7개 (누르면 이 카드 안에서 펼침, stock/profile.js) -->
    <div id="profile-box" class="pf-box"></div>
  </section>

  <!-- 핵심사항 카드 (장부에서 정리한 이 종목의 핵심 — 연결 장부의 최신 카드). 없으면 안내 문구. [스터디]는 아래 장부 패널 -->
  <section class="summary-section" id="card-section" style="display:none">
    <h3>핵심사항
      <button type="button" class="broker-chip study-btn" id="card-make-btn"
        title="claude.ai 를 열어 이 종목 카드 만들기 (장부 필요, TRP Labs 커넥터 필요)">카드 만들기</button></h3>
    <div id="card-body"></div>
  </section>

  <!-- 일정 (핵심사항 카드의 '일정' 칸을 따로 — 종목 카드 우선, stock/cards.js). 일정 없으면 숨김 -->
  <section class="summary-section" id="events-section" style="display:none">
    <h3>일정 <span id="events-meta" class="info-date"></span></h3>
    <div id="events-body"></div>
  </section>

  <!-- 매일 점검 (새벽 예약 작업이 이 종목 그날 일을 카드와 맞춰 본 기록, stock/daily.js). 기록 없으면 숨김 -->
  <section class="summary-section" id="daily-section" style="display:none">
    <h3>매일 점검 <span class="info-date">초관심·관심 종목 · 새벽 자동 · 최근 20건</span></h3>
    <div id="daily-body"></div>
  </section>

  <!-- 가격대 후보 (서버가 차트·매물대·수급·밸류·리포트로 계산, 저장 없음 — backend/web/levels.py, stock/levels.js).
       카드 '계획' 칸은 이 후보에서 고른다 -->
  <section class="summary-section" id="levels-section" style="display:none">
    <h3>가격대 후보 <span id="levels-meta" class="info-date"></span></h3>
    <div id="levels-body"></div>
  </section>

  <!-- 장부 (이 종목 장부: 현황 + 이슈 목차만 보이고 이슈 내용은 접힘 — 이슈를 누르면 그 내용, stock/ledger_panel.js).
       [HTML 자료] = 새 창(격리 sandbox), 없으면 [HTML 만들기]. 이전 판·카드 판·연결 종목은 [장부 화면 →] -->
  <section class="summary-section" id="ledger-section" style="display:none">
    <h3>장부 <span id="ledger-meta" class="info-date"></span>
      <button type="button" class="broker-chip" id="study-btn"
        title="claude.ai 를 열어 이 종목 장부로 대화 시작 — 없으면 새로 만들고, 있으면 이어서 (TRP Labs 커넥터 필요)">스터디</button>
      <a class="broker-chip" id="ledger-html-open" href="#" target="_blank" rel="noopener" hidden
        title="HTML 자료를 새 창으로 보기">HTML 자료</a>
      <button type="button" class="broker-chip" id="ledger-html-make" hidden
        title="claude.ai 를 열어 이 종목 HTML 자료 만들기 (장부 필요, TRP Labs 커넥터 필요)">HTML 만들기</button>
      <a class="broker-chip" id="ledger-open" href="#" hidden title="이전 판·카드 판·연결 종목">장부 화면 →</a></h3>
    <div id="ledger-body"></div>
    <button type="button" class="lp-expand" id="ledger-expand" hidden>이슈 내용 모두 보기</button>
  </section>

  <!-- 섹션 바로가기 (스크롤해도 위에 고정) -->
  <div class="sec-nav" id="sec-nav" style="display:none">
    <button type="button" data-target="chart-section">차트</button>
    <button type="button" data-target="investor-section">수급</button>
    <button type="button" data-target="fin-section">재무</button>
    <button type="button" data-target="report-section">리포트</button>
    <button type="button" data-target="disc-section">공시</button>
    <button type="button" data-target="news-section">뉴스</button>
  </div>

  <!-- 차트 -->
  <section class="chart-section" id="chart-section">
    <div class="chart-controls">
      <div class="toggle-buttons">
        <button type="button" data-chart-mode="daily" class="active">일봉</button>
        <button type="button" data-chart-mode="weekly">주봉</button>
        <button type="button" data-chart-mode="monthly">월봉</button>
      </div>
      <div class="ma-toggles" id="ma-toggles">
        <label><input type="checkbox" data-ma="5" checked>
          <span class="ma-chip ma5">5</span></label>
        <label><input type="checkbox" data-ma="10" checked>
          <span class="ma-chip ma10">10</span></label>
        <label><input type="checkbox" data-ma="20" checked>
          <span class="ma-chip ma20">20</span></label>
        <label><input type="checkbox" data-ma="60" checked>
          <span class="ma-chip ma60">60</span></label>
      </div>
      <label class="trend-toggle" title="봉 20개 이동평균 ± 2 표준편차 (일·주·월·분봉 모두 그 봉 기준). 일봉 백테스트: 위 띠 근처 종목은 5일 뒤 시장보다 약했음(과열), 아래 띠 근처는 차이 거의 없음">
        <input type="checkbox" id="bb-check"> 볼린저
      </label>
      <label class="trend-toggle">
        <input type="checkbox" id="trend-check"> 추세표시
        <span id="trend-label"></span>
      </label>
      <label class="trend-toggle">
        <input type="checkbox" id="full-trend-check"> 전체추세
      </label>
      <div class="extreme-toggles" id="extreme-toggles">
        <label><input type="checkbox" data-ext="hi">
          <span class="ext-chip ext-hi">고점</span></label>
        <label><input type="checkbox" data-ext="lo">
          <span class="ext-chip ext-lo">저점</span></label>
      </div>
      <div class="candle-count-wrap">
        <label for="candle-count">캔들 개수:</label>
        <input type="number" id="candle-count" class="candle-count-box"
               value="120" min="2">
      </div>
    </div>
    <div id="chart-container"></div>
    <div id="chart-empty" class="chart-empty">종목을 선택하면 차트가 표시됩니다.</div>
  </section>

  <!-- 투자자별 매매동향 -->
  <section class="table-section" id="investor-section" style="display:none">
    <h3>투자자별 매매동향
      <span id="investor-date" class="info-date"></span></h3>
    <div class="broker-chips inv-tabs">
      <button type="button" class="broker-chip inv-tab active" data-tab="inv" aria-pressed="true">투자자</button>
      <button type="button" class="broker-chip inv-tab" data-tab="short" aria-pressed="false">공매도</button>
    </div>
    <div class="table-controls">
      <div>기간:
        <input type="date" id="inv-from" class="date-input"> ~
        <input type="date" id="inv-to" class="date-input">
      </div>
      <label class="inv-only"><input type="checkbox" id="inv-cumulative"> 누적순매수 보기</label>
      <button type="button" id="inv-full-btn" class="inv-full-btn">전체 보기</button>
    </div>
    <div class="table-responsive inv-only">
      <table>
        <thead>
          <tr>
            <th>일자</th><th>종가</th><th class="inv-extra">등락률</th><th class="inv-extra">거래량</th>
            <th>개인</th><th>외국인</th><th>기관계</th><th class="inv-extra">금융투자</th>
            <th class="inv-extra">보험</th><th class="inv-extra">투신</th><th class="inv-extra">기타금융</th>
            <th class="inv-extra">은행</th><th class="inv-extra">연기금등</th><th class="inv-extra">사모펀드</th>
          </tr>
          <tr id="investor-sum" class="sum-row"></tr>
        </thead>
        <tbody id="investor-tbody"></tbody>
      </table>
    </div>
    <div class="table-responsive short-only">
      <table>
        <thead>
          <tr>
            <th>일자</th><th>종가</th><th class="inv-extra">등락률</th><th class="inv-extra">거래량</th>
            <th>공매도량</th><th>비중</th><th class="inv-extra">공매도 거래대금</th>
            <th class="inv-extra">공매도 평균가</th><th class="inv-extra">기간 누적</th>
          </tr>
          <tr id="short-sum" class="sum-row"></tr>
        </thead>
        <tbody id="short-tbody"></tbody>
      </table>
    </div>
    <div id="investor-empty" class="condition-placeholder" style="display:none"></div>
  </section>



  <!-- 재무상태 -->
  <section class="fin-section" id="fin-section" style="display:none">
    <h3>재무상태
      <label class="switch report-watch" title="켜면 매일 저녁 배치가 이 종목 컨센서스를 받습니다 (전체 사용자 공용)">
        <input type="checkbox" id="cons-watch" role="switch" aria-label="컨센서스 매일 수집">
        <span class="slider"></span></label></h3>
    <div class="broker-chips" id="fin-src-tabs">
      <button type="button" class="broker-chip fin-src-tab active" data-src="perf" aria-pressed="true">실적</button>
      <button type="button" class="broker-chip fin-src-tab" data-src="cons" aria-pressed="false">컨센서스</button>
    </div>
    <div class="table-responsive" id="fin-table-wrap"></div>
  </section>

  <!-- 증권사 리포트 -->
  <section class="report-section" id="report-section" style="display:none">
    <h3>증권사 리포트
      <span id="report-count" class="info-date"></span>
      <label class="switch report-watch" title="켜면 매일 저녁 배치가 이 종목 리포트를 받습니다 (전체 사용자 공용)">
        <input type="checkbox" id="report-watch" role="switch" aria-label="리포트 매일 수집">
        <span class="slider"></span></label></h3>
    <div class="broker-chips" id="report-brokers"></div>
    <div class="table-responsive" id="report-table-wrap"></div>
  </section>

  <!-- 공시 (DART) -->
  <section class="news-section" id="disc-section" style="display:none">
    <h3>공시
      <span id="disc-count" class="info-date"></span></h3>
    <div class="broker-chips" id="disc-filters"></div>
    <div id="disc-list"></div>
  </section>

  <!-- 종목 뉴스 -->
  <section class="news-section" id="news-section" style="display:none">
    <h3>종목 뉴스
      <span id="news-count" class="info-date"></span></h3>
    <div id="news-list"></div>
  </section>
`;


// #detail-root 에 상세 마크업을 주입하고 하위 모듈을 초기화한다.
export function initDetail() {
  const root = document.getElementById('detail-root');
  if (root && !root.dataset.ready) {
    root.innerHTML = DETAIL_HTML;
    root.dataset.ready = '1';
  }

  const chartEl = document.getElementById('chart-container');
  chartEl.style.display = 'none';
  const chart = initChart(chartEl);
  window.trpChart = chart;  // 콘솔 점검용 (실시간 갱신 확인 등)
  const investor = initInvestor();
  const summary = initSummary();
  const hero = initHero();
  const financials = initFinancials();
  const reports = initReports();
  const disclosures = initDisclosures();
  const news = initNews();
  const cards = initCards();
  const profile = initProfile();
  const ledgerPanel = initLedgerPanel();
  const daily = initDaily();
  const levels = initLevels(chart);

  let currentCode = null;
  let chartMode = 'daily';

  // 종목명은 헤더 카드 한 곳에만 표시 (섹션 제목에서는 제거)
  function setLabel() {}

  // 섹션 바로가기: 클릭 → 해당 섹션으로 스크롤, 스크롤 위치에 맞춰 현재 섹션 강조
  const secNav = document.getElementById('sec-nav');
  secNav.addEventListener('click', (e) => {
    const b = e.target.closest('button[data-target]');
    const t = b && document.getElementById(b.dataset.target);
    if (t) t.scrollIntoView({ behavior: 'smooth', block: 'start' });
  });
  const navBtns = [...secNav.querySelectorAll('button[data-target]')];
  const io = new IntersectionObserver((entries) => {
    for (const en of entries) {
      if (!en.isIntersecting) continue;
      navBtns.forEach(b => b.classList.toggle('active', b.dataset.target === en.target.id));
    }
  }, { rootMargin: '-140px 0px -65% 0px' });
  navBtns.forEach(b => { const t = document.getElementById(b.dataset.target); if (t) io.observe(t); });

  async function loadChart(code) {
    try {
      if (chartMode === 'minute') await chart.loadMinute(code);
      else if (chartMode === 'weekly') await chart.loadPeriod(code, 'W');
      else if (chartMode === 'monthly') await chart.loadPeriod(code, 'M');
      else await chart.loadStock(code);
    } catch (e) {
      const empty = document.getElementById('chart-empty');
      empty.style.display = '';
      empty.textContent = '데이터가 없습니다. (수집 후 다시 시도)';
      document.getElementById('chart-container').style.display = 'none';
    }
  }

  // 화면 위쪽부터 순서대로 갱신 (한꺼번에 몰려 느려지는 것 방지)
  async function selectStock(code, name) {
    currentCode = code;
    secNav.style.display = '';
    hero.loadStock(code, name);  // 헤더·요약은 기다리지 않고 바로 (맨 위)
    summary.loadStock(code);
    cards.loadStock(code, name);  // DB만 읽어 가벼움 — 기다리지 않음
    profile.loadStock(code, name);
    ledgerPanel.loadStock(code, name);
    daily.loadStock(code);
    levels.loadStock(code);
    await loadChart(code);
    await investor.loadStock(code);
    await financials.loadStock(code);
    await reports.loadStock(code);
    await disclosures.loadStock(code);
    await news.loadStock(code);
  }

  // 일봉/주봉/월봉/분봉 토글
  const modeBtns = document.querySelectorAll('[data-chart-mode]');
  for (const btn of modeBtns) {
    btn.addEventListener('click', async () => {
      if (chartMode === btn.dataset.chartMode) return;
      chartMode = btn.dataset.chartMode;
      for (const b of modeBtns) b.classList.toggle('active', b === btn);
      if (currentCode) await loadChart(currentCode);
    });
  }

  // 추세/전체추세 체크박스
  document.getElementById('trend-check').addEventListener('change', (e) => {
    chart.setTrendVisible(e.target.checked);
  });
  document.getElementById('full-trend-check').addEventListener('change', (e) => {
    chart.setFullTrendVisible(e.target.checked);
  });

  return { selectStock, setLabel };
}
