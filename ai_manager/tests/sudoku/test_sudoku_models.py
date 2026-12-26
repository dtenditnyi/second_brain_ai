"""Stage 2 tables (docs/specs/sudoku.md, section 6)."""
import pytest
from django.db import IntegrityError, transaction

from sudoku.models import SudokuAnalysis, SudokuEvent, SudokuGame, SudokuPuzzle, SudokuSettings, SudokuWeeklyReport
from tests.sudoku.conftest import COMFORTS, FLAGS, REF_GIVENS, REF_SOLUTION, make_puzzle, relabel

pytestmark = pytest.mark.django_db


def fields(model):
    return {f.name for f in model._meta.get_fields()}


def test_tables_have_the_fields_of_section_6():
    assert {"givens", "solution", "level", "rating", "hardest_technique", "technique_counts", "created_at"} <= fields(SudokuPuzzle)
    assert {"user", "puzzle", "status", "started_at", "finished_at", "active_ms", "state", "settings", "assisted"} <= fields(SudokuGame)
    assert {"user", "hints_enabled", *FLAGS, *COMFORTS} <= fields(SudokuSettings)
    assert {"game", "seq", "t_ms", "type", "cell", "digit", "payload", "created_at"} <= fields(SudokuEvent)
    assert {"game", "version", "metrics", "findings"} <= fields(SudokuAnalysis)
    assert {"user", "week_start", "metrics", "note_path"} <= fields(SudokuWeeklyReport)
    assert {s for s, _ in SudokuGame._meta.get_field("status").choices} == {"active", "paused", "completed", "abandoned"}


def test_settings_default_hints_off_comforts_on(player):
    settings = SudokuSettings.objects.create(user=player)
    assert settings.hints_enabled is False
    assert [getattr(settings, flag) for flag in FLAGS] == [False] * 5
    assert [getattr(settings, flag) for flag in COMFORTS] == [True] * 2      # conveniences, not hints


def test_migration_turns_auto_remove_notes_on_for_existing_settings(transactional_db, django_user_model):
    """Rows saved before the change had it off (the old default): the migration switches them on."""
    from django.db import connection
    from django.db.migrations.executor import MigrationExecutor
    executor = MigrationExecutor(connection)
    executor.migrate([("sudoku", "0004_weekly_report")])
    try:
        old = executor.loader.project_state([("sudoku", "0004_weekly_report")]).apps
        user = django_user_model.objects.create_user(username="early", password="x")
        old.get_model("sudoku", "SudokuSettings").objects.create(user_id=user.pk, hints_enabled=True, reveal_cell=True)
    finally:
        executor = MigrationExecutor(connection)
        executor.migrate(executor.loader.graph.leaf_nodes())
    row = SudokuSettings.objects.get(user=user)
    assert row.auto_remove_notes is True and row.auto_complete is True
    assert row.hints_enabled is True and row.reveal_cell is True and row.check_board is False   # the rest is untouched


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
