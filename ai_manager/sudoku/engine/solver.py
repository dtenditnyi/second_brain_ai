"""Logic solver: tries techniques from the simplest to the hardest, one step at a time.

The order and the level of each technique follow the table in docs/specs/sudoku.md, section 5.
"""
from collections import Counter, namedtuple

from . import chains, fish, intersections, singles, subsets, wings
from .grid import BIT, BOX, BOXES, COL, COLS, ROW, ROWS, Grid

LEVELS = ("easy", "medium", "hard", "expert", "master")
LEVEL_NAMES = {"easy": "Лёгкий", "medium": "Средний", "hard": "Сложный", "expert": "Эксперт", "master": "Мастер"}

Technique = namedtuple("Technique", "id fn level weight name")
TECHNIQUES = (
    Technique("hidden_single_box", singles.hidden_single_box, 0, 1, "Скрытая одиночка в квадрате"),
    Technique("hidden_single_line", singles.hidden_single_line, 1, 2, "Скрытая одиночка в строке или столбце"),
    Technique("naked_single", singles.naked_single, 1, 3, "Голая одиночка"),
    Technique("locked_candidates", intersections.locked_candidates, 2, 8, "Запертые кандидаты"),
    Technique("naked_pair", subsets.naked_pair, 2, 10, "Голая пара"),
    Technique("hidden_pair", subsets.hidden_pair, 2, 14, "Скрытая пара"),
    Technique("naked_triple", subsets.naked_triple, 3, 20, "Голая тройка"),
    Technique("hidden_triple", subsets.hidden_triple, 3, 28, "Скрытая тройка"),
    Technique("naked_quad", subsets.naked_quad, 3, 35, "Голая четвёрка"),
    Technique("hidden_quad", subsets.hidden_quad, 3, 45, "Скрытая четвёрка"),
    Technique("x_wing", fish.x_wing, 3, 40, "X-Wing"),
    Technique("swordfish", fish.swordfish, 4, 60, "Swordfish"),
    Technique("skyscraper", fish.skyscraper, 4, 55, "Skyscraper"),
    Technique("xy_wing", wings.xy_wing, 4, 60, "XY-Wing"),
    Technique("w_wing", wings.w_wing, 4, 65, "W-Wing"),
    Technique("xyz_wing", wings.xyz_wing, 4, 70, "XYZ-Wing"),
    Technique("simple_coloring", chains.simple_coloring, 4, 80, "Раскраска"),
    Technique("xy_chain", chains.xy_chain, 4, 100, "XY-цепочка"),
)
BY_ID = {t.id: t for t in TECHNIQUES}
ORDER = {t.id: n for n, t in enumerate(TECHNIQUES)}
SINGLES = ("hidden_single_box", "hidden_single_line", "naked_single")
ELIMINATORS = tuple(t for t in TECHNIQUES if t.id not in SINGLES)

Result = namedtuple("Result", "solved grid steps")


def technique_name(technique_id):
    return BY_ID[technique_id].name


def _grid(position):
    if isinstance(position, Grid):
        return position.copy()
    return Grid.from_string(position) if isinstance(position, str) else Grid(position)


def next_step(grid, techniques=None):
    """The simplest step available in this position (candidates as they are in `grid`), or None."""
    for technique in TECHNIQUES:
        if techniques is None or technique.id in techniques:
            step = technique.fn(grid)
            if step:
                return step
    return None


def solve_logic(position, techniques=None):
    """Solve without guessing. `techniques` limits the set (ids); the input is not modified."""
    grid = _grid(position)
    steps = []
    while not grid.solved():
        step = next_step(grid, techniques)
        if not step:
            break
        grid.apply(step)
        steps.append(step)
    return Result(grid.solved(), grid, steps)


def grade(givens):
    """Level, rating, hardest technique and counts — or None when logic alone does not solve the grid.

    The level is the level of the hardest technique needed; the rating also counts how often each one
    is needed. The number of empty cells plays no part.
    """
    result = solve_logic(givens)
    if not result.solved:
        return None
    counts = Counter(step.technique for step in result.steps)
    if not counts:                                            # a full grid: nothing to grade
        return None
    hardest = max(counts, key=ORDER.get)
    return {"level": LEVELS[BY_ID[hardest].level], "hardest_technique": hardest,
            "rating": sum(BY_ID[t].weight * n for t, n in counts.items()), "technique_counts": dict(counts)}


def _single_kind(grid, cell, digit):
    """Which single makes `digit` the answer for `cell` right now, simplest first; None if none does."""
    bit = BIT[digit]
    if not grid.cands[cell] & bit:
        return None
    if sum(1 for i in BOXES[BOX[cell]] if grid.cands[i] & bit) == 1:
        return "hidden_single_box"
    if (sum(1 for i in ROWS[ROW[cell]] if grid.cands[i] & bit) == 1
            or sum(1 for i in COLS[COL[cell]] if grid.cands[i] & bit) == 1):
        return "hidden_single_line"
    return "naked_single" if grid.cands[cell] == bit else None


def direct_singles(position):
    """Every digit that can be placed right now by a single: {(cell, digit): technique id}."""
    grid = _grid(position)
    found = {}
    for cell in range(81):
        for digit in range(1, 10):
            kind = _single_kind(grid, cell, digit)
            if kind:
                found[(cell, digit)] = kind
    return found


def justify(position, cell, digit):
    """The simplest technique that explains placing `digit` into `cell`, or None.

    A direct single explains itself. Otherwise eliminating techniques are applied (simplest first, no
    digit is placed) until the move becomes a single; the answer is the hardest of them. This is a guess
    about how a person could have reasoned, not a fact.
    """
    grid = _grid(position)
    kind = _single_kind(grid, cell, digit)
    if kind:
        return kind
    hardest = None
    while True:
        step = next((s for s in (t.fn(grid) for t in ELIMINATORS) if s), None)
        if not step:
            return None
        grid.apply(step)
        if hardest is None or ORDER[step.technique] > ORDER[hardest]:
            hardest = step.technique
        if _single_kind(grid, cell, digit):
            return hardest


def next_placement(position, techniques=None):
    """Next digit the solver would place: (cell, digit, key_step), or None.

    `key_step` is the hardest step of the chain that leads to it — the single itself when no
    elimination was needed. Used by the «Следующий шаг» hint.
    """
    grid = _grid(position)
    key = None
    while True:
        step = next_step(grid, techniques)
        if not step:
            return None
        if step.placements:
            cell, digit = step.placements[0]
            return cell, digit, key or step
        grid.apply(step)
        if key is None or ORDER[step.technique] > ORDER[key.technique]:
            key = step
