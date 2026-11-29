// 공통 삭제 확인: 확인 단어(바텍)를 정확히 입력해야 [삭제]가 눌린다. 모든 삭제 버튼이 이것을 쓴다.
//   import { confirmDelete } from '/static/common/confirm_delete.js';
//   if (!(await confirmDelete('장부 삭제', "'효성중공업' 장부와 질문 13개가 지워집니다."))) return;
// 스타일은 common/base.css 의 .del-dlg
export const DELETE_WORD = '바텍';

const esc = (s) => String(s ?? '').replace(/[&<>"']/g, c =>
  ({ '&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;', "'": '&#39;' }[c]));

export function confirmDelete(title, message) {
  return new Promise((resolve) => {
    const dlg = document.createElement('dialog');
    dlg.className = 'del-dlg';
    dlg.innerHTML = `
      <form method="dialog">
        <h4>${esc(title)}</h4>
        <p>${esc(message)}</p>
        <p class="del-warn">되돌릴 수 없습니다. 계속하려면 <b>${DELETE_WORD}</b> 를 입력하세요.</p>
        <input type="text" class="del-input" autocomplete="off" spellcheck="false" placeholder="${DELETE_WORD}">
        <div class="del-btns">
          <button type="button" class="del-cancel">취소</button>
          <button type="submit" class="del-ok" disabled>삭제</button>
        </div>
      </form>`;
    document.body.appendChild(dlg);
    const input = dlg.querySelector('.del-input');
    const ok = dlg.querySelector('.del-ok');
    let result = false;
    input.addEventListener('input', () => { ok.disabled = input.value.trim() !== DELETE_WORD; });
    dlg.querySelector('.del-cancel').addEventListener('click', () => dlg.close());
    dlg.querySelector('form').addEventListener('submit', (e) => {
      if (input.value.trim() !== DELETE_WORD) { e.preventDefault(); return; }   // Enter 로 우회 방지
      result = true;
    });
    dlg.addEventListener('close', () => { dlg.remove(); resolve(result); });   // Esc·취소·삭제 모두 여기로
    dlg.showModal();
    input.focus();
  });
}
