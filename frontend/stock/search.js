// 종목 검색창: HTS식 자동완성 (입력 중 실시간 후보, 클릭/엔터로 선택)
export function initSearch(onSelect) {
  const input = document.getElementById('search-input');
  const dropdown = document.getElementById('search-dropdown');
  const current = document.getElementById('current-stock');
  // 검색창 옆 현재종목 라벨만 담당. 상세 패널 내부 라벨은 detail.selectStock 이 갱신.
  function applyCurrent(text) {
    if (current) current.textContent = text;
  }
  let items = [];
  let selectedIdx = -1;
  let debounceTimer = null;

  async function fetchCandidates(q) {
    if (!q.trim()) { hide(); return; }
    try {
      const res = await fetch(`/api/stocks/search?q=${encodeURIComponent(q)}&limit=10`);
      if (!res.ok) { hide(); return; }
      items = await res.json();
      render();
    } catch { hide(); }
  }

  function render() {
    if (!items.length) { hide(); return; }
    dropdown.innerHTML = '';
    items.forEach((it, i) => {
      const div = document.createElement('div');
      div.className = 'autocomplete-item' + (i === selectedIdx ? ' selected' : '');
      div.innerHTML = `<span data-tc="${it.code}">${it.name}</span><span class="code">${it.code}</span>`;
      // blur보다 먼저 처리되도록 mousedown 사용
      div.addEventListener('mousedown', (e) => { e.preventDefault(); select(it); });
      dropdown.appendChild(div);
    });
    dropdown.style.display = 'block';
  }

  function hide() { dropdown.style.display = 'none'; selectedIdx = -1; }

  function select(it) {
    input.value = '';
    hide();
    applyCurrent(`${it.name} (${it.code})`);
    onSelect(it);
  }

  input.addEventListener('input', () => {
    selectedIdx = -1;
    clearTimeout(debounceTimer);
    debounceTimer = setTimeout(() => fetchCandidates(input.value), 150);
  });
  input.addEventListener('keydown', (e) => {
    if (dropdown.style.display !== 'block') return;
    if (e.key === 'ArrowDown') {
      e.preventDefault(); selectedIdx = Math.min(selectedIdx + 1, items.length - 1); render();
    } else if (e.key === 'ArrowUp') {
      e.preventDefault(); selectedIdx = Math.max(selectedIdx - 1, 0); render();
    } else if (e.key === 'Enter') {
      e.preventDefault();
      select(items[selectedIdx >= 0 ? selectedIdx : 0]);
    } else if (e.key === 'Escape') { hide(); }
  });
  input.addEventListener('blur', () => setTimeout(hide, 150));
  input.addEventListener('focus', () => { if (input.value) fetchCandidates(input.value); });

  return { setCurrent: (it) => { applyCurrent(`${it.name} (${it.code})`); } };
}
