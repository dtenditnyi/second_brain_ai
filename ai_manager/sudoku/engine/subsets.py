"""Naked and hidden subsets inside one unit: pairs, triples, quads."""
from itertools import combinations

from .grid import BIT, COUNT, DIGITS, UNITS, Step, cell_names, unit_name


def _removed(eliminations):
    """«3 из с1к2, с1к5; 5 из с1к2» — what goes away, digit by digit."""
    by_digit = {}
    for i, d in eliminations:
        by_digit.setdefault(d, []).append(i)
    return "; ".join(f"{d} из {cell_names(cells)}" for d, cells in sorted(by_digit.items()))


def _digits(ds):
    return ", ".join(map(str, ds))


def _naked(grid, n, technique):
    cands = grid.cands
    for u, unit in enumerate(UNITS):
        empty = [i for i in unit if cands[i]]
        if len(empty) <= n:                      # nothing outside the subset to clean
            continue
        pool = [i for i in empty if 1 < COUNT[cands[i]] <= n]
        for cells in combinations(pool, n):
            mask = 0
            for i in cells:
                mask |= cands[i]
            if COUNT[mask] != n:
                continue
            removed = [(i, d) for i in empty if i not in cells for d in DIGITS[cands[i] & mask]]
            if removed:
                area = unit_name(u)
                return Step(technique, eliminations=removed, cells=list(cells), digits=DIGITS[mask][:], area=area,
                            explanation=f"{area}: в клетках {cell_names(cells)} могут стоять только цифры "
                                        f"{_digits(DIGITS[mask])}, значит, в других клетках их не будет — "
                                        f"убираем {_removed(removed)}.")
    return None


def _hidden(grid, n, technique):
    cands = grid.cands
    for u, unit in enumerate(UNITS):
        where, empty = [0] * 10, 0               # digit → 9-bit mask of its places inside the unit
        for at, i in enumerate(unit):
            if cands[i]:
                empty += 1
                for d in DIGITS[cands[i]]:
                    where[d] |= 1 << at
        if empty <= n:                           # the subset would be the whole unit
            continue
        pool = [d for d in range(1, 10) if 1 < COUNT[where[d]] <= n]
        for digits in combinations(pool, n):
            places = keep = 0
            for d in digits:
                places |= where[d]
                keep |= BIT[d]
            if COUNT[places] != n:
                continue
            cells = [unit[at - 1] for at in DIGITS[places]]
            removed = [(i, d) for i in cells for d in DIGITS[cands[i] & ~keep]]
            if removed:
                area = unit_name(u)
                return Step(technique, eliminations=removed, cells=cells, digits=list(digits), area=area,
                            explanation=f"{area}: цифры {_digits(digits)} могут стоять только в клетках "
                                        f"{cell_names(cells)}, значит, другим цифрам там места нет — "
                                        f"убираем {_removed(removed)}.")
    return None


def naked_pair(grid):
    return _naked(grid, 2, "naked_pair")


def naked_triple(grid):
    return _naked(grid, 3, "naked_triple")


def naked_quad(grid):
    return _naked(grid, 4, "naked_quad")


def hidden_pair(grid):
    return _hidden(grid, 2, "hidden_pair")


def hidden_triple(grid):
    return _hidden(grid, 3, "hidden_triple")


def hidden_quad(grid):
    return _hidden(grid, 4, "hidden_quad")
