"""Puzzle generator: a random full grid, then digits are removed while the puzzle stays valid.

Every puzzle has exactly one solution and is solvable by the logic solver alone; its level is the
level of the hardest technique the solver needed. Run as a script to build the pool file:

    python -m sudoku.engine.generator --seed 1 --seconds 600 --need easy=40,medium=40,hard=40,expert=40,master=40
"""
import random
import time

from .brute import count_solutions, random_solution
from .solver import LEVELS, TECHNIQUES, grade, solve_logic

# Every level but the last is dug under a rule «stay solvable by techniques up to this level»: a random
# minimal grid almost never needs only box singles, and lands on «expert» about once in 300 tries.
_DIG_RULE = {LEVELS[n]: {t.id for t in TECHNIQUES if t.level <= n} for n in range(len(LEVELS) - 1)}


def _dig(solution, rng, allowed=None):
    """Remove digits in random order. With `allowed` the grid must stay solvable by those techniques
    (which also proves the solution is unique); without it only uniqueness is kept."""
    puzzle = list(solution)
    order = list(range(81))
    rng.shuffle(order)
    for i in order:
        saved, puzzle[i] = puzzle[i], "0"
        text = "".join(puzzle)
        ok = solve_logic(text, allowed).solved if allowed else count_solutions(text) == 1
        if not ok:
            puzzle[i] = saved
    return "".join(puzzle)


def make(rng, rule=None):
    """One graded puzzle as a dict, or None when the dug grid is not solvable by logic."""
    solution = random_solution(rng)
    givens = _dig(solution, rng, _DIG_RULE.get(rule))
    graded = grade(givens)
    return {"givens": givens, "solution": solution, **graded} if graded else None


def generate(level, rng=None, deadline=None):
    """A puzzle of exactly this level, or None when `deadline` (time.monotonic) passes first."""
    rng = rng or random.Random()
    while deadline is None or time.monotonic() < deadline:
        puzzle = make(rng, level)
        if puzzle and puzzle["level"] == level:
            return puzzle
    return None


def fill(need, rng=None, deadline=None):
    """Yield puzzles until every level in `need` ({level: count}) is covered or the deadline passes.

    Digging for one level often lands on another, so a grid is kept whenever its level is still needed.
    """
    rng = rng or random.Random()
    need = {level: count for level, count in need.items() if count > 0}
    while need and (deadline is None or time.monotonic() < deadline):
        puzzle = make(rng, rng.choice(sorted(need)))
        if puzzle and need.get(puzzle["level"]):
            need[puzzle["level"]] -= 1
            if not need[puzzle["level"]]:
                del need[puzzle["level"]]
            yield puzzle


def main(argv=None):
    import argparse
    import json
    parser = argparse.ArgumentParser(description="Generate graded sudoku puzzles as JSON lines.")
    parser.add_argument("--seed", type=int, default=None)
    parser.add_argument("--seconds", type=float, default=600)
    parser.add_argument("--need", default=",".join(f"{level}=40" for level in LEVELS))
    args = parser.parse_args(argv)
    need = {name: int(count) for name, count in (part.split("=") for part in args.need.split(","))}
    started = last = time.monotonic()
    for puzzle in fill(need, random.Random(args.seed), started + args.seconds):
        now = time.monotonic()
        print(json.dumps({**puzzle, "seconds": round(now - last, 2)}), flush=True)
        last = now


if __name__ == "__main__":
    main()
