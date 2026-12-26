/* Settings → «Судоку»: hints and conveniences, each checkbox saved when it changes. */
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
                body: JSON.stringify({ [changed.name]: changed.checked }),     // only what was touched: two quick clicks cannot undo each other
            });
            if (!res.ok || (await res.json()).status !== 'ok') throw new Error('HTTP ' + res.status);
            msg.textContent = 'Сохранено.';
        } catch (_) {                                           // also a login page instead of JSON (the session expired)
            changed.checked = !changed.checked;
            dim();
            msg.textContent = 'Не удалось сохранить. Обновите страницу и попробуйте ещё раз.';
        }
    }
    boxes.forEach(box => box.addEventListener('change', () => save(box)));
    dim();
})();
