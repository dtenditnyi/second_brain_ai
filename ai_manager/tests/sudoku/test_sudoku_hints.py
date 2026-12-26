"""Hints: off by default; a disabled kind has no button and the server refuses it; an enabled one works and is logged."""
import json
import re

import pytest

from sudoku import services
from sudoku.engine.grid import PEERS
from sudoku.models import SudokuSettings
from tests.sudoku.conftest import (COMFORTS, EMPTY, FLAGS, REF_GIVENS, REF_SOLUTION, cell, enable, ev, post,
                                   solving_events, stored, wrong_digit)

pytestmark = pytest.mark.django_db
A, B = EMPTY[0], EMPTY[1]
MENU = ("check_board", "reveal_cell", "next_step", "auto_notes")
MARKS = {"auto_remove_notes": "auto", "auto_complete": "autofill"}      # the mark of a convenience on a `place`


def hint(seq, kind, cell=None, **payload):
    return ev(seq, "hint", cell, kind=kind, **({"stage": 1} if kind == "next_step" else {}) | payload)


def refresh(game):
    game.refresh_from_db()
    return game


# ---- the settings block ----------------------------------------------------------------------------------

def block(client):
    html = client.get("/settings/").content.decode()
    return html.split('id="sudoku-settings"', 1)[1].split("</section>", 1)[0]


def test_settings_block_on_settings_page(auth):
    html = block(auth)
    assert "Судоку" in html and "Подсказки включены" in html
    for label in ("Подсветка ошибок", "Проверить поле", "Открыть клетку", "Следующий шаг", "Автозаметки",
                  "Автоудаление заметок"):
        assert label in html
    hints, comforts = html.split('id="sudoku-comforts"')
    assert "checked" not in hints                              # every hint is off by default
    assert "Удобства" in comforts and "Удобства" not in hints and "Автозавершение" in comforts
    assert "Автоудаление заметок" in comforts and "Автоудаление заметок" not in hints      # a convenience, not a hint
    assert re.findall(r'<input[^>]*name="(\w+)"[^>]*checked', comforts) == list(COMFORTS)   # both on by default
    assert "sudoku_settings.js" in auth.get("/settings/").content.decode()


def test_settings_block_has_only_hints_and_comforts(auth):
    html = block(auth)
    assert re.findall(r'<input[^>]*name="([^"]+)"', html) == ["hints_enabled", *FLAGS, *COMFORTS]
    assert len(re.findall(r"<input", html)) == 8 and "<select" not in html and "<textarea" not in html
    for word in ("Лёгкий", "Эксперт", "Мастер", "ложность", "level"):
        assert word not in html                                # the level is chosen on the sudoku page


def test_settings_save_roundtrip(auth, player):
    url = "/sudoku/api/settings/"
    response = auth.post(url, data=json.dumps({"hints_enabled": True, "reveal_cell": True}), content_type="application/json")
    assert response.status_code == 200
    row = SudokuSettings.objects.get(user=player)
    assert row.hints_enabled and row.reveal_cell and not row.check_board and not row.highlight_errors
    assert response.json()["settings"] == {"hints_enabled": True, **dict.fromkeys(FLAGS, False), "reveal_cell": True,
                                           **dict.fromkeys(COMFORTS, True)}
    html = block(auth)
    assert len(re.findall(r"<input[^>]*checked", html)) == 4   # the two hints and the two conveniences
    off = auth.post(url, data=json.dumps({"auto_complete": False}), content_type="application/json").json()["settings"]
    assert off["auto_complete"] is False and off["auto_remove_notes"] is True
    assert services.hint_flags(player)["auto_complete"] is False
    auth.post(url, data=json.dumps({"hints_enabled": False}), content_type="application/json")
    assert not SudokuSettings.objects.get(user=player).hints_enabled
    assert SudokuSettings.objects.get(user=player).reveal_cell             # the kind keeps its flag
    for bad in ('{"hints_enabled": "yes"}', '{"reveal_cell": 1}', "[1]", "{oops"):
        assert auth.post(url, data=bad, content_type="application/json").status_code == 400
    assert auth.get(url).status_code == 405
    assert not SudokuSettings.objects.get(user=player).hints_enabled


def test_settings_are_per_user(auth, player, django_user_model):
    other = django_user_model.objects.create_user(username="other", password="x")
    auth.post("/sudoku/api/settings/", data='{"hints_enabled": true, "check_board": true}', content_type="application/json")
    assert services.hint_flags(player)["check_board"] and not services.hint_flags(other)["check_board"]


# ---- disabled → no control, and the server refuses -----------------------------------------------------------

def refused(auth, game, event):
    before = len(stored(game))
    response = post(auth, game, event)
    assert response.status_code == 403, response.content
    body = response.json()
    assert body["code"] == "hint_disabled" and body["rejected"] == {"seq": event["seq"], "code": "hint_disabled"}
    assert body["results"] == {} and len(stored(game)) == before and refresh(game).assisted is False
    return body


@pytest.mark.parametrize("kind", FLAGS)
def test_hint_disabled_is_refused(auth, game, player, kind):
    enable(player, *[flag for flag in FLAGS if flag != kind])              # everything else is on
    if kind in MENU:
        refused(auth, game, hint(1, kind, A if kind == "reveal_cell" else None))
        if kind == "next_step":
            refused(auth, game, hint(1, kind, stage=2))
    else:                                                                  # highlight: the move is taken, nothing is told
        response = post(auth, game, ev(1, "place", A, wrong_digit(A)))
        assert response.status_code == 200 and response.json()["results"] == {}
        assert "checked" not in stored(game)[0].payload and refresh(game).assisted is False
        assert "wrong_cells" not in auth.get(f"/sudoku/api/games/{game.pk}/").json()
    page = auth.get(f"/sudoku/game/{game.pk}/").content.decode()
    assert f'data-hint="{kind}"' not in page


def test_master_switch_off_overrides_kinds(auth, game, player):
    enable(player, *FLAGS, master=False)
    assert services.hint_flags(player) == {**dict.fromkeys(FLAGS, False), **dict.fromkeys(COMFORTS, True)}
    for seq_event in (hint(1, "check_board"), hint(1, "reveal_cell", A), hint(1, "next_step"), hint(1, "auto_notes")):
        refused(auth, game, seq_event)
    response = post(auth, game, ev(1, "place", A, wrong_digit(A)))
    assert response.json()["results"] == {} and "checked" not in stored(game)[0].payload
    page = auth.get(f"/sudoku/game/{game.pk}/").content.decode()
    assert "sdk-hints-btn" not in page and "data-hint" not in page and "Подсказки" not in page


def test_hint_controls_absent_when_disabled(auth, game):
    page = auth.get(f"/sudoku/game/{game.pk}/").content.decode()
    for marker in ("sdk-hints-btn", "sdk-hints-menu", "data-hint", "Подсказки", "Открыть клетку", "Проверить поле",
                   "Следующий шаг", "Автозаметки", "sdk-modes"):
        assert marker not in page
    assert auth.get(f"/sudoku/api/games/{game.pk}/").json()["hints"] == {**dict.fromkeys(FLAGS, False),
                                                                         **dict.fromkeys(COMFORTS, True)}


def test_hint_menu_lists_only_enabled_kinds(auth, game, player):
    enable(player, "reveal_cell", "next_step", "highlight_errors")
    page = auth.get(f"/sudoku/game/{game.pk}/").content.decode()
    assert re.findall(r'data-hint="(\w+)"', page) == ["reveal_cell", "next_step"]
    assert page.count('id="sdk-hints-btn"') == 1 and "подсветка ошибок" in page
    actions = page.split('id="sdk-actions"', 1)[1].split('id="sdk-pad"', 1)[0]
    assert "data-hint" not in actions and "sdk-hints" not in actions       # never next to «Заметки / Стереть / Отменить»
    enable(player, "highlight_errors")                                     # a passive kind only: no button at all
    page = auth.get(f"/sudoku/game/{game.pk}/").content.decode()
    assert "sdk-hints-btn" not in page and "sdk-modes" in page and "подсветка ошибок" in page
    assert "автоудаление заметок" not in page                              # a convenience is not announced as a hint mode


# ---- enabled → works, is logged, marks the game ---------------------------------------------------------------

def use(auth, game, kind, seq=1):
    """Use one kind of hint; returns (response json, stored event)."""
    if kind == "highlight_errors":
        response = post(auth, game, ev(seq, "place", A, wrong_digit(A)))
    elif kind in COMFORTS:
        response = post(auth, game, ev(seq, "place", A, int(REF_SOLUTION[A]), **{MARKS[kind]: True}))
    else:
        response = post(auth, game, hint(seq, kind, A if kind == "reveal_cell" else None))
    assert response.status_code == 200, response.content
    return response.json(), stored(game)[-1]


@pytest.mark.parametrize("kind", FLAGS)
def test_hint_enabled_works_and_is_logged(auth, game, player, kind):
    enable(player, kind)                                                   # only this one
    if kind == "check_board":
        post(auth, game, ev(1, "place", B, wrong_digit(B)), ev(2, "place", EMPTY[2], int(REF_SOLUTION[EMPTY[2]])))
    seq = refresh(game).last_seq + 1
    data, row = use(auth, game, kind, seq)
    result = data["results"].get(str(seq))
    state = refresh(game).state
    if kind == "highlight_errors":
        assert result == {"wrong": True} and row.payload == {"wrong": True, "checked": True}
        right = post(auth, game, ev(seq + 1, "place", B, int(REF_SOLUTION[B]))).json()
        assert right["results"] == {str(seq + 1): {"wrong": False}} and stored(game)[-1].payload == {"checked": True}
        assert auth.get(f"/sudoku/api/games/{game.pk}/").json()["wrong_cells"] == [A]
    elif kind == "check_board":
        assert result == {"wrong_cells": [B]} and row.payload == {"kind": kind, "wrong_cells": [B]}
    elif kind == "reveal_cell":
        assert result == {"cell": A, "digit": int(REF_SOLUTION[A])} and row.payload == {"kind": kind, "digit": int(REF_SOLUTION[A])}
        assert state["v"][A] == REF_SOLUTION[A] and row.cell == A
    elif kind == "next_step":
        assert set(result) == {"stage", "technique", "technique_name", "area"} and row.payload["kind"] == kind
    else:
        assert result == {"notes": state["n"]} and row.payload["notes"] == state["n"]
        assert state["n"][cell("с3к7")] == 0b100010110                     # с3к7 can be 2, 3, 5 or 9 at the start
        assert all(not state["n"][i] for i in range(81) if REF_GIVENS[i] != "0")
    assert row.type == ("place" if kind == "highlight_errors" else "hint")
    assert services.hints_used(game) == {kind: 2 if kind == "highlight_errors" else 1}


# ---- conveniences («Удобства»): on by default, independent of the hints switch, never «с подсказками» ----------

def test_auto_remove_notes_works_by_default_without_hints(auth, game, player):
    """No settings row, hints off: a placed digit leaves the notes of its row, column and box; undo brings them back."""
    assert not SudokuSettings.objects.filter(user=player).exists()
    assert services.hint_flags(player) == {**dict.fromkeys(FLAGS, False), **dict.fromkeys(COMFORTS, True)}
    digit = int(REF_SOLUTION[A])
    far = next(i for i in EMPTY if i not in PEERS[A] and i != A)
    post(auth, game, ev(1, "note_add", B, digit), ev(2, "note_add", B, 9), ev(3, "note_add", far, digit))
    response = post(auth, game, ev(4, "place", A, digit, auto=True))
    assert response.status_code == 200 and response.json()["results"] == {} and response.json()["assisted"] is False
    state = refresh(game).state
    assert stored(game)[-1].payload == {"auto": True}
    assert state["n"][B] == 1 << 8 and state["n"][far] == 1 << digit - 1   # gone from the row; a far cell keeps it
    assert post(auth, game, ev(5, "undo")).status_code == 200
    state = refresh(game).state
    assert state["v"][A] == "0" and state["n"][B] == 1 << 8 | 1 << digit - 1      # the removed note is back
    assert refresh(game).assisted is False and services.hints_used(game) == {}
    assert refresh(game).settings["auto_remove_notes"] is True             # the flags of the start are kept for history


@pytest.mark.parametrize("kind", COMFORTS)
def test_comfort_disabled_is_refused_even_with_all_hints_on(auth, game, player, kind):
    enable(player, *FLAGS, **{kind: False})
    assert services.hint_flags(player)[kind] is False
    refused(auth, game, ev(1, "place", A, 5, **{MARKS[kind]: True}))
    page = auth.get(f"/sudoku/game/{game.pk}/").content.decode()
    assert ("sdk-autofill" in page) == (kind != "auto_complete")           # no button for a disabled convenience


@pytest.mark.parametrize("kind", COMFORTS)
def test_comforts_do_not_mark_assisted(auth, game, player, kind):
    data, row = use(auth, game, kind)
    assert data["assisted"] is False and refresh(game).assisted is False and row.payload == {MARKS[kind]: True}
    assert row.type == "place" and data["results"] == {} and services.hints_used(game) == {}
    assert 'id="sdk-assisted" class="badge badge-warning hidden"' in auth.get(f"/sudoku/game/{game.pk}/").content.decode()


def test_autofill_finishes_the_game_like_ordinary_moves(auth, game, player):
    """«Заполнить остальное» is a run of ordinary `place` events with a mark, then the usual end-of-game check."""
    last = EMPTY[-3:]
    post(auth, game, *solving_events(skip=last))
    seq = refresh(game).last_seq
    fills = [ev(seq + 1 + n, "place", i, int(REF_SOLUTION[i]), autofill=True) for n, i in enumerate(last)]
    data = post(auth, game, *fills, ev(seq + 4, "complete")).json()
    assert data["game_status"] == "completed" and data["assisted"] is False
    assert data["results"] == {str(seq + 4): {"completed": True}}
    assert [row.payload for row in stored(game)[-4:-1]] == [{"autofill": True}] * 3
    metrics = services.ensure_analysis(refresh(game)).metrics
    assert metrics["autofilled"] == 3 and metrics["moves"] == len(EMPTY) - 3
    assert "автозавершение" in services.frames(game)[-2]["label"]
    replay = auth.get(f"/sudoku/game/{game.pk}/replay/").content.decode()
    assert "<dt>Автозавершение</dt><dd>3</dd>" in replay and "Заполнить остальное" in replay      # marked in the analysis
    assert auth.get("/sudoku/").content.decode().count("с подсказками") == 0


@pytest.mark.parametrize("kind", FLAGS)
def test_assisted_flag(auth, game, player, kind):
    enable(player, kind)
    assert game.assisted is False
    data, _ = use(auth, game, kind)
    assert data["assisted"] is True and refresh(game).assisted is True
    assert auth.get(f"/sudoku/api/games/{game.pk}/").json()["assisted"] is True
    assert 'id="sdk-assisted" class="badge badge-warning"' in auth.get(f"/sudoku/game/{game.pk}/").content.decode()


def test_next_step_two_stages(auth, game, player):
    enable(player, "next_step")
    first = post(auth, game, hint(1, "next_step")).json()["results"]["1"]
    assert first["stage"] == 1 and first["technique_name"] and first["area"]
    assert "cell" not in first and "digit" not in first                    # the first press names no cell
    second = post(auth, game, hint(2, "next_step", stage=2)).json()["results"]["2"]
    assert second["stage"] == 2 and (second["technique"], second["area"]) == (first["technique"], first["area"])
    assert REF_SOLUTION[second["cell"]] == str(second["digit"]) and REF_GIVENS[second["cell"]] == "0"
    assert second["cell_name"] == f"с{second['cell'] // 9 + 1}к{second['cell'] % 9 + 1}"
    assert [e.payload["stage"] for e in stored(game)] == [1, 2] and stored(game)[1].payload["cell"] == second["cell"]
    assert refresh(game).state["v"] == REF_GIVENS                          # showing is not placing
    for bad in (0, 3, "1", None, True):
        assert post(auth, game, hint(3, "next_step", stage=bad)).status_code == 422


def test_next_step_reaches_a_placement_through_eliminations(auth, game, player):
    """On the position where singles run out the hint still ends in a digit, and names the technique behind it."""
    from tests.sudoku.conftest import REF_STUCK
    enable(player, "next_step")
    game.state = {**game.state, "v": REF_STUCK}
    game.save()
    first = post(auth, game, hint(1, "next_step")).json()["results"]["1"]
    second = post(auth, game, hint(2, "next_step", stage=2)).json()["results"]["2"]
    assert first["technique"] == "w_wing" and (second["cell_name"], second["digit"]) == ("с1к6", 4)


def test_next_step_with_error_is_logged_and_assisted(auth, game, player):
    enable(player, "next_step")
    post(auth, game, ev(1, "place", A, wrong_digit(A)))
    for seq, stage in ((2, 1), (3, 2)):
        result = post(auth, game, hint(seq, "next_step", stage=stage)).json()["results"][str(seq)]
        assert result == {"stage": stage, "board_error": True, "text": "На поле есть ошибка."}      # no place, no step
    assert [e.type for e in stored(game)] == ["place", "hint", "hint"] and refresh(game).assisted is True
    assert stored(game)[1].payload == {"kind": "next_step", "stage": 1, "board_error": True, "text": "На поле есть ошибка."}


def test_reveal_cell_returns_single_digit(auth, game, player):
    enable(player, "reveal_cell")
    response = post(auth, game, hint(1, "reveal_cell", A))
    body = response.content.decode()
    assert response.json()["results"] == {"1": {"cell": A, "digit": int(REF_SOLUTION[A])}}
    assert REF_SOLUTION not in body and len(re.findall(r"\d{9,}", body)) == 0            # one digit, not the grid
    assert post(auth, game, hint(2, "reveal_cell", A)).status_code == 422                # filled, right digit
    post(auth, game, ev(2, "place", B, wrong_digit(B)))
    assert post(auth, game, hint(3, "reveal_cell", B)).status_code == 422                # filled, wrong digit: same answer
    assert post(auth, game, hint(3, "reveal_cell", 0)).status_code == 422                # a given
    for bad in (None, 81, -1, "5"):
        assert post(auth, game, hint(3, "reveal_cell", bad)).status_code == 422
    assert [e.type for e in stored(game)] == ["hint", "place"]


def test_batch_with_two_hints_is_rejected(auth, game, player):
    enable(player, *FLAGS)
    two = post(auth, game, hint(1, "reveal_cell", A), hint(2, "reveal_cell", B))
    assert two.status_code == 422 and two.json()["code"] == "bad_batch" and "results" not in two.json()
    many = post(auth, game, *[hint(n + 1, "reveal_cell", i) for n, i in enumerate(EMPTY)])       # the whole solution at once
    assert many.status_code == 422 and REF_SOLUTION[A] + '"' not in many.content.decode()
    not_last = post(auth, game, hint(1, "reveal_cell", A), ev(2, "place", B, 5))
    assert not_last.status_code == 422
    assert not stored(game) and refresh(game).state["v"] == REF_GIVENS and refresh(game).assisted is False
    ok = post(auth, game, ev(1, "place", B, 5), hint(2, "reveal_cell", A))                     # moves, then one hint
    assert ok.status_code == 200 and ok.json()["results"]["2"] == {"cell": A, "digit": int(REF_SOLUTION[A])}


def test_client_payload_fields_are_ignored(auth, game, player):
    enable(player, *FLAGS)
    fake = [0] * 81
    post(auth, game, ev(1, "place", A, wrong_digit(A), wrong=False, checked=False, kind="reveal_cell", junk="x"))
    assert stored(game)[0].payload == {"wrong": True, "checked": True}
    post(auth, game, ev(2, "hint", B, kind="reveal_cell", digit=wrong_digit(B), notes=fake, wrong_cells=[]))
    assert stored(game)[1].payload == {"kind": "reveal_cell", "digit": int(REF_SOLUTION[B])}
    assert refresh(game).state["v"][B] == REF_SOLUTION[B]
    post(auth, game, ev(3, "hint", kind="auto_notes", notes=fake))
    assert stored(game)[2].payload["notes"] != fake
    post(auth, game, ev(4, "hint", kind="check_board", wrong_cells=[], digit=3))
    assert stored(game)[3].payload == {"kind": "check_board", "wrong_cells": [A]}
    post(auth, game, ev(5, "undo", 7, 7, auto=True, wrong=True))
    assert (stored(game)[4].cell, stored(game)[4].digit, stored(game)[4].payload) == (None, None, {})
    post(auth, game, *solving_events(start=6, skip=[A, B]), ev(6 + len(EMPTY) - 2, "complete", completed=True))
    assert stored(game)[-1].type == "check_failed" and stored(game)[-1].payload == {}    # A still holds a wrong digit


def test_auto_notes_do_not_reveal_wrong_digits(auth, game, player):
    """Candidates are counted from the board as it is: a wrong digit removes itself from its neighbours like a right one."""
    enable(player, "auto_notes")
    wrong = wrong_digit(A)
    post(auth, game, ev(1, "place", A, wrong))
    notes = post(auth, game, hint(2, "auto_notes")).json()["results"]["2"]["notes"]
    assert notes[A] == 0
    assert all(not notes[p] & 1 << (wrong - 1) for p in PEERS[A])
    right = int(REF_SOLUTION[A])
    assert any(notes[p] & 1 << (right - 1) for p in PEERS[A] if REF_GIVENS[p] == "0")       # the real digit is not «used»


def test_highlight_marks_follow_the_board(auth, game, player):
    enable(player, "highlight_errors")
    url = f"/sudoku/api/games/{game.pk}/"
    post(auth, game, ev(1, "place", A, wrong_digit(A)), ev(2, "place", B, wrong_digit(B)))
    assert auth.get(url).json()["wrong_cells"] == [A, B]
    post(auth, game, ev(3, "erase", B), ev(4, "undo"))                     # the digit is back, the mark is not
    assert auth.get(url).json()["wrong_cells"] == [A]
    post(auth, game, ev(5, "place", A, int(REF_SOLUTION[A])))
    assert auth.get(url).json()["wrong_cells"] == []
