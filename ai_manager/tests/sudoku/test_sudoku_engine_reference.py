"""The owner's game of 25.12 — the mandatory check grid (docs/specs/sudoku.md, section 5)."""
from sudoku.engine.grid import Grid
from sudoku.engine.solver import direct_singles, next_step, solve_logic
from sudoku.engine.wings import w_wing
from tests.sudoku.conftest import REF_GIVENS, REF_SOLUTION, REF_STUCK, cell

# «одиночки, locked candidates, naked-группы до 4 клеток, X-Wing и Swordfish»
STUCK_SET = {"hidden_single_box", "hidden_single_line", "naked_single", "locked_candidates",
             "naked_pair", "naked_triple", "naked_quad", "x_wing", "swordfish"}


def test_reference_is_solved_by_logic():
    result = solve_logic(REF_GIVENS)
    assert result.solved and result.grid.to_string() == REF_SOLUTION


def test_reference_without_w_wing_stops_at_spec_position():
    result = solve_logic(REF_GIVENS, STUCK_SET)
    assert not result.solved
    assert result.grid.to_string() == REF_STUCK and REF_STUCK.count("0") == 36


def test_reference_w_wing_gives_r1c6_4():
    grid = solve_logic(REF_GIVENS, STUCK_SET).grid
    assert grid.cands[cell("с1к6")] == grid.cands[cell("с4к4")] == 0b1001000          # both {4, 7}
    assert grid.places(tuple(range(4, 81, 9)), 7) == [cell("с2к5"), cell("с4к5")]     # 7 in column 5
    step = w_wing(grid)
    assert step.technique == "w_wing"
    assert set(step.cells) == {cell("с1к6"), cell("с4к4"), cell("с2к5"), cell("с4к5")}
    assert (cell("с1к4"), 4) in step.eliminations
    grid.apply(step)
    assert next_step(grid, STUCK_SET).placements == [(cell("с1к6"), 4)]
    full = solve_logic(REF_GIVENS, STUCK_SET | {"w_wing"})
    assert full.solved and full.grid.to_string() == REF_SOLUTION


def test_missed_nine_is_box_hidden_single():
    """с3к7 = 9: one place left in the top-right box once 9 stands in column 8 (с9к8)."""
    assert (cell("с3к7"), 9) not in direct_singles(REF_GIVENS)
    grid = Grid.from_string(REF_GIVENS)
    grid.place(cell("с9к8"), 9)
    assert direct_singles(grid)[(cell("с3к7"), 9)] == "hidden_single_box"
