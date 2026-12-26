"""Sudoku in a real browser (MS Edge): the game page against docs/specs/sudoku-plan.md, stage 2.

The page is driven only through what a player has: cells, digit buttons, the action row, the menus, the
keyboard. What was recorded is read back through the ORM (the live server shares the test database).
Screenshots: SCREENSHOT_DIR=../docs/reports/sudoku ../venv/Scripts/python.exe -m pytest tests/sudoku/test_sudoku_e2e.py -k screenshots
"""
import json
import math
import os
import random
import re
import time
import urllib.request
from collections import Counter

import pytest
from django.db import connection
from playwright.sync_api import expect

from core.models import get_user_settings
from sudoku import services
from sudoku.engine.grid import PEERS
from sudoku.game import replay
from sudoku.models import SudokuGame, SudokuSettings
from tests.sudoku.conftest import (EMPTY, REF_GIVENS, REF_SOLUTION, enable, ev, finished_game, make_puzzle,
                                   solving_events, stored, wrong_digit)
from tests.serial_middleware import _LOCK
from tests.sudoku.test_sudoku_reducer import AUTO, CASES, events_of

pytestmark = pytest.mark.e2e

PHONE, LOW_PHONE, DESKTOP = (390, 844), (360, 640), (1440, 900)
MENU = ("check_board", "reveal_cell", "next_step", "auto_notes")
SOL = [int(ch) for ch in REF_SOLUTION]
A, B, C, D = EMPTY[:4]                                        # с1к2 … с1к5: empty cells of the first row
GIVEN = 0                                                     # с1к1 = 9
EVENTS_URL = "**/events/"
OUT = os.environ.get("SCREENSHOT_DIR")


@pytest.fixture
def game(e2e_user):
    """An expert game of the browser user on the reference grid (replaces the API fixture of conftest)."""
    with _LOCK:                                               # the page that has just logged in is still loading
        make_puzzle()
        return services.start_game(e2e_user, "expert")


def _queued(execute, sql, params, many, context):
    with _LOCK:
        return execute(sql, params, many, context)


@pytest.fixture(autouse=True)
def one_connection(page, live_server, transactional_db):
    """The live server and the test share ONE SQLite connection, and two threads inside it at once deadlock.

    Requests already go one at a time (tests/serial_middleware.py); here the test's own queries join that queue.
    The game page also sends its queue on a timer and on closing: it falls silent before the database is flushed.
    """
    with connection.execute_wrapper(_queued):
        yield
        page.context.set_offline(True)
        for tab in page.context.pages:
            tab.close()
        urllib.request.urlopen(f"{live_server.url}/healthz/", timeout=30).read()   # the last request is over


# ---- helpers ---------------------------------------------------------------------------------------------

def size(page, viewport):
    page.set_viewport_size({"width": viewport[0], "height": viewport[1]})


def ready(page):
    page.wait_for_selector('#sdk-root[data-ready="1"]', timeout=10_000)


def open_game(page, live_server, game):
    page.goto(f"{live_server.url}/sudoku/game/{game.pk}/")
    ready(page)


def synced(page):
    """The queue is empty and nothing is in flight: the database has everything the page did."""
    page.wait_for_selector('#sdk-root[data-synced="1"]', timeout=20_000)


def cell_at(i):
    return f'.sdk-cell[data-cell="{i}"]'


def tap(page, cell, digit=None):
    page.click(cell_at(cell))
    if digit:
        page.click(f'.sdk-digit[data-digit="{digit}"]')


def fill(page, cells):
    for i in cells:
        tap(page, i, SOL[i])


def board(page):
    """The 81 characters the player sees."""
    return page.evaluate("""() => [...document.querySelectorAll('#sdk-board .sdk-cell')].map(c => {
        const value = c.querySelector('.sdk-value');
        return (value && value.textContent.trim()) || '0';
    }).join('')""")


def notes(page):
    """81 note masks as drawn (bit d-1 = digit d), comparable with `state["n"]`."""
    return page.evaluate("""() => [...document.querySelectorAll('#sdk-board .sdk-cell')].map(c =>
        [...c.querySelectorAll('.sdk-note')].reduce((m, s) => s.textContent.trim() ? m | 1 << (s.dataset.n - 1) : m, 0))""")


def shows(page, cell, digit=0, mask=0):
    """Wait until the cell shows this digit (0 = empty) and exactly these notes."""
    page.wait_for_function("""([cell, digit, mask]) => {
        const c = document.querySelector(`.sdk-cell[data-cell="${cell}"]`), value = c && c.querySelector('.sdk-value');
        const have = c ? [...c.querySelectorAll('.sdk-note')].reduce((m, s) => s.textContent.trim() ? m | 1 << (s.dataset.n - 1) : m, 0) : -1;
        return ((value && value.textContent.trim()) || '0') === String(digit) && have === mask;
    }""", arg=[cell, digit, mask], timeout=10_000)


def cells_with(page, name):
    return set(page.evaluate("name => [...document.querySelectorAll('#sdk-board .sdk-cell.' + name)].map(c => +c.dataset.cell)", name))


def cls(name):
    return re.compile(rf"(^|\s){name}(\s|$)")


def queue(page, game):
    """The unsent events in localStorage; None when the key does not exist."""
    return page.evaluate("id => JSON.parse(localStorage.getItem(`sb-sudoku:${document.body.dataset.uid}:${id}`))", game.pk)


def db_events(game):
    return [(e.type, e.cell, e.digit) for e in stored(game)]


def db_types(game):
    return [e.type for e in stored(game)]


def fresh(game):
    game.refresh_from_db()
    return game


def box(page, selector):
    """(left, top, right, bottom) of the first match."""
    b = page.locator(selector).first.bounding_box()
    return b["x"], b["y"], b["x"] + b["width"], b["y"] + b["height"]


def colour(page, selector):
    return page.locator(selector).first.evaluate("el => getComputedStyle(el).color")


def hint(page, kind):
    """A hint the way a player asks for it: the «Подсказки» button, then the menu item."""
    item = page.locator(f'#sdk-hints-menu [data-hint="{kind}"]')
    if not item.is_visible():
        page.click("#sdk-hints-btn")
    item.click()
    synced(page)


def lose_response(route):
    """The request reaches the server, its answer never comes back."""
    route.fetch()
    route.abort()


def set_theme(user, theme):
    row = get_user_settings(user)
    row.theme = theme                                         # "light"; anything else is dark
    row.save()


VISIBILITY_JS = """state => {
    Object.defineProperty(document, 'visibilityState', {configurable: true, get: () => state});
    Object.defineProperty(document, 'hidden', {configurable: true, get: () => state === 'hidden'});
    document.dispatchEvent(new Event('visibilitychange'));
}"""

# How many digits and notes a player can actually see on the board.
SEEN_JS = """() => [...document.querySelectorAll('#sdk-board .sdk-value, #sdk-board .sdk-note')].filter(el =>
    el.textContent.trim() && el.checkVisibility({opacityProperty: true, visibilityProperty: true,
                                                 checkOpacity: true, checkVisibilityCSS: true})).length"""

# Real colours of a cell: every ancestor's background (root first, they are semi-transparent color-mix layers)
# is painted onto one canvas pixel, then the text colour on top of it.
# shortcut: background images, pseudo-elements and opacity are not composited — add them if the board starts using them.
LOOK_JS = """async ([cell, inner]) => {
    const boardEl = document.getElementById('sdk-board');
    const moving = document.getAnimations().filter(a => a.effect && boardEl.contains(a.effect.target));
    await Promise.race([Promise.all(moving.map(a => a.finished.catch(() => null))), new Promise(done => setTimeout(done, 1000))]);
    const cellEl = document.querySelector(`.sdk-cell[data-cell="${cell}"]`);
    const el = inner ? cellEl.querySelector(inner) : cellEl;
    const ctx = Object.assign(document.createElement('canvas'), {width: 1, height: 1}).getContext('2d', {willReadFrequently: true});
    const paint = value => {
        ctx.fillStyle = '#010203';
        ctx.fillStyle = value;
        if (ctx.fillStyle === '#010203' && !/^rgb\\(1, 2, 3\\)$/.test(value)) throw new Error('canvas cannot read the colour ' + value);
        ctx.fillRect(0, 0, 1, 1);
        return [...ctx.getImageData(0, 0, 1, 1).data].slice(0, 3);
    };
    paint('#ffffff');
    const chain = [];
    for (let node = el; node; node = node.parentElement) chain.unshift(node);
    let bg;
    for (const node of chain) bg = paint(getComputedStyle(node).backgroundColor);
    return {bg, fg: paint(getComputedStyle(el).color), classes: [...cellEl.classList]};
}"""


def look(page, cell, inner=None):
    return page.evaluate(LOOK_JS, [cell, inner])


def luminance(rgb):
    r, g, b = [c / 255 / 12.92 if c / 255 <= 0.04045 else ((c / 255 + 0.055) / 1.055) ** 2.4 for c in rgb]
    return 0.2126 * r + 0.7152 * g + 0.0722 * b


def contrast(a, b):
    """WCAG 2 contrast ratio of two opaque sRGB colours."""
    hi, lo = sorted((luminance(a), luminance(b)), reverse=True)
    return (hi + 0.05) / (lo + 0.05)


# ---- G1, G6а: a whole game ---------------------------------------------------------------------------------

@pytest.mark.parametrize("viewport", [PHONE, DESKTOP], ids=["phone", "desktop"])
def test_full_game(logged_page, live_server, e2e_user, browser_errors, viewport):
    p = logged_page
    size(p, viewport)
    make_puzzle()
    p.goto(f"{live_server.url}/sudoku/")
    expect(p.locator("#sdk-levels button[data-level]")).to_have_count(5)
    p.locator("#sdk-levels button", has_text="Эксперт").click()
    p.wait_for_url(re.compile(r"/sudoku/game/\d+/$"))
    ready(p)
    game = SudokuGame.objects.get(user=e2e_user)
    assert board(p) == REF_GIVENS
    fill(p, EMPTY)
    expect(p.locator("#sdk-done")).to_be_visible()
    expect(p.locator("#sdk-root")).to_have_attribute("data-status", "completed")
    synced(p)
    assert board(p) == REF_SOLUTION
    assert fresh(game).status == "completed" and game.finished_at and not game.assisted
    kinds = Counter(db_types(game))
    assert len(stored(game)) >= 59 and kinds["place"] == 58 and kinds["complete"] == 1
    assert db_types(game)[-1] == "complete"
    assert game.state["v"] == REF_SOLUTION
    assert queue(p, game) is None                             # the localStorage key is removed with the game
    assert browser_errors == []


# ---- G2: notes ---------------------------------------------------------------------------------------------

@pytest.mark.parametrize("viewport", [PHONE, DESKTOP], ids=["phone", "desktop"])
def test_notes_mode(logged_page, live_server, game, viewport):
    p = logged_page
    size(p, viewport)
    open_game(p, live_server, game)
    button, label, pad = p.locator("#sdk-notes"), p.locator("#sdk-notes-state"), p.locator("#sdk-pad")
    expect(button).to_have_attribute("aria-pressed", "false")
    expect(label).to_have_text("ВЫКЛ")
    expect(pad).not_to_have_class(cls("is-notes"))
    button.click()
    expect(button).to_have_attribute("aria-pressed", "true")
    expect(label).to_have_text("ВКЛ")
    expect(pad).to_have_class(cls("is-notes"))

    tap(p, A, 1)
    p.click('.sdk-digit[data-digit="5"]')
    p.click('.sdk-digit[data-digit="9"]')
    shows(p, A, 0, 1 | 16 | 256)
    left, top, right, bottom = box(p, cell_at(A))
    for d in (1, 5, 9):                                       # digit d always sits in its own ninth of the cell
        note = f'{cell_at(A)} .sdk-note[data-n="{d}"]'
        expect(p.locator(note)).to_have_text(str(d))
        x0, y0, x1, y1 = box(p, note)
        col, row = ((x0 + x1) / 2 - left) * 3 // (right - left), ((y0 + y1) / 2 - top) * 3 // (bottom - top)
        assert (row, col) == ((d - 1) // 3, (d - 1) % 3), f"note {d} is drawn in row {row}, column {col}"

    muted = p.evaluate("""() => {
        const probe = document.body.appendChild(Object.assign(document.createElement('span'), {className: 'text-muted'}));
        const value = getComputedStyle(probe).color;
        probe.remove();
        return value;
    }""")
    assert colour(p, f'{cell_at(A)} .sdk-note[data-n="5"]') == muted          # grey…
    synced(p)
    assert db_events(game) == [("note_add", A, 1), ("note_add", A, 5), ("note_add", A, 9)]
    assert fresh(game).state["n"][A] == 1 | 16 | 256

    button.click()
    expect(button).to_have_attribute("aria-pressed", "false")
    expect(label).to_have_text("ВЫКЛ")
    expect(pad).not_to_have_class(cls("is-notes"))
    tap(p, B, SOL[B])
    assert colour(p, f"{cell_at(B)} .sdk-value") != muted                     # …and not the colour of my digits
    tap(p, A, SOL[A])                                         # a digit removes the notes of its cell
    shows(p, A, SOL[A], 0)
    synced(p)
    assert db_events(game)[3:] == [("place", B, SOL[B]), ("place", A, SOL[A])]
    assert (fresh(game).state["v"][A], game.state["n"][A]) == (str(SOL[A]), 0)


# ---- С4-5: undo, redo, the action row ----------------------------------------------------------------------

@pytest.mark.parametrize("viewport", [PHONE, DESKTOP], ids=["phone", "desktop"])
def test_undo_redo(logged_page, live_server, game, viewport):
    p = logged_page
    size(p, viewport)
    open_game(p, live_server, game)
    tap(p, A, 5)
    tap(p, A, 7)                                              # replacing a digit is one step
    shows(p, A, 7)
    p.click("#sdk-notes")
    tap(p, B, 3)
    shows(p, B, 0, 4)
    for after in ((A, 7, B, 0), (A, 5, B, 0), (A, 0, B, 0)):  # the note, then 7 → 5, then 5 → empty
        p.click("#sdk-undo")
        shows(p, after[0], after[1])
        shows(p, after[2], 0, after[3])
    for after in ((A, 5, B, 0), (A, 7, B, 0), (A, 7, B, 4)):
        p.click("#sdk-redo")
        shows(p, after[0], after[1])
        shows(p, after[2], 0, after[3])
    p.click("#sdk-undo")                                      # a new action after an undo: nothing left to redo
    p.click("#sdk-notes")
    tap(p, C, 2)
    shows(p, C, 2)
    synced(p)
    expected = [("place", A, 5), ("place", A, 7), ("note_add", B, 3)] + [("undo", None, None)] * 3 + \
               [("redo", None, None)] * 3 + [("undo", None, None), ("place", C, 2)]
    assert db_events(game) == expected                        # nothing is deleted: undo is an event of its own
    state = fresh(game).state
    assert (state["v"], state["n"]) == (board(p), notes(p))
    assert (len(state["u"]), len(state["r"])) == (3, 0)
    assert (board(p)[A], board(p)[C], notes(p)[B]) == ("7", "2", 0)


def test_action_row_has_only_safe_buttons(logged_page, live_server, e2e_user, game):
    p = logged_page
    size(p, PHONE)
    enable(e2e_user, *MENU)
    open_game(p, live_server, game)
    row = p.locator("#sdk-actions")
    controls = row.locator("button, a, input, select, [role=button], [role=menuitem], [tabindex]")
    assert controls.evaluate_all("els => els.map(el => el.id)") == ["sdk-undo", "sdk-redo", "sdk-erase", "sdk-notes"]
    text = row.inner_text()
    for word in ("Подсказ", "Сдаться", "Новая игра", "Открыть", "Проверить", "Следующий", "Автозаметки"):
        assert word not in text
    dangerous = "#sdk-hints-btn, #sdk-hints-menu [data-hint], #sdk-menu-btn, #sdk-new-game, #sdk-give-up"
    assert p.locator(dangerous).count() == 8
    assert row.locator(dangerous).count() == 0

    def under_the_row():
        return p.evaluate("""selector => {
            const row = document.getElementById('sdk-actions').getBoundingClientRect();
            return [...document.querySelectorAll(selector)].filter(el => {
                const r = el.getBoundingClientRect();
                return r.width > 0 && r.height > 0 && r.left < row.right && r.right > row.left && r.top < row.bottom && r.bottom > row.top;
            }).map(el => el.id || el.dataset.hint);
        }""", dangerous)

    assert under_the_row() == []
    p.click("#sdk-hints-btn")                                 # the open menus do not reach the row either
    expect(p.locator("#sdk-hints-menu")).to_be_visible()
    assert under_the_row() == []
    p.click("#sdk-menu-btn")
    expect(p.locator("#sdk-menu")).to_be_visible()
    assert under_the_row() == []


# ---- С4-2: the keyboard ------------------------------------------------------------------------------------

def test_keyboard_controls(logged_page, live_server, game):
    p = logged_page
    size(p, DESKTOP)
    open_game(p, live_server, game)
    tap(p, A)
    for key, cell in (("ArrowRight", A + 1), ("ArrowDown", A + 10), ("ArrowLeft", A + 9), ("ArrowUp", A)):
        p.keyboard.press(key)
        expect(p.locator(cell_at(cell))).to_have_class(cls("sdk-selected"))
        assert cells_with(p, "sdk-selected") == {cell}
    p.keyboard.press("5")
    shows(p, A, 5)
    p.keyboard.press("ArrowRight")
    p.keyboard.press("n")
    expect(p.locator("#sdk-notes")).to_have_attribute("aria-pressed", "true")
    p.keyboard.press("3")
    shows(p, B, 0, 4)
    p.keyboard.press("n")
    expect(p.locator("#sdk-notes")).to_have_attribute("aria-pressed", "false")
    p.keyboard.press("Backspace")                             # no digit in the cell: its notes go
    shows(p, B, 0, 0)
    p.keyboard.press("ArrowLeft")
    p.keyboard.press("Delete")
    shows(p, A, 0)
    p.keyboard.press("Control+z")
    shows(p, A, 5)
    p.keyboard.press("Control+y")
    shows(p, A, 0)
    synced(p)
    assert db_events(game) == [("place", A, 5), ("note_add", B, 3), ("erase", B, None), ("erase", A, None),
                               ("undo", None, None), ("redo", None, None)]
    assert (fresh(game).state["v"], game.state["n"]) == (board(p), notes(p))


# ---- С4-3: highlights and the remaining counters ------------------------------------------------------------

def test_highlights_and_remaining_counts(logged_page, live_server, game):
    p = logged_page
    size(p, PHONE)
    open_game(p, live_server, game)
    nines = {i for i, ch in enumerate(REF_GIVENS) if ch == "9"}
    plain = next(i for i in range(81) if i != GIVEN and i not in PEERS[GIVEN] and i not in nines)

    tap(p, GIVEN)                                             # a given cell can be selected: row, column, box, same digit
    expect(p.locator(cell_at(GIVEN))).to_have_class(cls("sdk-selected"))
    assert cells_with(p, "sdk-selected") == {GIVEN}
    assert cells_with(p, "sdk-peer") - {GIVEN} == set(PEERS[GIVEN])
    assert cells_with(p, "sdk-same") - {GIVEN} == nines - {GIVEN}
    usual = look(p, plain)["bg"]
    for cell in (GIVEN, PEERS[GIVEN][0], max(nines)):         # selected, peer, same digit: each is visibly tinted
        assert look(p, cell)["bg"] != usual, f"cell {cell} looks like a plain one"

    tap(p, A)                                                 # an empty cell has no «same digit»
    assert cells_with(p, "sdk-selected") == {A}
    assert cells_with(p, "sdk-peer") - {A} == set(PEERS[A])
    assert cells_with(p, "sdk-same") - {A} == set()

    def left():
        return p.evaluate("() => [...document.querySelectorAll('#sdk-pad .sdk-left')].map(el => [+el.dataset.left, el.textContent.trim()])")

    counts = {d: 9 - REF_GIVENS.count(str(d)) for d in range(1, 10)}
    assert left() == [[d, str(counts[d])] for d in range(1, 10)]
    p.click('.sdk-digit[data-digit="9"]')                     # my 9 joins the nines; one 9 less to place
    shows(p, A, 9)
    assert cells_with(p, "sdk-same") - {A} == nines
    assert left() == [[d, str(counts[d] - (d == 9))] for d in range(1, 10)]
    p.click("#sdk-erase")
    shows(p, A, 0)
    assert left() == [[d, str(counts[d])] for d in range(1, 10)]
    assert cells_with(p, "sdk-same") - {A} == set()


# ---- С4-4: givens ------------------------------------------------------------------------------------------

def test_given_cells_locked_and_styled(logged_page, live_server, game):
    p = logged_page
    size(p, PHONE)
    posts = []
    p.on("request", lambda r: posts.append(r.post_data_json) if r.method == "POST" and r.url.endswith("/events/") else None)
    open_game(p, live_server, game)
    tap(p, A, SOL[A])
    synced(p)
    expect(p.locator(cell_at(GIVEN))).to_have_class(cls("sdk-given"))
    expect(p.locator(cell_at(GIVEN))).not_to_have_class(cls("sdk-user"))
    expect(p.locator(cell_at(A))).to_have_class(cls("sdk-user"))
    expect(p.locator(cell_at(A))).not_to_have_class(cls("sdk-given"))
    assert colour(p, f"{cell_at(GIVEN)} .sdk-value") != colour(p, f"{cell_at(A)} .sdk-value")

    before = board(p)
    tap(p, GIVEN, 5)                                          # selected, but the digit bounces off
    expect(p.locator(cell_at(GIVEN))).to_have_class(cls("sdk-selected"))
    p.click("#sdk-erase")
    p.keyboard.press("7")
    p.keyboard.press("Backspace")
    p.click("#sdk-notes")
    p.click('.sdk-digit[data-digit="3"]')
    p.click("#sdk-notes")
    assert (board(p), notes(p)[GIVEN]) == (before, 0)
    assert queue(p, game) in (None, [])                       # nothing was even queued
    tap(p, B, SOL[B])
    synced(p)
    assert db_events(game) == [("place", A, SOL[A]), ("place", B, SOL[B])]
    assert [e["cell"] for batch in posts for e in batch["events"]] == [A, B]
    assert board(p)[GIVEN] == REF_GIVENS[GIVEN]


# ---- С4-7, С6-3: pause -------------------------------------------------------------------------------------

@pytest.mark.parametrize("viewport", [PHONE, DESKTOP], ids=["phone", "desktop"])
def test_pause_hides_board(logged_page, live_server, game, viewport):
    p = logged_page
    size(p, viewport)
    open_game(p, live_server, game)
    tap(p, A, SOL[A])
    p.click("#sdk-notes")
    tap(p, B, 4)
    p.click("#sdk-notes")
    shows(p, B, 0, 8)
    on_board = 81 - len(EMPTY) + 2                            # the givens, my digit, my note
    assert p.evaluate(SEEN_JS) == on_board

    p.click("#sdk-pause")
    expect(p.locator("#sdk-paused")).to_be_visible()
    expect(p.locator("#sdk-board")).to_have_class(cls("is-paused"))
    expect(p.locator("#sdk-root")).to_have_attribute("data-status", "paused")
    assert p.evaluate(SEEN_JS) == 0                           # not one digit or note can be read
    synced(p)
    assert db_types(game) == ["place", "note_add", "pause"] and fresh(game).status == "paused"

    p.click("#sdk-resume")
    expect(p.locator("#sdk-paused")).to_be_hidden()
    expect(p.locator("#sdk-board")).not_to_have_class(cls("is-paused"))
    expect(p.locator("#sdk-root")).to_have_attribute("data-status", "active")
    assert p.evaluate(SEEN_JS) == on_board
    synced(p)
    assert db_types(game) == ["place", "note_add", "pause", "resume"] and fresh(game).status == "active"


def test_autopause_on_hidden_tab(logged_page, live_server, game):
    p = logged_page
    size(p, PHONE)
    open_game(p, live_server, game)
    tap(p, A, SOL[A])
    p.evaluate(VISIBILITY_JS, "hidden")
    expect(p.locator("#sdk-paused")).to_be_visible()
    expect(p.locator("#sdk-root")).to_have_attribute("data-status", "paused")
    p.evaluate(VISIBILITY_JS, "visible")
    synced(p)
    expect(p.locator("#sdk-paused")).to_be_visible()          # coming back does not resume the game by itself
    expect(p.locator("#sdk-root")).to_have_attribute("data-status", "paused")
    assert p.evaluate(SEEN_JS) == 0
    assert db_types(game) == ["place", "pause"] and fresh(game).status == "paused"
    p.click("#sdk-resume")
    expect(p.locator("#sdk-paused")).to_be_hidden()
    synced(p)
    assert db_types(game) == ["place", "pause", "resume"] and fresh(game).status == "active"


def test_timer_stops_on_pause(logged_page, live_server, game):
    p = logged_page
    size(p, PHONE)
    open_game(p, live_server, game)
    timer = p.locator("#sdk-timer")
    expect(timer).to_have_text(re.compile(r"^\d+:\d\d$"))
    ticking = "shown => document.getElementById('sdk-timer').textContent !== shown"
    p.wait_for_function(ticking, arg=timer.inner_text(), timeout=3000)       # runs while the game is active

    p.click("#sdk-pause")
    expect(p.locator("#sdk-paused")).to_be_visible()
    frozen = timer.inner_text()
    p.wait_for_timeout(2200)                                  # a pause long enough to show on a m:ss clock
    assert timer.inner_text() == frozen
    resumed_at = time.monotonic()
    p.click("#sdk-resume")
    tap(p, A, SOL[A])
    played = (time.monotonic() - resumed_at) * 1000
    p.wait_for_function(ticking, arg=frozen, timeout=3000)                    # …and runs again after it
    synced(p)
    pause, resume, place = stored(game)
    assert (pause.type, resume.type, place.type) == ("pause", "resume", "place")
    assert 0 <= resume.t_ms - pause.t_ms < 500                # t_ms is play time: the 2.2 s of the pause are not in it
    assert 0 <= place.t_ms - pause.t_ms <= played + 300
    assert fresh(game).active_ms == place.t_ms


# ---- С4-6: giving up ---------------------------------------------------------------------------------------

def test_give_up_needs_confirmation(logged_page, live_server, game):
    p = logged_page
    size(p, PHONE)
    open_game(p, live_server, game)
    tap(p, A, SOL[A])
    asked = []

    def give_up(accept):
        p.once("dialog", lambda d: (asked.append(d.type), d.accept() if accept else d.dismiss()))
        if not p.locator("#sdk-give-up").is_visible():
            p.click("#sdk-menu-btn")
        p.click("#sdk-give-up")

    expect(p.locator("#sdk-menu")).to_be_hidden()             # «Сдаться» lives in the ⋮ menu, never one tap away
    expect(p.locator("#sdk-new-game")).to_have_attribute("href", "/sudoku/")
    give_up(False)
    synced(p)
    assert asked == ["confirm"]
    assert p.url.endswith(f"/sudoku/game/{game.pk}/")
    expect(p.locator("#sdk-root")).to_have_attribute("data-status", "active")
    assert fresh(game).status == "active" and db_types(game) == ["place"]

    give_up(True)
    p.wait_for_url(f"{live_server.url}/sudoku/")
    expect(p.locator(f'#sdk-history li[data-game="{game.pk}"]')).to_be_visible()      # already in the history
    assert asked == ["confirm", "confirm"]
    assert fresh(game).status == "abandoned" and db_types(game) == ["place", "abandon"]
    assert queue(p, game) is None


# ---- С4-8, С4-9: reload, no network, closed browser ----------------------------------------------------------

def play_a_little(p):
    """A digit, two notes, another digit, an undo of it: enough to tell a lost or doubled event."""
    tap(p, A, SOL[A])
    p.click("#sdk-notes")
    tap(p, B, 2)
    p.click('.sdk-digit[data-digit="4"]')
    p.click("#sdk-notes")
    tap(p, C, SOL[C])
    p.click("#sdk-undo")
    shows(p, C, 0)
    shows(p, B, 0, 2 | 8)
    return [("place", A, SOL[A]), ("note_add", B, 2), ("note_add", B, 4), ("place", C, SOL[C]), ("undo", None, None)]


@pytest.mark.parametrize("viewport", [PHONE, DESKTOP], ids=["phone", "desktop"])
def test_reload_mid_game_keeps_state(logged_page, live_server, game, viewport):
    p = logged_page
    size(p, viewport)
    open_game(p, live_server, game)
    played = play_a_little(p)
    local = (board(p), notes(p))
    assert local[0][A] == str(SOL[A]) and local[0] != REF_GIVENS
    p.reload()                                                # at once: the tail may still be only in localStorage
    ready(p)
    assert (board(p), notes(p)) == local
    synced(p)
    assert db_events(game) == played                          # each event once
    state = fresh(game).state
    assert (state["v"], state["n"]) == local
    p.reload()                                                # and once more, now from the server alone
    ready(p)
    assert (board(p), notes(p)) == local
    p.click("#sdk-redo")                                      # the undo/redo stacks came back too
    shows(p, C, SOL[C])


@pytest.mark.parametrize("viewport", [PHONE, DESKTOP], ids=["phone", "desktop"])
def test_offline_moves_are_sent_after_reconnect(logged_page, live_server, game, viewport):
    p = logged_page
    size(p, viewport)
    open_game(p, live_server, game)
    tap(p, D, SOL[D])
    synced(p)
    p.context.set_offline(True)
    played = play_a_little(p)
    local = (board(p), notes(p))
    expect(p.locator("#sdk-root")).to_have_attribute("data-synced", "0")
    waiting = queue(p, game)
    assert [(e["type"], e["cell"], e["digit"]) for e in waiting] == played
    assert [e["seq"] for e in waiting] == [2, 3, 4, 5, 6]
    assert db_events(game) == [("place", D, SOL[D])]

    p.context.set_offline(False)
    synced(p)
    assert db_events(game) == [("place", D, SOL[D])] + played
    assert [e.seq for e in stored(game)] == [1, 2, 3, 4, 5, 6]
    state = fresh(game).state
    assert (state["v"], state["n"]) == local == (board(p), notes(p))
    assert queue(p, game) in (None, [])


def test_unsent_queue_survives_reload(logged_page, live_server, game, monkeypatch):
    p = logged_page
    size(p, PHONE)
    open_game(p, live_server, game)

    def down(*args):
        raise RuntimeError("the server does not take moves")
    # The outage is on the server: a request the page sends while it is being unloaded slips past page.route().
    monkeypatch.setattr(services, "ingest", down)
    with p.expect_response(lambda r: r.url.endswith("/events/") and r.status == 500, timeout=15_000):
        played = play_a_little(p)
    local = (board(p), notes(p))
    assert stored(game) == []
    p.reload()                                                # as after a closed browser: only localStorage has the moves
    ready(p)
    assert (board(p), notes(p)) == local
    expect(p.locator("#sdk-root")).to_have_attribute("data-synced", "0")
    expect(p.locator("#sdk-unsent")).to_have_text(f"не отправлено: {len(played)}")
    assert stored(game) == []
    monkeypatch.undo()
    synced(p)
    assert db_events(game) == played
    state = fresh(game).state
    assert (state["v"], state["n"]) == local == (board(p), notes(p))
    assert queue(p, game) in (None, [])


def test_timer_keeps_thinking_time_over_reload(logged_page, live_server, game):
    """A reload is not a pause, and the time spent thinking before it is not lost."""
    p = logged_page
    size(p, PHONE)
    open_game(p, live_server, game)
    tap(p, A, SOL[A])
    synced(p)
    p.wait_for_timeout(3200)
    p.reload()
    ready(p)
    expect(p.locator("#sdk-root")).to_have_attribute("data-status", "active")
    assert p.locator("#sdk-timer").inner_text() >= "0:03"
    tap(p, B, SOL[B])
    synced(p)
    first, second = stored(game)
    assert (first.type, second.type) == ("place", "place") and second.t_ms - first.t_ms >= 3000
    assert fresh(game).active_ms >= 3000


def test_full_grid_is_checked_again_after_a_change_and_after_a_reload(logged_page, live_server, e2e_user, game):
    p = logged_page
    size(p, PHONE)
    last = EMPTY[-1]
    rest = solving_events(skip=[last])
    with _LOCK:
        assert services.ingest(e2e_user, game.pk, rest)[0] == 200
    open_game(p, live_server, game)
    msg = p.locator("#sdk-msg")
    tap(p, last, wrong_digit(last))
    expect(msg).to_contain_text("Есть ошибка")
    synced(p)
    tap(p, last, wrong_digit(last))                           # the same digit again: erased…
    expect(msg).not_to_contain_text("Есть ошибка")
    tap(p, last, wrong_digit(last))                           # …and put back: the same full grid is checked again
    expect(msg).to_contain_text("Есть ошибка")
    synced(p)
    assert db_types(game)[len(rest):] == ["place", "check_failed", "erase", "place", "check_failed"]
    p.reload()                                                # a full grid after a reload gets its answer too
    ready(p)
    expect(msg).to_contain_text("Есть ошибка")
    synced(p)
    assert db_types(game)[-1] == "check_failed" and fresh(game).status == "active"
    assert cells_with(p, "sdk-wrong") == set()                # still without the place of the mistake


def test_unsent_moves_stay_visible_and_a_game_finished_offline_says_so(logged_page, live_server, e2e_user, game):
    p = logged_page
    size(p, PHONE)
    last = EMPTY[-3:]
    with _LOCK:
        assert services.ingest(e2e_user, game.pk, solving_events(skip=last))[0] == 200
    open_game(p, live_server, game)
    unsent = p.locator("#sdk-unsent")
    expect(unsent).to_be_hidden()
    p.context.set_offline(True)
    fill(p, last[:2])
    expect(unsent).to_have_text("не отправлено: 2")           # stays while the moves wait, whatever is pressed next
    tap(p, last[2], SOL[last[2]])
    expect(unsent).to_have_text("не отправлено: 4")           # the third digit and the request to check the grid
    expect(p.locator("#sdk-msg")).to_contain_text("проверю, когда появится сеть")
    m = p.evaluate(FIT_JS)
    assert m["overflowing"] == [] and m["mainScrollHeight"] <= m["mainClientHeight"]
    p.context.set_offline(False)
    expect(p.locator("#sdk-done")).to_be_visible(timeout=15_000)
    expect(unsent).to_be_hidden()
    assert fresh(game).status == "completed" and db_types(game)[-1] == "complete"


# ---- С4-10/11: another tab, lost answers, an expired session -------------------------------------------------

def test_two_tabs_resync(logged_page, live_server, game):
    first, second = logged_page, logged_page.context.new_page()
    open_game(first, live_server, game)
    open_game(second, live_server, game)
    tap(first, A, SOL[A])
    synced(first)
    tap(second, B, SOL[B])                                    # this tab never saw the move in A
    expect(second.locator("#sdk-msg")).to_contain_text("Партия обновлена с сервера")
    synced(second)
    shows(second, A, SOL[A])
    assert board(second) == board(first) and board(second)[B] == "0"
    assert db_events(game) == [("place", A, SOL[A])]          # the stale move was dropped in the open, not stored
    assert queue(second, game) in (None, [])

    tap(second, B, SOL[B])                                    # the tab is in step again: the same move now goes through
    synced(second)
    assert db_events(game) == [("place", A, SOL[A]), ("place", B, SOL[B])]
    assert fresh(game).state["v"] == board(second)
    second.close()


def test_reload_after_lost_response_no_double_apply(logged_page, live_server, game):
    p = logged_page
    size(p, PHONE)
    open_game(p, live_server, game)
    tap(p, A, SOL[A])
    tap(p, C, SOL[C])
    synced(p)
    p.route(EVENTS_URL, lose_response)
    p.click("#sdk-notes")
    tap(p, B, 3)
    p.click("#sdk-undo")                                      # takes the note back…
    p.click("#sdk-undo")                                      # …and the digit in C: applied twice, it would take A as well
    shows(p, B, 0, 0)
    shows(p, C, 0)
    while len(stored(game)) < 5:                              # every lost answer is a batch the server did receive
        p.wait_for_event("requestfailed", lambda r: r.url.endswith("/events/"), timeout=15_000)
    assert db_events(game)[2:] == [("note_add", B, 3), ("undo", None, None), ("undo", None, None)]

    p.reload()
    ready(p)
    state = fresh(game).state
    assert (board(p), notes(p)) == (state["v"], state["n"])
    assert (board(p)[A], board(p)[C], notes(p)[B]) == (str(SOL[A]), "0", 0)
    p.unroute(EVENTS_URL)
    synced(p)
    assert len(stored(game)) == 5 and queue(p, game) in (None, [])
    p.click("#sdk-redo")                                      # the stacks are the server's as well: redo brings C back
    shows(p, C, SOL[C])
    shows(p, A, SOL[A])


def test_lost_hint_response_resyncs(logged_page, live_server, e2e_user, game):
    p = logged_page
    size(p, PHONE)
    enable(e2e_user, "reveal_cell")
    open_game(p, live_server, game)
    p.route(EVENTS_URL, lose_response)
    tap(p, A)
    p.click("#sdk-hints-btn")
    p.click('#sdk-hints-menu [data-hint="reveal_cell"]')
    shows(p, A, SOL[A])                                       # the page re-read the game: the hint was stored after all
    synced(p)
    expect(p.locator("#sdk-assisted")).to_be_visible()
    p.unroute(EVENTS_URL)
    tap(p, B, SOL[B])                                         # input is unlocked again
    shows(p, B, SOL[B])
    synced(p)
    assert db_events(game) == [("hint", A, None), ("place", B, SOL[B])]
    assert fresh(game).assisted and game.state["v"] == board(p)


def test_expired_session_message(logged_page, live_server, game):
    p = logged_page
    size(p, PHONE)
    open_game(p, live_server, game)
    p.route(EVENTS_URL, lambda route: route.fulfill(status=200, content_type="text/html",
                                                    body="<!doctype html><title>Login</title><form></form>"))
    tap(p, A, SOL[A])
    expect(p.locator("#sdk-msg")).to_contain_text("Сессия истекла")
    shows(p, A, SOL[A])                                       # the move stays on the board and in the queue
    assert [(e["type"], e["cell"], e["digit"]) for e in queue(p, game)] == [("place", A, SOL[A])]
    assert stored(game) == []


# ---- G3: hints ---------------------------------------------------------------------------------------------

def test_each_hint_from_menu(logged_page, live_server, e2e_user, game):
    p = logged_page
    size(p, PHONE)
    enable(e2e_user, *MENU)
    open_game(p, live_server, game)
    items = p.locator("#sdk-hints-menu [data-hint]")
    assert items.evaluate_all("els => els.map(el => el.dataset.hint)") == list(MENU)
    expect(p.locator("#sdk-assisted")).to_be_hidden()

    tap(p, A)                                                 # «Открыть клетку»: the right digit in the selected cell
    hint(p, "reveal_cell")
    shows(p, A, SOL[A])
    expect(p.locator("#sdk-assisted")).to_be_visible()

    tap(p, B, wrong_digit(B))                                 # «Проверить поле»: the wrong digit, and only it, is marked
    tap(p, C, SOL[C])
    assert cells_with(p, "sdk-wrong") == set()
    hint(p, "check_board")
    expect(p.locator(cell_at(B))).to_have_class(cls("sdk-wrong"))
    assert cells_with(p, "sdk-wrong") == {B}
    tap(p, B, SOL[B])                                         # «Следующий шаг» gives no step on a board with a mistake

    msg = p.locator("#sdk-msg")
    hint(p, "next_step")                                      # first press: the technique and where to look
    first = stored(game)[-1].payload
    assert first["stage"] == 1 and first["technique_name"] and first["area"]
    expect(msg).to_contain_text(first["technique_name"])
    expect(msg).to_contain_text(first["area"])
    assert cells_with(p, "sdk-hinted") == set()
    hint(p, "next_step")                                      # second press: the cell
    second = stored(game)[-1].payload
    assert second["stage"] == 2
    expect(p.locator(cell_at(second["cell"]))).to_have_class(cls("sdk-hinted"))
    assert cells_with(p, "sdk-hinted") == {second["cell"]}

    hint(p, "auto_notes")                                     # «Автозаметки»: candidates in every empty cell
    state = fresh(game).state
    shows(p, D, 0, state["n"][D])
    assert notes(p) == state["n"] and state["n"][D] and board(p) == state["v"]

    hints = [e for e in stored(game) if e.type == "hint"]
    assert [e.payload["kind"] for e in hints] == ["reveal_cell", "check_board", "next_step", "next_step", "auto_notes"]
    assert hints[0].cell == A and hints[0].payload["digit"] == SOL[A] and hints[1].payload["wrong_cells"] == [B]
    assert game.assisted


def test_hints_button_is_separate_from_action_row(logged_page, live_server, e2e_user, game):
    p = logged_page
    size(p, PHONE)
    enable(e2e_user, *MENU)
    open_game(p, live_server, game)
    button, menu = p.locator("#sdk-hints-btn"), p.locator("#sdk-hints-menu")
    expect(button).to_be_visible()
    assert p.locator("#sdk-actions #sdk-hints-btn, #sdk-actions [data-hint]").count() == 0
    assert p.locator("[data-hint]").count() == p.locator("#sdk-hints-menu [data-hint]").count() == 4
    x0, y0, x1, y1 = box(p, "#sdk-hints-btn")
    nx0, ny0, nx1, ny1 = box(p, "#sdk-notes")
    assert math.hypot((x0 + x1 - nx0 - nx1) / 2, (y0 + y1 - ny0 - ny1) / 2) >= 150
    assert y1 <= box(p, "#sdk-board")[1] + 1                  # in the top row, above the board

    expect(menu).to_be_hidden()                               # a hint is always two taps: the menu starts closed
    expect(button).to_have_attribute("aria-expanded", "false")
    tap(p, A)
    button.click()                                            # tap one opens the menu and asks for nothing
    expect(menu).to_be_visible()
    expect(button).to_have_attribute("aria-expanded", "true")
    synced(p)
    assert stored(game) == [] and board(p) == REF_GIVENS
    menu.locator('[data-hint="reveal_cell"]').click()         # tap two is the hint
    shows(p, A, SOL[A])
    synced(p)
    assert db_events(game) == [("hint", A, None)]


def test_hint_unavailable_offline(logged_page, live_server, e2e_user, game):
    p = logged_page
    size(p, PHONE)
    enable(e2e_user, "reveal_cell", "check_board")
    open_game(p, live_server, game)
    tap(p, A)
    p.context.set_offline(True)
    p.click("#sdk-hints-btn")
    items = p.locator("#sdk-hints-menu [data-hint]")
    expect(items).to_have_count(2)
    for n in range(2):
        expect(items.nth(n)).to_be_disabled()
    expect(p.locator("#sdk-hints-menu")).to_contain_text("Нет сети")
    assert board(p) == REF_GIVENS
    assert [e for e in queue(p, game) or [] if e["type"] == "hint"] == []     # a hint is never queued for later

    p.context.set_offline(False)
    p.keyboard.press("Escape")                                # the open menu lies over the first rows of the board
    tap(p, B, SOL[B])
    synced(p)
    assert db_types(game) == ["place"] and not fresh(game).assisted
    if not items.first.is_visible():
        p.click("#sdk-hints-btn")
    for n in range(2):                                        # with the network back the menu works again
        expect(items.nth(n)).to_be_enabled()


def test_no_hints_button_when_hints_are_off(logged_page, live_server, e2e_user, game):
    p = logged_page
    controls = "#sdk-hints-btn, #sdk-hints-menu, [data-hint]"
    open_game(p, live_server, game)                           # no settings row at all: everything is off by default
    assert p.locator(controls).count() == 0
    for flags, master in ((MENU, False), (("highlight_errors", "auto_remove_notes"), True)):
        enable(e2e_user, *flags, master=master)               # kinds without the main switch; passive modes only
        open_game(p, live_server, game)
        assert p.locator(controls).count() == 0
    expect(p.locator("#sdk-assisted")).to_be_hidden()


# ---- G5б: the site shows no mistakes by itself ---------------------------------------------------------------

def test_wrong_full_grid_message(logged_page, live_server, game):
    p = logged_page
    size(p, PHONE)
    open_game(p, live_server, game)
    last = EMPTY[-1]
    fill(p, EMPTY[:-1])
    tap(p, last, wrong_digit(last))
    expect(p.locator("#sdk-msg")).to_contain_text("Есть ошибка")
    synced(p)
    assert cells_with(p, "sdk-wrong") == set()                # «there is a mistake», never where
    expect(p.locator("#sdk-done")).to_be_hidden()
    expect(p.locator("#sdk-root")).to_have_attribute("data-status", "active")
    assert fresh(game).status == "active" and db_types(game)[-1] == "check_failed"

    tap(p, last, SOL[last])
    expect(p.locator("#sdk-done")).to_be_visible()
    expect(p.locator("#sdk-root")).to_have_attribute("data-status", "completed")
    synced(p)
    assert fresh(game).status == "completed" and game.state["v"] == REF_SOLUTION and not game.assisted
    assert Counter(db_types(game)) == {"place": 59, "check_failed": 1, "complete": 1}


def test_no_visual_error_cue_when_hints_off(logged_page, live_server, game):
    p = logged_page
    size(p, PHONE)
    right, twin = A, C                                        # twin gets a 9: the first row already has a given 9
    wrong = next(i for i in EMPTY[4:] if not {right, twin} & set(PEERS[i])
                 and all(REF_GIVENS[peer] != str(wrong_digit(i)) for peer in PEERS[i]))
    placed = {right: SOL[right], wrong: wrong_digit(wrong), twin: int(REF_GIVENS[GIVEN])}
    aside = next(i for i in range(81) if REF_GIVENS[i] not in ["0", *map(str, placed.values())]
                 and not set(placed) & set(PEERS[i]))         # a selection that highlights none of the three
    open_game(p, live_server, game)

    def counters():
        return p.evaluate("() => [...document.querySelectorAll('#sdk-pad .sdk-left')].map(el => getComputedStyle(el).color)")

    before = counters()
    assert len(before) == 9 and len(set(before)) == 1
    for cell, digit in placed.items():
        tap(p, cell, digit)
    tap(p, aside)
    synced(p)
    looks = p.evaluate("""cells => cells.map(cell => {
        const cellEl = document.querySelector(`.sdk-cell[data-cell="${cell}"]`), value = cellEl.querySelector('.sdk-value');
        const style = (el, pseudo) => { const s = getComputedStyle(el, pseudo); return [s.color, s.backgroundColor, s.backgroundImage,
            s.fontWeight, s.fontStyle, s.textDecorationLine, s.boxShadow, s.outlineStyle, s.opacity, s.content].join(' | '); };
        return {classes: [...cellEl.classList].filter(c => !['sdk-selected', 'sdk-peer', 'sdk-same'].includes(c)).sort(),
                cell: style(cellEl), value: style(value), before: style(cellEl, '::before'), after: style(cellEl, '::after'),
                title: cellEl.title, invalid: cellEl.getAttribute('aria-invalid')};
    })""", list(placed))
    assert looks[0] == looks[1] == looks[2]                   # right, wrong, duplicate of a given: one and the same look
    assert "sdk-user" in looks[0]["classes"] and "sdk-wrong" not in looks[0]["classes"]
    assert cells_with(p, "sdk-wrong") == set()
    assert counters() == before                               # the remaining counters keep their colour as well
    assert [e.payload.get("wrong", False) for e in stored(game)] == [False, True, True]       # …while the program knows


# ---- G6б: one reducer in two languages -----------------------------------------------------------------------

def random_events(rng, length=40):
    kinds = ["place"] * 4 + ["note_add"] * 4 + ["note_remove", "erase", "undo", "undo", "redo", "pause", "resume",
                                                "check_failed", "reveal_cell", "auto_notes"]

    def one():
        kind, cell, digit = rng.choice(kinds), rng.choice(EMPTY[:12]), rng.randint(1, 9)
        if kind == "place":
            return {"type": kind, "cell": cell, "digit": digit, "payload": {"auto": rng.random() < 0.5}}
        if kind in ("note_add", "note_remove"):
            return {"type": kind, "cell": cell, "digit": digit}
        if kind == "erase":
            return {"type": kind, "cell": cell}
        if kind == "reveal_cell":
            return {"type": "hint", "cell": cell, "payload": {"kind": kind, "digit": digit}}
        if kind == "auto_notes":
            return {"type": "hint", "payload": {"kind": kind, "notes": AUTO}}
        return {"type": kind}
    return [one() for _ in range(length)]


def test_js_reducer_matches_python(logged_page, live_server, game):
    p = logged_page
    open_game(p, live_server, game)
    rng = random.Random(20261225)
    sequences = {case["name"]: events_of(case) for case in CASES}
    sequences.update({f"random {n}": random_events(rng) for n in range(30)})
    got = p.evaluate("([givens, lists]) => lists.map(events => JSON.stringify(SudokuReducer.replay(givens, events)))",
                     [REF_GIVENS, list(sequences.values())])
    for (name, events), state in zip(sequences.items(), got):
        assert json.loads(state) == replay(REF_GIVENS, events), name
    assert json.loads(p.evaluate("givens => JSON.stringify(SudokuReducer.newState(givens))", REF_GIVENS)) == replay(REF_GIVENS, [])

    bad = [{"type": "place", "cell": GIVEN, "digit": 5}, {"type": "erase", "cell": GIVEN},
           {"type": "note_add", "cell": GIVEN, "digit": 5}, {"type": "note_remove", "cell": GIVEN, "digit": 5},
           {"type": "hint", "cell": GIVEN, "payload": {"kind": "reveal_cell", "digit": 5}},
           {"type": "place", "cell": A, "digit": 0}, {"type": "place", "cell": A, "digit": 10},
           {"type": "note_add", "cell": A, "digit": 0}, {"type": "place", "cell": 81, "digit": 5},
           {"type": "place", "cell": -1, "digit": 5}, {"type": "hint", "payload": {"kind": "teleport"}}, {"type": "explode"}]
    outcome = p.evaluate("""([givens, bad]) => bad.map(event => {
        const state = SudokuReducer.replay(givens, [{type: 'note_add', cell: 1, digit: 2}]), before = JSON.stringify(state);
        try { SudokuReducer.applyEvent(givens, state, event); } catch (error) { return JSON.stringify(state) === before ? 'refused' : 'changed'; }
        return 'accepted';
    })""", [REF_GIVENS, bad])
    assert outcome == ["refused"] * len(bad), list(zip(outcome, bad))


# ---- G8, С4-17: the phone first, no scrolling ----------------------------------------------------------------

FIT_JS = """() => {
    const vw = document.documentElement.clientWidth, vh = window.innerHeight, main = document.getElementById('main-content');
    const name = el => el.tagName.toLowerCase() + (el.id ? '#' + el.id : '') +
        (typeof el.className === 'string' && el.className ? '.' + el.className.split(' ')[0] : '') + (el.dataset.cell ? `[${el.dataset.cell}]` : '');
    const overflowing = [];
    for (const el of document.querySelectorAll('#sdk-root, #sdk-root *')) {
        const style = getComputedStyle(el), r = el.getBoundingClientRect();
        if (style.visibility === 'hidden' || style.display === 'none' || r.width <= 1 || r.height <= 1) continue;
        if (r.left < -1 || r.top < -1 || r.right > vw + 1 || r.bottom > vh + 1)
            overflowing.push(`${name(el)} ${Math.round(r.left)},${Math.round(r.top)}–${Math.round(r.right)},${Math.round(r.bottom)}`);
    }
    const sizes = selector => [...document.querySelectorAll(selector)].map(el => { const r = el.getBoundingClientRect(); return [r.width, r.height]; });
    return {vw, vh, bodyHeight: document.body.getBoundingClientRect().height, mainScrollHeight: main.scrollHeight, mainClientHeight: main.clientHeight, mainScrollWidth: main.scrollWidth,
            mainClientWidth: main.clientWidth, docWidth: document.documentElement.scrollWidth, docHeight: document.documentElement.scrollHeight,
            overflowing: overflowing.slice(0, 15), cells: sizes('.sdk-cell'), digits: sizes('.sdk-digit'), actions: sizes('.sdk-action')};
}"""


@pytest.mark.parametrize("viewport,cell_min", [(PHONE, 36), (LOW_PHONE, 32)], ids=["390x844", "360x640"])
def test_no_scroll_on_phone(logged_page, live_server, e2e_user, game, viewport, cell_min):
    p = logged_page
    size(p, viewport)

    def fits(when):
        m = p.evaluate(FIT_JS)
        assert (m["vw"], m["vh"]) == viewport
        assert m["mainScrollHeight"] <= m["mainClientHeight"], f"{when}: vertical scroll {m}"
        assert m["mainScrollWidth"] <= m["mainClientWidth"] and m["docWidth"] <= viewport[0], f"{when}: horizontal scroll {m}"
        assert m["docHeight"] <= viewport[1], f"{when}: the page is taller than the screen"
        assert m["overflowing"] == [], when
        assert len(m["cells"]) == 81 and min(min(wh) for wh in m["cells"]) >= cell_min - 0.5, f"{when}: cells {min(m['cells'])}"
        assert len(m["actions"]) == 4 and min(h for _, h in m["actions"]) >= 43.5, f"{when}: actions {m['actions']}"
        assert len(m["digits"]) == 9
        if viewport == PHONE:
            assert min(w for w, _ in m["digits"]) >= 35.5 and min(h for _, h in m["digits"]) >= 47.5, f"{when}: digits {m['digits']}"

    open_game(p, live_server, game)
    fits("hints off")
    enable(e2e_user, *MENU, "highlight_errors", "auto_remove_notes")
    open_game(p, live_server, game)
    expect(p.locator("#sdk-hints-btn")).to_be_visible()       # one more button in the top row
    fits("hints on")
    hint(p, "auto_notes")                                     # the fullest page there is: notes everywhere, the
    expect(p.locator("#sdk-assisted")).to_be_visible()        # «с подсказками» badge next to the «Подсказки» button
    fits("after a hint")


# ---- Feedback from the phone (26.12): the bottom of the page was cut, the controls with it ----------------------

WINDOWS = [(360, 640), (390, 844), (412, 915), (980, 1900),   # three phones, a phone in «Версия для ПК»,
           (844, 390), (667, 375)]                            # and two phones on their side

LAST_JS = """() => {
    const vh = window.innerHeight, vw = document.documentElement.clientWidth;
    const shown = [...document.querySelectorAll('#sdk-actions .sdk-action, #sdk-autofill, #sdk-pad .sdk-digit')]
        .filter(el => getComputedStyle(el).display !== 'none');
    return shown.map(el => {
        const r = el.getBoundingClientRect();
        const top = document.elementFromPoint(r.left + r.width / 2, r.bottom - 2);    // what a finger meets at its lower edge
        return {id: el.id || el.dataset.digit, left: r.left, top: r.top, right: r.right, bottom: r.bottom, width: r.width,
                height: r.height, reachable: el.disabled || top === el || el.contains(top), vh, vw};
    });
}"""


def lone_cells(count):
    """Empty cells of the reference grid that do not see each other: alone on a full board each has one digit left."""
    picked = []
    for i in EMPTY:
        if all(i not in PEERS[j] for j in picked):
            picked.append(i)
    return picked[:count]


def play_up_to(user, game, left, wrong=None):
    """Everything is placed right on the server except the cells `left` (and `wrong`, which gets a wrong digit)."""
    events = solving_events(skip=[*left, *([wrong] if wrong is not None else [])])
    if wrong is not None:
        events.append(ev(len(events) + 1, "place", wrong, wrong_digit(wrong)))
    status, body = services.ingest(user, game.pk, events)
    assert status == 200, body


@pytest.mark.parametrize("viewport", WINDOWS, ids=[f"{w}x{h}" for w, h in WINDOWS])
def test_controls_are_inside_the_window(logged_page, live_server, e2e_user, game, viewport):
    """The digit pad and the action row are whole inside the visible window and nothing scrolls — also at
    980×1900, where the phone showed the board only."""
    p = logged_page
    size(p, viewport)

    def inside(when, buttons):
        m = p.evaluate(FIT_JS)
        assert (m["vw"], m["vh"]) == viewport
        assert m["bodyHeight"] == viewport[1], f"{when}: the shell is {m['bodyHeight']} px tall in a window of {viewport[1]}"
        assert m["docHeight"] <= viewport[1] and m["docWidth"] <= viewport[0], f"{when}: the page scrolls {m}"
        assert m["mainScrollHeight"] <= m["mainClientHeight"] and m["mainScrollWidth"] <= m["mainClientWidth"], f"{when}: {m}"
        assert m["overflowing"] == [], when
        last = p.evaluate(LAST_JS)
        assert len(last) == buttons, f"{when}: {[b['id'] for b in last]}"
        for b in last:
            assert b["top"] >= 0 and b["left"] >= 0 and b["right"] <= viewport[0] + 0.5, f"{when}: {b}"
            assert b["bottom"] <= viewport[1] + 0.5, f"{when}: {b['id']} ends at {b['bottom']} in a window of {viewport[1]}"
            assert b["height"] >= 43.5 and b["width"] >= 30 and b["reachable"], f"{when}: {b}"
        if viewport[0] >= 900:                                # drawn 2.4 times smaller on the phone: still a finger wide
            assert min(b["height"] for b in last) >= 100 and min(b["width"] for b in last) >= 100, f"{when}: {last}"
        return last

    open_game(p, live_server, game)
    last = inside("start", 13)
    assert max(b["bottom"] for b in last) == last[-1]["bottom"]             # the pad is the last thing on the page
    left = lone_cells(3)
    play_up_to(e2e_user, game, left)
    open_game(p, live_server, game)
    expect(p.locator("#sdk-autofill")).to_be_visible()
    inside("with «Заполнить остальное»", 14)
    actions, button, pad = box(p, "#sdk-actions"), box(p, "#sdk-autofill"), box(p, "#sdk-pad")
    if viewport[0] < viewport[1]:
        assert actions[3] <= button[1] and button[3] <= pad[1]              # the button stands right above the digits
    else:
        assert actions[3] <= button[1] and button[2] <= pad[0]              # on its side: under the actions, beside them


def test_digit_pad_keeps_clear_of_the_gesture_bar(logged_page, live_server, game):
    """safe-area-inset-bottom (the system gesture bar of an edge-to-edge phone): the pad ends above it, nothing scrolls."""
    p = logged_page
    size(p, PHONE)
    cdp = p.context.new_cdp_session(p)
    cdp.send("Emulation.setSafeAreaInsetsOverride", {"insets": {"bottom": 34, "bottomMax": 34}})
    open_game(p, live_server, game)
    last, m = p.evaluate(LAST_JS), p.evaluate(FIT_JS)
    assert len(last) == 13 and PHONE[1] - 34 - 8 <= max(b["bottom"] for b in last) <= PHONE[1] - 34 + 0.5, last[-1]
    assert m["overflowing"] == [] and m["mainScrollHeight"] <= m["mainClientHeight"] and m["docHeight"] <= PHONE[1]


def test_autofill_button_fills_the_rest(logged_page, live_server, e2e_user, game, browser_errors):
    """Every empty cell has one digit left → «Заполнить остальное» places them as ordinary moves. The button looks at
    the board only: with a mistake on it the button is still there, and the end is the usual «Есть ошибка»."""
    p = logged_page
    size(p, PHONE)
    open_game(p, live_server, game)
    fill_button = p.locator("#sdk-autofill")
    expect(fill_button).to_be_hidden()                        # the start: cells have many candidates
    left = lone_cells(3)
    wrong = next(i for i in EMPTY if i not in left and all(i not in PEERS[j] for j in left))
    play_up_to(e2e_user, game, left, wrong)
    open_game(p, live_server, game)
    expect(fill_button).to_be_visible()
    expect(fill_button).to_have_text("Заполнить остальное")
    fill_button.click()
    expect(p.locator("#sdk-msg")).to_contain_text("Есть ошибка")
    expect(fill_button).to_be_hidden()
    assert board(p).count("0") == 0 and all(board(p)[i] == str(SOL[i]) for i in left)
    synced(p)
    rows = stored(game)[-4:]
    assert [(row.type, row.cell, row.digit) for row in rows[:3]] == [("place", i, SOL[i]) for i in left]
    assert [row.payload for row in rows[:3]] == [{"autofill": True}] * 3 and rows[3].type == "check_failed"
    assert fresh(game).assisted is False and fresh(game).status == "active"
    expect(p.locator("#sdk-assisted")).to_be_hidden()

    p.click("#sdk-undo")                                      # ordinary moves: undo takes the last one back…
    shows(p, left[-1], 0)
    expect(fill_button).to_be_visible()                       # …and the one empty cell can be filled again
    tap(p, wrong, SOL[wrong])                                 # the mistake is fixed by hand
    fill_button.click()
    expect(p.locator("#sdk-done")).to_be_visible(timeout=15_000)
    done = fresh(game)
    assert done.status == "completed" and done.assisted is False and done.state["v"] == REF_SOLUTION
    metrics = services.ensure_analysis(done).metrics
    assert metrics["autofilled"] == 4 and metrics["hints"] == {}
    assert browser_errors == []


def test_auto_remove_notes_is_on_by_default(logged_page, live_server, e2e_user, game):
    """No settings touched, hints off: a placed digit leaves the notes of its row, column and box; undo brings them back."""
    p = logged_page
    open_game(p, live_server, game)
    assert not SudokuSettings.objects.filter(user=e2e_user, hints_enabled=True).exists()
    far = next(i for i in EMPTY if i not in PEERS[A] and i != A)
    p.click("#sdk-notes")
    for cell in (B, far):
        tap(p, cell, SOL[A])
    tap(p, B, SOL[A] % 9 + 1)
    p.click("#sdk-notes")
    tap(p, A, SOL[A])
    bit, other = 1 << SOL[A] - 1, 1 << SOL[A] % 9
    shows(p, B, 0, other)                                     # gone from the same row
    shows(p, far, 0, bit)                                     # a cell that does not see it keeps its note
    p.click("#sdk-undo")
    shows(p, A, 0)
    shows(p, B, 0, bit | other)
    synced(p)
    assert stored(game)[-2].payload == {"auto": True} and fresh(game).assisted is False
    expect(p.locator("#sdk-hints-btn")).to_have_count(0)
    expect(p.locator("#sdk-modes")).to_have_count(0)


# ---- G7: the layout of the reference, the colours of the site -------------------------------------------------

@pytest.mark.parametrize("viewport", [PHONE, DESKTOP], ids=["phone", "desktop"])
def test_layout_order_matches_reference(logged_page, live_server, e2e_user, game, viewport):
    p = logged_page
    size(p, viewport)
    enable(e2e_user, *MENU)
    open_game(p, live_server, game)
    grid, actions, pad = box(p, "#sdk-board"), box(p, "#sdk-actions"), box(p, "#sdk-pad")
    if viewport == DESKTOP:
        for name, part in (("actions", actions), ("digits", pad)):
            assert grid[2] <= part[0] + 1, f"{name} are not to the right of the board"
            assert part[1] < grid[3], f"{name} are under the board, not beside it"
        return
    for selector in ("#sdk-top", "#sdk-level", "#sdk-hints-btn", "#sdk-timer", "#sdk-pause", "#sdk-menu-btn"):
        assert box(p, selector)[3] <= grid[1] + 1, f"{selector} is not above the board"
    assert grid[3] <= actions[1] + 1 and actions[3] <= pad[1] + 1          # board → actions → digits
    row = {name: box(p, f"#sdk-{name}") for name in ("undo", "redo", "erase", "notes")}
    assert sorted(row, key=lambda name: row[name][0]) == ["undo", "redo", "erase", "notes"]
    assert max(b[1] for b in row.values()) - min(b[1] for b in row.values()) <= 1                 # one row
    for d in range(1, 10):                                    # the remaining counter is under its digit, in the same button
        button = f'.sdk-digit[data-digit="{d}"]'
        expect(p.locator(f"{button} .sdk-left")).to_have_attribute("data-left", str(d))
        expect(p.locator(f"{button} .sdk-left")).to_have_text(str(9 - REF_GIVENS.count(str(d))))
        bx0, by0, bx1, by1 = box(p, button)
        _, dy0, _, dy1 = box(p, f"{button} > span:first-child")
        lx0, ly0, lx1, ly1 = box(p, f"{button} .sdk-left")
        assert ly0 >= (dy0 + dy1) / 2 and (ly0 + ly1) / 2 > dy1 - 1, f"digit {d}: the counter is not under the digit"
        assert bx0 - 1 <= lx0 and lx1 <= bx1 + 1 and by0 <= ly0 and ly1 <= by1 + 1, f"digit {d}: the counter leaves its button"


def test_light_and_dark_theme(logged_page, live_server, e2e_user, game):
    p = logged_page
    size(p, PHONE)
    own, noted = A, B
    aside = next(i for i in range(80, -1, -1) if REF_GIVENS[i] not in ("0", REF_GIVENS[GIVEN], str(SOL[own]))
                 and not {GIVEN, own, noted} & set(PEERS[i]))
    same_given = next(i for i in range(1, 81) if REF_GIVENS[i] == REF_GIVENS[GIVEN] and GIVEN not in PEERS[i])
    same_own = next(i for i in range(81) if REF_GIVENS[i] == str(SOL[own]) and own not in PEERS[i])
    inner = {GIVEN: ".sdk-value", own: ".sdk-value", noted: '.sdk-note[data-n="4"]'}
    plan = ((aside, {"given plain": GIVEN, "own plain": own, "note plain": noted}),      # selected cell → what to measure
            (GIVEN, {"given selected": GIVEN, "own peer": own, "note peer": noted}),
            (own, {"own selected": own, "given peer": GIVEN}),
            (noted, {"note selected": noted}),
            (same_given, {"given same": GIVEN}),
            (same_own, {"own same": own}))
    paper = {}
    for theme in ("light", "cyberpunk"):
        set_theme(e2e_user, theme)
        open_game(p, live_server, game)
        expect(p.locator("html")).to_have_attribute("data-theme", theme)
        if theme == "light":                                  # played once, the dark pass reads it from the server
            tap(p, own, SOL[own])
            p.click("#sdk-notes")
            tap(p, noted, 4)
            p.click("#sdk-notes")
            synced(p)
        shows(p, own, SOL[own])
        shows(p, noted, 0, 8)
        low = []
        for selected, measured in plan:
            tap(p, selected)
            for name, cell in measured.items():
                kind, state = name.split()
                seen = look(p, cell, inner[cell])
                marks = {"sdk-selected", "sdk-peer", "sdk-same"} & set(seen["classes"])
                assert (f"sdk-{state}" in marks) if state != "plain" else not marks, f"{theme}: {name} has {seen['classes']}"
                ratio, need = contrast(seen["fg"], seen["bg"]), 3 if kind == "note" else 4.5
                if ratio < need:
                    low.append(f"{name}: {ratio:.2f} < {need} ({seen['fg']} on {seen['bg']})")
                if name == "given plain":
                    paper[theme] = seen["bg"]
        assert low == [], f"{theme} theme"
    assert luminance(paper["light"]) > 0.5 > luminance(paper["cyberpunk"])    # the board follows the theme of the site


# ---- П2, П3: CSP and the service worker -----------------------------------------------------------------------

def test_no_csp_violations_on_sudoku_pages(logged_page, live_server, e2e_user, game):
    p = logged_page
    enable(e2e_user, *MENU)
    violations = []
    p.on("console", lambda m: violations.append(f"{m.type}: {m.text}")
         if "Content Security Policy" in m.text or "Content-Security-Policy" in m.text else None)
    p.add_init_script("window.__csp = []; document.addEventListener('securitypolicyviolation', "
                      "e => window.__csp.push(e.violatedDirective + ' ' + (e.blockedURI || e.sourceFile)));")

    def collect():
        p.wait_for_load_state("networkidle")
        violations.extend(p.evaluate("() => window.__csp"))

    p.goto(f"{live_server.url}/sudoku/")
    collect()
    open_game(p, live_server, game)
    tap(p, A, SOL[A])                                         # the script at work: board, notes, menus, covers, a hint
    p.click("#sdk-notes")
    tap(p, B, 4)
    p.click("#sdk-notes")
    hint(p, "auto_notes")
    p.click("#sdk-menu-btn")
    p.click("#sdk-pause")
    p.click("#sdk-resume")
    synced(p)
    collect()
    p.goto(f"{live_server.url}/settings/")
    expect(p.locator("#sudoku-settings")).to_be_visible()
    collect()
    assert violations == []


def test_service_worker_does_not_cache_game(logged_page, live_server, game):
    p = logged_page
    open_game(p, live_server, game)
    p.evaluate("""() => !navigator.serviceWorker ? false : Promise.race([navigator.serviceWorker.ready.then(() => true),
                                                                        new Promise(done => setTimeout(() => done(false), 5000))])""")
    for _ in range(2):                                        # from here a worker (if there is one) sees every request
        open_game(p, live_server, game)
        tap(p, A, SOL[A])
        tap(p, B, SOL[B])
        p.click("#sdk-undo")
        synced(p)
        p.goto(f"{live_server.url}/sudoku/")
        p.wait_for_load_state("networkidle")
    cached = p.evaluate("""async () => {
        const urls = [];
        for (const name of await caches.keys()) for (const request of await (await caches.open(name)).keys()) urls.push(request.url);
        return urls;
    }""")
    assert [url for url in cached if "/sudoku/" in url] == []


# ---- С7-5: the replay of a finished game ----------------------------------------------------------------------

def test_replay_slider_and_markers(logged_page, live_server, e2e_user, game, browser_errors):
    p = logged_page
    size(p, PHONE)
    wrong = wrong_digit(A)
    rest = [dict(e, t_ms=15_000 + e["seq"] * 1000) for e in solving_events(start=3)]
    with _LOCK:                                               # the whole game on the server: a mistake that stays for 10 s
        answer = services.ingest(e2e_user, game.pk, [ev(1, "place", A, wrong, t_ms=5_000), ev(2, "erase", A, t_ms=15_000),
                                                     *rest, ev(3 + len(rest), "complete", t_ms=rest[-1]["t_ms"])])
    assert answer[1]["game_status"] == "completed"
    p.add_init_script("window.__csp = []; document.addEventListener('securitypolicyviolation', "
                      "e => window.__csp.push(e.violatedDirective + ' ' + (e.blockedURI || e.sourceFile)));")
    p.goto(f"{live_server.url}/sudoku/")
    p.click(f'#sdk-history li[data-game="{game.pk}"] a')        # «Разбор» in the history
    p.wait_for_url(f"**/sudoku/game/{game.pk}/replay/")
    p.wait_for_selector('#sdk-replay[data-ready="1"]')
    slider, label = p.locator("#sdk-replay-slider"), p.locator("#sdk-replay-label")
    last = len(stored(game))
    assert slider.get_attribute("max") == slider.input_value() == str(last)
    assert board(p) == REF_SOLUTION and cells_with(p, "sdk-wrong") == set()      # opens on the final position
    expect(p.locator("#sdk-replay-next")).to_be_disabled()

    slider.fill("1")                                          # the slider: the moment of the mistake
    assert board(p)[A] == str(wrong) and cells_with(p, "sdk-wrong") == {A} and board(p).count("0") == len(EMPTY) - 1
    expect(label).to_contain_text(f"Шаг 1 из {last}")
    expect(label).to_contain_text("0:05")
    expect(label).to_contain_text(f"с1к2 = {wrong}")
    p.click("#sdk-replay-prev")                               # steps back and forth
    assert board(p) == REF_GIVENS and slider.input_value() == "0"
    expect(p.locator("#sdk-replay-prev")).to_be_disabled()
    p.click("#sdk-replay-next")
    p.click("#sdk-replay-next")
    assert slider.input_value() == "2" and board(p) == REF_GIVENS and cells_with(p, "sdk-wrong") == set()
    slider.focus()
    p.keyboard.press("ArrowRight")                            # the keyboard moves it too
    assert slider.input_value() == "3" and board(p).count("0") == len(EMPTY) - 1

    error = p.locator('#sdk-findings .sdk-finding[data-type="error"]')          # marks of the findings
    expect(error).to_have_count(1)
    expect(error).to_contain_text(f"Ошибка: с1к2 = {wrong}")
    expect(error).to_contain_text("исправлена через 10 с")
    slider.fill(str(last))
    error.click()                                             # a finding takes the board to its moment
    assert slider.input_value() == "1" and cells_with(p, "sdk-wrong") == {A}
    marks = p.locator(".sdk-marks .sdk-mark")
    assert marks.count() == p.locator("#sdk-findings .sdk-finding").count() >= 1
    mark, track = box(p, ".sdk-marks .sdk-mark-error"), box(p, "#sdk-replay-slider")
    assert track[0] - 8 <= mark[0] and mark[2] <= track[0] + (track[2] - track[0]) * 0.1 + 8     # near the start, above the slider
    assert p.evaluate("() => document.documentElement.scrollWidth <= document.documentElement.clientWidth")
    assert p.locator("#sdk-export").get_attribute("href") == f"/sudoku/api/export/?game={game.pk}"

    p.goto(f"{live_server.url}/sudoku/game/{game.pk}/")         # the game page of a finished game is its replay
    p.wait_for_url(f"**/sudoku/game/{game.pk}/replay/")
    if OUT:
        p.wait_for_selector('#sdk-replay[data-ready="1"]')
        p.locator("#sdk-replay-slider").fill("1")
        p.screenshot(path=os.path.join(OUT, "sudoku_replay_dark_390x844.png"), full_page=True)
    assert p.evaluate("() => window.__csp") == [] and browser_errors == []


# ---- С9: the statistics page ------------------------------------------------------------------------------------

def test_stats_page_on_phone(logged_page, live_server, e2e_user, browser_errors):
    from django.utils import timezone
    p = logged_page
    size(p, PHONE)
    with _LOCK:
        for n, seconds in enumerate((500, 420, 380)):
            finished_game(e2e_user, timezone.now() - timezone.timedelta(days=3 - n), "easy", seconds=seconds, wrong=n % 2)
        finished_game(e2e_user, timezone.now(), "expert", seconds=1200, assisted=True)
    p.add_init_script("window.__csp = []; document.addEventListener('securitypolicyviolation', "
                      "e => window.__csp.push(e.violatedDirective + ' ' + (e.blockedURI || e.sourceFile)));")
    p.goto(f"{live_server.url}/sudoku/")
    p.click('a[href="/sudoku/stats/"]')
    p.wait_for_url("**/sudoku/stats/")
    row = p.locator("#sdk-stats-levels tbody tr", has_text="Лёгкий")
    expect(row).to_contain_text("7:13")                        # the average of 500, 420 and 380 s
    expect(row).to_contain_text("6:20")
    expect(row.locator("svg.sdk-spark circle")).to_have_count(3)
    line = row.locator("svg.sdk-spark").bounding_box()
    assert line["width"] > 40 and line["height"] > 15
    ys = row.locator("svg.sdk-spark circle").evaluate_all("els => els.map(el => +el.getAttribute('cy'))")
    assert ys[0] < ys[1] < ys[2]                              # faster and faster: the line goes down
    expect(p.locator("#sdk-stats-levels tbody tr", has_text="Эксперт")).to_contain_text("20:00")
    assert p.evaluate("() => document.documentElement.scrollWidth <= document.documentElement.clientWidth")
    if OUT:
        p.screenshot(path=os.path.join(OUT, "sudoku_stats_dark_390x844.png"), full_page=True)
    assert p.evaluate("() => window.__csp") == [] and browser_errors == []


# ---- G3: the settings block -----------------------------------------------------------------------------------

def test_settings_block_toggles_hints(logged_page, live_server, e2e_user, game):
    p = logged_page
    p.goto(f"{live_server.url}/settings/")
    for label in ("Подсказки включены", "Открыть клетку"):
        with p.expect_response(lambda r: r.url.endswith("/sudoku/api/settings/") and r.ok):
            p.locator("#sudoku-settings label", has_text=label).locator("input[type=checkbox]").check()
    expect(p.locator("#sudoku-settings-msg")).to_have_text("Сохранено.")
    row = SudokuSettings.objects.get(user=e2e_user)
    assert {name for name in ("hints_enabled", *services.FLAGS) if getattr(row, name)} == {"hints_enabled", "reveal_cell"}

    open_game(p, live_server, game)
    expect(p.locator("#sdk-hints-btn")).to_be_visible()
    p.click("#sdk-hints-btn")
    items = p.locator("#sdk-hints-menu [data-hint]")
    expect(items).to_have_count(1)
    expect(items).to_be_visible()
    expect(items).to_have_attribute("data-hint", "reveal_cell")
    expect(items).to_have_text("Открыть клетку")


# ---- screenshots for the report (only on request) --------------------------------------------------------------

@pytest.mark.skipif(not OUT, reason="set SCREENSHOT_DIR to take screenshots")
def test_screenshots(logged_page, live_server, e2e_user, game):
    p = logged_page
    os.makedirs(OUT, exist_ok=True)
    size(p, PHONE)
    open_game(p, live_server, game)
    fill(p, EMPTY[:12])
    p.click("#sdk-notes")
    for cell in EMPTY[12:18]:
        tap(p, cell, SOL[cell])
        for digit in {wrong_digit(cell), (SOL[cell] + 3) % 9 + 1}:
            p.click(f'.sdk-digit[data-digit="{digit}"]')
    p.click("#sdk-notes")
    synced(p)
    for theme, name in (("light", "light"), ("cyberpunk", "dark")):
        set_theme(e2e_user, theme)
        for width, height in (PHONE, DESKTOP):
            size(p, (width, height))
            open_game(p, live_server, game)
            tap(p, EMPTY[5])                                  # a selection, so the highlights are in the picture
            p.screenshot(path=os.path.join(OUT, f"sudoku_game_{name}_{width}x{height}.png"))
            p.goto(f"{live_server.url}/sudoku/")
            p.wait_for_load_state("networkidle")
            p.screenshot(path=os.path.join(OUT, f"sudoku_home_{name}_{width}x{height}.png"))
