/* Settings → «Судоку»: seven checkboxes, saved on change. */
(function () {
    const section = document.getElementById('sudoku-settings');
    if (!section) return;
    const boxes = [...section.querySelectorAll('input[type=checkbox]')];
    const master = section.querySelector('input[name=hints_enabled]');
    const kinds = document.getElementById('sudoku-kinds');
    const msg = document.getElementById('sudoku-settings-msg');
    const dim = () => kinds.classList.toggle('opacity-60', !master.checked);   // kinds stay editable, just visibly inactive

    async function save(changed) {
        dim();
        try {
            const res = await fetch('/sudoku/api/settings/', {
                method: 'POST', headers: window.jsonHeaders(),
                body: JSON.stringify(Object.fromEntries(boxes.map(box => [box.name, box.checked]))),
            });
            if (!res.ok) throw new Error('HTTP ' + res.status);
            msg.textContent = 'Сохранено.';
        } catch (error) {
            changed.checked = !changed.checked;
            dim();
            msg.textContent = 'Не удалось сохранить: ' + error.message;
        }
    }
    boxes.forEach(box => box.addEventListener('change', () => save(box)));
    dim();
})();
