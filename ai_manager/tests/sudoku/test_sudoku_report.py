"""The weekly report: which week a game belongs to, what the note says, how it gets into the vault."""
import ast
from datetime import date, datetime, timedelta, timezone as tz
from pathlib import Path

import pytest

from core import notes_service
from sudoku import reports
from sudoku.models import SudokuWeeklyReport
from tests.sudoku.conftest import connect_vault, finished_game, remote_files
from tests.vault_helpers import remote_file, remote_log

pytestmark = pytest.mark.django_db
WEEK = date(2026, 12, 21)                                       # Monday of 2026-W52; Bucharest is UTC+2 in winter
NOTE = "02 - Areas/Games/Sudoku/Судоку — неделя 2026-W52.md"
HEADINGS = ["## 1. Партии", "## 2. Время", "## 3. Ошибки и пропуски", "## 4. Техники", "## 5. Главные пропуски",
            "## 6. Интересные партии", "## 🤖 Разбор Claude"]


def at(day, hour=12, minute=0):
    """A moment of December 2026 by the Bucharest clock."""
    return datetime(2026, 12, day, hour, minute, tzinfo=tz.utc) - timedelta(hours=2)


def three_games(user):
    return [finished_game(user, at(22), seconds=600), finished_game(user, at(23), "easy", seconds=300, wrong=2),
            finished_game(user, at(24), seconds=900, slow=200)]


def note(remote, tmp_path, path=NOTE):
    return remote_file(remote, path, tmp_path)


# ---- С8-1: the week ----------------------------------------------------------------------------------------

def test_week_is_monday_to_sunday_in_bucharest():
    assert reports.week_start(at(21, 0, 0)) == WEEK == reports.week_start(at(27, 23, 59))
    assert reports.week_start(at(20, 23, 59)) == date(2026, 12, 14)
    assert reports.week_start(at(28, 0, 0)) == date(2026, 12, 28)
    late_utc = datetime(2026, 12, 27, 22, 30, tzinfo=tz.utc)      # Sunday evening in UTC is already Monday in Bucharest
    assert reports.week_start(late_utc) == date(2026, 12, 28)


def test_week_label_uses_iso_year():
    monday = reports.week_start(datetime(2027, 1, 1, 12, tzinfo=tz.utc))
    assert monday == date(2026, 12, 28) and reports.week_label(monday) == "2026-W53"
    assert reports.note_path(monday) == "02 - Areas/Games/Sudoku/Судоку — неделя 2026-W53.md"
    assert reports.week_label(date(2027, 1, 4)) == "2027-W01"


def test_game_belongs_to_week_of_finish(player):
    game = finished_game(player, at(28, 0, 30))                   # started on Sunday, finished after midnight
    type(game).objects.filter(pk=game.pk).update(started_at=at(27, 23, 40))
    assert reports.week_metrics(player, WEEK)["games"] == 0
    assert reports.week_metrics(player, date(2026, 12, 28))["games"] == 1


# ---- С8-2, С8-3, G9: the note in the vault -------------------------------------------------------------------

def test_report_created_in_temp_vault(player, vault, tmp_path):
    three_games(player)
    assert reports.write_weekly_report(player, WEEK) == NOTE
    text = note(vault, tmp_path)
    assert text.startswith("---\ntags: [games]\n") and "type: report" in text.split("---")[1]
    assert "# 🔢 Судоку — неделя 2026-W52" in text and "21.12–27.12" in text
    assert text.rstrip("\n").splitlines()[-1] == "🔗 [[Игры (MOC)]]"
    row = SudokuWeeklyReport.objects.get(user=player, week_start=WEEK)
    assert row.note_path == NOTE and row.metrics == reports.week_metrics(player, WEEK) and row.metrics["games"] == 3


def test_report_folder_setting(player, vault, tmp_path, settings):
    settings.SUDOKU_REPORT_FOLDER = "09 - Test/Судоку"
    three_games(player)
    path = reports.write_weekly_report(player, WEEK)
    assert path == "09 - Test/Судоку/Судоку — неделя 2026-W52.md" and "## 1. Партии" in note(vault, tmp_path, path)


def test_report_lands_in_the_folder_as_it_is_spelled_in_the_vault(player, vault, tmp_path):
    """Connector v2 rule (no case twins): on the Linux server «Games» next to «games» would be two folders."""
    from tests.vault_helpers import clone, commit_and_push
    commit_and_push(clone(vault, tmp_path / "phone"), "02 - Areas/games/Sudoku/Правила.md", "x")
    three_games(player)
    reports.write_weekly_report(player, WEEK)
    assert NOTE.replace("Games", "games") in remote_files(vault) and NOTE not in remote_files(vault)
    assert reports._link_is_last(player, WEEK)
    notes_service.append_to_note(player, NOTE, "Разбор.")       # after the link, as an old client would
    assert not reports._link_is_last(player, WEEK)


def test_report_goes_through_vault_writer(player, vault, monkeypatch):
    three_games(player)
    calls = []
    real = reports.vault_apply
    monkeypatch.setattr(reports, "vault_apply", lambda user, *a, **k: calls.append(user) or real(user, *a, **k))
    reports.write_weekly_report(player, WEEK)
    assert calls == [player]
    assert remote_log(vault)[0][1].startswith("sudoku: ")
    tree = ast.parse(Path(reports.__file__).read_text(encoding="utf-8"))
    names = {a.name.split(".")[0] for n in ast.walk(tree) if isinstance(n, ast.Import) for a in n.names} | \
            {(n.module or "").split(".")[0] for n in ast.walk(tree) if isinstance(n, ast.ImportFrom)}
    assert not names & {"git", "subprocess", "os", "shutil"}      # no git and no files of its own


def test_only_weekly_note_is_written(player, vault, tmp_path):
    before = remote_files(vault)
    old = {path: note(vault, tmp_path, path) for path in before}
    three_games(player)
    reports.write_weekly_report(player, WEEK)
    assert remote_files(vault) - before == {NOTE} and before <= remote_files(vault)
    assert all(note(vault, tmp_path, path) == text for path, text in old.items())
    text = note(vault, tmp_path)
    assert "с1к" not in text.split("## 5.")[0]                   # no moves of the games, only the summary
    assert len(remote_log(vault)) == 2                           # the seed and one commit of the report


# ---- С8-4: what the note says --------------------------------------------------------------------------------

def test_report_sections_and_size(player, vault, tmp_path, settings):
    settings.SUDOKU_SITE_URL = "https://brain.example"
    for day in range(14, 21):                                    # the week before: something to compare with
        finished_game(player, at(day), seconds=700)
    games = [finished_game(player, at(21 + n % 7, 8 + n), level, seconds=400 + 60 * n, wrong=n % 3, slow=100 * (n % 2),
                           assisted=n == 5, status="abandoned" if n == 7 else "completed")
             for n, level in enumerate(["easy", "medium", "hard", "expert", "master"] * 3)]
    reports.write_weekly_report(player, WEEK)
    text = note(vault, tmp_path)
    places = [text.index(heading) for heading in HEADINGS]
    assert places == sorted(places)
    assert len(text.encode("utf-8")) < 8500
    parts = {heading: text.split(heading)[1].split("\n## ")[0] for heading in HEADINGS}
    assert "Всего: 15" in parts[HEADINGS[0]] and "брошено 1" in parts[HEADINGS[0]]
    for name in ("Лёгкий", "Средний", "Сложный", "Эксперт", "Мастер"):
        assert name in parts[HEADINGS[0]]
    assert "Среднее" in parts[HEADINGS[1]] and "Лучшее" in parts[HEADINGS[1]]
    assert "прошлой неделей" in parts[HEADINGS[1]] and "4 недели" in parts[HEADINGS[1]]
    metrics = reports.week_metrics(player, WEEK)
    assert metrics["errors"] > 0 and f"Ошибок: {metrics['errors']}" in parts[HEADINGS[2]]
    assert f"пропусков: {metrics['misses']}" in parts[HEADINGS[2]].lower() and "затупов" in parts[HEADINGS[2]].lower()
    assert "(предположительно)" in parts[HEADINGS[3]] or "предположительно" in parts[HEADINGS[3]]
    top = [line for line in parts[HEADINGS[4]].splitlines() if line.startswith("- ")]
    assert 1 <= len(top) <= 5 and all("`" in line for line in top)                 # each with its 81-character position
    links = [line for line in parts[HEADINGS[5]].splitlines() if "https://brain.example/sudoku/game/" in line]
    assert 1 <= len(links) <= 3 and all("/replay/" in line for line in links)
    assert any(f"/sudoku/game/{game.pk}/replay/" in text for game in games)

    settings.SUDOKU_SITE_URL = ""                                # no address of the site: the path as plain text
    finished_game(player, at(27, 9))
    reports.write_weekly_report(player, WEEK)
    text = note(vault, tmp_path)
    assert "https://" not in text and "/sudoku/game/" in text.split(HEADINGS[5])[1]


def test_assisted_games_reported_separately(player, vault, tmp_path):
    finished_game(player, at(21), seconds=600)
    finished_game(player, at(22), seconds=800)
    finished_game(player, at(23), seconds=100, assisted=True)
    metrics = reports.week_metrics(player, WEEK)
    assert (metrics["clean"]["games"], metrics["assisted"]["games"]) == (2, 1)
    assert (metrics["clean"]["avg_s"], metrics["clean"]["best_s"]) == (700, 600)   # the hinted 100 s are not «the best»
    assert (metrics["assisted"]["avg_s"], metrics["assisted"]["best_s"]) == (100, 100)
    assert metrics["hints"] == {"check_board": 1}
    reports.write_weekly_report(player, WEEK)
    text = note(vault, tmp_path)
    assert "Без подсказок: 2" in text and "С подсказками: 1" in text
    assert "10:00" in text.split("## 2. Время")[1].split("## 3.")[0] and "1:40" in text


def test_hinted_games_do_not_mix_into_mistakes_and_misses(player, vault, tmp_path):
    finished_game(player, at(21), seconds=600)
    finished_game(player, at(22), seconds=800)
    finished_game(player, at(23), seconds=900, assisted=True, wrong=3, slow=200)
    metrics = reports.week_metrics(player, WEEK)
    assert (metrics["errors"], metrics["misses"], metrics["stalls"], metrics["no_error_games"]) == (0, 0, 0, 2)
    assert metrics["top_misses"] == [] and metrics["stuck_techniques"] == {}
    assert metrics["assisted"]["errors"] == 3 and metrics["assisted"]["misses"] >= 1 and metrics["assisted"]["stalls"] >= 1
    reports.write_weekly_report(player, WEEK)
    text = note(vault, tmp_path)
    part = text.split("## 3. Ошибки и пропуски")[1].split("## 4.")[0]
    assert "Ошибок: 0" in part and "Партий без ошибок: 2 из 2" in part
    assert f"С подсказками (отдельно): ошибок 3 · пропусков {metrics['assisted']['misses']}" in part
    assert "Пропусков не найдено." in text.split("## 5. Главные пропуски")[1].split("## 6.")[0]


# ---- С8-5: few games, no games, a second run -------------------------------------------------------------------

def test_less_than_three_games(player, vault, tmp_path):
    for day in range(14, 21):
        finished_game(player, at(day))
    finished_game(player, at(22))
    finished_game(player, at(23))
    reports.write_weekly_report(player, WEEK)
    text = note(vault, tmp_path)
    assert "мало данных" in text.lower()
    assert "прошлой неделей" not in text and "4 недели" not in text      # no conclusions about progress
    assert all(heading in text for heading in HEADINGS)


def test_zero_games_creates_no_note(player, vault, tmp_path):
    finished_game(player, at(14))                                 # another week
    assert reports.write_weekly_report(player, WEEK) is None
    assert NOTE not in remote_files(vault) and len(remote_log(vault)) == 1
    assert not SudokuWeeklyReport.objects.exists()


def test_rerun_keeps_claude_section(player, vault, tmp_path):
    three_games(player)
    reports.write_weekly_report(player, WEEK)
    notes_service.append_to_note(player, NOTE, "Ты стал реже пропускать скрытые одиночки.\n\n- совет: смотри квадраты")
    finished_game(player, at(26))
    reports.write_weekly_report(player, WEEK)
    text = note(vault, tmp_path)
    assert "Всего: 4" in text and "Всего: 3" not in text         # the numbers are new
    tail = text.split("## 🤖 Разбор Claude")[1]
    assert "Ты стал реже пропускать скрытые одиночки." in tail and "- совет: смотри квадраты" in tail
    assert text.count("🔗 [[Игры (MOC)]]") == 1 and text.rstrip("\n").endswith("🔗 [[Игры (MOC)]]")
    assert text.count("## 🤖 Разбор Claude") == 1 and text.count("# 🔢 Судоку") == 1
    reports.write_weekly_report(player, WEEK)                    # and once more: nothing is lost, nothing doubles
    assert note(vault, tmp_path) == text


def test_unfinished_game_is_not_in_the_report(player, vault, tmp_path):
    from sudoku import services
    from tests.sudoku.conftest import make_puzzle
    three_games(player)
    make_puzzle()
    services.start_game(player, "expert")
    assert reports.week_metrics(player, reports.week_start(datetime.now(tz.utc)))["games"] in (0, 3)
    assert reports.week_metrics(player, WEEK)["games"] == 3


def test_report_of_a_user_without_vault_is_skipped(player):
    three_games(player)
    assert reports.write_weekly_report(player, WEEK) is None and not SudokuWeeklyReport.objects.exists()


def test_each_user_gets_only_own_games(player, vault, tmp_path, django_user_model, monkeypatch):
    other = django_user_model.objects.create_user(username="other", password="x")
    remote = connect_vault(other, tmp_path, monkeypatch, name="other.git")
    three_games(player)
    finished_game(other, at(22))
    reports.write_weekly_report(other, WEEK)
    assert "Всего: 1" in note(remote, tmp_path) and reports.week_metrics(player, WEEK)["games"] == 3
