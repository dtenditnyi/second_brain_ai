import random
import time

from sudoku.engine import generator
from sudoku.engine.brute import count_solutions, solve
from sudoku.engine.solver import grade


GIVENS = {"easy": (36, 40), "medium": (32, 35), "hard": (28, 31)}       # the owner's ranges; expert and master: no bound


def check(puzzle, level):
    assert puzzle["level"] == level
    count = 81 - puzzle["givens"].count("0")
    low, high = GIVENS.get(level, (17, 81))
    assert low <= count <= high, (level, count)
    if level in ("easy", "medium"):
        assert set(puzzle["givens"]) == set("0123456789"), puzzle["givens"]      # no digit is missing among the givens
    assert generator.fits(puzzle["givens"], level)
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


def test_free_digging_gives_unique_logic_solvable_grids_of_the_hardest_levels():
    """Dug to the minimum without a rule: 22–28 givens, so only the levels without a lower bound can come out."""
    made = [generator.make(random.Random(seed)) for seed in range(40)]
    made = [puzzle for puzzle in made if puzzle]
    assert len(made) >= 5 and {p["level"] for p in made} <= {"hard", "expert", "master"} and "master" in {p["level"] for p in made}
    for puzzle in made:
        check(puzzle, puzzle["level"])
        assert puzzle["givens"].count("0") >= 81 - 30


def test_every_level_has_its_number_of_givens():
    """Easy 36–40, medium 32–35, hard 28–31 — and the level is still the hardest technique the solver needs."""
    rng = random.Random(2026)
    counts = {level: set() for level in GIVENS}
    for level in GIVENS:
        for _ in range(12):
            puzzle = generator.generate(level, rng, deadline=time.monotonic() + 120)
            check(puzzle, level)
            counts[level].add(81 - puzzle["givens"].count("0"))
    assert all(len(seen) > 1 for seen in counts.values()), counts        # a range, not one number


def test_fits_is_the_rule_of_the_level():
    easy = generator.generate("easy", random.Random(4))["givens"]
    assert generator.fits(easy, "easy") and not generator.fits(easy, "medium") and not generator.fits(easy, "hard")
    assert generator.fits(easy, "expert") and generator.fits(easy, "master")        # no bound there
    holes = [i for i, ch in enumerate(easy) if ch != "0"]
    fewer = "".join("0" if i in holes[:10] else ch for i, ch in enumerate(easy))    # 26–30 givens: too few for «easy»
    assert not generator.fits(fewer, "easy")
    digit = easy[holes[0]]
    assert not generator.fits(easy.replace(digit, "0"), "easy")                     # a digit is missing among the givens
    assert generator.fits("0" * 58 + "1" * 23, "master")                            # expert, master: as before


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
