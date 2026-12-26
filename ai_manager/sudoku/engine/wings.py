"""Wings: XY-Wing, XYZ-Wing and W-Wing. Each returns the first pattern that removes a candidate."""
from .grid import BIT, COUNT, DIGITS, PEER_SETS, PEERS, UNITS, Step, cell_name, cell_names, unit_name


def _pairs(items):
    for at, a in enumerate(items):
        for b in items[at + 1:]:
            yield a, b


def _with(cell, mask):
    return f"{cell_name(cell)} ({', '.join(map(str, DIGITS[mask]))})"


def xy_wing(grid):
    cands = grid.cands
    for pivot in range(81):
        mask = cands[pivot]
        if COUNT[mask] != 2:
            continue
        # pincers: bivalue cells that share exactly one digit with the pivot
        wings = [p for p in PEERS[pivot] if COUNT[cands[p]] == 2 and COUNT[cands[p] & mask] == 1]
        for a, b in _pairs(wings):
            zbit = cands[a] & ~mask
            if cands[b] & ~mask != zbit or cands[a] == cands[b]:
                continue
            targets = sorted(c for c in PEER_SETS[a] & PEER_SETS[b] if cands[c] & zbit)
            if targets:
                z = DIGITS[zbit][0]
                return Step(
                    "xy_wing", eliminations=[(c, z) for c in targets], cells=[pivot, a, b],
                    digits=[z] + DIGITS[mask], area=cell_names([pivot, a, b]),
                    explanation=(f"Клетка {_with(pivot, mask)} видит {_with(a, cands[a])} и {_with(b, cands[b])}. "
                                 f"Какая бы цифра ни встала в {cell_name(pivot)}, в одной из этих двух клеток "
                                 f"окажется {z} — убираем {z} из клеток, которые видят обе: {cell_names(targets)}."))
    return None


def xyz_wing(grid):
    cands = grid.cands
    for pivot in range(81):
        mask = cands[pivot]
        if COUNT[mask] != 3:
            continue
        wings = [p for p in PEERS[pivot] if COUNT[cands[p]] == 2 and not cands[p] & ~mask]
        for a, b in _pairs(wings):
            if cands[a] == cands[b]:
                continue
            zbit = cands[a] & cands[b]
            targets = sorted(c for c in PEER_SETS[pivot] & PEER_SETS[a] & PEER_SETS[b] if cands[c] & zbit)
            if targets:
                z = DIGITS[zbit][0]
                return Step(
                    "xyz_wing", eliminations=[(c, z) for c in targets], cells=[pivot, a, b],
                    digits=[z] + DIGITS[mask & ~zbit], area=cell_names([pivot, a, b]),
                    explanation=(f"Клетка {_with(pivot, mask)} видит {_with(a, cands[a])} и {_with(b, cands[b])}. "
                                 f"В одной из этих трёх клеток обязательно стоит {z} — убираем {z} из клеток, "
                                 f"которые видят все три: {cell_names(targets)}."))
    return None


def w_wing(grid):
    cands = grid.cands
    bivalue = [i for i in range(81) if COUNT[cands[i]] == 2]
    links = {}                                   # digit → [(p, q, unit)]: units where the digit has two places

    def strong(d):
        if d not in links:
            found = ((grid.places(unit, d), u) for u, unit in enumerate(UNITS))
            links[d] = [(*places, u) for places, u in found if len(places) == 2]
        return links[d]

    for a, b in _pairs(bivalue):
        if cands[a] != cands[b] or b in PEER_SETS[a]:
            continue
        common = PEER_SETS[a] & PEER_SETS[b]
        for x in DIGITS[cands[a]]:               # x is the linking digit, y the one that goes away
            y = DIGITS[cands[a] & ~BIT[x]][0]
            targets = sorted(c for c in common if cands[c] & BIT[y])
            if not targets:
                continue
            for p, q, u in strong(x):
                if q in PEER_SETS[a] and p in PEER_SETS[b]:
                    p, q = q, p
                elif not (p in PEER_SETS[a] and q in PEER_SETS[b]):
                    continue
                na, nb, np, nq = map(cell_name, (a, b, p, q))
                lo, hi = DIGITS[cands[a]]
                return Step(
                    "w_wing", eliminations=[(c, y) for c in targets], cells=[a, b, p, q], digits=[y, x],
                    area=cell_names([a, b]),
                    explanation=(f"В клетках {na} и {nb} возможны только {lo} и {hi}. {unit_name(u).capitalize()}: "
                                 f"цифра {x} возможна только в {np} и {nq}; {np} видит {na}, {nq} видит {nb}, "
                                 f"поэтому {x} не может стоять сразу в {na} и {nb} — в одной из них {y}. "
                                 f"Убираем {y} из клеток, которые видят обе: {cell_names(targets)}."))
    return None
