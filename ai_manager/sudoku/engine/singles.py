"""Singles: the only techniques that place a digit."""
from .grid import BOXES, COLS, COUNT, DIGITS, PEERS, ROWS, Step, cell_name, unit_name


def _hidden(grid, technique, units, first_unit):
    for d in range(1, 10):                       # digit by digit, the way the owner scans the board
        for index, unit in enumerate(units):
            places = grid.places(unit, d)
            if len(places) == 1:
                area = unit_name(first_unit + index)
                return Step(technique, placements=[(places[0], d)], cells=places, digits=[d], area=area,
                            explanation=f"{area}: для цифры {d} осталось одно место — {cell_name(places[0])}.")
    return None


def hidden_single_box(grid):
    return _hidden(grid, "hidden_single_box", BOXES, 18)


def hidden_single_line(grid):
    return _hidden(grid, "hidden_single_line", ROWS + COLS, 0)


def naked_single(grid):
    for i in range(81):
        if COUNT[grid.cands[i]] == 1:
            d = DIGITS[grid.cands[i]][0]
            seen = {grid.values[p] for p in PEERS[i]} - {0}
            why = (f"все цифры, кроме {d}, уже есть в строке, столбце или квадрате" if len(seen) == 8
                   else f"в клетке остался один кандидат — {d}")        # the rest was removed by eliminations
            return Step("naked_single", placements=[(i, d)], cells=[i], digits=[d], area=cell_name(i),
                        explanation=f"{cell_name(i)}: {why}.")
    return None
