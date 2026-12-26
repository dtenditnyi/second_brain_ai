"""The whole path in a real browser against a LOCAL server on a copy of the database (final re-check, П7).

Skipped unless SUDOKU_LOCAL_URL, SUDOKU_LOCAL_USER and SUDOKU_LOCAL_PASSWORD are set: start
`manage.py runserver --settings=ai_manager.settings_local` on the copy first (commands: docs/reports/sudoku-summary.md).
The test never opens a database; it knows a solution only the way a player could — by solving the givens it sees.
"""
import os
import re
from types import SimpleNamespace

import pytest
from playwright.sync_api import expect

from sudoku.engine.brute import count_solutions, solve
from sudoku.engine.grid import PEERS
from sudoku.engine.solver import LEVEL_NAMES
from tests.e2e.conftest import login
from tests.sudoku.test_sudoku_e2e import MENU, PHONE, board, cell_at, cells_with, cls, hint, notes, ready, size, synced, tap

URL = os.environ.get("SUDOKU_LOCAL_URL", "").rstrip("/")
USER, PASSWORD = os.environ.get("SUDOKU_LOCAL_USER"), os.environ.get("SUDOKU_LOCAL_PASSWORD")
pytestmark = [pytest.mark.e2e, pytest.mark.skipif(not (URL and USER and PASSWORD), reason="needs a local server: SUDOKU_LOCAL_URL/USER/PASSWORD")]


def new_game(p, level):
    p.goto(f"{URL}/sudoku/")
    p.locator("#sdk-levels button", has_text=LEVEL_NAMES[level]).click()
    p.wait_for_url(re.compile(r"/sudoku/game/\d+/$"))
    ready(p)
    expect(p.locator("#sdk-level")).to_have_text(LEVEL_NAMES[level])
    givens = board(p)
    assert count_solutions(givens) == 1                       # a proper puzzle from the pool
    return givens, [int(ch) for ch in solve(givens)]


def switch(p, names, on):
    p.goto(f"{URL}/settings/")
    for name in names:
        with p.expect_response(lambda r: r.url.endswith("/sudoku/api/settings/") and r.ok):
            p.locator(f'#sudoku-settings input[name="{name}"]').set_checked(on)
    expect(p.locator("#sudoku-settings-msg")).to_have_text("Сохранено.")


def ask_server_for_a_digit(p, cell):
    """What a tampered page could try: a «reveal cell» request straight to the API → (status, body)."""
    return p.evaluate("""async cell => {
        const api = document.getElementById('sdk-root').dataset.api;
        const seq = (await (await fetch(api, { headers: { Accept: 'application/json' } })).json()).last_seq + 1;
        const res = await fetch(api + 'events/', { method: 'POST', headers: window.jsonHeaders(), body: JSON.stringify(
            { events: [{ seq, t_ms: 3600000, type: 'hint', cell, digit: null, payload: { kind: 'reveal_cell' } }] }) });
        return [res.status, await res.text()];
    }""", cell)


def test_whole_path_on_local_copy(page):
    p = page
    size(p, PHONE)
    p.on("dialog", lambda dialog: dialog.accept())            # a new game over an unfinished one asks first
    login(p, SimpleNamespace(url=URL), USER, PASSWORD)

    # a game of every level starts at once from the pool, with no hints button (hints are off by default)
    for level in ("master", "expert", "hard", "medium", "easy"):
        givens, solution = new_game(p, level)
        expect(p.locator("#sdk-hints-btn")).to_have_count(0)
    status, body = ask_server_for_a_digit(p, givens.index("0"))
    assert status == 403 and "hint_disabled" in body and '"digit"' not in body

    # the easy game to the end → its replay and analysis → the statistics
    for cell in (i for i in range(81) if givens[i] == "0"):
        tap(p, cell, solution[cell])
    expect(p.locator("#sdk-done")).to_be_visible()
    expect(p.locator("#sdk-root")).to_have_attribute("data-status", "completed")
    expect(p.locator("#sdk-assisted")).to_be_hidden()
    synced(p)
    p.click("#sdk-done-link")
    p.wait_for_url(re.compile(r"/sudoku/game/\d+/replay/$"))
    p.wait_for_selector('#sdk-replay[data-ready="1"]')
    slider = p.locator("#sdk-replay-slider")
    assert board(p) == "".join(map(str, solution)) and int(slider.get_attribute("max")) >= givens.count("0")
    slider.fill("0")
    assert board(p) == givens
    p.click("#sdk-replay-next")
    assert board(p).count("0") == givens.count("0") - 1
    expect(p.locator("#sdk-export")).to_be_visible()
    p.goto(f"{URL}/sudoku/stats/")
    easy = p.locator("#sdk-stats-levels tbody tr", has_text="Лёгкий")
    expect(easy.locator("svg.sdk-spark circle")).to_have_count(1)       # one clean finished game

    # settings: everything on → every hint works
    switch(p, ["hints_enabled", "highlight_errors", "check_board", "reveal_cell", "next_step", "auto_notes", "auto_remove_notes"], True)
    givens, solution = new_game(p, "easy")
    game_url = p.url
    empty = [i for i in range(81) if givens[i] == "0"]
    a, b, c = empty[:3]
    p.click("#sdk-hints-btn")
    assert p.locator("#sdk-hints-menu [data-hint]").evaluate_all("els => els.map(el => el.dataset.hint)") == list(MENU)
    p.keyboard.press("Escape")

    tap(p, a, solution[a] % 9 + 1)                            # а: a wrong digit is highlighted at once
    expect(p.locator(cell_at(a))).to_have_class(cls("sdk-wrong"))
    tap(p, a, solution[a])
    expect(p.locator(cell_at(a))).not_to_have_class(cls("sdk-wrong"))

    tap(p, b)                                                 # в: «Открыть клетку»
    hint(p, "reveal_cell")
    assert board(p)[b] == str(solution[b])
    expect(p.locator("#sdk-assisted")).to_be_visible()

    tap(p, c, solution[c] % 9 + 1)                            # б: «Проверить поле» marks the wrong cell, and only it
    hint(p, "check_board")
    assert cells_with(p, "sdk-wrong") == {c}
    tap(p, c, solution[c])

    synced(p)                                                 # г: first the technique and the area, then the cell
    with p.expect_response(lambda r: r.url.endswith("/events/")) as answer:
        hint(p, "next_step")
    first = next(iter(answer.value.json()["results"].values()))
    assert first["stage"] == 1 and "cell" not in first and "digit" not in first
    expect(p.locator("#sdk-msg")).to_contain_text(first["technique_name"])
    expect(p.locator("#sdk-msg")).to_contain_text(first["area"])
    assert cells_with(p, "sdk-hinted") == set()
    with p.expect_response(lambda r: r.url.endswith("/events/")) as answer:
        hint(p, "next_step")
    assert cells_with(p, "sdk-hinted") == {next(iter(answer.value.json()["results"].values()))["cell"]}

    hint(p, "auto_notes")                                     # д: candidates in every empty cell
    p.wait_for_function("() => document.querySelectorAll('#sdk-board .sdk-note:not(:empty)').length > 0")
    masks, seen = notes(p), board(p)
    assert all(masks[i] for i in range(81) if seen[i] == "0")

    cell, digit, losers = next(                               # е: a placed digit leaves the notes of its row, column and box
        (i, solution[i], [j for j in PEERS[i] if masks[j] >> (solution[i] - 1) & 1])
        for i in range(81) if seen[i] == "0" and any(masks[j] >> (solution[i] - 1) & 1 for j in PEERS[i]))
    tap(p, cell, digit)
    synced(p)
    assert not any(notes(p)[j] >> (digit - 1) & 1 for j in losers)

    # settings: the master switch off → no hints again, in the page and on the server
    switch(p, ["hints_enabled"], False)
    p.goto(game_url)
    ready(p)
    expect(p.locator("#sdk-hints-btn")).to_have_count(0)
    left = board(p).index("0")
    tap(p, left, solution[left] % 9 + 1)
    synced(p)
    assert cells_with(p, "sdk-wrong") == set()                # a wrong digit is no longer shown as wrong
    status, body = ask_server_for_a_digit(p, board(p).index("0"))
    assert status == 403 and "hint_disabled" in body and '"digit"' not in body
