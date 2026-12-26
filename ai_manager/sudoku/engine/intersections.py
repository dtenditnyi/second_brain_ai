"""Locked candidates: a digit confined to the crossing of a box and a line (pointing and claiming)."""
from .grid import BOXES, DIGITS, UNITS, Step, cell_names, unit_name


def _mask(cells):
    return sum(1 << i for i in cells)


def _cells(mask):
    return [i for i in range(81) if mask >> i & 1]


def _crossings(pointing):
    """(home unit, other unit, crossing, rest of home, rest of other) as 81-bit cell masks.

    Pointing: home = box, other = line. Claiming: home = line, other = box.
    """
    found = []
    for b in range(9):
        for line in range(18):
            box, row = set(BOXES[b]), set(UNITS[line])
            if box & row:
                home, other = (box, row) if pointing else (row, box)
                units = (18 + b, line) if pointing else (line, 18 + b)
                found.append((*units, _mask(box & row), _mask(home - other), _mask(other - home)))
    return sorted(found)                         # by home unit, then by the other one


_FORMS = (_crossings(True), _crossings(False))    # pointing is checked before claiming


def locked_candidates(grid):
    where = [0] * 10                             # digit → 81-bit mask of the cells that still have it
    for i, mask in enumerate(grid.cands):
        for d in DIGITS[mask]:
            where[d] |= 1 << i
    for form in _FORMS:
        for d in range(1, 10):
            cells = where[d]
            if not cells:
                continue
            for home, other, crossing, home_rest, other_rest in form:
                if cells & home_rest or not cells & other_rest:
                    continue
                inside = cells & crossing
                if not inside & (inside - 1):    # one place only is a hidden single, not this technique
                    continue
                pattern, removed = _cells(inside), _cells(cells & other_rest)
                return Step("locked_candidates", eliminations=[(i, d) for i in removed], cells=pattern, digits=[d],
                            area=f"{unit_name(home)}, {unit_name(other)}",
                            explanation=f"{unit_name(home)}: цифра {d} может стоять только в {cell_names(pattern)}, "
                                        f"поэтому {unit_name(other)} получит её именно здесь — "
                                        f"убираем {d} из {cell_names(removed)}.")
    return None
