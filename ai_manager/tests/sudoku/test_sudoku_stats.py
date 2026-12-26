"""The statistics page: levels, time, share of games without mistakes, misses, techniques — no scores, no awards."""
import re
from datetime import timedelta

import pytest
from django.utils import timezone

from sudoku import reports, services
from sudoku.models import SudokuAnalysis
from tests.sudoku.conftest import finished_game, make_puzzle

pytestmark = pytest.mark.django_db


def ago(days, hours=0):
    return timezone.now() - timedelta(days=days, hours=hours)


def page(client):
    response = client.get("/sudoku/stats/")
    assert response.status_code == 200
    return response.content.decode()


def test_stats_page_is_empty_without_games(auth):
    main = page(auth).split("<main", 1)[1].split("</main>", 1)[0]
    assert "Законченных партий пока нет" in main and "<svg" not in main and "<table" not in main


def test_stats_by_level_time_chart_and_shares(auth, player):
    finished_game(player, ago(3), "easy", seconds=300)
    finished_game(player, ago(2), "easy", seconds=200, wrong=2)
    finished_game(player, ago(1), "easy", seconds=400, slow=200)
    finished_game(player, ago(1), "expert", seconds=1500)
    finished_game(player, ago(0, 1), "expert", seconds=900, status="abandoned")
    html = page(auth)
    assert SudokuAnalysis.objects.count() == 5                   # the page computes what was missing
    data = reports.stats(player)
    easy, expert = data["all"]["clean"]["by_level"]["easy"], data["all"]["clean"]["by_level"]["expert"]
    assert (easy["games"], easy["completed"], easy["avg_s"], easy["best_s"]) == (3, 3, 300, 200)
    assert (expert["games"], expert["completed"], expert["avg_s"], expert["best_s"]) == (2, 1, 1500, 1500)
    rows = html.split('id="sdk-stats-levels"')[1].split("</table>")[0]
    easy_row = next(row for row in rows.split("<tr") if "Лёгкий" in row)
    assert "5:00" in easy_row and "3:20" in easy_row and "<svg" in easy_row         # average, best, the time chart
    assert easy_row.count("<circle") == 3                        # one point per solved game
    expert_row = next(row for row in rows.split("<tr") if "Эксперт" in row)
    assert "25:00" in expert_row
    assert "Мастер" not in rows                                  # no games — no row
    # 4 solved games, 3 of them without a mistake
    assert data["all"]["completed"] == 4 and data["all"]["no_error_games"] == 3
    assert "75%" in html and "Партий без ошибок" in html
    misses = data["all"]["misses"]
    assert misses >= 1 and "Пропусков на партию" in html and f"{misses / 5:.1f}".replace(".", ",") in html
    stuck = data["all"]["stuck_techniques"]
    assert stuck and "Где застревал" in html
    from sudoku.engine.solver import technique_name
    assert technique_name(max(stuck, key=stuck.get)) in html
    assert "Скачать JSON" in html and "/sudoku/api/export/?from=" in html


def test_a_game_the_analysis_fails_on_does_not_take_the_pages_down(auth, player, monkeypatch):
    finished_game(player, ago(2), "easy", seconds=300)
    good = SudokuAnalysis.objects.count()
    services.ensure_analyses(player)
    broken = finished_game(player, ago(1), "easy", seconds=200)

    def crash(*args, **kwargs):
        raise RuntimeError("boom")
    monkeypatch.setattr(services.analysis, "analyze", crash)
    assert auth.get("/sudoku/").status_code == 200
    html = page(auth)                                            # the other game is still counted
    data = reports.stats(player)["all"]
    assert data["games"] == 2 and data["not_analysed"] == 1 and data["clean"]["by_level"]["easy"]["best_s"] == 200
    assert SudokuAnalysis.objects.count() == good + 1 and not SudokuAnalysis.objects.filter(game=broken).exists()
    assert "Лёгкий" in html


def test_export_and_mcp_survive_absurd_dates(auth, player):
    finished_game(player, ago(1), "easy", seconds=300)
    response = auth.get("/sudoku/api/export/?from=0001-01-01&to=9999-12-31")
    assert response.status_code == 200 and len(response.json()["games"]) == 1
    from sudoku import mcp_tools
    assert mcp_tools.games(player, "0001-01-01", "9999-12-31")["count"] == 1


def test_clean_and_assisted_are_separate(auth, player):
    finished_game(player, ago(2), "hard", seconds=600)
    finished_game(player, ago(1), "hard", seconds=100, assisted=True)
    data = reports.stats(player)["all"]
    assert data["clean"]["by_level"]["hard"] == {"games": 1, "completed": 1, "avg_s": 600, "best_s": 600}
    assert data["assisted"]["by_level"]["hard"] == {"games": 1, "completed": 1, "avg_s": 100, "best_s": 100}
    html = page(auth)
    table = html.split('id="sdk-stats-levels"')[1].split("</table>")[0]
    row = next(row for row in table.split("<tr") if "Сложный" in row)
    cells = re.findall(r"<td[^>]*>(.*?)</td>", row, flags=re.S)
    assert "10:00" in cells[1] and "1:40" not in "".join(cells[:4])     # the clean columns know nothing of the hinted game
    assert "1:40" in "".join(cells[4:]) and "с подсказками" in html.lower()
    assert row.count("<circle") == 1                             # the chart is of clean games only


def test_mistakes_of_hinted_games_stay_out_of_clean_numbers(auth, player):
    finished_game(player, ago(2), "hard", seconds=600)
    finished_game(player, ago(1), "hard", seconds=900, assisted=True, wrong=3, slow=200)
    data = reports.stats(player)["all"]
    assert (data["errors"], data["misses"], data["stalls"], data["no_error_games"]) == (0, 0, 0, 1)
    assert data["top_misses"] == [] and data["stuck_techniques"] == {} and data["techniques"]
    hinted = data["assisted"]
    assert hinted["errors"] == 3 and hinted["misses"] >= 1 and hinted["stalls"] >= 1 and hinted["no_error_games"] == 0
    assert data["clean"]["errors"] == 0 and data["clean"]["no_error_games"] == 1
    html = page(auth)
    top = html.split('class="sdk-stats mb-6"')[1].split("</dl>")[0]
    assert "100%" in top and ">0,0<" in top                      # one clean solved game: no mistake, no miss
    quality = html.split('id="sdk-quality-title"')[1].split("</section>")[0]
    assert "без подсказок" in quality and re.search(r"<dt>Ошибки</dt><dd>0</dd>", quality)
    assert re.search(r"С подсказками \(отдельно\): ошибок 3\b", quality)
    week = reports.stats(player)["weeks"]
    assert sum(w["errors"] for w in week) == 0 and sum(w["assisted"]["errors"] for w in week) == 3


def test_stats_has_no_scores_or_awards(auth, player):
    finished_game(player, ago(1))
    html = page(auth).lower()
    main = html.split("<main", 1)[1].split("</main>", 1)[0]
    for word in (r"\bочк(и|ов|о)\b", "балл", "достижен", "награ", r"\bсери[яйи]\b", "streak", "рекорд", "уровень игрока",
                 "монет", "звёзд", "рейтинг"):
        assert not re.search(word, main), word


def test_stats_are_only_about_own_finished_games(auth, player, django_user_model):
    other = django_user_model.objects.create_user(username="other", password="x")
    finished_game(other, ago(1), "master", seconds=50)
    finished_game(player, ago(1), "easy", seconds=300)
    make_puzzle()
    services.start_game(player, "expert")                        # going on: not in the numbers
    data = reports.stats(player)["all"]
    assert data["games"] == 1 and list(data["clean"]["by_level"]) == ["easy"]
    html = page(auth)
    assert "Мастер" not in html.split('id="sdk-stats-levels"')[1].split("</table>")[0] and "0:50" not in html


def test_stats_weeks_compare_with_the_past(player):
    now = timezone.now()
    monday = reports.week_start(now)
    finished_game(player, now, seconds=600)
    finished_game(player, now - timedelta(days=7), seconds=900)
    data = reports.stats(player, weeks=4)
    assert [week["week"] for week in data["weeks"]] == [reports.week_label(monday - timedelta(days=7 * n)) for n in range(4)]
    assert [week["games"] for week in data["weeks"]] == [1, 1, 0, 0]
    assert data["weeks"][0]["clean"]["avg_s"] == 600 and data["weeks"][1]["clean"]["avg_s"] == 900


def test_home_links_to_stats(auth):
    assert 'href="/sudoku/stats/"' in auth.get("/sudoku/").content.decode()
