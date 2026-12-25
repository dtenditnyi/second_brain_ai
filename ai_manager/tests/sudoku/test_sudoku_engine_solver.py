import re

from sudoku.engine.grid import Grid, Step
from sudoku.engine.solver import (BY_ID, LEVELS, ORDER, SINGLES, TECHNIQUES, direct_singles, grade, justify,
                                  next_placement, next_step, solve_logic, technique_name)
from tests.sudoku.conftest import REF_GIVENS, REF_SOLUTION, cell


def test_technique_table_matches_the_spec_levels():
    level = {t.id: LEVELS[t.level] for t in TECHNIQUES}
    assert level["hidden_single_box"] == "easy"
    assert {level[t] for t in ("hidden_single_line", "naked_single")} == {"medium"}
    assert {level[t] for t in ("locked_candidates", "naked_pair", "hidden_pair")} == {"hard"}
    assert {level[t] for t in ("naked_triple", "hidden_triple", "naked_quad", "hidden_quad", "x_wing")} == {"expert"}
    assert {level[t] for t in ("swordfish", "xy_wing", "xyz_wing", "w_wing", "skyscraper", "simple_coloring",
                               "xy_chain")} == {"master"}
    assert [t.level for t in TECHNIQUES] == sorted(t.level for t in TECHNIQUES)      # simplest first
    assert all(re.search("[а-яА-Я]|Wing|Swordfish|Skyscraper", t.name) for t in TECHNIQUES)
    assert technique_name("w_wing") == "W-Wing"


def test_step_format_and_russian_explanation():
    result = solve_logic(REF_GIVENS)
    assert result.steps and all(isinstance(step, Step) for step in result.steps)
    for step in result.steps:
        assert step.technique in BY_ID and (step.placements or step.eliminations)
        assert step.cells and step.digits and step.area
        assert re.search("[а-я]", step.explanation) and re.search(r"с\dк\d", step.explanation)
        if step.technique in SINGLES:
            assert len(step.placements) == 1 and not step.eliminations
        else:
            assert step.eliminations and not step.placements


def test_solver_does_not_modify_its_input_and_respects_the_technique_set():
    grid = Grid.from_string(REF_GIVENS)
    before = (grid.values[:], grid.cands[:])
    only_box = solve_logic(grid, {"hidden_single_box"})
    assert (grid.values, grid.cands) == before
    assert {step.technique for step in only_box.steps} <= {"hidden_single_box"} and not only_box.solved
    assert next_step(Grid.from_string(REF_SOLUTION)) is None


def test_direct_singles_lists_every_available_single_with_the_simplest_kind():
    text = list(REF_SOLUTION)
    for name in ("с3к7", "с5к5"):
        text[cell(name)] = "0"
    found = direct_singles("".join(text))
    assert found == {(cell("с3к7"), 9): "hidden_single_box", (cell("с5к5"), 5): "hidden_single_box"}
    assert direct_singles(REF_SOLUTION) == {}


def test_justify_names_the_simplest_technique_or_none():
    text = list(REF_SOLUTION)
    text[cell("с3к7")] = "0"
    assert justify("".join(text), cell("с3к7"), 9) == "hidden_single_box"
    assert justify("".join(text), cell("с3к7"), 5) is None                 # a wrong digit is never explained
    steps = solve_logic(REF_GIVENS).steps
    hard = next(n for n, step in enumerate(steps) if step.technique not in SINGLES)
    grid = Grid.from_string(REF_GIVENS)
    for step in steps[:hard]:
        grid.apply(step)
    target = next(step for step in steps[hard:] if step.placements).placements[0]
    values = grid.values                                                    # fresh candidates, as in the analysis
    assert direct_singles(values) == {}
    assert ORDER[justify(values, *target)] > ORDER["naked_single"]
    assert justify("0" * 81, 0, 1) is None                                  # nothing forces a digit on an empty grid


def test_next_placement_goes_through_eliminations_to_a_digit():
    cell_, digit, key = next_placement(REF_GIVENS)
    assert REF_SOLUTION[cell_] == str(digit) and key.technique in SINGLES
    steps = solve_logic(REF_GIVENS).steps
    hard = next(n for n, step in enumerate(steps) if step.technique not in SINGLES)
    grid = Grid.from_string(REF_GIVENS)
    for step in steps[:hard]:
        grid.apply(step)
    cell_, digit, key = next_placement(grid.values)
    assert REF_SOLUTION[cell_] == str(digit) and key.technique not in SINGLES and key.eliminations
    assert next_placement(REF_SOLUTION) is None


def test_grade_reports_level_by_hardest_technique():
    graded = grade(REF_GIVENS)
    assert graded["level"] == LEVELS[max(BY_ID[t].level for t in graded["technique_counts"])]
    assert graded["hardest_technique"] == max(graded["technique_counts"], key=ORDER.get)
    assert graded["level"] in ("expert", "master")
    counts = graded["technique_counts"]                                     # the rating counts every repeat
    assert graded["rating"] == sum(BY_ID[t].weight * n for t, n in counts.items()) and max(counts.values()) > 1
    assert graded["rating"] > sum(BY_ID[t].weight for t in counts)
    assert grade(REF_SOLUTION) is None                                      # a full grid: nothing to grade
    assert grade("0" * 81) is None                                          # not solvable by logic → thrown away
