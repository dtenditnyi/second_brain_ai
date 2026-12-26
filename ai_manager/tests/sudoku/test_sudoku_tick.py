"""manage.py sudoku_tick — the scheduler's round: stock of puzzles, analyses, the weekly report when it is due."""
import os
import subprocess
import sys
from datetime import date, datetime, timedelta, timezone as tz
from pathlib import Path

import pytest
import yaml
from django.core.management import call_command

from core.vault_writer import VaultError
from sudoku import pool, reports
from sudoku.models import SudokuAnalysis, SudokuPuzzle, SudokuWeeklyReport
from tests.sudoku.conftest import connect_vault, finished_game, remote_files
from tests.vault_helpers import remote_log

pytestmark = pytest.mark.django_db
ROOT = Path(__file__).resolve().parents[3]
WEEK, NEXT = date(2026, 12, 21), date(2026, 12, 28)
NOTE = "02 - Areas/Games/Sudoku/Судоку — неделя 2026-W52.md"


def at(day, hour=12, minute=0):
    """A moment of December 2026 by the Bucharest clock (UTC+2)."""
    return datetime(2026, 12, day, hour, minute, tzinfo=tz.utc) - timedelta(hours=2)


@pytest.fixture(autouse=True)
def quiet_pool(monkeypatch):
    """The report tests do not wait for puzzle generation; the pool has its own test below."""
    monkeypatch.setattr(pool, "POOL_MIN", 0)
    reports._failed.clear()


def tick(monkeypatch, now):
    monkeypatch.setattr(reports, "_now", lambda: now)
    call_command("sudoku_tick")


def spy(monkeypatch, fail=None):
    calls = []
    real = reports.vault_apply

    def wrapper(user, *args, **kwargs):
        calls.append(user.username)
        if fail and user.username in fail:
            raise VaultError("offline", "нет сети")
        return real(user, *args, **kwargs)
    monkeypatch.setattr(reports, "vault_apply", wrapper)
    return calls


# ---- С5-5: the stock ---------------------------------------------------------------------------------------

def test_tick_fills_pool(monkeypatch):
    monkeypatch.setattr(pool, "POOL_MIN", 30)
    assert not SudokuPuzzle.objects.exists()
    call_command("sudoku_tick")                                # an empty database gets the bundled puzzles
    assert SudokuPuzzle.objects.count() == 200 and min(pool.free_counts().values()) >= 30
    keep = list(SudokuPuzzle.objects.filter(level="easy").values_list("pk", flat=True)[:29])
    SudokuPuzzle.objects.filter(level="easy").exclude(pk__in=keep).delete()
    budgets = []
    real = pool.fill_pool
    monkeypatch.setattr(pool, "fill_pool", lambda minimum, seconds: budgets.append(seconds) or real(minimum, seconds))
    call_command("sudoku_tick")                                # below the minimum → generated, within the time limit
    assert budgets == [10] and pool.free_counts()["easy"] >= 30
    call_command("sudoku_tick")
    assert budgets == [10]                                     # enough again: no generation at all


def test_tick_computes_missing_analyses(player):
    game = finished_game(player, at(22), wrong=1)
    call_command("sudoku_tick")
    assert SudokuAnalysis.objects.get(game=game).metrics["errors"] == 1


# ---- С8-1: when the report is written -----------------------------------------------------------------------

def test_report_due_only_after_sunday_20_bucharest(player, vault, monkeypatch):
    finished_game(player, at(22))
    for now in (at(23, 20, 0), at(26, 23, 0), at(27, 19, 59)):
        tick(monkeypatch, now)
        assert NOTE not in remote_files(vault), now
    tick(monkeypatch, at(27, 20, 0))
    assert NOTE in remote_files(vault)
    assert SudokuWeeklyReport.objects.get().week_start == WEEK


def test_missed_sunday_report_is_created_later(player, vault, monkeypatch):
    finished_game(player, at(22))
    finished_game(player, at(29))                               # the week that is still going on gets no note yet
    tick(monkeypatch, at(30, 9, 0))                             # the server was off on Sunday
    assert NOTE in remote_files(vault) and not any("W53" in path for path in remote_files(vault))
    assert [row.week_start for row in SudokuWeeklyReport.objects.all()] == [WEEK]


def test_tick_does_not_touch_vault_when_unchanged(player, vault, monkeypatch):
    finished_game(player, at(22))
    calls = spy(monkeypatch)
    tick(monkeypatch, at(27, 20, 0))
    assert calls == ["player"] and len(remote_log(vault)) == 2
    for minute in (1, 2, 3):
        tick(monkeypatch, at(27, 20, minute))
    assert calls == ["player"] and len(remote_log(vault)) == 2    # no lock, no pull, no commit
    finished_game(player, at(27, 21))                           # a game played after the report
    tick(monkeypatch, at(27, 22, 0))
    assert calls == ["player", "player"] and len(remote_log(vault)) == 3
    assert SudokuWeeklyReport.objects.get().metrics["games"] == 2
    tick(monkeypatch, at(29, 10, 0))                            # next week: the old report is still the same
    assert calls == ["player", "player"]


def test_tick_puts_the_link_back_under_claudes_text(player, vault, monkeypatch, tmp_path):
    from core import notes_service
    from tests.vault_helpers import remote_file
    finished_game(player, at(22))
    tick(monkeypatch, at(27, 20, 0))
    first = remote_file(vault, NOTE, tmp_path)
    assert first.rstrip().endswith("## 🤖 Разбор Claude\n\n🔗 [[Игры (MOC)]]")       # the section is empty until Claude writes
    notes_service.append_to_note(player, NOTE, "Меньше пропусков, чем неделю назад.")   # what Claude does over MCP
    tick(monkeypatch, at(27, 20, 1))                            # the numbers are the same, the order is not
    text = remote_file(vault, NOTE, tmp_path)
    assert text.rstrip().endswith("Меньше пропусков, чем неделю назад.\n\n🔗 [[Игры (MOC)]]")
    assert text.count("🔗 [[Игры (MOC)]]") == 1 and text.split("## 🤖 Разбор Claude")[0] == first.split("## 🤖 Разбор Claude")[0]
    commits = len(remote_log(vault))
    tick(monkeypatch, at(27, 20, 2))
    assert len(remote_log(vault)) == commits and remote_file(vault, NOTE, tmp_path) == text


@pytest.mark.parametrize("heading", [None, "🤖 Разбор Claude"])
def test_tick_keeps_what_claude_appends_with_connector_v2(player, vault, monkeypatch, tmp_path, heading):
    """After the merge with connector v2, append_to_note writes before the «🔗» line or under a heading."""
    from core import notes_service
    from tests.vault_helpers import remote_file
    finished_game(player, at(22))
    tick(monkeypatch, at(27, 20, 0))
    first = remote_file(vault, NOTE, tmp_path)
    notes_service.append_to_note(player, NOTE, "Меньше пропусков, чем неделю назад.", before_moc=True, heading=heading)
    tick(monkeypatch, at(27, 20, 1))
    text = remote_file(vault, NOTE, tmp_path)
    assert text.rstrip().endswith("Меньше пропусков, чем неделю назад.\n\n🔗 [[Игры (MOC)]]")
    assert text.count("🔗 [[Игры (MOC)]]") == 1 and text.split("## 🤖 Разбор Claude")[0] == first.split("## 🤖 Разбор Claude")[0]
    commits = len(remote_log(vault))
    tick(monkeypatch, at(27, 20, 2))
    assert len(remote_log(vault)) == commits and remote_file(vault, NOTE, tmp_path) == text


def test_failing_analysis_does_not_stop_the_reports(player, vault, monkeypatch):
    from sudoku import services
    finished_game(player, at(22))

    def crash(*args, **kwargs):
        raise RuntimeError("boom")
    monkeypatch.setattr(services.analysis, "analyze", crash)
    tick(monkeypatch, at(27, 20, 0))                            # the round goes on and the note is written
    assert NOTE in remote_files(vault) and SudokuWeeklyReport.objects.get().metrics["not_analysed"] == 1


def test_tick_is_idempotent(player, vault, monkeypatch):
    for day in (22, 23, 24):
        finished_game(player, at(day))
    tick(monkeypatch, at(27, 20, 0))
    seen = (remote_log(vault), SudokuWeeklyReport.objects.count(), SudokuAnalysis.objects.count(), SudokuPuzzle.objects.count())
    updated = SudokuWeeklyReport.objects.get().updated_at
    tick(monkeypatch, at(27, 20, 0))
    tick(monkeypatch, at(27, 20, 1))
    assert seen == (remote_log(vault), 1, 3, SudokuPuzzle.objects.count())
    assert SudokuWeeklyReport.objects.get().updated_at == updated


def test_one_users_failure_does_not_stop_others(player, vault, tmp_path, monkeypatch, django_user_model, capsys):
    other = django_user_model.objects.create_user(username="other", password="x")
    remote = connect_vault(other, tmp_path, monkeypatch, name="other.git")
    nobody = django_user_model.objects.create_user(username="novault", password="x")
    for user in (player, other, nobody):
        finished_game(user, at(22))
    calls = spy(monkeypatch, fail={"other"})
    tick(monkeypatch, at(27, 20, 0))                            # does not raise
    assert sorted(calls) == ["other", "player"]                 # no vault → not even tried
    assert NOTE in remote_files(vault) and NOTE not in remote_files(remote)
    assert [row.user for row in SudokuWeeklyReport.objects.all()] == [player]
    assert "other" in capsys.readouterr().err


def test_vault_failure_backs_off(player, vault, monkeypatch):
    finished_game(player, at(22))
    calls = spy(monkeypatch, fail={"player"})
    tick(monkeypatch, at(27, 20, 0))
    tick(monkeypatch, at(27, 20, 1))
    tick(monkeypatch, at(27, 20, 14))
    assert calls == ["player"]                                  # not every minute
    tick(monkeypatch, at(27, 20, 16))
    assert calls == ["player", "player"] and not SudokuWeeklyReport.objects.exists()


# ---- П5: one light process ------------------------------------------------------------------------------------

def test_loop_runs_in_one_process(player, monkeypatch):
    from sudoku.management.commands import sudoku_tick
    rounds, naps = [], []
    monkeypatch.setattr(sudoku_tick.Command, "_once", lambda self: rounds.append(1))
    monkeypatch.setattr(sudoku_tick.time, "sleep", naps.append)
    call_command("sudoku_tick", loop=60, max_iterations=3)
    assert rounds == [1, 1, 1] and naps == [60, 60]


def test_loop_survives_a_failed_round(monkeypatch, capsys):
    from sudoku.management.commands import sudoku_tick
    rounds = []

    def once(self):
        rounds.append(1)
        raise RuntimeError("boom")
    monkeypatch.setattr(sudoku_tick.Command, "_once", once)
    monkeypatch.setattr(sudoku_tick.time, "sleep", lambda seconds: None)
    call_command("sudoku_tick", loop=1, max_iterations=2)
    assert rounds == [1, 1] and "boom" in capsys.readouterr().err


LIGHT = ["sudoku.management.commands.sudoku_tick", "sudoku.reports", "sudoku.services", "sudoku.mcp_tools"]


def test_light_imports():
    """The scheduler must not load the embedding model: no torch, no rag_engine, no views in the process."""
    code = ("import django, sys, importlib; django.setup(); [importlib.import_module(m) for m in sys.argv[1:]]; "
            "print([m for m in ('torch', 'core.rag_engine', 'core.views', 'sudoku.views', 'llama_index') if m in sys.modules])")
    out = subprocess.run([sys.executable, "-c", code, *LIGHT], cwd=ROOT / "ai_manager", capture_output=True, text=True,
                         env={**os.environ, "DJANGO_SETTINGS_MODULE": "ai_manager.settings_test"})
    assert out.returncode == 0 and out.stdout.strip() == "[]", out.stdout + out.stderr
    from sudoku.management.commands.sudoku_tick import Command
    assert Command.requires_system_checks == []                 # the checks would import the URLconf → core.views
    for module in LIGHT:
        source = (ROOT / "ai_manager" / (module.replace(".", "/") + ".py")).read_text(encoding="utf-8")
        assert "reverse(" not in source and "django.urls" not in source, module


def test_compose_has_sudoku_scheduler():
    compose = yaml.safe_load((ROOT / "docker-compose.yml").read_text(encoding="utf-8"))
    service = compose["services"]["sudoku-scheduler"]
    assert service["command"] == ["scheduler", "sudoku_tick"]
    assert service["depends_on"] == compose["services"]["scheduler"]["depends_on"]
    assert compose["services"]["scheduler"]["command"] == ["scheduler", "sync_tasks", "--all", "--if-stale"]   # untouched
