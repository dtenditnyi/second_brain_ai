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

FLAGS = ("highlight_errors", "check_board", "reveal_cell", "next_step", "auto_notes")      # hints: need the main switch
COMFORTS = ("auto_remove_notes", "auto_complete")             # conveniences: on by default, no main switch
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


def enable(user, *flags, master=True, **comforts):
    """Turn hint kinds on in the user's sudoku settings (`master` = the main switch).

    The conveniences keep their value (on by default) unless named: `enable(user, auto_complete=False)`.
    """
    from sudoku.models import SudokuSettings
    SudokuSettings.objects.update_or_create(
        user=user, defaults={"hints_enabled": master, **{flag: flag in flags for flag in FLAGS}, **comforts})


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


# ---- Stages 4–5: finished games straight in the database, a local «GitHub» for the vault ------------------
import itertools  # noqa: E402

_variants = itertools.count(1)
_order = []


def variant(k):
    """The k-th relabelling of the reference grid: another valid puzzle with the same logic."""
    table = str.maketrans("123456789", "".join(next(itertools.islice(itertools.permutations("123456789"), k, None))))
    return REF_GIVENS.translate(table), REF_SOLUTION.translate(table)


def solver_order():
    """Empty cells of the reference grid in the order the logic solver fills them."""
    if not _order:
        from sudoku.engine.solver import solve_logic
        _order.extend(cell_ for step in solve_logic(REF_GIVENS).steps for cell_, _digit in step.placements)
    return _order


def finished_game(user, finished_at, level="expert", seconds=600, status="completed", assisted=False, wrong=0, slow=0):
    """A finished game with its events: right digits in the solver's order, spread evenly over `seconds`.

    `wrong` — that many digits are first put wrong and fixed 5 s later; `slow` — seconds of silence before the
    first digit (a stall, and the simple moves of the start become misses); an abandoned game stops half-way.
    """
    from sudoku.game import replay
    from sudoku.models import SudokuEvent, SudokuGame
    givens, solution = variant(next(_variants))
    puzzle = make_puzzle(givens, solution, level)
    cells = solver_order() if status == "completed" else solver_order()[:len(solver_order()) // 2]
    step = max(1, (seconds - slow - 5 * wrong) * 1000 // (len(cells) + 1))
    events, t = [], slow * 1000
    if assisted:
        events.append({"type": "hint", "cell": None, "digit": None, "t_ms": t, "payload": {"kind": "check_board", "wrong_cells": []}})
    for n, i in enumerate(cells):
        t += step
        if n < wrong:
            events.append({"type": "place", "cell": i, "digit": int(solution[i]) % 9 + 1, "t_ms": t, "payload": {}})
            t += 5000
            events.append({"type": "erase", "cell": i, "digit": None, "t_ms": t, "payload": {}})
            t += 1
        events.append({"type": "place", "cell": i, "digit": int(solution[i]), "t_ms": t, "payload": {}})
    events.append({"type": "complete" if status == "completed" else "abandon", "cell": None, "digit": None,
                   "t_ms": seconds * 1000, "payload": {}})
    game = SudokuGame.objects.create(user=user, puzzle=puzzle, status=status, finished_at=finished_at,
                                     active_ms=seconds * 1000, assisted=assisted, last_seq=len(events),
                                     state=replay(givens, events))
    SudokuEvent.objects.bulk_create(SudokuEvent(game=game, seq=n, **event) for n, event in enumerate(events, 1))
    return game


@pytest.fixture
def vault(player, tmp_path, monkeypatch, isolated_vault):
    """The player's Obsidian vault: a local bare repository in the place of GitHub. → path of the «remote»."""
    return connect_vault(player, tmp_path, monkeypatch)


def connect_vault(user, tmp_path, monkeypatch, name="remote.git"):
    import git
    from core import git_sync, vault_writer
    from tests import vault_helpers
    monkeypatch.setattr(git_sync, "Repo", git.Repo)
    monkeypatch.setattr(vault_writer, "Repo", git.Repo)
    remote = vault_helpers.make_remote(tmp_path, name=name)
    user.settings.github_repo_url = str(remote)
    user.settings.save()
    return remote


def remote_files(remote):
    from tests.vault_helpers import git
    return set(git(remote, "ls-tree", "-r", "--name-only", "main").stdout.splitlines())
