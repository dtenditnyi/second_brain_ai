"""Games over HTTP: every action is recorded, the server checks digits, the protocol loses nothing."""
import json

import pytest
from django.test import Client
from django.urls import URLPattern, URLResolver

from sudoku import pool, services
from sudoku.game import replay
from sudoku.models import SudokuEvent, SudokuGame, SudokuPuzzle
from tests.sudoku.conftest import (COMFORTS, EMPTY, FLAGS, REF_GIVENS, REF_SOLUTION, ev, make_puzzle, post, relabel,
                                   solving_events, stored, wrong_digit)

pytestmark = pytest.mark.django_db
DEFAULT_FLAGS = {**dict.fromkeys(FLAGS, False), **dict.fromkeys(COMFORTS, True)}
A, B, C = EMPTY[0], EMPTY[1], EMPTY[2]


def refresh(game):
    game.refresh_from_db()
    return game


def events_as_dicts(game):
    return [{"type": e.type, "cell": e.cell, "digit": e.digit, "payload": e.payload} for e in stored(game)]


# ---- access ----------------------------------------------------------------------------------------

def sudoku_urls():
    from sudoku import urls

    def walk(patterns, prefix="/sudoku/"):
        for p in patterns:
            if isinstance(p, URLResolver):
                yield from walk(p.url_patterns, prefix + str(p.pattern))
            elif isinstance(p, URLPattern):
                yield prefix + str(p.pattern).replace("<int:game_id>", "1")
    return list(walk(urls.urlpatterns))


def test_all_sudoku_urls_require_login(client, game):
    urls = sudoku_urls()
    assert len(urls) >= 6
    for url in urls:
        for response in (client.get(url), client.post(url, data="{}", content_type="application/json")):
            assert response.status_code == 302 and response["Location"].startswith("/login/"), url
    assert not stored(game)


def test_other_users_game_is_404(client, game, django_user_model):
    client.force_login(django_user_model.objects.create_user(username="stranger", password="x"))
    assert client.get(f"/sudoku/game/{game.pk}/").status_code == 404
    assert client.get(f"/sudoku/api/games/{game.pk}/").status_code == 404
    assert client.get(f"/sudoku/game/{game.pk}/replay/").status_code == 404
    assert client.get(f"/sudoku/api/export/?game={game.pk}").status_code == 404
    assert post(client, game, ev(1, "place", A, 5)).status_code == 404
    assert not stored(game)
    home = client.get("/sudoku/").content.decode()
    assert "sdk-continue" not in home and f"/sudoku/game/{game.pk}/" not in home and "data-game=" not in home


def test_json_endpoints_enforce_csrf(player, game):
    client = Client(enforce_csrf_checks=True)
    client.force_login(player)
    assert post(client, game, ev(1, "place", A, 5)).status_code == 403
    assert client.post("/sudoku/api/settings/", data='{"hints_enabled": true}', content_type="application/json").status_code == 403
    assert client.post("/sudoku/new/", {"level": "expert", "confirm": game.pk}).status_code == 403
    assert not stored(game) and refresh(game).status == "active"


def test_bad_requests_are_400_not_500(auth, game):
    url = f"/sudoku/api/games/{game.pk}/events/"
    assert auth.get(url).status_code == 405
    assert auth.post(url, data="{not json", content_type="application/json").status_code == 400
    for body in ({}, {"events": []}, {"events": "x"}, {"events": [5]}, {"events": [{"seq": "1", "type": "undo"}]},
                 {"events": [{"seq": 1, "type": "place", "cell": A, "digit": 5, "t_ms": "soon"}]},
                 {"events": [{"seq": 1, "type": "undo", "payload": 5}]}):
        assert auth.post(url, data=json.dumps(body), content_type="application/json").status_code == 422, body
    assert auth.post("/sudoku/api/games/999999/events/", data='{"events": []}', content_type="application/json").status_code == 404
    assert not stored(game)


# ---- recording --------------------------------------------------------------------------------------

def test_every_action_type_is_recorded(auth, game):
    batch = [ev(1, "place", A, 5), ev(2, "erase", A), ev(3, "note_add", A, 3), ev(4, "note_remove", A, 3),
             ev(5, "undo"), ev(6, "redo"), ev(7, "pause"), ev(8, "resume")]
    response = post(auth, game, *batch)
    assert response.status_code == 200 and response.json()["last_seq"] == 8
    rows = stored(game)
    assert [(e.seq, e.type, e.cell, e.digit, e.t_ms) for e in rows] == [
        (1, "place", A, 5, 1000), (2, "erase", A, None, 2000), (3, "note_add", A, 3, 3000),
        (4, "note_remove", A, 3, 4000), (5, "undo", None, None, 5000), (6, "redo", None, None, 6000),
        (7, "pause", None, None, 7000), (8, "resume", None, None, 8000)]
    assert all(e.created_at for e in rows)
    assert refresh(game).active_ms == 8000 and game.last_seq == 8


def test_state_equals_replay_of_stored_events(auth, game):
    post(auth, game, ev(1, "place", A, 5), ev(2, "note_add", B, 3), ev(3, "note_add", B, 4), ev(4, "undo"),
         ev(5, "place", C, 7), ev(6, "erase", C), ev(7, "undo"), ev(8, "undo"), ev(9, "redo"))
    assert refresh(game).state == replay(REF_GIVENS, events_as_dicts(game))
    assert game.state["v"][A] == "5" and game.state["n"][B] == 0b100 and game.state["v"][C] == "7"


def test_wrong_digit_is_recorded_server_side(auth, game):
    post(auth, game, ev(1, "place", A, wrong_digit(A)), ev(2, "place", B, int(REF_SOLUTION[B])))
    wrong, right = stored(game)
    assert wrong.payload.get("wrong") is True
    assert "wrong" not in right.payload
    assert "checked" not in wrong.payload and refresh(game).assisted is False        # nobody was shown anything


def test_many_mistakes_do_not_end_game(auth, game):
    batch = [ev(n + 1, "place", cell, wrong_digit(cell)) for n, cell in enumerate(EMPTY[:40])]
    response = post(auth, game, *batch)
    assert response.status_code == 200 and response.json()["game_status"] == "active"
    assert refresh(game).status == "active" and len(stored(game)) == 40
    assert post(auth, game, ev(41, "place", EMPTY[41], 5)).status_code == 200


def test_undo_keeps_original_events(auth, game):
    post(auth, game, ev(1, "place", A, 5), ev(2, "undo"), ev(3, "place", A, 6), ev(4, "erase", A))
    assert [e.type for e in stored(game)] == ["place", "undo", "place", "erase"]
    assert refresh(game).state["v"][A] == "0"


def test_t_ms_never_decreases(auth, game):
    post(auth, game, ev(1, "place", A, 5, t_ms=9000), ev(2, "erase", A, t_ms=4000), ev(3, "undo", t_ms=-5))
    assert [e.t_ms for e in stored(game)] == [9000, 9000, 9000]
    assert refresh(game).active_ms == 9000


def test_pause_and_resume_change_status_and_moves_still_arrive(auth, game):
    assert post(auth, game, ev(1, "pause")).json()["game_status"] == "paused"
    assert refresh(game).status == "paused"
    assert post(auth, game, ev(2, "place", A, 5)).status_code == 200           # offline queue: move sent after pause
    assert refresh(game).status == "paused"
    assert post(auth, game, ev(3, "resume")).json()["game_status"] == "active"


# ---- completion --------------------------------------------------------------------------------------

def test_check_failed_and_complete_events(auth, game):
    batch = solving_events(skip=[A]) + [ev(58, "place", A, wrong_digit(A)), ev(59, "complete")]
    response = post(auth, game, *batch)
    assert response.status_code == 200
    assert response.json()["results"] == {"59": {"check_failed": True}} and response.json()["game_status"] == "active"
    assert stored(game)[-1].type == "check_failed" and refresh(game).finished_at is None
    response = post(auth, game, ev(60, "place", A, int(REF_SOLUTION[A])), ev(61, "complete"))
    assert response.json()["results"] == {"61": {"completed": True}} and response.json()["game_status"] == "completed"
    assert [e.type for e in stored(game)][-3:] == ["check_failed", "place", "complete"]
    assert refresh(game).status == "completed" and game.finished_at is not None and game.active_ms == 61000


def test_full_wrong_grid_says_error_without_place(auth, game):
    batch = solving_events(skip=[A, B]) + [ev(57, "place", A, wrong_digit(A)), ev(58, "place", B, wrong_digit(B)),
                                           ev(59, "complete")]
    body = post(auth, game, *batch).content.decode()
    assert json.loads(body)["results"] == {"59": {"check_failed": True}}
    assert "wrong" not in body and "cell" not in body                             # no place, no count
    assert stored(game)[-1].payload == {}


def test_complete_on_partial_grid_is_422(auth, game):
    response = post(auth, game, ev(1, "place", A, 5), ev(2, "complete"))
    assert response.status_code == 422 and response.json()["rejected"] == {"seq": 2, "code": "invalid"}
    assert response.json()["last_seq"] == 1 and "results" in response.json() and response.json()["results"] == {}
    assert [e.type for e in stored(game)] == ["place"]


def test_finished_game_rejects_events(auth, game):
    post(auth, game, *solving_events(), ev(59, "complete"))
    response = post(auth, game, ev(60, "erase", A))
    assert response.status_code == 409 and response.json()["code"] == "game_finished"
    assert len(stored(game)) == 59
    make_puzzle(relabel(REF_GIVENS), relabel(REF_SOLUTION))
    game2 = services.start_game(game.user, "expert")
    response = post(auth, game2, ev(1, "abandon"))                       # «Сдаться»
    assert response.status_code == 200 and response.json()["game_status"] == "abandoned"
    assert refresh(game2).status == "abandoned" and game2.finished_at is not None
    assert post(auth, game2, ev(2, "place", A, 5)).json()["code"] == "game_finished"
    assert [e.type for e in stored(game2)] == ["abandon"]


# ---- the protocol: resend, gaps, stale tabs ------------------------------------------------------------

def test_batch_resend_creates_no_duplicates(auth, game):
    batch = [ev(1, "place", A, 5), ev(2, "note_add", B, 3), ev(3, "undo")]
    first = post(auth, game, *batch)
    again = post(auth, game, *batch)
    assert first.status_code == again.status_code == 200 and again.json() == first.json()
    assert len(stored(game)) == 3 and refresh(game).last_seq == 3
    overlap = post(auth, game, ev(3, "undo"), ev(4, "redo"))                        # half old, half new
    assert overlap.status_code == 200 and overlap.json()["last_seq"] == 4
    assert [e.seq for e in stored(game)] == [1, 2, 3, 4]
    assert refresh(game).state == replay(REF_GIVENS, events_as_dicts(game))         # nothing applied twice


def test_seq_gap_returns_409(auth, game):
    post(auth, game, ev(1, "place", A, 5))
    response = post(auth, game, ev(3, "erase", A))
    assert response.status_code == 409 and response.json()["code"] == "resync" and response.json()["last_seq"] == 1
    assert len(stored(game)) == 1
    assert post(auth, game, ev(2, "place", B, 5), ev(4, "erase", B)).status_code == 422       # a hole inside a batch
    assert len(stored(game)) == 1


def test_same_seq_different_content_is_409(auth, game):
    post(auth, game, ev(1, "place", A, 5), ev(2, "note_add", B, 3))
    for other in (ev(2, "note_add", B, 4), ev(2, "note_add", C, 3), ev(2, "note_remove", B, 3), ev(1, "place", A, 6)):
        response = post(auth, game, other)
        assert response.status_code == 409 and response.json()["code"] == "resync", other
    assert len(stored(game)) == 2 and refresh(game).state["v"][A] == "5"


def test_stale_client_gets_diverged_not_silent_skip(auth, game):
    """A second tab that never saw moves 1–2 sends its own 1–3: nothing of it is silently dropped or mixed in."""
    post(auth, game, ev(1, "place", A, 5), ev(2, "place", B, 6))
    response = post(auth, game, ev(1, "place", C, 7), ev(2, "erase", C), ev(3, "place", C, 8))
    assert response.status_code == 409 and response.json() == {"status": "error", "code": "resync", "last_seq": 2,
                                                               "msg": response.json()["msg"]}
    assert len(stored(game)) == 2 and refresh(game).state["v"][C] == "0"


def test_rejected_event_does_not_block_queue(auth, game):
    response = post(auth, game, ev(1, "place", A, 5), ev(2, "place", 0, 5), ev(3, "place", B, 6))   # cell 0 is given
    assert response.status_code == 422
    assert response.json()["rejected"] == {"seq": 2, "code": "invalid"} and response.json()["last_seq"] == 1
    assert [e.seq for e in stored(game)] == [1] and refresh(game).state["v"][B] == "0"
    assert post(auth, game, ev(2, "place", B, 6)).status_code == 200                # the client reloads and goes on
    for bad in (ev(3, "place", A, 0), ev(3, "place", A, 10), ev(3, "explode"), ev(3, "check_failed"),
                ev(3, "place", 81, 5), ev(3, "note_add", A)):
        assert post(auth, game, bad).status_code == 422, bad
    assert refresh(game).last_seq == 2


def test_resend_of_failed_complete_is_not_resync(auth, game):
    batch = solving_events(skip=[A]) + [ev(58, "place", A, wrong_digit(A)), ev(59, "complete")]
    first = post(auth, game, *batch)
    again = post(auth, game, batch[-1])                       # the client still calls it `complete`
    assert again.status_code == 200 and again.json()["results"] == first.json()["results"] == {"59": {"check_failed": True}}
    assert len(stored(game)) == 59


def test_resend_returns_stored_results(auth, game):
    batch = solving_events() + [ev(59, "complete")]
    first = post(auth, game, *batch)
    again = post(auth, game, *batch[-2:])                     # the answer was lost; the game is already finished
    assert again.status_code == 200 and again.json()["results"] == first.json()["results"] == {"59": {"completed": True}}
    assert again.json()["game_status"] == "completed" and len(stored(game)) == 59


# ---- starting a game -----------------------------------------------------------------------------------

def test_new_game_requires_confirm_when_unfinished(auth, game):
    make_puzzle(relabel(REF_GIVENS), relabel(REF_SOLUTION))
    post(auth, game, ev(1, "place", A, 5))
    response = auth.post("/sudoku/new/", {"level": "expert"})
    assert response.status_code == 302 and response["Location"] == f"/sudoku/game/{game.pk}/"
    assert refresh(game).status == "active" and SudokuGame.objects.count() == 1
    response = auth.post("/sudoku/new/", {"level": "expert", "confirm": str(game.pk + 100)})     # not the current game
    assert response["Location"] == f"/sudoku/game/{game.pk}/" and refresh(game).status == "active"
    response = auth.post("/sudoku/new/", {"level": "expert", "confirm": str(game.pk)})
    new = SudokuGame.objects.exclude(pk=game.pk).get()
    assert response["Location"] == f"/sudoku/game/{new.pk}/" and new.status == "active"
    assert refresh(game).status == "abandoned" and game.finished_at is not None
    last = stored(game)[-1]
    assert (last.type, last.seq) == ("abandon", 2) and game.last_seq == 2


def test_double_new_game_redirects_to_existing(auth, ref_puzzle):
    make_puzzle(relabel(REF_GIVENS), relabel(REF_SOLUTION))
    first = auth.post("/sudoku/new/", {"level": "expert"})
    second = auth.post("/sudoku/new/", {"level": "expert"})
    assert first.status_code == second.status_code == 302 and first["Location"] == second["Location"]
    assert SudokuGame.objects.count() == 1
    old = SudokuGame.objects.get()
    first = auth.post("/sudoku/new/", {"level": "expert", "confirm": str(old.pk)})      # double tap on «Новая игра»
    second = auth.post("/sudoku/new/", {"level": "expert", "confirm": str(old.pk)})
    assert first["Location"] == second["Location"] and SudokuGame.objects.count() == 2
    assert SudokuGame.objects.filter(status="active").count() == 1


def test_new_game_survives_a_parallel_request(player, ref_puzzle, monkeypatch):
    """Two requests at once: the loser of the race gets the winner's game; a confirmed replacement is tried again."""
    from django.db import IntegrityError
    make_puzzle(relabel(REF_GIVENS), relabel(REF_SOLUTION))
    make_puzzle(relabel(REF_GIVENS, "3", "4"), relabel(REF_SOLUTION, "3", "4"))
    real, calls = services.new_state, []

    def lost_race(givens):                                     # the other request took the place first
        calls.append(givens)
        if len(calls) == 1:
            raise IntegrityError("sudoku_one_unfinished_game")
        return real(givens)
    monkeypatch.setattr(services, "new_state", lost_race)
    game = services.start_game(player, "expert")               # nobody's game exists after the rollback: tried again
    assert len(calls) == 2 and game.status == "active" and SudokuGame.objects.count() == 1

    calls.clear()
    new = services.start_game(player, "expert", confirm=game.pk)       # the replacement loses a race for the puzzle
    assert len(calls) == 2 and new.pk != game.pk and new.status == "active"
    assert refresh(game).status == "abandoned" and SudokuGame.objects.filter(status="active").count() == 1

    calls.clear()
    assert services.start_game(player, "expert").pk == new.pk and calls == []     # no confirmation: the game goes on


def test_parallel_batches_for_one_seq_give_resync(auth, game, monkeypatch):
    from django.db import IntegrityError

    def taken(*args, **kwargs):
        raise IntegrityError("sudoku_event_seq")
    monkeypatch.setattr(SudokuEvent.objects, "bulk_create", taken)
    response = post(auth, game, ev(1, "place", A, 5))
    assert response.status_code == 409 and response.json() == {
        "status": "error", "code": "resync", "msg": response.json()["msg"], "last_seq": 0}
    assert not stored(game) and refresh(game).state["v"] == REF_GIVENS


def test_new_game_rejects_unknown_level_and_get(auth, ref_puzzle):
    assert auth.post("/sudoku/new/", {"level": "godlike"}).status_code == 400
    assert auth.get("/sudoku/new/").status_code == 405
    assert SudokuGame.objects.count() == 0


def test_new_game_loads_pool_file_when_db_empty(auth):
    assert SudokuPuzzle.objects.count() == 0
    response = auth.post("/sudoku/new/", {"level": "master"})
    game = SudokuGame.objects.get()
    assert response["Location"] == f"/sudoku/game/{game.pk}/" and game.puzzle.level == "master"
    assert SudokuPuzzle.objects.count() == 200
    assert game.state == {"v": game.puzzle.givens, "n": [0] * 81, "u": [], "r": []}
    assert game.settings == DEFAULT_FLAGS                       # snapshot: hints off, conveniences on


def test_same_puzzle_not_given_twice(auth, player, django_user_model):
    for n in range(3):
        make_puzzle(relabel(REF_GIVENS, "1", str(n + 2)), relabel(REF_SOLUTION, "1", str(n + 2)))
    other = django_user_model.objects.create_user(username="other", password="x")
    seen = []
    for user in (player, other, player):
        active = SudokuGame.objects.filter(user=user, status="active").first()
        if active:
            active.status = "abandoned"
            active.save()
        seen.append(services.start_game(user, "expert").puzzle_id)
    assert len(set(seen)) == 3
    assert pool.free_counts()["expert"] == 0 and not pool.free_puzzles().exists()


def test_exhausted_level_says_so(auth, game):
    game.status = "abandoned"
    game.save()
    response = auth.post("/sudoku/new/", {"level": "expert"})           # the only expert puzzle is already played
    assert response.status_code == 200 and "закончились" in response.content.decode()
    assert SudokuGame.objects.count() == 1
    with pytest.raises(services.PoolEmpty):
        services.start_game(game.user, "expert")


def test_get_state_for_loading(auth, game):
    post(auth, game, ev(1, "place", A, 5), ev(2, "note_add", B, 3))
    response = auth.get(f"/sudoku/api/games/{game.pk}/")
    data = response.json()
    assert data["givens"] == REF_GIVENS and data["state"] == refresh(game).state and data["last_seq"] == 2
    assert data["game_status"] == "active" and data["level"] == "expert" and data["active_ms"] == 2000
    assert data["hints"] == DEFAULT_FLAGS
    assert "no-store" in response["Cache-Control"]
    assert "no-store" in auth.get(f"/sudoku/game/{game.pk}/")["Cache-Control"]
