from sudoku.engine.grid import Grid
from sudoku.engine.singles import hidden_single_box, hidden_single_line, naked_single
from tests.sudoku.conftest import REF_SOLUTION, cell


def blank(solution, *names):
    text = list(solution)
    for name in names:
        text[cell(name)] = "0"
    return Grid.from_string("".join(text))


def test_hidden_single_in_box_finds_the_only_place():
    g = blank(REF_SOLUTION, "с3к7")
    step = hidden_single_box(g)
    assert step.technique == "hidden_single_box" and step.placements == [(cell("с3к7"), 9)]
    assert step.area == "квадрат 3" and "с3к7" in step.explanation and "9" in step.explanation
    assert hidden_single_box(Grid.from_string(REF_SOLUTION)) is None


def test_hidden_single_in_box_ignores_cells_with_two_places():
    # empty grid except one given: every digit has many places in every box
    assert hidden_single_box(Grid.from_string("1" + "0" * 80)) is None


def test_hidden_single_in_line():
    # row 1: 1..7 given, 8 is given in column 9 of another row → 8 fits only с1к8 in row 1,
    # while box 3 still has several free places for 8, so the box rule does not fire
    g = Grid.from_string("123456700" + "0" * 9 + "0" * 9 + "000000008" + "0" * 45)
    assert hidden_single_box(g) is None
    step = hidden_single_line(g)
    assert step.technique == "hidden_single_line" and step.placements == [(7, 8)] and step.area == "строка 1"
    assert hidden_single_line(Grid.from_string("1" + "0" * 80)) is None


def test_naked_single():
    # с1к1 sees 1..8 → only 9 is left; nothing else is forced
    g = Grid.from_string("012300000" + "400000000" + "500000000" + "600000000" + "700000000" + "800000000" + "0" * 27)
    step = naked_single(g)
    assert step.technique == "naked_single" and step.placements == [(0, 9)] and "с1к1" in step.explanation
    assert naked_single(Grid.from_string("1" + "0" * 80)) is None
