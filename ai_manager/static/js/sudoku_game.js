/* Sudoku board. Every action is applied locally at once, kept in localStorage and sent to the server in
   batches. The script never checks a digit: whether it is right is known to the server only. */
(function () {
    'use strict';

    // ---- Reducer: the same rules as sudoku/game.py (shared cases: tests/sudoku/reducer_cases.json) ----
    const PEERS = Array.from({ length: 81 }, (_, i) => {
        const box = j => Math.floor(j / 27) * 3 + Math.floor((j % 9) / 3);
        const out = [];
        for (let j = 0; j < 81; j++) {
            if (j !== i && (Math.floor(j / 9) === Math.floor(i / 9) || j % 9 === i % 9 || box(j) === box(i))) out.push(j);
        }
        return out;
    });
    const BOARD_FREE = ['undo', 'redo', 'pause', 'resume', 'complete', 'check_failed', 'abandon'];
    const isInt = (x, lo, hi) => Number.isInteger(x) && x >= lo && x <= hi;

    function newState(givens) {
        return { v: givens, n: new Array(81).fill(0), u: [], r: [] };
    }

    function cellOf(givens, event) {
        if (!isInt(event.cell, 0, 80) || givens[event.cell] !== '0') throw new Error('invalid cell');
        return event.cell;
    }

    function digitOf(value) {
        if (!isInt(value, 1, 9)) throw new Error('invalid digit');
        return value;
    }

    // Cell changes [cell, digitBefore, notesBefore, digitAfter, notesAfter]; null = nothing to compute. Throws before any change.
    function changesOf(givens, state, event) {
        let kind = event.type, payload = event.payload || {};
        const v = state.v, n = state.n;
        if (kind === 'hint') {
            kind = payload.kind;
            if (kind === 'check_board' || kind === 'next_step') return [];
            if (kind === 'auto_notes') {
                const notes = payload.notes, out = [];
                if (!Array.isArray(notes) || notes.length !== 81 || !notes.every(m => isInt(m, 0, 511))) throw new Error('invalid notes');
                for (let i = 0; i < 81; i++) if (v[i] === '0' && n[i] !== notes[i]) out.push([i, 0, n[i], 0, notes[i]]);
                return out;
            }
            if (kind !== 'reveal_cell') throw new Error('invalid hint');
            event = { cell: event.cell, digit: payload.digit };
            kind = 'place';
            payload = {};
        }
        if (kind === 'place') {
            const cell = cellOf(givens, event), digit = digitOf(event.digit), old = Number(v[cell]);
            if (old === digit) return [];
            const out = [[cell, old, n[cell], digit, 0]];
            if (payload.auto) {
                const bit = 1 << (digit - 1);
                for (const p of PEERS[cell]) if (n[p] & bit) out.push([p, 0, n[p], 0, n[p] & ~bit]);
            }
            return out;
        }
        if (kind === 'erase') {
            const cell = cellOf(givens, event);
            return v[cell] !== '0' || n[cell] ? [[cell, Number(v[cell]), n[cell], 0, 0]] : [];
        }
        if (kind === 'note_add' || kind === 'note_remove') {
            const cell = cellOf(givens, event), bit = 1 << (digitOf(event.digit) - 1);
            const next = kind === 'note_add' ? n[cell] | bit : n[cell] & ~bit;
            return v[cell] === '0' && next !== n[cell] ? [[cell, 0, n[cell], 0, next]] : [];
        }
        if (BOARD_FREE.includes(kind)) return null;
        throw new Error('invalid event');
    }

    function write(state, changes, after) {
        const v = state.v.split('');
        for (const [cell, digitBefore, notesBefore, digitAfter, notesAfter] of changes) {
            v[cell] = String(after ? digitAfter : digitBefore);
            state.n[cell] = after ? notesAfter : notesBefore;
        }
        state.v = v.join('');
    }

    function applyEvent(givens, state, event) {
        const changes = changesOf(givens, state, event);
        if (event.type === 'undo' || event.type === 'redo') {
            const from = event.type === 'undo' ? state.u : state.r, to = event.type === 'undo' ? state.r : state.u;
            if (from.length) {
                const entry = from.pop();
                write(state, entry, event.type === 'redo');
                to.push(entry);
            }
        } else if (changes && changes.length) {
            write(state, changes, true);
            state.u.push(changes);
            state.r = [];
        }
        return state;
    }

    function replay(givens, events) {
        const state = newState(givens);
        events.forEach(event => applyEvent(givens, state, event));
        return state;
    }

    window.SudokuReducer = { newState, applyEvent, replay };

    // ---- The page ---------------------------------------------------------------------------------------
    const root = document.getElementById('sdk-root');
    if (!root) return;
    const $ = id => document.getElementById(id);
    const api = root.dataset.api;
    const storeKey = `sb-sudoku:${document.body.dataset.uid}:${root.dataset.game}`;
    const noticeKey = storeKey + ':notice';
    const clockKey = storeKey + ':t';             // play time when the page was left: a reload loses no thinking time
    const board = $('sdk-board'), pad = $('sdk-pad'), msgBox = $('sdk-msg'), msgText = $('sdk-msg-text');
    const cells = [...board.querySelectorAll('.sdk-cell')];
    const fillButton = $('sdk-autofill');           // rendered only when «Автозавершение» is on
    const menus = [['sdk-menu-btn', 'sdk-menu'], ['sdk-hints-btn', 'sdk-hints-menu']].filter(([button]) => $(button));

    let givens = null, state = null, flags = {}, status = 'active';
    let queue = [], nextSeq = 1, inflight = null, timer = null;
    let stopped = false;                        // the session expired: nothing is sent until the page is reloaded
    let locked = true;                          // input is blocked while the game loads or a hint is on its way
    let leaving = false;                        // the page is being reloaded or left: no automatic pause
    let sendFailed = false;                     // the last batch did not get through: «не отправлено» stays visible
    let baseMs = 0, runningSince = null;        // play time without pauses
    let selected = null, notesMode = false, stepStage = 1, hinted = null, lastChecked = null;
    const wrong = new Map();                    // cell → digit the SERVER called wrong (hints enabled); nothing is checked here

    const elapsed = () => Math.floor(baseMs + (runningSince === null ? 0 : performance.now() - runningSince));
    const startClock = () => { if (runningSince === null) runningSince = performance.now(); };
    const stopClock = () => { baseMs = elapsed(); runningSince = null; };

    function clock(ms) {
        const s = Math.floor(ms / 1000), h = Math.floor(s / 3600), m = Math.floor(s % 3600 / 60);
        const two = x => String(x).padStart(2, '0');
        return h ? `${h}:${two(m)}:${two(s % 60)}` : `${m}:${two(s % 60)}`;
    }

    function msg(text, alert) {
        msgText.textContent = text || '';
        msgBox.classList.toggle('is-alert', Boolean(text && alert));
        const modes = $('sdk-modes');
        if (modes) modes.hidden = Boolean(text);
    }

    function readQueue() {
        try {
            const saved = JSON.parse(localStorage.getItem(storeKey) || '[]');
            return Array.isArray(saved) ? saved : [];
        } catch (_) { return []; }
    }

    function saveQueue() {
        try {
            if (queue.length) localStorage.setItem(storeKey, JSON.stringify(queue));
            else localStorage.removeItem(storeKey);
        } catch (_) { /* storage full or blocked: the moves still go to the server */ }
        setSynced();
    }

    function setSynced() {
        root.dataset.synced = !queue.length && !inflight ? '1' : '0';
        const waiting = queue.length && (sendFailed || stopped || !navigator.onLine);
        $('sdk-unsent').textContent = waiting ? 'не отправлено: ' + queue.length : '';
        $('sdk-unsent').classList.toggle('hidden', !waiting);
    }

    function saveClock() {
        try { localStorage.setItem(clockKey, String(elapsed())); } catch (_) { /* the server time is used then */ }
    }

    function forget() {
        queue = [];
        saveQueue();
        try { localStorage.removeItem(clockKey); } catch (_) { /* nothing to remove */ }
    }

    function leave() {
        forget();
        window.location.href = root.dataset.home;
    }

    // One rule for «the server and this tab disagree» (409 resync, a rejected event, 422): drop the local queue and
    // start again from the server state and the server's hint flags. The queue can never jam.
    function resync() {
        queue = [];
        saveQueue();
        try { sessionStorage.setItem(noticeKey, '1'); } catch (_) { /* no notice then */ }
        window.location.reload();
    }

    function expired() {
        stopped = true;
        setSynced();
        msg('Сессия истекла: войдите и обновите страницу, ходы сохранены', true);
    }

    // ---- Loading ------------------------------------------------------------------------------------------
    async function load(note) {
        locked = true;
        let data;
        try {
            const res = await fetch(api, { headers: { Accept: 'application/json' }, cache: 'no-store' });
            if (res.status >= 500) throw new TypeError('HTTP ' + res.status);
            data = await res.json();
            if (!res.ok) throw new TypeError('HTTP ' + res.status);
        } catch (error) {
            if (error instanceof SyntaxError) return expired();
            msg('Нет сети — партия не загружена', true);
            window.addEventListener('online', () => load(note), { once: true });
            return;
        }
        if (data.game_status === 'completed' || data.game_status === 'abandoned') return leave();
        givens = data.givens;
        flags = data.hints;
        status = data.game_status;
        baseMs = data.active_ms;
        runningSince = null;
        try {
            const prefix = `sb-sudoku:${document.body.dataset.uid}:`;      // older games of this user left nothing to send
            Object.keys(localStorage).filter(key => key.startsWith(prefix) && key !== storeKey && !key.startsWith(storeKey + ':'))
                .forEach(key => localStorage.removeItem(key));
            baseMs = Math.max(baseMs, Number(localStorage.getItem(clockKey)) || 0);
        } catch (_) { /* no storage: the time of the last stored action */ }
        // Only events the server has not seen: the rest it already applied (the answer was lost on a reload),
        // applying them again would undo twice.
        // shortcut: unsent moves of two devices on one game can mix after a reload (the tail of the longer queue is
        // applied to the other device's board); the next send answers 409 and the board is re-read. Upgrade: per-device ids.
        queue = readQueue().filter(event => event.seq > data.last_seq);
        if (queue.length && queue[0].seq !== data.last_seq + 1) queue = [];
        let next = structuredClone(data.state);
        try {
            queue.forEach(event => applyEvent(givens, next, event));
        } catch (_) {
            queue = [];
            next = data.state;
        }
        state = next;
        for (const event of queue) {
            if (event.type === 'pause') status = 'paused';
            if (event.type === 'resume') status = 'active';
            if (event.type === 'abandon') status = 'abandoned';
            baseMs = Math.max(baseMs, event.t_ms);
        }
        nextSeq = (queue.length ? queue[queue.length - 1].seq : data.last_seq) + 1;
        wrong.clear();
        (data.wrong_cells || []).forEach(cell => wrong.set(cell, state.v[cell]));
        setAssisted(data.assisted);
        saveQueue();
        locked = status === 'abandoned';
        root.dataset.ready = '1';
        if (status === 'active' && document.visibilityState === 'hidden') pause();
        else if (status === 'active') startClock();
        render();
        msg(note, true);
        flush();
        if (playing()) checkFull();                             // a full grid waits for its answer after a reload too
    }

    // ---- Actions ------------------------------------------------------------------------------------------
    function act(type, cell = null, digit = null, payload = {}) {
        if (locked || !state) return false;
        const event = { seq: nextSeq, t_ms: elapsed(), type, cell, digit, payload };
        try {
            applyEvent(givens, state, event);
        } catch (_) {
            return false;
        }
        nextSeq += 1;
        queue.push(event);
        if (type === 'pause') status = 'paused';
        if (type === 'resume') status = 'active';
        stepStage = 1;
        hinted = null;
        if (state.v.includes('0')) lastChecked = null;          // the same full grid is offered again after a change
        saveQueue();
        if (!stopped) msg('');
        render();
        clearTimeout(timer);
        timer = setTimeout(flush, 400);
        return true;
    }

    const playing = () => !locked && status === 'active';
    const editable = cell => cell !== null && givens[cell] === '0';

    // A full grid is offered to the server for checking; the answer is «решено» or «есть ошибка», nothing more.
    function checkFull() {
        if (state.v.includes('0') || state.v === lastChecked) return;
        lastChecked = state.v;
        if (!act('complete')) return;
        flush();
        if (!navigator.onLine) msg('Поле проверю, когда появится сеть', true);
    }

    function pressDigit(digit) {
        if (!playing() || !editable(selected)) return;
        if (notesMode) {
            if (state.v[selected] === '0') act(state.n[selected] & (1 << (digit - 1)) ? 'note_remove' : 'note_add', selected, digit);
        } else if (state.v[selected] === String(digit)) {
            act('erase', selected);
        } else {
            act('place', selected, digit, flags.auto_remove_notes ? { auto: true } : {});
            checkFull();
        }
    }

    // «Заполнить остальное»: [cell, digit] for every empty cell when each has exactly one digit left by its row,
    // column and box; otherwise nothing. Counted from the digits on the board only: a wrong digit is not noticed
    // here, and the full grid gets the usual answer of the server.
    function lastDigits() {
        const out = [];
        for (let i = 0; i < 81; i++) {
            if (state.v[i] !== '0') continue;
            let free = 511;
            for (const p of PEERS[i]) if (state.v[p] !== '0') free &= ~(1 << (state.v[p] - 1));
            if (!free || free & (free - 1)) return [];
            out.push([i, Math.log2(free) + 1]);
        }
        return out;
    }

    function autofill() {
        if (!playing() || !flags.auto_complete) return;
        for (const [cell, digit] of lastDigits()) act('place', cell, digit, { autofill: true });
        checkFull();
    }

    function erase() {
        if (playing() && editable(selected) && (state.v[selected] !== '0' || state.n[selected])) act('erase', selected);
    }

    function step(type) {
        if (playing() && state[type === 'undo' ? 'u' : 'r'].length) {
            act(type);
            checkFull();
        }
    }

    function toggleNotes() {
        notesMode = !notesMode;
        render();
    }

    function pause() {
        if (locked || status !== 'active') return;
        stopClock();
        act('pause');
    }

    function resume() {
        if (locked || status !== 'paused') return;
        act('resume');
        startClock();
    }

    function giveUp() {
        closeMenus();
        if (locked || !window.confirm('Сдаться? Партия будет записана как брошенная.')) return;
        stopClock();
        if (!act('abandon')) return;
        status = 'abandoned';
        locked = true;
        msg('Партия брошена', true);
        render();
        flush();
    }

    // ---- Sending ------------------------------------------------------------------------------------------
    function flush(keepalive) {
        if (!inflight && queue.length && !stopped && givens) {
            inflight = send(keepalive === true).finally(() => {
                inflight = null;
                setSynced();
            });
            setSynced();
        }
        return inflight || Promise.resolve();
    }

    async function send(keepalive) {
        const batch = queue.slice(0, 400);
        let res, data;
        try {
            res = await fetch(api + 'events/', {
                method: 'POST', headers: window.jsonHeaders(), body: JSON.stringify({ events: batch }), keepalive,
            });
        } catch (_) {
            sendFailed = true;
            return;                                             // no network: the queue stays, a timer tries again
        }
        sendFailed = res.status >= 500;
        if (sendFailed) return;
        try {
            data = await res.json();
        } catch (_) {
            return expired();                                   // a login page or a CSRF page instead of JSON
        }
        if (res.status === 409 && data.code === 'game_finished') {     // finished elsewhere: its page is the replay now
            forget();
            return window.location.reload();
        }
        if (!res.ok) return resync();
        queue = queue.filter(event => event.seq > data.last_seq);
        saveQueue();
        setAssisted(data.assisted);
        for (const event of batch) {
            const result = data.results[event.seq];
            if (!result) continue;
            if (result.completed) return finish();
            if (result.wrong && state.v[event.cell] === String(event.digit)) wrong.set(event.cell, String(event.digit));
            if (result.check_failed && !state.v.includes('0')) msg('Есть ошибка', true);
        }
        if (data.game_status === 'abandoned') return leave();
        render();
        if (queue.length) setTimeout(flush, 0);
    }

    function finish() {
        stopClock();
        status = 'completed';
        locked = true;
        forget();
        $('sdk-done-time').textContent = 'Время: ' + clock(baseMs);
        $('sdk-done').classList.remove('hidden');
        render();
    }

    // ---- Hints: one per request, never from the offline queue ----------------------------------------------
    async function hint(kind) {
        closeMenus();
        if (!playing()) return;
        if (!navigator.onLine) return msg('Нет сети — подсказка недоступна', true);
        const reveal = kind === 'reveal_cell';
        if (reveal && !(editable(selected) && state.v[selected] === '0')) return msg('Выберите пустую клетку', true);
        locked = true;
        clearTimeout(timer);
        for (let tries = 0; tries < 20 && queue.length && !stopped; tries++) {
            const first = queue[0].seq;
            await flush();
            if (queue.length && queue[0].seq === first) break;
        }
        if (queue.length || stopped) {
            locked = false;
            return msg('Нет сети — подсказка недоступна', true);
        }
        const stage = stepStage;
        const event = { seq: nextSeq, t_ms: elapsed(), type: 'hint', cell: reveal ? selected : null, digit: null,
                        payload: kind === 'next_step' ? { kind, stage } : { kind } };
        let res, data;
        try {
            res = await fetch(api + 'events/', { method: 'POST', headers: window.jsonHeaders(), body: JSON.stringify({ events: [event] }) });
            data = await res.json();
        } catch (_) {
            return load('');                                    // the hint may have been stored: re-read before unlocking
        }
        if (!res.ok) return resync();
        const result = data.results[event.seq] || {};
        applyEvent(givens, state, { ...event, payload: { kind, ...result } });
        nextSeq = data.last_seq + 1;
        setAssisted(data.assisted);
        hinted = null;
        let text = '';
        if (kind === 'check_board') {
            result.wrong_cells.forEach(cell => wrong.set(cell, state.v[cell]));
            text = result.wrong_cells.length ? 'Неверных цифр: ' + result.wrong_cells.length : 'Ошибок нет';
        } else if (kind === 'next_step') {
            stepStage = 1;
            if (result.text) {
                text = result.text;
            } else if (stage === 1) {
                text = `${result.technique_name} — ${result.area}`;
                stepStage = 2;
            } else {
                text = `${result.technique_name}: ${result.cell_name} = ${result.digit}`;
                hinted = selected = result.cell;
            }
        }
        locked = false;
        msg(text, kind === 'next_step' && Boolean(result.text));
        render();
        checkFull();
        if (document.visibilityState === 'hidden') pause();     // the tab was left while the hint was on its way
    }

    // ---- Rendering ----------------------------------------------------------------------------------------
    function setAssisted(on) {
        $('sdk-assisted').classList.toggle('hidden', !on);
    }

    function el(tag, className, text) {
        const node = document.createElement(tag);
        node.className = className;
        if (text) node.textContent = text;
        return node;
    }

    function render() {
        if (!state) return;
        const picked = selected !== null && state.v[selected] !== '0' ? state.v[selected] : null;
        const peers = selected !== null ? new Set(PEERS[selected]) : new Set();
        const left = new Array(10).fill(9);
        cells.forEach((cell, i) => {
            const ch = state.v[i];
            if (ch !== '0') left[ch] -= 1;
            if (wrong.has(i) && wrong.get(i) !== ch) wrong.delete(i);
            let name = 'sdk-cell';
            if (givens[i] !== '0') name += ' sdk-given';
            else if (ch !== '0') name += ' sdk-user';
            if (i === selected) name += ' sdk-selected';
            else if (picked && ch === picked) name += ' sdk-same';
            else if (peers.has(i)) name += ' sdk-peer';
            if (wrong.has(i)) name += ' sdk-wrong';
            if (i === hinted) name += ' sdk-hinted';
            cell.className = name;
            cell.setAttribute('aria-selected', String(i === selected));
            cell.setAttribute('aria-label', `Строка ${Math.floor(i / 9) + 1}, столбец ${i % 9 + 1}: ${ch !== '0' ? ch : 'пусто'}`);
            if (ch !== '0') {
                cell.replaceChildren(el('span', 'sdk-value', ch));
            } else if (state.n[i]) {
                const notes = el('span', 'sdk-notes');
                for (let d = 1; d <= 9; d++) {
                    const note = el('span', 'sdk-note', state.n[i] & (1 << (d - 1)) ? String(d) : '');
                    note.dataset.n = d;
                    notes.append(note);
                }
                cell.replaceChildren(notes);
            } else {
                cell.replaceChildren();
            }
        });
        pad.querySelectorAll('.sdk-digit').forEach(button => {
            const rest = Math.max(0, left[button.dataset.digit]);
            button.querySelector('.sdk-left').textContent = rest;
            button.classList.toggle('is-done', rest === 0);
        });
        const paused = status === 'paused';
        root.dataset.status = status;
        board.classList.toggle('is-paused', paused);
        $('sdk-paused').classList.toggle('hidden', !paused);
        $('sdk-undo').disabled = !state.u.length;
        $('sdk-redo').disabled = !state.r.length;
        $('sdk-notes').setAttribute('aria-pressed', String(notesMode));
        $('sdk-notes-state').textContent = notesMode ? 'ВКЛ' : 'ВЫКЛ';
        pad.classList.toggle('is-notes', notesMode);
        if (fillButton) fillButton.classList.toggle('hidden', !(playing() && flags.auto_complete && lastDigits().length));
        $('sdk-timer').textContent = clock(elapsed());
    }

    function select(cell) {
        if (!playing()) return;
        selected = cell;
        render();
    }

    // ---- Menus --------------------------------------------------------------------------------------------
    function closeMenus() {
        menus.forEach(([button, menu]) => {
            $(menu).classList.add('hidden');
            $(button).setAttribute('aria-expanded', 'false');
        });
    }

    menus.forEach(([button, menu]) => $(button).addEventListener('click', event => {
        event.stopPropagation();
        const open = $(menu).classList.contains('hidden');
        closeMenus();
        if (!open) return;
        const offline = menu === 'sdk-hints-menu' && !navigator.onLine;
        $(menu).querySelectorAll('[data-hint]').forEach(item => { item.disabled = offline; });
        if (menu === 'sdk-hints-menu') $('sdk-hints-offline').classList.toggle('hidden', !offline);
        $(menu).classList.remove('hidden');
        $(button).setAttribute('aria-expanded', 'true');
    }));
    document.addEventListener('click', closeMenus);

    // ---- Wiring -------------------------------------------------------------------------------------------
    board.addEventListener('click', event => {
        const cell = event.target.closest('.sdk-cell');
        if (cell) select(Number(cell.dataset.cell));
    });
    pad.addEventListener('click', event => {
        const button = event.target.closest('.sdk-digit');
        if (button) pressDigit(Number(button.dataset.digit));
    });
    $('sdk-undo').addEventListener('click', () => step('undo'));
    $('sdk-redo').addEventListener('click', () => step('redo'));
    $('sdk-erase').addEventListener('click', erase);
    $('sdk-notes').addEventListener('click', toggleNotes);
    $('sdk-pause').addEventListener('click', pause);
    $('sdk-resume').addEventListener('click', resume);
    $('sdk-give-up').addEventListener('click', giveUp);
    if (fillButton) fillButton.addEventListener('click', autofill);
    document.querySelectorAll('#sdk-hints-menu [data-hint]').forEach(item => item.addEventListener('click', () => hint(item.dataset.hint)));

    document.addEventListener('keydown', event => {
        if (event.target.closest('input, textarea, select, [contenteditable]') || event.altKey || event.metaKey) return;
        const moves = { ArrowUp: -9, ArrowDown: 9, ArrowLeft: -1, ArrowRight: 1 };
        if (event.ctrlKey) {
            if (event.code === 'KeyZ') step(event.shiftKey ? 'redo' : 'undo');
            else if (event.code === 'KeyY') step('redo');
            else return;
        } else if (event.key in moves) {
            if (!playing()) return;
            const from = selected === null ? 40 : selected, delta = moves[event.key];
            const edge = delta === -1 ? from % 9 === 0 : delta === 1 ? from % 9 === 8 : from + delta < 0 || from + delta > 80;
            select(edge ? from : from + delta);
        } else if (event.key >= '1' && event.key <= '9') {
            pressDigit(Number(event.key));
        } else if (event.key === 'Backspace' || event.key === 'Delete') {
            erase();
        } else if (event.code === 'KeyN') {
            toggleNotes();
        } else if (event.key === 'Escape') {
            closeMenus();
            return;
        } else {
            return;
        }
        event.preventDefault();
    });

    // A reload or a link is not a break: without this every reload would leave the game paused.
    window.addEventListener('beforeunload', () => { leaving = true; });
    window.addEventListener('pageshow', () => { leaving = false; });
    document.addEventListener('visibilitychange', () => {
        if (document.visibilityState === 'hidden') {            // tab left or the screen went dark: pause and save
            if (!leaving) pause();
            saveClock();
            flush(true);
        }
    });
    window.addEventListener('offline', () => {
        setSynced();
        msg('Нет сети — ходы сохранятся и отправятся позже', true);
    });
    window.addEventListener('pagehide', () => {
        saveClock();
        flush(true);
    });
    window.addEventListener('online', () => {
        setSynced();
        flush();
    });
    setInterval(() => {
        if (state) $('sdk-timer').textContent = clock(elapsed());
    }, 500);
    setInterval(flush, 5000);

    let note = '';
    try {
        note = sessionStorage.getItem(noticeKey) ? 'Партия обновлена с сервера' : '';
        sessionStorage.removeItem(noticeKey);
    } catch (_) { /* no notice then */ }
    load(note);
})();
