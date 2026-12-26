"""Analysis of a finished game: what was available and not taken, where the player stopped, what went wrong.

Plain Python: the events are replayed with the reducer and the logic solver is asked at every step.
No AI here. The solver looks at the player's board with the wrong digits taken out and counts the
candidates anew — the player's own notes are incomplete on purpose and play no part.
The technique of a move is an assumption (the simplest one that explains it), and the texts say so.
"""
from collections import Counter
from math import ceil

from .engine import solver
from .engine.grid import BOX, COL, PEERS, ROW, cell_name
from .game import Invalid, apply_event, new_state

VERSION = 3
HINT_NAMES = {"check_board": "Проверить поле", "reveal_cell": "Открыть клетку", "next_step": "Следующий шаг",
              "auto_notes": "Автозаметки"}


def _seconds(ms):
    return round(ms / 1000, 1) if ms % 1000 else ms // 1000


def _named(technique):
    return f"{solver.technique_name(technique)} (предположительно)"


def _conflict(values, cell, digit):
    """Where the same digit already stands: («строка 1», «в строке 1») or (None, None)."""
    same = [p for p in PEERS[cell] if values[p] == str(digit)]
    for name, where, index in (("строка", "в строке", ROW), ("столбец", "в столбце", COL), ("квадрат", "в квадрате", BOX)):
        if any(index[p] == index[cell] for p in same):
            return f"{name} {index[cell] + 1}", f"{where} {index[cell] + 1}"
    return None, None


def analyze(givens, solution, events, thresholds):
    """→ {"metrics": {...}, "findings": [...]}; `events` are dicts with t_ms, type, cell, digit, payload."""
    stall_ms, miss_ms, idle_ms, slip_ms = (thresholds[key] * 1000 for key in ("stall_s", "miss_s", "idle_s", "slip_s"))
    state = new_state(givens)
    findings, techniques, stuck, hints = [], Counter(), Counter(), Counter()
    placed = {}                      # cell → an own digit standing there: when, which, wrong or not
    shown = None                     # (cell, digit) named by «Следующий шаг»: placing it is not the player's find
    moves = hinted = 0
    first_digit = None
    place_times, autofilled, filled = [], [], set()           # `filled`: (cell, digit) placed by «Заполнить остальное»
    prev_t = longest_gap = 0

    def position():
        return "".join(ch if ch == solution[i] else "0" for i, ch in enumerate(state["v"]))

    def simple_moves(since, where):
        return {key: {"since": since, "idle": 0, "technique": kind, "position": where}
                for key, kind in solver.direct_singles(where).items()}

    def close(cell, t):
        record = placed.pop(cell)
        lasted = t - record["t"]
        name = cell_name(cell)
        if lasted < slip_ms:
            findings.append({"type": "slip", "t_ms": record["t"], "cell": name, "digit": record["digit"],
                             "waited_s": _seconds(lasted),
                             "text": f"Промах пальцем: {name} = {record['digit']}, убрано через {_seconds(lasted)} с."})
        elif record["wrong"]:
            error(cell, record, lasted)

    def error(cell, record, lasted):
        name, (unit, where) = cell_name(cell), record["conflict"]
        why = f"такая цифра уже есть {where}" if unit else "не совпадает с решением"
        fixed = f"исправлена через {_seconds(lasted)} с" if lasted is not None else "не исправлена"
        findings.append({"type": "error", "t_ms": record["t"], "cell": name, "digit": record["digit"],
                         "contradiction": unit, "fixed_after_s": None if lasted is None else _seconds(lasted),
                         "position": record["position"],
                         "text": f"Ошибка: {name} = {record['digit']} — {why}; {fixed}."})

    def miss(key, item, t, done):
        name = cell_name(key[0])
        waited, idle = _seconds(t - item["since"]), _seconds(item["idle"])
        end = "" if done else " и так и не был сделан"
        findings.append({"type": "miss", "t_ms": item["since"], "cell": name, "digit": key[1],
                         "technique": item["technique"], "technique_name": solver.technique_name(item["technique"]),
                         "waited_s": waited, "idle_s": idle, "position": item["position"], "placed": done,
                         "text": f"Пропуск: ход {name} = {key[1]} — {_named(item['technique'])} — был доступен {waited} с, "
                                 f"из них {idle} с простоя{end}."})

    pos = position()
    available = simple_moves(0, pos)
    known = solver.Knowledge()       # eliminations stay true while their patterns come and go
    for number, event in enumerate(events):
        t, kind, payload = event["t_ms"], event["type"], event.get("payload") or {}
        cell, digit = event.get("cell"), event.get("digit")
        idle = kind in ("pause", "resume")                     # the clock stands still: a pause does not cut a silence in two
        gap = 0 if idle else t - prev_t
        longest_gap = max(longest_gap, gap)
        if gap > stall_ms:                                     # a stall: nothing at all for longer than stall_s
            options = [{"cell": cell_name(c), "digit": d, "technique": item["technique"]}
                       for (c, d), item in sorted(available.items())]
            if options:
                technique = min((o["technique"] for o in options), key=solver.ORDER.get)
                listed = ", ".join(f"{o['cell']} = {o['digit']}" for o in options[:5]) + ("…" if len(options) > 5 else "")
                text = f"Было доступно простых ходов: {len(options)} ({listed}); самый простой — {_named(technique)}."
            else:
                step = solver.next_placement(pos)
                technique = step[2].technique if step else None
                text = (f"Простых ходов не было; следующий шаг решателя — {_named(technique)}." if technique
                        else "Простых ходов не было, решатель шага не нашёл.")
            if technique:
                stuck[technique] += 1
            findings.append({"type": "stall", "t_ms": prev_t, "waited_s": _seconds(gap), "position": pos,
                             "available": options, "technique": technique,
                             "technique_name": solver.technique_name(technique) if technique else None,
                             "text": f"Затуп {_seconds(gap)} с. {text}"})
        # A miss counts idle time only: of every silence between two actions, what is left after its first idle_s.
        # A move that waits while the player is busy elsewhere (other digits, notes) is not a miss.
        for item in available.values() if gap > idle_ms else ():
            item["idle"] += gap - idle_ms
            item["missed"] = item["idle"] > miss_ms
        reveal = kind == "hint" and payload.get("kind") == "reveal_cell"
        auto = kind == "place" and bool(payload.get("autofill"))  # «Заполнить остальное»: the site's move, not the player's
        before, notes_before = state["v"], list(state["n"])
        try:
            apply_event(givens, state, event)
        except Invalid:
            prev_t = prev_t if idle else t
            continue
        if kind == "hint":
            hints[payload.get("kind")] += 1
            where = cell if reveal else payload.get("cell")
            finding = {"type": "hint", "t_ms": t, "kind": payload.get("kind"),
                       "text": f"Подсказка: {HINT_NAMES.get(payload.get('kind'), payload.get('kind'))}"}
            if where is not None:
                finding.update(cell=cell_name(where), text=f"{finding['text']} ({cell_name(where)}).")
            findings.append(finding)
            if payload.get("kind") == "next_step" and payload.get("cell") is not None:
                shown = (payload["cell"], payload.get("digit"))
            if reveal and state["v"] != before:
                hinted += 1
                place_times.append(t)
        elif kind == "place":
            if payload.get("checked"):
                hints["highlight_errors"] += 1
            first_digit = t if first_digit is None else first_digit
        elif kind in ("note_remove", "erase") and notes_before[cell] & ~state["n"][cell] & 1 << int(solution[cell]) - 1:
            name, right = cell_name(cell), int(solution[cell])   # «Стереть» wipes the notes of an empty cell too
            findings.append({"type": "note_error", "t_ms": t, "cell": name, "digit": right,
                             "text": f"Из заметок {name} убрана верная цифра {right}."})
        for other in [c for c, record in placed.items() if state["v"][c] != str(record["digit"])]:
            close(other, t)                                    # the digit is gone: a slip, or the mistake is fixed
        if kind in ("undo", "redo"):                           # a wrong digit that came back without a `place`
            for back in (c for c in range(81) if state["v"][c] not in (before[c], "0", solution[c])
                         and (c, state["v"][c]) not in filled):
                placed[back] = {"t": t, "digit": int(state["v"][back]), "wrong": True, "position": pos,
                                "conflict": _conflict(before, back, int(state["v"][back]))}
        if auto and state["v"] != before:
            autofilled.append(t)                               # no find, no miss and no mistake of its own
            filled.add((cell, str(digit)))
        elif kind == "place" and state["v"] != before:
            wrong = str(digit) != solution[cell]
            placed[cell] = {"t": t, "digit": digit, "wrong": wrong, "position": pos,
                            "conflict": _conflict(before, cell, digit) if wrong else None}
            if not wrong:
                place_times.append(t)
                moves += 1
                technique = solver.justify(pos, cell, digit, known)     # also for a hinted move: it feeds `known`
                if shown == (cell, digit):
                    hinted += 1
                else:
                    if technique:
                        techniques[technique] += 1
                    else:
                        name = cell_name(cell)
                        findings.append({"type": "unexplained", "t_ms": t, "cell": name, "digit": digit,
                                         "technique": None, "position": pos,
                                         "text": f"{name} = {digit}: решатель не нашёл обоснования для этого хода."})
                shown = None
        new_pos = position()
        if new_pos != pos:
            fresh = simple_moves(t, new_pos)
            for key, item in available.items():
                if key in fresh:
                    fresh[key] = item                          # still waiting since the same moment
                elif item.get("missed") and new_pos[key[0]] == str(key[1]) and not auto:
                    miss(key, item, t, True)
            pos, available = new_pos, fresh
        prev_t = prev_t if idle else t
    for cell, record in placed.items():
        if record["wrong"]:
            error(cell, record, None)
    for key, item in available.items():
        if item.get("missed"):
            miss(key, item, prev_t, False)
    if autofilled:
        findings.append({"type": "autofill", "t_ms": autofilled[0], "count": len(autofilled),
                         "text": f"Автозавершение: цифр поставлено кнопкой «Заполнить остальное» — {len(autofilled)}; "
                                 "это не ходы игрока."})
    findings.sort(key=lambda finding: finding["t_ms"])
    count = Counter(finding["type"] for finding in findings)
    thirds = None
    if len(place_times) >= 3:
        one, two = (place_times[ceil(len(place_times) * part / 3) - 1] for part in (1, 2))
        thirds = [_seconds(one), _seconds(two - one), _seconds(prev_t - two)]
    metrics = {"version": VERSION, "active_s": _seconds(prev_t), "moves": moves, "errors": count["error"],
               "slips": count["slip"], "misses": count["miss"], "stalls": count["stall"],
               "note_errors": count["note_error"], "unexplained": count["unexplained"], "hinted_moves": hinted,
               "autofilled": len(autofilled),
               "hints": dict(hints), "techniques": dict(techniques), "stuck_techniques": dict(stuck),
               "first_digit_s": None if first_digit is None else _seconds(first_digit), "thirds_s": thirds,
               "longest_gap_s": _seconds(longest_gap)}
    return {"metrics": metrics, "findings": findings}
