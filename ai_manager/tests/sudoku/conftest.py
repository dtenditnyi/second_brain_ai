"""Sudoku tests reuse the e2e fixtures (live server users, logged-in page), like tests/acceptance."""
from tests.e2e.conftest import browser_errors, e2e_user, logged_page  # noqa: F401

# The owner's game of 25.12 (docs/specs/sudoku.md, section 5): givens, solution, and the position where
# singles + locked candidates + naked subsets up to 4 + X-Wing + Swordfish get stuck.
REF_GIVENS = "900000010004009800000000007506003000030800602000020004063090400090300000000008001"
REF_SOLUTION = "958734216674219853312685947526473189439851672781926534863197425195342768247568391"
REF_STUCK = "900000210004209800002000947526003189439800672000926534063090400090300700240068391"


def cell(name):
    """«с3к7» → index 0..80."""
    return (int(name[1]) - 1) * 9 + int(name[3]) - 1


import json  # noqa: E402
from pathlib import Path  # noqa: E402

import pytest  # noqa: E402

POOL_FILE = Path(__file__).resolve().parents[2] / "sudoku" / "data" / "pool.json"


@pytest.fixture(scope="session")
def pool_solved():
    """Every bundled puzzle with its logic solution — solved once for all pool and soundness tests."""
    from sudoku.engine.solver import solve_logic
    return [(puzzle, solve_logic(puzzle["givens"])) for puzzle in json.loads(POOL_FILE.read_text(encoding="utf-8"))]


# ---- Stage 2: games over the HTTP API -------------------------------------------------------------
from tests.conftest import PASSWORD  # noqa: E402

FLAGS = ("highlight_errors", "check_board", "reveal_cell", "next_step", "auto_notes", "auto_remove_notes")
EMPTY = [i for i, ch in enumerate(REF_GIVENS) if ch == "0"]


def make_puzzle(givens=REF_GIVENS, solution=REF_SOLUTION, level="expert"):
    from sudoku.models import SudokuPuzzle
    return SudokuPuzzle.objects.create(givens=givens, solution=solution, level=level, rating=100,
                                       hardest_technique="w_wing", technique_counts={"w_wing": 1})


def relabel(grid, a="1", b="2"):
    """The same puzzle with two digits swapped: another valid grid with other givens."""
    return grid.translate(str.maketrans(a + b, b + a))


@pytest.fixture
def ref_puzzle(db):
    return make_puzzle()


@pytest.fixture
def player(db, django_user_model):
    return django_user_model.objects.create_user(username="player", password=PASSWORD)


@pytest.fixture
def auth(client, player):
    client.force_login(player)
    return client


@pytest.fixture
def game(player, ref_puzzle):
    from sudoku import services
    return services.start_game(player, "expert")


def enable(user, *flags, master=True):
    """Turn hint kinds on in the user's sudoku settings (`master` = the main switch)."""
    from sudoku.models import SudokuSettings
    SudokuSettings.objects.update_or_create(
        user=user, defaults={"hints_enabled": master, **{flag: flag in flags for flag in FLAGS}})


def ev(seq, type, cell=None, digit=None, t_ms=None, **payload):
    return {"seq": seq, "t_ms": seq * 1000 if t_ms is None else t_ms, "type": type, "cell": cell, "digit": digit,
            "payload": payload}


def post(client, game, *events):
    return client.post(f"/sudoku/api/games/{game.pk}/events/", data=json.dumps({"events": list(events)}),
                       content_type="application/json")


def wrong_digit(i):
    return int(REF_SOLUTION[i]) % 9 + 1


def solving_events(start=1, skip=(), cells=None):
    """`place` events that fill every empty cell of the reference grid with the right digit."""
    cells = [i for i in (EMPTY if cells is None else cells) if i not in skip]
    return [ev(start + n, "place", i, int(REF_SOLUTION[i])) for n, i in enumerate(cells)]


def stored(game):
    from sudoku.models import SudokuEvent
    return list(SudokuEvent.objects.filter(game=game).order_by("seq"))
