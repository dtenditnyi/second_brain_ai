"""Chains: Simple Colouring (one digit) and XY-Chain (bivalue cells)."""
from .grid import BIT, COUNT, DIGITS, PEER_SETS, UNITS, Step, cell_name, cell_names

MAX_CHAIN = 8                                    # cells in an XY-chain; longer ones are not for a human


def simple_coloring(grid):
    cands = grid.cands
    for d in range(1, 10):
        bit = BIT[d]
        links = {}
        for unit in UNITS:
            places = [i for i in unit if cands[i] & bit]
            if len(places) == 2:
                links.setdefault(places[0], []).append(places[1])
                links.setdefault(places[1], []).append(places[0])
        done = set()
        for start in sorted(links):
            if start in done:
                continue
            colour = {start: 0}
            queue = [start]
            for cell in queue:
                for other in links[cell]:
                    if other not in colour:
                        colour[other] = 1 - colour[cell]
                        queue.append(other)
            done.update(queue)
            if len(queue) < 3:                   # a single pair gives only what locked candidates already give
                continue
            groups = [sorted(c for c in queue if colour[c] == k) for k in (0, 1)]
            names = f"цвет А — {cell_names(groups[0])}; цвет Б — {cell_names(groups[1])}"
            intro = f"Цифра {d}: клетки-пары раскрашены в два цвета, верен ровно один ({names}). "
            for k in (0, 1):                     # rule A: two cells of one colour see each other
                clash = next(((a, b) for a in groups[k] for b in groups[k] if a < b and b in PEER_SETS[a]), None)
                if clash:
                    letter = "АБ"[k]
                    return Step(
                        "simple_coloring", eliminations=[(c, d) for c in groups[k]], cells=groups[0] + groups[1],
                        digits=[d], area=f"цифра {d}: {cell_names(groups[0] + groups[1])}",
                        explanation=(f"{intro}Клетки {cell_names(clash)} цвета {letter} видят друг друга, "
                                     f"значит цвет {letter} ложный — убираем {d} из всех его клеток: "
                                     f"{cell_names(groups[k])}."))
            sets = [frozenset(g) for g in groups]
            targets = [c for c in range(81)      # rule B: an outside cell sees both colours
                       if cands[c] & bit and c not in colour and PEER_SETS[c] & sets[0] and PEER_SETS[c] & sets[1]]
            if targets:
                return Step(
                    "simple_coloring", eliminations=[(c, d) for c in targets], cells=groups[0] + groups[1],
                    digits=[d], area=f"цифра {d}: {cell_names(groups[0] + groups[1])}",
                    explanation=(f"{intro}Клетки {cell_names(targets)} видят клетки обоих цветов, а в одном из цветов "
                                 f"{d} точно стоит — убираем {d} из {cell_names(targets)}."))
    return None


def xy_chain(grid):
    cands = grid.cands
    bivalue = [i for i in range(81) if COUNT[cands[i]] == 2]
    if len(bivalue) < 3:
        return None
    nxt = {(i, BIT[d]): [j for j in bivalue if j in PEER_SETS[i] and cands[j] & BIT[d]]
           for i in bivalue for d in DIGITS[cands[i]]}
    jobs = []                                    # (start, z, {end: cells that would lose z})
    for start in bivalue:
        for z in DIGITS[cands[start]]:
            ends = {}
            for end in bivalue:
                if end > start and cands[end] & BIT[z]:      # end > start: a reversed chain is the same chain
                    targets = [c for c in PEER_SETS[start] & PEER_SETS[end] if cands[c] & BIT[z]]
                    if targets:
                        ends[end] = targets
            if ends:
                jobs.append((start, z, ends))

    def walk(cell, value, left):
        """`cell` holds `value` if the start is not z; add exactly `left` more cells."""
        for j in nxt[cell, value]:
            if j in on_path:
                continue
            other = cands[j] ^ value
            if left > 1:
                path.append(j)
                on_path.add(j)
                targets = walk(j, other, left - 1)
                if targets:
                    return targets
                on_path.discard(path.pop())
            elif other == zbit and j in ends:
                targets = sorted(c for c in ends[j] if c not in on_path)
                if targets:
                    path.append(j)
                    return targets
        return None

    for length in range(3, MAX_CHAIN + 1):       # shortest chains first
        for start, z, ends in jobs:
            zbit = BIT[z]
            path, on_path = [start], {start}
            targets = walk(start, cands[start] ^ zbit, length - 1)
            if targets:
                values = [z]                     # the digit each cell takes when the first one is not z
                for cell in path:
                    values.append(DIGITS[cands[cell] & ~BIT[values[-1]]][0])
                story = ", ".join(f"в {cell_name(c)} — {v}" for c, v in zip(path[1:], values[2:]))
                first, last = cell_name(path[0]), cell_name(path[-1])
                return Step(
                    "xy_chain", eliminations=[(c, z) for c in targets], cells=path, digits=values[:-1],
                    area=" → ".join(cell_name(c) for c in path),
                    explanation=(f"Цепочка клеток с двумя кандидатами: если в {first} не {z}, то там {values[1]}, "
                                 f"тогда {story}. Значит, {z} стоит либо в {first}, либо в {last} — убираем {z} из "
                                 f"клеток, которые видят обе: {cell_names(targets)}."))
    return None
