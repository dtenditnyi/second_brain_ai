import pytest

from sudoku.engine.grid import BOXES, COLS, PEERS, ROWS, UNITS, Grid, cell_name, digits, parse, unit_name
from tests.sudoku.conftest import REF_GIVENS, cell


def test_parse_accepts_zero_and_dot_and_rejects_garbage():
    assert parse(REF_GIVENS)[0] == 9 and parse(REF_GIVENS.replace("0", "."))[1] == 0
    for bad in ("123", "x" * 81, REF_GIVENS + "1", None):
        with pytest.raises(ValueError):
            parse(bad)


def test_cell_names_are_russian_row_and_column():
    assert cell_name(0) == "с1к1" and cell_name(80) == "с9к9" and cell_name(cell("с3к7")) == "с3к7"
    assert cell("с3к7") == 24
    assert [unit_name(u) for u in (0, 9, 18, 26)] == ["строка 1", "столбец 1", "квадрат 1", "квадрат 9"]


def test_units_and_peers():
    assert len(UNITS) == 27 and UNITS[:9] == ROWS and UNITS[9:18] == COLS and UNITS[18:] == BOXES
    assert all(len(u) == 9 for u in UNITS) and all(len(p) == 20 and i not in p for i, p in enumerate(PEERS))
    assert BOXES[2] == (6, 7, 8, 15, 16, 17, 24, 25, 26)


def test_candidates_follow_values_and_place():
    g = Grid.from_string(REF_GIVENS)
    assert g.values[0] == 9 and g.cands[0] == 0
    assert 9 not in digits(g.cands[1]) and 1 not in digits(g.cands[1])      # row 1 has 9 and 1
    assert digits(g.cands[cell("с3к7")]) == [2, 3, 5, 9]       # row has 7, column 8 6 4, box 1 8 7
    g.place(cell("с3к7"), 9)
    assert g.values[24] == 9 and g.cands[24] == 0
    assert all(9 not in digits(g.cands[p]) for p in PEERS[24])
    assert g.to_string()[24] == "9" and not g.solved()
    copy = g.copy()
    copy.eliminate(1, 5)
    assert g.has(1, 5) and not copy.has(1, 5)
