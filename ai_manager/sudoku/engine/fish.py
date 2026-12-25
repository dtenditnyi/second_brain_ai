"""Single-digit line patterns: X-Wing, Swordfish, Skyscraper.

Every pattern is searched over rows first, then transposed (over columns): a «line» is a row or a column,
a «position» is the index of the cell inside it.
"""
from itertools import combinations

from .grid import BIT, COL, COUNT, DIGITS, PEER_SETS, ROW, Step, cell_name, cell_names, unit_name

_WORDS = (("строки", "строках", "столбцы", "столбцах"), ("столбцы", "столбцах", "строки", "строках"))


def _line_masks(grid):
    """masks[d] = (rows, cols): rows[r] has bit c set, and cols[c] has bit r set, where d is a candidate."""
    masks = [([0] * 9, [0] * 9) for _ in range(10)]
    for i, mask in enumerate(grid.cands):
        if mask:
            r, c = ROW[i], COL[i]
            for d in DIGITS[mask]:
                rows, cols = masks[d]
                rows[r] |= 1 << c
                cols[c] |= 1 << r
    return masks


def _cells(by_cols, line, mask):
    """Cells of a line (row, or column when by_cols) at the positions set in mask."""
    return [(p - 1) * 9 + line if by_cols else line * 9 + p - 1 for p in DIGITS[mask]]


def _numbers(items):
    items = [str(k + 1) for k in items]
    return ", ".join(items[:-1]) + " и " + items[-1]


def _fish(grid, technique, size):
    masks = _line_masks(grid)
    for d in range(1, 10):
        for by_cols in (0, 1):
            lines = masks[d][by_cols]
            base = [k for k in range(9) if 2 <= COUNT[lines[k]] <= size]
            for combo in combinations(base, size):
                cover = 0
                for k in combo:
                    cover |= lines[k]
                if COUNT[cover] != size:
                    continue
                if size > 2 and any(COUNT[lines[a] | lines[b]] == 2 for a, b in combinations(combo, 2)):
                    continue                     # two of the lines are an X-Wing on their own
                eliminations = sorted((i, d) for k in range(9) if k not in combo
                                      for i in _cells(by_cols, k, lines[k] & cover))
                if not eliminations:
                    continue
                cells = sorted(i for k in combo for i in _cells(by_cols, k, lines[k]))
                base_name, in_base, _, in_cover = _WORDS[by_cols]
                rows, cols = _numbers(combo), _numbers(p - 1 for p in DIGITS[cover])
                return Step(technique, eliminations=eliminations, cells=cells, digits=[d],
                            area=f"{base_name} {rows}",
                            explanation=f"Цифра {d} в {in_base} {rows} может стоять только в {in_cover} {cols} "
                                        f"({cell_names(cells)}), значит, в этих {in_cover} других мест для неё нет — "
                                        f"убираем {d} из {cell_names(i for i, _ in eliminations)}.")
    return None


def x_wing(grid):
    return _fish(grid, "x_wing", 2)


def swordfish(grid):
    return _fish(grid, "swordfish", 3)


def skyscraper(grid):
    masks = _line_masks(grid)
    cands = grid.cands
    for d in range(1, 10):
        bit = BIT[d]
        for by_cols in (0, 1):
            lines = masks[d][by_cols]
            pairs = [k for k in range(9) if COUNT[lines[k]] == 2]
            for a, b in combinations(pairs, 2):
                common = lines[a] & lines[b]
                if COUNT[common] != 1:           # no shared position, or both shared: that is an X-Wing
                    continue
                # the two base cells share a line, so one of the roof cells must hold d
                roof = _cells(by_cols, a, lines[a] ^ common) + _cells(by_cols, b, lines[b] ^ common)
                eliminations = sorted((i, d) for i in PEER_SETS[roof[0]] & PEER_SETS[roof[1]] if cands[i] & bit)
                if not eliminations:
                    continue
                base = _cells(by_cols, a, common) + _cells(by_cols, b, common)
                base_name, in_base = _WORDS[by_cols][:2]
                rows = _numbers((a, b))
                shared = unit_name((0 if by_cols else 9) + DIGITS[common][0] - 1)
                return Step("skyscraper", eliminations=eliminations, cells=sorted(base + roof), digits=[d],
                            area=f"{base_name} {rows}",
                            explanation=f"Цифра {d}: в {in_base} {rows} у неё по два места, {cell_names(base)} стоят "
                                        f"на одной линии ({shared}) и обе быть {d} не могут, значит, {d} есть в "
                                        f"{cell_name(roof[0])} или {cell_name(roof[1])} — убираем {d} из клеток, "
                                        f"которые видят обе: {cell_names(i for i, _ in eliminations)}.")
    return None
