"""Sudoku pages: levels on the page itself, site theme only, nothing from the old app."""
import re
from pathlib import Path

import pytest

from sudoku.models import SudokuGame
from tests.sudoku.conftest import (EMPTY, REF_GIVENS, REF_SOLUTION, ev, finished_game, make_puzzle, post, relabel,
                                   solving_events)

pytestmark = pytest.mark.django_db
ROOT = Path(__file__).resolve().parents[2]
TEMPLATES = sorted((ROOT / "templates" / "sudoku").glob("*.html"))
SCRIPTS = sorted((ROOT / "static" / "js").glob("sudoku_*.js"))


def test_home_offers_five_levels(auth, ref_puzzle):
    html = auth.get("/sudoku/").content.decode()
    assert re.findall(r'data-level="(\w+)"[^>]*>([^<]+)<', html) == [
        ("easy", "Лёгкий"), ("medium", "Средний"), ("hard", "Сложный"), ("expert", "Эксперт"), ("master", "Мастер")]
    assert html.count('action="/sudoku/new/"') == 5 and 'name="confirm"' not in html and "sdk-continue" not in html
    assert 'aria-current="page"><span aria-hidden="true">🔢</span> Судоку' in html          # the sidebar item is active


def test_sidebar_has_sudoku_item_on_other_pages(auth):
    html = auth.get("/settings/").content.decode()
    assert 'href="/sudoku/"' in html and "🔢</span> Судоку" in html


def test_level_is_not_in_site_settings(auth):
    html = auth.get("/settings/").content.decode()
    block = html.split('id="sudoku-settings"', 1)[1].split("</section>", 1)[0]
    assert "data-level" not in html and "Эксперт" not in block and "уровень" not in block.lower()


def test_home_continue_history_stats_links(auth, game, player):
    html = auth.get("/sudoku/").content.decode()
    assert f'id="sdk-continue" class="btn btn-solid min-h-11" href="/sudoku/game/{game.pk}/"' in html
    assert html.count(f'name="confirm" value="{game.pk}"') == 5 and html.count("data-confirm=") == 5
    assert "Законченных партий пока нет" in html
    post(auth, game, *solving_events(), ev(59, "complete", t_ms=754000))
    make_puzzle(relabel(REF_GIVENS), relabel(REF_SOLUTION))
    auth.post("/sudoku/new/", {"level": "expert"})
    second = SudokuGame.objects.get(status="active")
    post(auth, second, ev(1, "abandon", t_ms=61000))
    html = auth.get("/sudoku/").content.decode()
    history = html.split('id="sdk-history"', 1)[1].split("</ul>", 1)[0]
    assert history.count("<li") == 2 and history.index("Брошена") < history.index("Решена")      # newest first
    assert "12:34" in history and "1:01" in history and "Эксперт" in history
    assert "sdk-continue" not in html and "с подсказками" not in history


def test_history_and_replay_show_the_time_of_sudoku_tz(auth, player, settings):
    """A game finished at 10:02 UTC was played at 12:02 in Bucharest; the site itself stays in UTC."""
    from datetime import datetime, timezone
    assert settings.TIME_ZONE == "UTC" and settings.SUDOKU_TZ == "Europe/Bucharest"
    winter = finished_game(player, datetime(2026, 12, 26, 10, 2, tzinfo=timezone.utc))
    summer = finished_game(player, datetime(2026, 7, 1, 21, 30, tzinfo=timezone.utc))        # +3 h: already the next day
    home = auth.get("/sudoku/").content.decode()
    assert "26.12.2026 12:02" in home and "02.07.2026 00:30" in home and "26.12.2026 10:02" not in home
    replay = auth.get(f"/sudoku/game/{winter.pk}/replay/").content.decode()
    assert "26.12.2026 12:02" in replay and "26.12.2026 10:02" not in replay
    assert "02.07.2026 00:30" in auth.get(f"/sudoku/game/{summer.pk}/replay/").content.decode()


def test_finished_game_page_redirects(auth, game):
    post(auth, game, ev(1, "abandon"))
    response = auth.get(f"/sudoku/game/{game.pk}/")
    assert response.status_code == 302 and response["Location"].startswith("/sudoku/")


def test_game_page_is_a_shell_with_versioned_assets(auth, game):
    html = auth.get(f"/sudoku/game/{game.pk}/").content.decode()
    assert html.count('class="sdk-cell"') == 81 and html.count('class="sdk-digit"') == 9
    assert re.search(r'src="/static/js/sudoku_game\.js\?v=[0-9a-f]{10}"', html)
    assert re.search(r'href="/static/css/styles\.css\?v=[0-9a-f]{10}"', html)
    top, actions = html.split('id="sdk-top"', 1)[1].split('id="sdk-board"', 1)[0], html.split('id="sdk-actions"', 1)[1]
    assert "Сдаться" in top and "Новая игра" in top and "sdk-pause" in top and "sdk-timer" in top
    assert re.findall(r'id="(sdk-\w+)" class="sdk-action"', actions) == ["sdk-undo", "sdk-redo", "sdk-erase", "sdk-notes"]
    assert "Сдаться" not in actions and "Новая игра" not in actions and "Подсказ" not in actions


FORBIDDEN = ("сердеч", "жизн", "монет", "магазин", "бомб", "реклам", "уведомлен", "достижен", "очков", "очки",
             "heart", "lives", "coin", "shop", "bomb", "streak", "notification", "achievement", "advert",
             "попыт", "серия", "серии", "серию", "подряд")


def test_no_lives_coins_ads_streaks():
    files = TEMPLATES + SCRIPTS
    assert len(files) >= 6
    for path in files:
        text = path.read_text(encoding="utf-8").lower()
        for word in FORBIDDEN:
            assert word not in text, f"{path.name}: {word}"


def sdk_css():
    css = (ROOT / "static" / "css" / "input.css").read_text(encoding="utf-8")
    block = css.split("SUDOKU", 1)[1]
    assert block.count(".sdk-") > 20
    return block


def test_css_uses_theme_tokens_only():
    block = re.sub(r"/\*.*?\*/", "", sdk_css(), flags=re.S)
    assert not re.findall(r"#[0-9a-fA-F]{3,8}\b", block), "hard-coded colour"
    assert not re.findall(r"\b(rgb|rgba|hsl|hsla|oklch)\(", block), "hard-coded colour"
    assert not re.findall(r"font-family", block), "the site font only"
    for token in ("--active-accent", "--text-primary", "--text-muted", "--border-strong", "--danger"):
        assert token in block
    built = (ROOT / "static" / "css" / "styles.css").read_text(encoding="utf-8")
    for name in (".sdk-board", ".sdk-cell", ".sdk-note", ".sdk-pad", ".sdk-digit", ".sdk-action", ".sdk-cover"):
        assert name in built, f"{name}: rebuild styles.css"


def test_inline_scripts_have_nonce():
    for path in TEMPLATES:
        html = path.read_text(encoding="utf-8")
        for tag in re.findall(r"<script\b[^>]*>", html):
            assert "src=" in tag or "nonce=" in tag, f"{path.name}: {tag}"
        assert not re.findall(r"\son[a-z]+\s*=", html), f"{path.name}: inline handler"
        assert not re.findall(r"""(src|href)=["']https?://""", html), f"{path.name}: external resource"
        assert "javascript:" not in html
    for path in SCRIPTS:
        source = path.read_text(encoding="utf-8")
        assert "eval(" not in source and "new Function" not in source and "https://" not in source and "http://" not in source
