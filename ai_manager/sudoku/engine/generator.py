"""Puzzle generator: a random full grid, then digits are removed while the puzzle stays valid.

Every puzzle has exactly one solution and is solvable by the logic solver alone; its level is the
level of the hardest technique the solver needed. The easier levels also have their number of givens
(`GIVENS`): a grid dug to the minimum needs only singles too, but with 24 givens it is long and dull.
Run as a script to build the pool file:

    python -m sudoku.engine.generator --seed 1 --seconds 600 --need easy=40,medium=40,hard=40,expert=40,master=40
"""
import random
import time

from .brute import count_solutions, random_solution
from .solver import LEVELS, TECHNIQUES, grade, solve_logic

# Every level but the last is dug under a rule «stay solvable by techniques up to this level»: a random
# minimal grid almost never needs only box singles, and lands on «expert» about once in 300 tries.
_DIG_RULE = {LEVELS[n]: {t.id for t in TECHNIQUES if t.level <= n} for n in range(len(LEVELS) - 1)}
GIVENS = {"easy": (36, 40), "medium": (32, 35), "hard": (28, 31)}       # how many digits a grid starts with; the
ALL_DIGITS = ("easy", "medium")                                         # other levels are dug to the minimum. Here
                                                                        # no digit 1–9 is missing among the givens.


def fits(givens, level):
    """Does the grid look like its level: the number of givens and, on the easier levels, every digit among them."""
    low, high = GIVENS.get(level, (0, 81))
    return low <= 81 - givens.count("0") <= high and (level not in ALL_DIGITS or len(set(givens) - {"0"}) == 9)


def _dig(solution, rng, allowed=None, stop=0, keep_digits=False):
    """Remove digits in random order. With `allowed` the grid must stay solvable by those techniques
    (which also proves the solution is unique); without it only uniqueness is kept.
    Digging ends at `stop` givens; `keep_digits` never removes the last copy of a digit."""
    puzzle = list(solution)
    order = list(range(81))
    rng.shuffle(order)
    left = 81
    for i in order:
        if left == stop:
            break
        saved = puzzle[i]
        if keep_digits and puzzle.count(saved) == 1:
            continue
        puzzle[i] = "0"
        text = "".join(puzzle)
        if solve_logic(text, allowed).solved if allowed else count_solutions(text) == 1:
            left -= 1
        else:
            puzzle[i] = saved
    return "".join(puzzle)


def make(rng, rule=None):
    """One graded puzzle as a dict, or None when the dug grid is not solvable by logic or does not look like its level."""
    solution = random_solution(rng)
    stop = rng.randint(*GIVENS[rule]) if rule in GIVENS else 0
    givens = _dig(solution, rng, _DIG_RULE.get(rule), stop, rule in ALL_DIGITS)
    graded = grade(givens)
    return {"givens": givens, "solution": solution, **graded} if graded and fits(givens, graded["level"]) else None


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
