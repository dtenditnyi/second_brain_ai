"""The reducer: a game state is nothing but its events played in order (G6)."""
import copy
import json
from pathlib import Path

import pytest
from hypothesis import given, settings, strategies as st

from sudoku.game import Invalid, apply_event, new_state, replay
from tests.sudoku.conftest import EMPTY, REF_GIVENS

CASES = json.loads((Path(__file__).parent / "reducer_cases.json").read_text(encoding="utf-8"))
AUTO = [0 if ch != "0" else 7 for ch in REF_GIVENS]       # «AUTO» in the cases file: notes 1,2,3 in every empty cell


def events_of(case):
    events = copy.deepcopy(case["events"])
    for event in events:
        if event.get("payload", {}).get("notes") == "AUTO":
            event["payload"]["notes"] = AUTO
    return events


@pytest.mark.parametrize("case", CASES, ids=[c["name"] for c in CASES])
def test_shared_cases(case):
    state = replay(REF_GIVENS, events_of(case))
    for cell, digit in case["cells"].items():
        assert state["v"][int(cell)] == str(digit), f"cell {cell}"
    for cell, mask in case["notes"].items():
        assert state["n"][int(cell)] == mask, f"notes of cell {cell}"
    assert (len(state["u"]), len(state["r"])) == (case["undo"], case["redo"])
    assert all(state["v"][i] == ch for i, ch in enumerate(REF_GIVENS) if ch != "0")


cells = st.sampled_from(EMPTY)
digits = st.integers(1, 9)
event = st.one_of(
    st.builds(lambda c, d, a: {"type": "place", "cell": c, "digit": d, "payload": {"auto": a}}, cells, digits, st.booleans()),
    st.builds(lambda c: {"type": "erase", "cell": c}, cells),
    st.builds(lambda t, c, d: {"type": t, "cell": c, "digit": d}, st.sampled_from(["note_add", "note_remove"]), cells, digits),
    st.sampled_from([{"type": "undo"}, {"type": "redo"}, {"type": "pause"}, {"type": "resume"}, {"type": "check_failed"}]),
    st.builds(lambda c, d: {"type": "hint", "cell": c, "payload": {"kind": "reveal_cell", "digit": d}}, cells, digits),
    st.just({"type": "hint", "payload": {"kind": "auto_notes", "notes": AUTO}}),
)


@settings(max_examples=150, deadline=None)
@given(st.lists(event, max_size=60))
def test_replay_equals_state(events):
    state = new_state(REF_GIVENS)
    snapshots = []
    for e in events:
        state = apply_event(REF_GIVENS, state, e)
        snapshots.append(copy.deepcopy(state))
        assert all(state["v"][i] == ch for i, ch in enumerate(REF_GIVENS) if ch != "0")
        assert all(not state["n"][i] for i in range(81) if state["v"][i] != "0")       # notes only in empty cells
    assert replay(REF_GIVENS, events) == state
    for upto in range(len(events) + 1):                                              # any moment in the past
        assert replay(REF_GIVENS, events, upto=upto) == (snapshots[upto - 1] if upto else new_state(REF_GIVENS))
    for _ in range(len(state["u"])):                                                 # undoing everything = clean board
        state = apply_event(REF_GIVENS, state, {"type": "undo"})
    assert (state["v"], state["n"]) == (REF_GIVENS, [0] * 81)


def test_state_at_any_moment():
    events = [{"type": "place", "cell": 1, "digit": 5}, {"type": "note_add", "cell": 2, "digit": 3},
              {"type": "erase", "cell": 1}, {"type": "undo"}]
    assert replay(REF_GIVENS, events, upto=0) == new_state(REF_GIVENS)
    assert replay(REF_GIVENS, events, upto=1)["v"][1] == "5"
    assert replay(REF_GIVENS, events, upto=2)["n"][2] == 4
    assert replay(REF_GIVENS, events, upto=3)["v"][1] == "0"
    assert replay(REF_GIVENS, events)["v"][1] == "5"


def test_state_is_json_and_events_are_not_modified():
    events = [{"type": "note_add", "cell": 2, "digit": 3}, {"type": "place", "cell": 1, "digit": 5, "payload": {"auto": True}}]
    before = copy.deepcopy(events)
    state = replay(REF_GIVENS, events)
    assert json.loads(json.dumps(state)) == state and events == before
    assert set(state) == {"v", "n", "u", "r"}


@pytest.mark.parametrize("bad", [
    {"type": "place", "cell": 0, "digit": 5},                 # a given cell
    {"type": "erase", "cell": 0},
    {"type": "note_add", "cell": 0, "digit": 5},
    {"type": "note_remove", "cell": 0, "digit": 5},
    {"type": "hint", "cell": 0, "payload": {"kind": "reveal_cell", "digit": 5}},
    {"type": "place", "cell": 1, "digit": 0},
    {"type": "place", "cell": 1, "digit": 10},
    {"type": "place", "cell": 1, "digit": "5"},
    {"type": "place", "cell": 1, "digit": True},
    {"type": "place", "cell": 81, "digit": 5},
    {"type": "place", "cell": -1, "digit": 5},
    {"type": "place", "cell": None, "digit": 5},
    {"type": "note_add", "cell": 1, "digit": None},
    {"type": "erase"},
    {"type": "hint", "payload": {"kind": "auto_notes", "notes": [1, 2]}},
    {"type": "hint", "payload": {"kind": "teleport"}},
    {"type": "explode"},
    {},
])
def test_given_cells_cannot_change(bad):
    state = replay(REF_GIVENS, [{"type": "note_add", "cell": 1, "digit": 2}])
    before = copy.deepcopy(state)
    with pytest.raises(Invalid):
        apply_event(REF_GIVENS, state, bad)
    assert state == before                                    # a refused event leaves no trace
