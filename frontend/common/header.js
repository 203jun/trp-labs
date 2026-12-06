// 공통 헤더: 테마 토글 (밝음/어두움, localStorage 저장)
(function () {
  const saved = localStorage.getItem('trp-theme');
  if (saved === 'dark') document.documentElement.dataset.theme = 'dark';

  window.addEventListener('DOMContentLoaded', () => {
    // 고정 헤더의 실제 높이를 --header-h 로 내보낸다. 폭이 좁아 메뉴가 두 줄이 되면
    // 헤더가 높아지는데, 본문이 고정값(60px)만큼만 내려가 있으면 위쪽이 가려진다.
    const hd = document.querySelector('header');
    if (hd) {
      const setH = () => document.documentElement.style.setProperty('--header-h', hd.offsetHeight + 'px');
      setH();
      if (window.ResizeObserver) new ResizeObserver(setH).observe(hd);
    }

    const btn = document.querySelector('.theme-btn');
    if (!btn) return;
    const label = () =>
      document.documentElement.dataset.theme === 'dark' ? '밝게' : '어둡게';
    btn.textContent = label();
    btn.addEventListener('click', () => {
      const dark = document.documentElement.dataset.theme === 'dark';
      document.documentElement.dataset.theme = dark ? '' : 'dark';
      localStorage.setItem('trp-theme', dark ? 'light' : 'dark');
      btn.textContent = label();
      window.dispatchEvent(new CustomEvent('trp-theme-changed'));
    });

    // 로그인 사용자 표시 + 로그아웃 (로그인 페이지 제외: 헤더 없음)
    const header = document.querySelector('header');
    if (!header) return;
    fetch('/api/me').then(r => r.ok ? r.json() : null).then(d => {
      if (!d) return;
      // 관리자로 로그인했을 때만 상단 메뉴 가장 오른쪽에 '설정' 추가
      if (d.user.role === 'admin') {
        const nav = header.querySelector('nav');
        if (nav && !nav.querySelector('a[href="/settings"]')) {
          const a = document.createElement('a');
          a.href = '/settings';
          a.textContent = '설정';
          if (location.pathname === '/settings') a.className = 'active';
          nav.appendChild(a);
        }
      }
      const roleKo = { admin: '관리자', paid: '유료회원', free: '무료회원' };
      const wrap = document.createElement('span');
      wrap.className = 'user-box';
      wrap.innerHTML =
        `<span class="user-name">${d.user.username}` +
        `<span class="user-role">${roleKo[d.user.role] || d.user.role}</span></span>` +
        `<button class="logout-btn" type="button">로그아웃</button>`;
      btn.insertAdjacentElement('afterend', wrap);
      wrap.querySelector('.logout-btn').addEventListener('click', async () => {
        await fetch('/api/logout', { method: 'POST' });
        location.href = '/login';
      });
    }).catch(() => {});

    // 관심·대기 별: 화면 어디서든 data-tc="종목코드" 가 붙은 종목명에 data-tier 를 달아
    // CSS(base.css)가 앞에 ★(관심)·☆(대기)를 그린다. 나중에 그려지는 목록도 MutationObserver 로 처리.
    let tiers = {};
    const mark = (root) => {
      if (!root.querySelectorAll) return;
      const els = root.matches && root.matches('[data-tc]') ? [root] : [];
      els.push(...root.querySelectorAll('[data-tc]'));
      for (const el of els) {
        const t = tiers[el.dataset.tc] || '';
        if ((el.dataset.tier || '') !== t) {
          if (t) el.dataset.tier = t; else delete el.dataset.tier;
          if (el.dataset.tcTitle === undefined) el.dataset.tcTitle = el.title || '';
          const base = el.dataset.tcTitle, label = t ? `${t === 'focus' ? '관심' : '대기'} 종목` : '';
          el.title = [base, label].filter(Boolean).join(' · ');
        }
      }
    };
    const load = () => fetch('/api/tiers/codes').then(r => r.ok ? r.json() : {})
      .then(d => { tiers = d || {}; mark(document.body); }).catch(() => {});
    load();
    new MutationObserver((ms) => {
      for (const m of ms) for (const n of m.addedNodes) if (n.nodeType === 1) mark(n);
    }).observe(document.body, { childList: true, subtree: true });
    // 종목상세에서 등급을 바꾸면 (hero.js) 다시 읽는다
    window.addEventListener('trp-tier-changed', load);
  });
})();
