import random
import time

from sudoku.engine import generator
from sudoku.engine.brute import count_solutions, solve
from sudoku.engine.solver import grade


def check(puzzle, level):
    assert puzzle["level"] == level
    assert count_solutions(puzzle["givens"]) == 1 and solve(puzzle["givens"]) == puzzle["solution"]
    graded = grade(puzzle["givens"])
    assert graded == {k: puzzle[k] for k in ("level", "hardest_technique", "rating", "technique_counts")}


def test_easy_needs_only_box_singles():
    puzzle = generator.generate("easy", random.Random(11))
    check(puzzle, "easy")
    assert set(puzzle["technique_counts"]) == {"hidden_single_box"}
    assert puzzle == generator.generate("easy", random.Random(11))         # same seed → same grid


def test_medium_needs_a_line_or_naked_single_and_nothing_harder():
    puzzle = generator.generate("medium", random.Random(12))
    check(puzzle, "medium")
    assert set(puzzle["technique_counts"]) & {"hidden_single_line", "naked_single"}
    assert set(puzzle["technique_counts"]) <= {"hidden_single_box", "hidden_single_line", "naked_single"}


def test_free_digging_gives_unique_logic_solvable_grids_of_the_harder_levels():
    made = [generator.make(random.Random(seed)) for seed in range(40)]
    made = [puzzle for puzzle in made if puzzle]
    assert len(made) >= 20 and {p["level"] for p in made} >= {"hard", "master"}
    for puzzle in made:
        check(puzzle, puzzle["level"])


def test_rule_digging_gives_the_asked_level():
    for level, seed in (("hard", 21), ("expert", 5)):
        puzzle = generator.generate(level, random.Random(seed), deadline=time.monotonic() + 60)
        check(puzzle, level)


def test_generate_gives_up_at_the_deadline():
    assert generator.generate("master", random.Random(1), deadline=time.monotonic() - 1) is None


def test_fill_yields_exactly_what_is_needed():
    made = list(generator.fill({"easy": 2, "medium": 1, "hard": 0}, random.Random(13)))
    assert sorted(p["level"] for p in made) == ["easy", "easy", "medium"]
    assert len({p["givens"] for p in made}) == 3
    assert list(generator.fill({"master": 1}, random.Random(1), deadline=time.monotonic() - 1)) == []


def test_unsolvable_by_logic_is_thrown_away(monkeypatch):
    monkeypatch.setattr(generator, "grade", lambda givens: None)
    assert generator.make(random.Random(3)) is None
