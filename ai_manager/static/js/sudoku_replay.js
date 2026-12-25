// Replay of a finished game: shows the frames the server computed (board + notes after every event).
(function () {
    'use strict';
    const root = document.getElementById('sdk-replay');
    if (!root) return;
    const frames = JSON.parse(root.dataset.frames), givens = root.dataset.givens;
    const cells = [...root.querySelectorAll('.sdk-cell')];
    const slider = document.getElementById('sdk-replay-slider'), label = document.getElementById('sdk-replay-label');
    const last = frames.length - 1;

    function clock(ms) {
        const s = Math.floor(ms / 1000), h = Math.floor(s / 3600), m = Math.floor(s % 3600 / 60);
        const tail = String(s % 60).padStart(2, '0');
        return h ? `${h}:${String(m).padStart(2, '0')}:${tail}` : `${m}:${tail}`;
    }

    function span(className, text) {
        const node = document.createElement('span');
        node.className = className;
        node.textContent = text;
        return node;
    }

    function show(index) {
        const k = Math.max(0, Math.min(last, Number(index) || 0)), frame = frames[k];
        cells.forEach((cell, i) => {
            const ch = frame.v[i];
            let name = 'sdk-cell';
            if (givens[i] !== '0') name += ' sdk-given';
            else if (ch !== '0') name += ' sdk-user';
            if (frame.w.includes(i)) name += ' sdk-wrong';
            if (i === frame.cell) name += ' sdk-selected';
            cell.className = name;
            if (ch !== '0') {
                cell.replaceChildren(span('sdk-value', ch));
            } else if (frame.n[i]) {
                const notes = span('sdk-notes', '');
                for (let d = 1; d <= 9; d++) notes.append(span('sdk-note', frame.n[i] & (1 << (d - 1)) ? String(d) : ''));
                cell.replaceChildren(notes);
            } else {
                cell.replaceChildren();
            }
        });
        slider.value = k;
        root.dataset.frame = k;
        label.textContent = `Шаг ${k} из ${last} · ${clock(frame.t_ms)} · ${frame.label}`;
        document.getElementById('sdk-replay-prev').disabled = k === 0;
        document.getElementById('sdk-replay-next').disabled = k === last;
    }

    slider.addEventListener('input', () => show(slider.value));
    document.getElementById('sdk-replay-prev').addEventListener('click', () => show(Number(slider.value) - 1));
    document.getElementById('sdk-replay-next').addEventListener('click', () => show(Number(slider.value) + 1));
    root.querySelectorAll('.sdk-finding').forEach(button => button.addEventListener('click', () => {
        show(button.dataset.frame);
        slider.scrollIntoView({ block: 'center' });
    }));
    // The marks above the slider stand where their frames are.
    root.querySelectorAll('.sdk-marks .sdk-mark').forEach(mark => {
        mark.style.left = (last ? mark.dataset.frame / last * 100 : 0) + '%';
    });
    show(last);
    root.dataset.ready = '1';
})();
