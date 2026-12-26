"""Backtracking solver: only to check uniqueness and to build full grids for the generator.

It is never shown to the player and never used as an explanation — that is the logic solver's job.
"""
import random

from .grid import ALL, BIT, BOX, COL, COUNT, DIGITS, ROW, parse


def _search(givens, limit, rng=None):
    values = parse(givens)
    rows, cols, boxes = [0] * 9, [0] * 9, [0] * 9
    for i, d in enumerate(values):
        if d:
            bit = BIT[d]
            if (rows[ROW[i]] | cols[COL[i]] | boxes[BOX[i]]) & bit:
                return []                                       # two equal givens see each other
            rows[ROW[i]] |= bit
            cols[COL[i]] |= bit
            boxes[BOX[i]] |= bit
    empty = [i for i in range(81) if not values[i]]
    found = []

    def step():
        best, best_mask, best_count, best_at = -1, 0, 10, -1
        for at, i in enumerate(empty):
            if values[i]:
                continue
            mask = ALL & ~(rows[ROW[i]] | cols[COL[i]] | boxes[BOX[i]])
            count = COUNT[mask]
            if count < best_count:
                best, best_mask, best_count, best_at = i, mask, count, at
                if count <= 1:
                    break
        if best < 0:
            found.append("".join(map(str, values)))
            return len(found) >= limit
        if not best_count:
            return False
        r, c, b = ROW[best], COL[best], BOX[best]
        choices = DIGITS[best_mask]
        if rng:
            choices = rng.sample(choices, len(choices))
        for d in choices:
            bit = BIT[d]
            values[best] = d
            rows[r] |= bit
            cols[c] |= bit
            boxes[b] |= bit
            done = step()
            rows[r] &= ~bit
            cols[c] &= ~bit
            boxes[b] &= ~bit
            values[best] = 0
            if done:
                return True
        return False

    step()
    return found


def count_solutions(givens, limit=2):
    return len(_search(givens, limit))


def solve(givens):
    found = _search(givens, 1)
    return found[0] if found else None


def random_solution(rng=None):
    """A full valid grid, random."""
    return _search("0" * 81, 1, rng or random.Random())[0]
