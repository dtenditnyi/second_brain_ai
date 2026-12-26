"""The bundled stock: 200+ generated grids, each with one solution, solvable without guessing, graded by the table."""
from collections import Counter

from sudoku.engine import generator
from sudoku.engine.brute import count_solutions, solve
from sudoku.engine.grid import Grid
from sudoku.engine.solver import BY_ID, LEVELS, ORDER


def test_pool_has_enough_puzzles_per_level_and_no_repeats(pool_solved):
    per_level = Counter(puzzle["level"] for puzzle, _ in pool_solved)
    assert set(per_level) == set(LEVELS) and min(per_level.values()) >= 40, per_level
    assert len(pool_solved) >= 200
    assert len({puzzle["givens"] for puzzle, _ in pool_solved}) == len(pool_solved)


def test_every_pool_puzzle_has_exactly_one_solution(pool_solved):
    for puzzle, _ in pool_solved:
        givens, solution = puzzle["givens"], puzzle["solution"]
        assert len(givens) == len(solution) == 81 and "0" not in solution
        assert all(g in ("0", s) for g, s in zip(givens, solution))
        assert count_solutions(givens) == 1 and solve(givens) == solution


def test_every_pool_puzzle_is_solved_by_logic_and_its_level_matches_the_table(pool_solved):
    for puzzle, result in pool_solved:
        assert result.solved and result.grid.to_string() == puzzle["solution"], puzzle["givens"]
        counts = Counter(step.technique for step in result.steps)
        hardest = max(counts, key=ORDER.get)
        assert puzzle["hardest_technique"] == hardest and puzzle["technique_counts"] == dict(counts)
        assert puzzle["level"] == LEVELS[BY_ID[hardest].level], puzzle["givens"]
        assert puzzle["rating"] == sum(BY_ID[t].weight * n for t, n in counts.items())
        if puzzle["level"] == "easy":
            assert set(counts) == {"hidden_single_box"}
        if puzzle["level"] == "medium":
            assert set(counts) <= {"hidden_single_box", "hidden_single_line", "naked_single"}


def test_no_step_of_any_technique_contradicts_the_solution(pool_solved):
    used = Counter()
    for puzzle, result in pool_solved:
        solution = [int(ch) for ch in puzzle["solution"]]
        grid = Grid.from_string(puzzle["givens"])
        for step in result.steps:
            used[step.technique] += 1
            for cell, digit in step.placements:
                assert solution[cell] == digit, (step.technique, puzzle["givens"])
                assert grid.has(cell, digit)
            for cell, digit in step.eliminations:
                assert solution[cell] != digit, (step.technique, puzzle["givens"], step.explanation)
                assert grid.has(cell, digit), (step.technique, "eliminates a candidate that is not there")
            grid.apply(step)
    # the stock exercises the whole ladder, not just singles
    # (swordfish and hidden quads are too rare to show up in 200 grids; their own test files cover them)
    assert {"locked_candidates", "naked_pair", "hidden_pair", "naked_triple", "x_wing", "skyscraper", "xy_wing",
            "w_wing", "xy_chain"} <= set(used), used


def test_every_pool_puzzle_has_the_number_of_givens_of_its_level(pool_solved):
    """Easy 36–40 givens, medium 32–35, hard 28–31 (expert and master are dug to the minimum, as before);
    on easy and medium every digit 1–9 is among the givens."""
    ranges = {"easy": (36, 40), "medium": (32, 35), "hard": (28, 31), "expert": (17, 30), "master": (17, 30)}
    seen = {level: set() for level in LEVELS}
    for puzzle, _ in pool_solved:
        givens, level = puzzle["givens"], puzzle["level"]
        count = 81 - givens.count("0")
        low, high = ranges[level]
        assert low <= count <= high, (level, count, givens)
        if level in ("easy", "medium"):
            assert set(givens) == set("0123456789"), (level, givens)
        assert generator.fits(givens, level)
        seen[level].add(count)
    assert all(len(counts) > 1 for counts in seen.values()), seen


def test_level_is_still_the_hardest_technique_not_the_number_of_empty_cells(pool_solved):
    """The ranges shape easy, medium and hard; the level itself still comes from the technique (the table above),
    and where there is no range it does not follow the number of holes."""
    empties = {level: [puzzle["givens"].count("0") for puzzle, _ in pool_solved if puzzle["level"] == level]
               for level in LEVELS}
    assert min(empties["master"]) < max(empties["expert"])    # a master grid with fewer holes than some expert grid
    assert min(empties["expert"]) < max(empties["master"])


def test_rating_grows_with_how_often_the_hardest_technique_is_needed(pool_solved):
    by_hardest = {}
    for puzzle, _ in pool_solved:
        by_hardest.setdefault(puzzle["hardest_technique"], set()).add(puzzle["rating"])
    assert any(len(ratings) > 1 for ratings in by_hardest.values())
    same = [puzzle for puzzle, _ in pool_solved if puzzle["hardest_technique"] == "locked_candidates"]
    more = max(same, key=lambda p: p["technique_counts"]["locked_candidates"])
    fewer = min(same, key=lambda p: p["technique_counts"]["locked_candidates"])
    weight = BY_ID["locked_candidates"].weight
    assert more["technique_counts"]["locked_candidates"] > fewer["technique_counts"]["locked_candidates"]
    assert weight * more["technique_counts"]["locked_candidates"] <= more["rating"]
