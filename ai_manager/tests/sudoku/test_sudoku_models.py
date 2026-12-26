"""Stage 2 tables (docs/specs/sudoku.md, section 6)."""
import pytest
from django.db import IntegrityError, transaction

from sudoku.models import SudokuAnalysis, SudokuEvent, SudokuGame, SudokuPuzzle, SudokuSettings, SudokuWeeklyReport
from tests.sudoku.conftest import FLAGS, REF_GIVENS, REF_SOLUTION, make_puzzle, relabel

pytestmark = pytest.mark.django_db


def fields(model):
    return {f.name for f in model._meta.get_fields()}


def test_tables_have_the_fields_of_section_6():
    assert {"givens", "solution", "level", "rating", "hardest_technique", "technique_counts", "created_at"} <= fields(SudokuPuzzle)
    assert {"user", "puzzle", "status", "started_at", "finished_at", "active_ms", "state", "settings", "assisted"} <= fields(SudokuGame)
    assert {"user", "hints_enabled", *FLAGS} <= fields(SudokuSettings)
    assert {"game", "seq", "t_ms", "type", "cell", "digit", "payload", "created_at"} <= fields(SudokuEvent)
    assert {"game", "version", "metrics", "findings"} <= fields(SudokuAnalysis)
    assert {"user", "week_start", "metrics", "note_path"} <= fields(SudokuWeeklyReport)
    assert {s for s, _ in SudokuGame._meta.get_field("status").choices} == {"active", "paused", "completed", "abandoned"}


def test_settings_default_all_off(player):
    settings = SudokuSettings.objects.create(user=player)
    assert settings.hints_enabled is False
    assert [getattr(settings, flag) for flag in FLAGS] == [False] * 6


def test_givens_unique(ref_puzzle):
    with pytest.raises(IntegrityError), transaction.atomic():
        make_puzzle()


def test_event_seq_unique_per_game(game):
    SudokuEvent.objects.create(game=game, seq=1, t_ms=0, type="pause")
    with pytest.raises(IntegrityError), transaction.atomic():
        SudokuEvent.objects.create(game=game, seq=1, t_ms=5, type="resume")


def test_one_unfinished_game_per_user(game, player):
    other = make_puzzle(relabel(REF_GIVENS), relabel(REF_SOLUTION))
    for status in ("active", "paused"):
        with pytest.raises(IntegrityError), transaction.atomic():
            SudokuGame.objects.create(user=player, puzzle=other, status=status, state={})
    game.status = "completed"
    game.save()
    SudokuGame.objects.create(user=player, puzzle=other, status="active", state={})


def test_puzzle_is_given_only_once(game, django_user_model):
    someone = django_user_model.objects.create_user(username="someone", password="x")
    with pytest.raises(IntegrityError), transaction.atomic():
        SudokuGame.objects.create(user=someone, puzzle=game.puzzle, status="active", state={})
