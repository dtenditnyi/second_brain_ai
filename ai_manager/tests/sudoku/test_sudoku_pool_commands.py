import pytest
from django.core.management import call_command

from sudoku import pool
from sudoku.engine.solver import LEVELS
from sudoku.models import SudokuPuzzle

pytestmark = pytest.mark.django_db


def test_load_pool_is_idempotent(capsys):
    call_command("sudoku_load_pool")
    first = SudokuPuzzle.objects.count()
    assert first >= 200 and all(count >= 30 for count in pool.free_counts().values())
    call_command("sudoku_load_pool")
    assert SudokuPuzzle.objects.count() == first
    assert "added 0 puzzle(s)" in capsys.readouterr().out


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
    assert "generated" in capsys.readouterr().out


def test_fill_pool_stops_at_the_time_budget():
    assert pool.fill_pool(minimum=1, seconds=0) == dict.fromkeys(LEVELS, 0)
    assert SudokuPuzzle.objects.count() == 0


def test_givens_are_unique():
    from django.db import IntegrityError, transaction
    SudokuPuzzle.objects.create(givens="1" * 81, solution="2" * 81, level="easy", hardest_technique="x")
    with pytest.raises(IntegrityError), transaction.atomic():
        SudokuPuzzle.objects.create(givens="1" * 81, solution="3" * 81, level="hard", hardest_technique="y")
