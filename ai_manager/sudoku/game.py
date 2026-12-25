"""The game reducer: a board and its notes are nothing but the events played in order.

Pure Python, no Django and no solution of the grid here. `static/js/sudoku_game.js` holds the same
rules; both are checked against `tests/sudoku/reducer_cases.json`.

state = {"v": 81 chars, "n": 81 note masks (bit d-1 = digit d), "u": undo stack, "r": redo stack};
a stack entry is a list of cell changes [cell, digit_before, notes_before, digit_after, notes_after].
"""
from .engine.grid import PEERS

BOARD_FREE = ("pause", "resume", "complete", "check_failed", "abandon")     # recorded, the board stays as it is
SHOW_ONLY_HINTS = ("check_board", "next_step")


class Invalid(ValueError):
    """An event the rules do not allow (a given cell, a digit outside 1–9, an unknown type)."""


def new_state(givens):
    return {"v": givens, "n": [0] * 81, "u": [], "r": []}


def _cell(givens, event):
    cell = event.get("cell")
    if type(cell) is not int or not 0 <= cell <= 80:
        raise Invalid("Нет такой клетки.")
    if givens[cell] != "0":
        raise Invalid("Исходную цифру менять нельзя.")
    return cell


def _digit(value):
    if type(value) is not int or not 1 <= value <= 9:
        raise Invalid("Цифра должна быть от 1 до 9.")
    return value


def _changes(givens, state, event):
    """Cell changes the event makes, or None for an undo/redo/board-free event. Raises before any change."""
    kind = event.get("type")
    values, notes = state["v"], state["n"]
    payload = event.get("payload") or {}
    if kind == "hint":
        kind = payload.get("kind")
        if kind in SHOW_ONLY_HINTS:
            return []
        if kind == "auto_notes":
            new = payload.get("notes")
            if not isinstance(new, list) or len(new) != 81 or any(type(m) is not int or not 0 <= m < 512 for m in new):
                raise Invalid("Неверные автозаметки.")
            return [[i, 0, notes[i], 0, new[i]] for i in range(81) if values[i] == "0" and notes[i] != new[i]]
        if kind != "reveal_cell":
            raise Invalid("Неизвестный вид подсказки.")
        event = {**event, "digit": payload.get("digit")}
        kind, payload = "place", {}
    if kind == "place":
        cell, digit = _cell(givens, event), _digit(event.get("digit"))
        old = int(values[cell])
        if old == digit:
            return []
        changes = [[cell, old, notes[cell], digit, 0]]
        if payload.get("auto"):
            bit = 1 << (digit - 1)
            changes += [[p, 0, notes[p], 0, notes[p] & ~bit] for p in PEERS[cell] if notes[p] & bit]
        return changes
    if kind == "erase":
        cell = _cell(givens, event)
        return [[cell, int(values[cell]), notes[cell], 0, 0]] if values[cell] != "0" or notes[cell] else []
    if kind in ("note_add", "note_remove"):
        cell, bit = _cell(givens, event), 1 << (_digit(event.get("digit")) - 1)
        new = notes[cell] | bit if kind == "note_add" else notes[cell] & ~bit
        return [[cell, 0, notes[cell], 0, new]] if values[cell] == "0" and new != notes[cell] else []
    if kind in ("undo", "redo") or kind in BOARD_FREE:
        return None
    raise Invalid("Неизвестное действие.")


def _write(state, changes, after):
    values = list(state["v"])
    for cell, digit_before, notes_before, digit_after, notes_after in changes:
        values[cell] = str(digit_after if after else digit_before)
        state["n"][cell] = notes_after if after else notes_before
    state["v"] = "".join(values)


def apply_event(givens, state, event):
    """Apply one event in place and return the state. A refused event raises Invalid and changes nothing."""
    changes = _changes(givens, state, event)
    kind = event.get("type")
    if kind in ("undo", "redo"):
        source, target = (state["u"], state["r"]) if kind == "undo" else (state["r"], state["u"])
        if source:
            entry = source.pop()
            _write(state, entry, after=kind == "redo")
            target.append(entry)
    elif changes:
        _write(state, changes, after=True)
        state["u"].append(changes)
        state["r"] = []
    return state


def replay(givens, events, upto=None):
    """The state after the first `upto` events (all of them by default)."""
    state = new_state(givens)
    for event in events[:upto]:
        apply_event(givens, state, event)
    return state
