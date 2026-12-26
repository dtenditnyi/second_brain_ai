import pytest
from django.core.management import call_command

from sudoku import pool
from sudoku.engine.solver import LEVELS
from sudoku.engine import generator
from sudoku.models import SudokuEvent, SudokuGame, SudokuPuzzle
from tests.sudoku.conftest import REF_GIVENS, REF_SOLUTION, make_puzzle, variant

pytestmark = pytest.mark.django_db


def test_load_pool_is_idempotent(capsys):
    call_command("sudoku_load_pool")
    first = SudokuPuzzle.objects.count()
    assert first >= 200 and all(count >= 30 for count in pool.free_counts().values())
    call_command("sudoku_load_pool")
    assert SudokuPuzzle.objects.count() == first
    assert "added 0 puzzle(s)" in capsys.readouterr().out


def test_load_pool_replace_swaps_unplayed_old_puzzles_and_keeps_played_ones(capsys, django_user_model):
    """Deploy of the new stock: free puzzles of the old look (22–28 givens on easy/medium/hard) go, the new ones
    come; a puzzle that was given to a game stays with its game and events, whatever it looks like."""
    user = django_user_model.objects.create_user(username="owner", password="x")
    old_free = [make_puzzle(*variant(n), level) for n, level in enumerate(("easy", "medium", "hard"), 1)]
    old_expert = make_puzzle(*variant(4), "expert")             # 23 givens are fine for expert: stays
    played = make_puzzle(REF_GIVENS, REF_SOLUTION, "easy")      # the first game from the phone
    game = SudokuGame.objects.create(user=user, puzzle=played, status="completed", state={})
    SudokuEvent.objects.create(game=game, seq=1, t_ms=5, type="complete")
    current = make_puzzle(*variant(5), "medium")                # an unfinished game is «played» too
    SudokuGame.objects.create(user=django_user_model.objects.create_user(username="other", password="x"),
                              puzzle=current, status="paused", state={})

    call_command("sudoku_load_pool")                            # without the flag nothing is removed
    assert SudokuPuzzle.objects.filter(pk__in=[p.pk for p in old_free]).count() == 3
    assert "removed" not in capsys.readouterr().out

    call_command("sudoku_load_pool", "--replace")
    out = capsys.readouterr().out
    assert "removed 3 outdated" in out and "added 0 puzzle(s)" in out
    assert not SudokuPuzzle.objects.filter(pk__in=[p.pk for p in old_free]).exists()
    assert SudokuPuzzle.objects.filter(pk__in=[played.pk, current.pk, old_expert.pk]).count() == 3
    assert SudokuGame.objects.count() == 2 and SudokuEvent.objects.filter(game=game).count() == 1
    free = pool.free_puzzles()
    assert all(generator.fits(p.givens, p.level) for p in free) and all(count >= 40 for count in pool.free_counts().values())

    call_command("sudoku_load_pool", "--replace")               # safe to repeat
    assert "removed 0 outdated" in capsys.readouterr().out and SudokuGame.objects.count() == 2


def test_fill_pool_reaches_minimum(capsys):
    pool.load_pool()
    SudokuPuzzle.objects.filter(level="easy").delete()
    keep = list(SudokuPuzzle.objects.filter(level="medium").values_list("pk", flat=True)[:1])
    SudokuPuzzle.objects.filter(level="medium").exclude(pk__in=keep).delete()
    call_command("sudoku_fill_pool", "--min", "2", "--seconds", "120")
    counts = pool.free_counts()
    assert counts["easy"] == 2 and counts["medium"] == 2
    assert all(counts[level] >= 2 for level in LEVELS)
    easy = SudokuPuzzle.objects.filter(level="easy").first()
    assert set(easy.technique_counts) == {"hidden_single_box"} and len(easy.solution) == 81
    assert all(generator.fits(p.givens, p.level) for p in SudokuPuzzle.objects.all())
    assert "generated" in capsys.readouterr().out


def test_fill_pool_stops_at_the_time_budget():
    assert pool.fill_pool(minimum=1, seconds=0) == dict.fromkeys(LEVELS, 0)
    assert SudokuPuzzle.objects.count() == 0


def test_givens_are_unique():
    from django.db import IntegrityError, transaction
    SudokuPuzzle.objects.create(givens="1" * 81, solution="2" * 81, level="easy", hardest_technique="x")
    with pytest.raises(IntegrityError), transaction.atomic():
        SudokuPuzzle.objects.create(givens="1" * 81, solution="3" * 81, level="hard", hardest_technique="y")
