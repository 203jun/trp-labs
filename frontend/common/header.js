// 공통 헤더: 테마 토글 (밝음/어두움, localStorage 저장)
(function () {
  const saved = localStorage.getItem('trp-theme');
  if (saved === 'dark') document.documentElement.dataset.theme = 'dark';

  window.addEventListener('DOMContentLoaded', () => {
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
  });
})();
