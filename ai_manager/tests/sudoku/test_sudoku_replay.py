"""After a game: the replay page (frames, marks of findings), the JSON export, when the analysis is computed."""
import json
from datetime import timedelta

import pytest
from django.utils import timezone

from sudoku import analysis, services
from sudoku.game import replay
from sudoku.models import SudokuAnalysis, SudokuGame
from tests.sudoku.conftest import (EMPTY, REF_GIVENS, REF_SOLUTION, ev, make_puzzle, post, relabel, solving_events,
                                   stored, wrong_digit)

pytestmark = pytest.mark.django_db
A, B = EMPTY[0], EMPTY[1]


def play(client, game):
    """A whole game with a mistake that stays for 10 s, a note and an undo; → number of events."""
    start = [ev(1, "place", A, wrong_digit(A), t_ms=5_000), ev(2, "note_add", B, 3, t_ms=6_000),
             ev(3, "undo", t_ms=7_000), ev(4, "erase", A, t_ms=15_000)]
    rest = [dict(e, t_ms=15_000 + e["seq"] * 1000) for e in solving_events(start=5)]
    done = ev(5 + len(rest), "complete", t_ms=rest[-1]["t_ms"])
    assert post(client, game, *start, *rest, done).json()["game_status"] == "completed"
    game.refresh_from_db()
    return 5 + len(rest)


def as_dicts(game):
    return [{"type": e.type, "cell": e.cell, "digit": e.digit, "payload": e.payload} for e in stored(game)]


def page(client, game):
    return client.get(f"/sudoku/game/{game.pk}/replay/")


# ---- С7-3: only after the game ---------------------------------------------------------------------------

def test_replay_forbidden_until_finished(auth, game):
    post(auth, game, ev(1, "place", A, wrong_digit(A)))
    response = page(auth, game)
    assert response.status_code == 302 and response["Location"] == f"/sudoku/game/{game.pk}/"
    export = auth.get(f"/sudoku/api/export/?game={game.pk}")
    assert export.status_code == 403 and REF_SOLUTION not in export.content.decode()
    assert not SudokuAnalysis.objects.exists()


def test_finished_game_opens_as_replay(auth, game):
    play(auth, game)
    response = auth.get(f"/sudoku/game/{game.pk}/")
    assert response.status_code == 302 and response["Location"] == f"/sudoku/game/{game.pk}/replay/"
    home = auth.get("/sudoku/").content.decode()
    assert f'href="/sudoku/game/{game.pk}/replay/"' in home


def test_abandoned_game_has_a_replay_too(auth, game):
    post(auth, game, ev(1, "place", A, wrong_digit(A)), ev(2, "abandon"))
    response = page(auth, game)
    assert response.status_code == 200 and len(response.context["frames"]) == 3


def test_other_users_replay_and_export_are_404(client, auth, game, django_user_model):
    play(auth, game)
    client.force_login(django_user_model.objects.create_user(username="stranger", password="x"))
    assert page(client, game).status_code == 404
    assert client.get(f"/sudoku/api/export/?game={game.pk}").status_code == 404
    everything = client.get("/sudoku/api/export/?from=2000-01-01&to=2100-01-01").json()
    assert everything["games"] == []


# ---- С7-5: frames and marks ------------------------------------------------------------------------------

def test_replay_frames_match_events(auth, game):
    count = play(auth, game)
    response = page(auth, game)
    assert response.status_code == 200
    frames, events = response.context["frames"], as_dicts(game)
    assert len(frames) == count + 1 == len(events) + 1
    assert frames[0]["v"] == REF_GIVENS and frames[0]["t_ms"] == 0 and frames[-1]["v"] == REF_SOLUTION
    for k, frame in enumerate(frames):                         # the board and the notes at any moment
        state = replay(REF_GIVENS, events, upto=k)
        assert (frame["v"], frame["n"]) == (state["v"], state["n"]), k
    assert [frame["t_ms"] for frame in frames[1:]] == [e.t_ms for e in stored(game)]
    assert frames[2]["n"][B] == 0b100 and frames[3]["n"][B] == 0 and frames[1]["cell"] == A
    html = response.content.decode()
    assert 'id="sdk-replay-slider"' in html and f'max="{count}"' in html
    assert 'id="sdk-replay-prev"' in html and 'id="sdk-replay-next"' in html


def test_replay_shows_errors(auth, game):
    play(auth, game)
    response = page(auth, game)
    frames, findings = response.context["frames"], response.context["findings"]
    assert [frame["w"] for frame in frames[:5]] == [[], [A], [A], [A], []]      # wrong digits are marked, frame by frame
    assert all(frame["w"] == [] for frame in frames[5:])
    errors = [f for f in findings if f["type"] == "error"]
    assert len(errors) == 1 and errors[0]["cell"] == "с1к2" and errors[0]["digit"] == wrong_digit(A)
    assert errors[0]["frame"] == 1 and errors[0]["fixed_after_s"] == 10
    assert all(0 <= f["frame"] < len(frames) for f in findings)
    html = response.content.decode()
    assert errors[0]["text"] in html and 'data-frame="1"' in html
    assert response.context["metrics"]["errors"] == 1 and "Скачать JSON" in html


def test_replay_marks_follow_the_time_of_the_finding(auth, game):
    """A stall is marked where it began: on the frame of the last event before the silence."""
    rest = solving_events(start=2, skip=[A])
    post(auth, game, ev(1, "place", A, int(REF_SOLUTION[A]), t_ms=1_000),
         *[dict(e, t_ms=200_000 + e["seq"] * 1000) for e in rest], ev(2 + len(rest), "complete", t_ms=400_000))
    findings = page(auth, game).context["findings"]
    stall = next(f for f in findings if f["type"] == "stall")
    assert stall["t_ms"] == 1_000 and stall["frame"] == 1


# ---- when the analysis is computed -------------------------------------------------------------------------

def test_analysis_is_not_computed_inside_the_completing_request(auth, game):
    play(auth, game)
    assert not SudokuAnalysis.objects.exists()                  # the player does not wait for it
    auth.get("/sudoku/")                                        # the pages that show it compute what is missing
    row = SudokuAnalysis.objects.get(game=game)
    assert row.version == analysis.VERSION and row.metrics["errors"] == 1 and row.findings


def test_analysis_recomputed_on_new_version(auth, game, monkeypatch):
    play(auth, game)
    first = services.ensure_analysis(game)
    calls = []
    real = analysis.analyze
    monkeypatch.setattr(analysis, "analyze", lambda *args: calls.append(1) or real(*args))
    assert services.ensure_analysis(game).pk == first.pk and calls == []        # the same version: kept as it is
    monkeypatch.setattr(analysis, "VERSION", analysis.VERSION + 1)
    again = services.ensure_analysis(game)
    assert calls == [1] and again.pk == first.pk and again.version == analysis.VERSION
    assert SudokuAnalysis.objects.count() == 1
    services.ensure_analyses(game.user)
    assert calls == [1]


def test_analysis_uses_the_thresholds_of_the_settings(auth, game, settings):
    play(auth, game)                                            # the mistake stayed for 10 s
    settings.SUDOKU_ANALYSIS = {"stall_s": 45, "miss_s": 60, "idle_s": 20, "slip_s": 30}
    metrics = services.ensure_analysis(game).metrics
    assert (metrics["slips"], metrics["errors"]) == (1, 0)


def test_unfinished_game_gets_no_analysis(auth, game):
    post(auth, game, ev(1, "place", A, wrong_digit(A)))
    assert services.ensure_analysis(game) is None
    services.ensure_analyses(game.user)
    auth.get("/sudoku/")
    assert not SudokuAnalysis.objects.exists()


# ---- С6-4: export ----------------------------------------------------------------------------------------

def test_export_game_and_date_range(auth, game):
    count = play(auth, game)
    response = auth.get(f"/sudoku/api/export/?game={game.pk}")
    assert response.status_code == 200 and "attachment" in response["Content-Disposition"]
    data = response.json()
    assert data["status"] == "ok" and len(data["games"]) == 1
    one = data["games"][0]
    assert (one["id"], one["level"], one["status"]) == (game.pk, "expert", "completed")
    assert (one["givens"], one["solution"], one["assisted"]) == (REF_GIVENS, REF_SOLUTION, False)
    assert one["active_ms"] == game.active_ms and one["started_at"] and one["finished_at"]
    assert len(one["events"]) == count
    assert one["events"][0] == {"seq": 1, "t_ms": 5000, "type": "place", "cell": A, "digit": wrong_digit(A),
                                "payload": stored(game)[0].payload}
    assert one["analysis"]["version"] == analysis.VERSION and one["analysis"]["metrics"]["errors"] == 1
    assert [f["type"] for f in one["analysis"]["findings"]].count("error") == 1

    day = timezone.localdate(game.finished_at, services.zone())
    span = auth.get(f"/sudoku/api/export/?from={day}&to={day}").json()
    assert [g["id"] for g in span["games"]] == [game.pk] and span["games"][0] == one
    before = day - timedelta(days=1)
    assert auth.get(f"/sudoku/api/export/?from={before}&to={before}").json()["games"] == []
    for bad in ("", "?from=2026-12-01", "?from=yesterday&to=2026-12-02", "?game=abc", "?from=2026-12-05&to=2026-12-01"):
        assert auth.get(f"/sudoku/api/export/{bad}").status_code == 400, bad


def test_export_excludes_unfinished(auth, game, player):
    play(auth, game)
    make_puzzle(relabel(REF_GIVENS), relabel(REF_SOLUTION), "easy")
    second = services.start_game(player, "easy")
    post(auth, second, ev(1, "place", A, 5))
    assert second.status == "active" and SudokuGame.objects.filter(user=player).count() == 2
    span = auth.get("/sudoku/api/export/?from=2000-01-01&to=2100-01-01")
    assert [g["id"] for g in span.json()["games"]] == [game.pk]
    assert relabel(REF_SOLUTION) not in span.content.decode()
    assert auth.get(f"/sudoku/api/export/?game={second.pk}").status_code == 403


def test_export_range_uses_the_local_day(auth, game, settings):
    """A game finished at 23:30 UTC belongs to the next day in Bucharest."""
    play(auth, game)
    SudokuGame.objects.filter(pk=game.pk).update(finished_at=timezone.now().replace(
        year=2026, month=12, day=1, hour=23, minute=30))
    assert auth.get("/sudoku/api/export/?from=2026-12-01&to=2026-12-01").json()["games"] == []
    assert len(auth.get("/sudoku/api/export/?from=2026-12-02&to=2026-12-02").json()["games"]) == 1


def test_export_is_json_serialisable_and_small_enough(auth, game):
    play(auth, game)
    body = auth.get(f"/sudoku/api/export/?game={game.pk}").content
    assert json.loads(body) and len(body) < 200_000
