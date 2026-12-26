"""Nothing about the right digits leaves the server while a game is unfinished (unless a hint is switched on)."""
import json
import re
from pathlib import Path

import pytest

from sudoku.models import SudokuGame
from tests.sudoku.conftest import EMPTY, FLAGS, REF_GIVENS, REF_SOLUTION, enable, ev, post, solving_events, wrong_digit

pytestmark = pytest.mark.django_db
A, B = EMPTY[0], EMPTY[1]
ROOT = Path(__file__).resolve().parents[2]
GAME_KEYS = {"status", "game_status", "level", "level_name", "givens", "state", "last_seq", "active_ms", "hints", "assisted"}
EVENT_KEYS = {"status", "last_seq", "game_status", "results", "assisted"}
ERROR_KEYS = EVENT_KEYS | {"code", "msg", "rejected"}
# Pages and answers that exist while a game is unfinished. Later stages add their own (stats, export, replay, MCP).
VIEWS = ["/sudoku/", "/sudoku/game/{id}/", "/sudoku/api/games/{id}/", "/settings/", "/sudoku/game/{id}/replay/",
         "/sudoku/api/export/?game={id}", "/sudoku/api/export/?from=2000-01-01&to=2100-01-01", "/sudoku/stats/"]


def clean(text):
    """Drop what legitimately differs between two requests: CSRF tokens and CSP nonces."""
    text = re.sub(r'(csrfmiddlewaretoken" value|csrf-token" content|nonce)="[^"]*"', "", text)
    return text


def views(client, game):
    return {url: clean(client.get(url.format(id=game.pk)).content.decode()) for url in VIEWS}


def test_no_solution_in_any_response_while_unfinished(auth, game, player):
    """Every kind of request of a game without hints: the solution string never appears, nor any extra grid."""
    bodies = [body for body in views(auth, game).values()]
    batches = [
        [ev(1, "place", A, wrong_digit(A)), ev(2, "erase", A), ev(3, "place", A, int(REF_SOLUTION[A]))],
        [ev(4, "note_add", B, 3), ev(5, "note_remove", B, 3), ev(6, "undo"), ev(7, "redo"), ev(8, "pause"), ev(9, "resume")],
        [ev(9, "resume")],                                                                       # resend
        [ev(20, "undo")],                                                                        # gap → 409
        [ev(10, "place", 0, 5)],                                                                 # given → 422
        [ev(10, "complete")],                                                                    # not full → 422
        [ev(10, "hint", A, kind="reveal_cell")], [ev(10, "hint", kind="check_board")],           # disabled → 403
        [ev(10, "hint", kind="next_step", stage=2)], [ev(10, "hint", kind="auto_notes")],
        [ev(10, "place", B, wrong_digit(B), auto=True, autofill=True), ev(11, "erase", B)],      # conveniences: no verdict
        solving_events(start=12, skip=[A, B]) + [ev(68, "place", B, wrong_digit(B), autofill=True), ev(69, "complete")],   # «Есть ошибка»
    ]
    for batch in batches:
        bodies.append(post(auth, game, *batch).content.decode())
        bodies += views(auth, game).values()
    assert SudokuGame.objects.get(pk=game.pk).status == "active"
    for body in bodies:
        assert REF_SOLUTION not in body
        for grid in re.findall(r"\d{81}", body):
            assert grid == REF_GIVENS or grid[A] != "0"            # the givens or the player's own board, nothing else
        assert "solution" not in body and '"wrong"' not in body and "wrong_cells" not in body


OFF_SETS = [(), ("check_board",), ("reveal_cell", "next_step"), ("auto_notes", "auto_remove_notes"),
            tuple(f for f in FLAGS if f != "highlight_errors")]


@pytest.mark.parametrize("flags", OFF_SETS, ids=lambda f: "+".join(f) or "all-off")
def test_wrong_and_right_answers_identical(auth, game, player, flags):
    """Without the error highlight a wrong digit and a right one get the same answers — whatever else is enabled."""
    if flags:
        enable(player, *flags)
    seen = {}
    for name, digit in (("right", int(REF_SOLUTION[A])), ("wrong", wrong_digit(A))):
        SudokuGame.objects.filter(pk=game.pk).update(state=game.state, last_seq=0, active_ms=0, status="active")
        game.events.all().delete()
        answer = post(auth, game, ev(1, "place", A, digit), ev(2, "note_add", B, 3))
        assert answer.status_code == 200
        pages = views(auth, game)
        api = json.loads(pages.pop("/sudoku/api/games/{id}/"))
        state = api.pop("state")
        assert state["v"][A] == str(digit) and state["u"][0] == [[A, 0, 0, digit, 0]]
        seen[name] = (answer.content, pages, api)
    assert seen["right"] == seen["wrong"]


def test_autofill_tells_nothing_about_the_board(auth, game, player):
    """«Заполнить остальное» is counted in the browser from the digits on the board. The server takes the marked
    moves like any others: the same answers for right and wrong digits, and «Есть ошибка» without a place at the end."""
    seen = {}
    last = EMPTY[-3:]
    for name, digits in (("right", [int(REF_SOLUTION[i]) for i in last]), ("wrong", [wrong_digit(i) for i in last])):
        SudokuGame.objects.filter(pk=game.pk).update(state=game.state, last_seq=0, active_ms=0, status="active", finished_at=None)
        game.events.all().delete()
        post(auth, game, *solving_events(skip=last))
        fills = [ev(56 + n, "place", i, d, autofill=True) for n, (i, d) in enumerate(zip(last, digits))]
        answer = post(auth, game, *fills)
        assert answer.status_code == 200 and answer.json()["results"] == {} and answer.json()["assisted"] is False
        pages = views(auth, game)
        pages.pop("/sudoku/api/games/{id}/")
        seen[name] = (answer.content, pages)
    assert seen["right"] == seen["wrong"]
    failed = post(auth, game, ev(59, "complete")).json()       # the wrong board: the usual answer, no cell, no digit
    assert failed["results"] == {"59": {"check_failed": True}} and failed["game_status"] == "active"
    assert REF_SOLUTION not in json.dumps(failed) and "wrong" not in json.dumps(failed)
    script = (ROOT / "static" / "js" / "sudoku_game.js").read_text(encoding="utf-8")
    body = script.split("function autofill()", 1)[1].split("function ", 1)[0]
    assert "fetch" not in body and "hint(" not in body          # no request of its own: only queued `place` events


def test_active_game_views_identical_for_right_and_wrong_move(auth, game, player):
    """Home, the game page, the settings page: none of them shows how an unfinished game is going."""
    seen = []
    for digits in ([int(REF_SOLUTION[i]) for i in EMPTY[:20]], [wrong_digit(i) for i in EMPTY[:20]]):
        SudokuGame.objects.filter(pk=game.pk).update(state=game.state, last_seq=0, active_ms=0)
        game.events.all().delete()
        post(auth, game, *[ev(n + 1, "place", i, d) for n, (i, d) in enumerate(zip(EMPTY, digits))])
        pages = views(auth, game)
        pages.pop("/sudoku/api/games/{id}/")
        seen.append(pages)
    assert seen[0] == seen[1]
    assert "0:20" in seen[0]["/sudoku/"]                          # the only thing shown: level and time


def test_responses_have_only_allowed_keys(auth, game, player):
    assert set(auth.get(f"/sudoku/api/games/{game.pk}/").json()) == GAME_KEYS
    assert set(post(auth, game, ev(1, "place", A, 5)).json()) == EVENT_KEYS
    assert set(post(auth, game, ev(2, "place", 0, 5)).json()) == ERROR_KEYS
    assert set(post(auth, game, ev(9, "place", A, 5)).json()) == {"status", "code", "msg", "last_seq"}
    enable(player, *FLAGS)
    assert set(auth.get(f"/sudoku/api/games/{game.pk}/").json()) == GAME_KEYS | {"wrong_cells"}
    assert set(auth.get(f"/sudoku/api/games/{game.pk}/").json()["state"]) == {"v", "n", "u", "r"}


def test_highlight_enabled_midgame_reveals_nothing_on_reload(auth, game, player):
    """Switching the highlight on in the middle of a game and reloading is not a way to check the board."""
    post(auth, game, ev(1, "place", A, wrong_digit(A)), ev(2, "place", B, int(REF_SOLUTION[B])))
    enable(player, "highlight_errors")
    data = auth.get(f"/sudoku/api/games/{game.pk}/").json()
    assert data["wrong_cells"] == [] and data["assisted"] is False
    page = auth.get(f"/sudoku/game/{game.pk}/").content.decode()
    assert "sdk-wrong" not in page
    again = post(auth, game, ev(1, "place", A, wrong_digit(A)), ev(2, "place", B, int(REF_SOLUTION[B])))    # a resend
    assert again.json()["results"] == {} and SudokuGame.objects.get(pk=game.pk).assisted is False


def test_page_html_and_js_have_no_solution(auth, game):
    page = auth.get(f"/sudoku/game/{game.pk}/").content.decode()
    assert REF_SOLUTION not in page and not re.findall(r"\d{81}", page)          # the grid comes from the API
    scripts = sorted((ROOT / "static" / "js").glob("sudoku_*.js"))
    assert {p.name for p in scripts} >= {"sudoku_game.js", "sudoku_home.js", "sudoku_settings.js"}
    for path in scripts:
        source = path.read_text(encoding="utf-8")
        assert "solution" not in source.lower(), path.name
        assert not re.findall(r"\d{81}", source), path.name
    game_js = (ROOT / "static" / "js" / "sudoku_game.js").read_text(encoding="utf-8")
    assert len(game_js) > 2000
    urls = set(re.findall(r"['\"`](/[\w/.-]*)['\"`]", game_js))
    assert urls <= {"/"}, urls                                     # no address of its own: only the game API from the page
