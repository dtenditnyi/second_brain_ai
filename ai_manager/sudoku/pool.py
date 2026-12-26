"""The stock of ready puzzles: a file in the repository plus background generation.

Generating a hard grid takes time, so a game never waits for it: puzzles come from the database,
the database is filled from `data/pool.json` and topped up by the scheduler.
"""
import json
import time
from pathlib import Path

from .engine import generator
from .engine.solver import LEVELS
from .models import SudokuPuzzle

POOL_FILE = Path(__file__).resolve().parent / "data" / "pool.json"
POOL_MIN = 30          # free puzzles kept per level
FIELDS = ("solution", "level", "rating", "hardest_technique", "technique_counts")


def _save(puzzle):
    _, created = SudokuPuzzle.objects.get_or_create(givens=puzzle["givens"], defaults={k: puzzle[k] for k in FIELDS})
    return created


def load_pool(path=POOL_FILE):
    """Load the bundled puzzles; puzzles already in the database are left alone. Returns how many were added."""
    return sum(_save(puzzle) for puzzle in json.loads(Path(path).read_text(encoding="utf-8")))


def free_puzzles():
    """Puzzles nobody has been given yet."""
    return SudokuPuzzle.objects.filter(sudokugame__isnull=True)


def drop_outdated():
    """Delete the free puzzles that no longer look like their level (`generator.fits`). Returns how many.
    A puzzle that was given to a game — finished or not — is never touched."""
    old = [pk for pk, givens, level in free_puzzles().values_list("pk", "givens", "level") if not generator.fits(givens, level)]
    free_puzzles().filter(pk__in=old).delete()
    return len(old)


def free_counts():
    counts = dict.fromkeys(LEVELS, 0)
    for level in free_puzzles().values_list("level", flat=True):
        counts[level] += 1
    return counts


def fill_pool(minimum=POOL_MIN, seconds=60):
    """Generate until every level has `minimum` free puzzles or the time is up. Returns {level: added}."""
    need = {level: minimum - count for level, count in free_counts().items() if count < minimum}
    added = dict.fromkeys(need, 0)
    for puzzle in generator.fill(need, deadline=time.monotonic() + seconds):
        if _save(puzzle):
            added[puzzle["level"]] += 1
    return added
