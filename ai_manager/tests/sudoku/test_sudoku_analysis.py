"""Analysis of a finished game: misses, stalls, mistakes, slips, techniques, tempo, hints (spec section 7)."""
import ast
from pathlib import Path

import pytest

from sudoku import analysis
from sudoku.analysis import analyze
from sudoku.engine.solver import direct_singles, solve_logic
from tests.sudoku.conftest import EMPTY, REF_GIVENS, REF_SOLUTION, REF_STUCK, cell, wrong_digit

T = {"stall_s": 45, "miss_s": 60, "idle_s": 20, "slip_s": 3}
NINE = (cell("с3к7"), 9)
ORDER = [move for step in solve_logic(REF_GIVENS).steps for move in step.placements]     # how the solver fills the grid


class Play:
    """Builds the event list of an artificial game on the reference grid."""

    def __init__(self):
        self.events, self.t, self.board = [], 0, list(REF_GIVENS)

    def add(self, type_, cell_=None, digit=None, dt=2, payload=None, **more):
        payload = {**(payload or {}), **more}
        self.t += int(dt * 1000)
        self.events.append({"seq": len(self.events) + 1, "t_ms": self.t, "type": type_, "cell": cell_, "digit": digit,
                            "payload": payload})
        return self

    def put(self, cell_, digit, dt=2, **payload):
        self.board[cell_] = str(digit)
        return self.add("place", cell_, digit, dt, **payload)

    def singles(self):
        return direct_singles("".join(self.board))

    def rest(self, dt=2):
        for cell_, digit in ORDER:
            if self.board[cell_] != REF_SOLUTION[cell_]:
                self.put(cell_, digit, dt)
        return self.add("complete", dt=0)

    def run(self, thresholds=T):
        return analyze(REF_GIVENS, REF_SOLUTION, self.events, thresholds)


def of(result, kind):
    return [f for f in result["findings"] if f["type"] == kind]


def missed_nine(wait=300):
    """The owner's game of 25.12: every other simple move is made, the nine of с3к7 is not seen for five minutes."""
    play = Play()
    todo = iter(ORDER)
    while NINE not in play.singles():
        play.put(*next(todo))
    while others := [move for move in play.singles() if move != NINE]:
        play.put(*others[0])
    play.put(*NINE, dt=wait)
    return play.rest()


def test_missed_nine_r3c7_is_found_and_only_it():
    result = missed_nine().run()
    misses = of(result, "miss")
    assert [(m["cell"], m["digit"]) for m in misses] == [("с3к7", 9)]
    miss = misses[0]
    assert miss["technique"] == "hidden_single_box" and miss["technique_name"] == "Скрытая одиночка в квадрате"
    assert 300 <= miss["waited_s"] <= 420 and miss["idle_s"] == 280          # five minutes of silence minus the first 20 s
    assert "простоя" in miss["text"]
    assert len(miss["position"]) == 81 and miss["position"][cell("с3к7")] == "0"
    assert direct_singles(miss["position"]).get(NINE) == "hidden_single_box"          # it really was there to take
    assert "с3к7" in miss["text"] and "9" in miss["text"]
    assert result["metrics"]["misses"] == 1 and result["metrics"]["errors"] == 0
    stalls = of(result, "stall")
    assert len(stalls) == 1 and stalls[0]["waited_s"] == 300 and stalls[0]["technique"] == "hidden_single_box"
    assert stalls[0]["available"] == [{"cell": "с3к7", "digit": 9, "technique": "hidden_single_box"}]
    assert result["metrics"]["stuck_techniques"] == {"hidden_single_box": 1}


def test_finding_format():
    for finding in missed_nine().run()["findings"]:
        assert {"type", "t_ms", "text"} <= set(finding) and isinstance(finding["t_ms"], int)
        if "cell" in finding:
            assert finding["cell"][0] == "с" and finding["cell"][2] == "к"           # «с3к7», not an index
        if finding.get("technique"):
            assert finding["technique_name"]
    times = [f["t_ms"] for f in missed_nine().run()["findings"]]
    assert times == sorted(times)


def test_fast_clean_game_has_no_misses():
    """Twenty singles are available at once and are placed one by one: none of them is a «miss»."""
    result = Play().rest(dt=5).run()
    assert result["findings"] == []
    metrics = result["metrics"]
    assert (metrics["misses"], metrics["stalls"], metrics["errors"], metrics["slips"], metrics["unexplained"]) == (0, 0, 0, 0, 0)
    assert metrics["moves"] == 58 and sum(metrics["techniques"].values()) == 58
    assert "w_wing" in metrics["techniques"] and metrics["techniques"]["hidden_single_box"] > 10


def test_miss_needs_a_long_idle_time():
    play = Play()
    first = sorted(play.singles())[:6]
    for move in first[1:]:
        play.put(*move, dt=30)                                 # 150 s pass, but a digit goes down every 30 s
    play.put(*first[0], dt=30)
    assert of(play.rest().run(), "miss") == []
    slow = Play()
    slow.add("note_add", EMPTY[0], 1, dt=60).add("note_add", EMPTY[0], 2, dt=60)      # two long silences: 40 s + 40 s idle
    slow.put(*first[0], dt=1)
    misses = of(slow.rest().run(), "miss")
    assert (first[0][0] in [cell(m["cell"]) for m in misses]) and all(m["waited_s"] >= 121 and m["idle_s"] == 80 for m in misses)
    assert len(misses) == len(Play().singles())                # everything that was available during those silences


def test_busy_start_is_not_a_miss():
    """The first game from the phone: dozens of moves are there at 0:00 and I am busy with other cells.
    Two minutes of notes, an action every 15 s — nothing waited while I was idle, so nothing is a miss."""
    play = Play()
    for n in range(8):
        play.add("note_add", EMPTY[n], 1, dt=15)
    result = play.rest(dt=5).run()
    assert of(result, "miss") == [] and result["metrics"]["misses"] == 0 and of(result, "stall") == []


def test_only_idle_time_counts_towards_a_miss():
    """A silence between two actions gives its length minus the first 20 s; a miss needs more than 60 s of that."""
    def game(silences, thresholds=T):
        play = Play()
        for n in range(silences):
            play.add("note_add", EMPTY[n], 1, dt=30)
        return of(play.rest(dt=1).run(thresholds), "miss")
    assert game(6) == []                                       # 6 × (30 − 20) = 60 s: not more than the threshold
    misses = game(7)                                           # 70 s
    assert len(misses) == len(Play().singles()) and all(m["idle_s"] == 70 and m["waited_s"] >= 211 for m in misses)
    assert game(7, {**T, "idle_s": 25}) == []                  # 7 × 5 s: the idle threshold comes from the settings
    paused = Play().add("pause", dt=50).add("resume", dt=0)    # the clock stands still in a pause: one silence of 90 s
    assert {m["idle_s"] for m in of(paused.put(*ORDER[0], dt=40).rest().run(), "miss")} == {70}


def test_autofilled_moves_are_marked_and_are_neither_finds_nor_misses():
    """«Заполнить остальное» places the last digits: they are the site's moves, not the player's."""
    play = Play()
    for move in ORDER[:-6]:
        play.put(*move)
    play.add("note_add", ORDER[-1][0], 1, dt=200)              # a long silence: placed by hand they would be misses
    for n, move in enumerate(ORDER[-6:]):
        play.put(*move, dt=0, autofill=True)
    result = play.add("complete", dt=0).run()
    metrics = result["metrics"]
    assert of(result, "miss") == [] and metrics["misses"] == 0 and metrics["errors"] == 0
    assert metrics["autofilled"] == 6 and metrics["moves"] == 52 and sum(metrics["techniques"].values()) == 52
    marks = of(result, "autofill")
    assert len(marks) == 1 and marks[0]["count"] == 6 and "Заполнить остальное" in marks[0]["text"]
    assert Play().rest().run()["metrics"]["autofilled"] == 0
    by_hand = Play()                                           # the same game with the last six placed by the player
    for move in ORDER[:-6]:
        by_hand.put(*move)
    by_hand.add("note_add", ORDER[-1][0], 1, dt=200)
    assert of(by_hand.rest(dt=0).run(), "miss") and by_hand.run()["metrics"]["moves"] == 58


def test_wrong_autofilled_digit_is_not_a_mistake_of_its_own_even_after_redo():
    """A wrong digit from «Заполнить остальное» follows from an earlier mistake, which is already recorded.
    Taking it back and returning it with «Вернуть» does not turn it into the player's mistake."""
    a = EMPTY[0]
    events = lambda **mark: Play().put(a, wrong_digit(a), **mark).add("undo", dt=1).add("redo", dt=5).add("abandon", dt=5)   # noqa: E731
    result = events(autofill=True).run()
    assert of(result, "error") == [] and result["metrics"]["errors"] == 0 and result["metrics"]["autofilled"] == 1
    assert result["metrics"]["slips"] == 0
    assert events().run()["metrics"]["errors"] == 1            # the same by hand is a mistake, as before


def test_stall_lists_what_was_available():
    play = Play()
    play.add("note_add", EMPTY[0], 1, dt=50)
    stall = of(play.rest().run(), "stall")[0]
    assert stall["t_ms"] == 0 and stall["waited_s"] == 50 and stall["position"] == REF_GIVENS
    assert len(stall["available"]) == len(Play().singles()) and "Было доступно" in stall["text"]
    assert of(Play().rest(dt=44).run(), "stall") == [] and len(of(Play().rest(dt=46).run(), "stall")) == 58


def test_pause_does_not_cut_a_stall_in_two():
    """The game clock stands still in a pause: 40 s of thinking before it and 40 s after are one silence of 80 s."""
    play = Play().add("pause", dt=40).add("resume", dt=0)
    result = play.put(*ORDER[0], dt=40).rest().run()
    stalls = of(result, "stall")
    assert [(s["t_ms"], s["waited_s"]) for s in stalls] == [(0, 80)] and result["metrics"]["longest_gap_s"] == 80
    play = Play().add("pause", dt=50).add("resume", dt=0)       # already long before the pause: still one stall
    assert [(s["t_ms"], s["waited_s"]) for s in of(play.put(*ORDER[0], dt=40).rest().run(), "stall")] == [(0, 90)]


def test_wrong_digit_brought_back_by_redo_is_an_error():
    a = cell("с1к2")
    play = Play().put(a, 9).add("undo", dt=1).add("redo", dt=1).add("note_add", EMPTY[5], 3, dt=20).add("erase", a, dt=10)
    result = play.rest().run()
    errors = of(result, "error")
    assert [(e["cell"], e["digit"], e["fixed_after_s"]) for e in errors] == [("с1к2", 9, 30)]
    assert result["metrics"]["errors"] == 1


def test_erase_that_wipes_the_right_note_is_a_note_error():
    a = EMPTY[0]
    right, other = int(REF_SOLUTION[a]), wrong_digit(a)
    result = Play().add("note_add", a, right).add("note_add", a, other).add("erase", a).rest().run()
    assert [(f["cell"], f["digit"]) for f in of(result, "note_error")] == [("с1к2", right)]
    result = Play().add("note_add", a, other).add("erase", a).rest().run()      # only a wrong note is wiped: fine
    assert of(result, "note_error") == []


def test_stall_without_simple_moves_names_the_solver_step():
    play = Play()
    for i, ch in enumerate(REF_STUCK):                         # everything the simpler techniques give
        if ch != "0" and REF_GIVENS[i] == "0":
            play.put(i, int(ch))
    while play.singles():
        play.put(*next(iter(play.singles())))
    play.put(cell("с1к6"), 4, dt=120)                          # two minutes on the W-Wing
    result = play.rest().run()
    stall = of(result, "stall")[0]
    assert stall["available"] == [] and stall["technique"] == "w_wing" and "W-Wing" in stall["text"]
    assert result["metrics"]["stuck_techniques"] == {"w_wing": 1} and of(result, "miss") == []


def test_wrong_digit_error_with_contradiction_and_fix_time():
    a = cell("с1к2")                                           # row 1 already holds 9 and 1
    play = Play().put(a, 9).add("note_add", EMPTY[5], 3, dt=5).add("erase", a, dt=7)
    play.board[a] = "0"
    other = wrong_digit(EMPTY[10]) if wrong_digit(EMPTY[10]) not in (9, 1) else 2
    play.put(EMPTY[10], other, dt=1)
    never = play.board[EMPTY[10]]
    play.board[EMPTY[10]] = "0"
    result = analyze(REF_GIVENS, REF_SOLUTION, play.add("abandon").events, T)
    errors = of(result, "error")
    assert [(e["cell"], e["digit"]) for e in errors] == [("с1к2", 9), (f"с{EMPTY[10] // 9 + 1}к{EMPTY[10] % 9 + 1}", int(never))]
    assert errors[0]["contradiction"] == "строка 1" and "строке 1" in errors[0]["text"] and errors[0]["fixed_after_s"] == 12
    assert errors[1]["fixed_after_s"] is None and "не исправлена" in errors[1]["text"]
    assert result["metrics"]["errors"] == 2 and result["metrics"]["slips"] == 0


def test_wrong_digit_without_visible_conflict():
    from sudoku.engine.grid import Grid
    free = next((i, d) for i in EMPTY for d in range(1, 10)
                if Grid.from_string(REF_GIVENS).has(i, d) and str(d) != REF_SOLUTION[i])
    error = of(Play().put(*free).add("abandon", dt=30).run(), "error")[0]
    assert error["contradiction"] is None and "не совпадает с решением" in error["text"]


def test_slip_is_counted_separately():
    a = EMPTY[0]
    play = Play().put(a, wrong_digit(a)).add("undo", dt=1.5)
    play.board[a] = "0"
    result = play.rest().run()
    assert of(result, "error") == [] and result["metrics"]["errors"] == 0 and result["metrics"]["slips"] == 1
    slip = of(result, "slip")[0]
    assert slip["cell"] == "с1к2" and slip["waited_s"] == 1.5 and "Промах" in slip["text"]
    slow = Play().put(a, wrong_digit(a)).add("undo", dt=3.5)                         # not a slip: a mistake
    slow.board[a] = "0"
    assert slow.rest().run()["metrics"]["errors"] == 1


def test_missing_note_is_not_error():
    """Notes are incomplete on purpose: a digit that was never written is no mistake; a removed right one is."""
    a = EMPTY[0]
    right, other = int(REF_SOLUTION[a]), wrong_digit(a)
    play = Play().add("note_add", a, other).add("note_remove", a, other).add("note_add", EMPTY[1], wrong_digit(EMPTY[1]))
    result = play.rest().run()
    assert of(result, "note_error") == [] and result["metrics"]["note_errors"] == 0 and result["findings"] == []
    play = Play().add("note_add", a, right).add("note_remove", a, right)
    result = play.rest().run()
    assert [(f["cell"], f["digit"]) for f in of(result, "note_error")] == [("с1к2", right)]
    assert result["metrics"]["note_errors"] == 1


def test_unexplained_move_is_neutral():
    """A right digit that no technique chain gives at that moment is reported, never called a guess."""
    grid = "0" * 81
    result = analyze(grid, REF_SOLUTION, [{"seq": 1, "t_ms": 1000, "type": "place", "cell": 0, "digit": 9, "payload": {}},
                                          {"seq": 2, "t_ms": 2000, "type": "abandon", "cell": None, "digit": None, "payload": {}}], T)
    found = of(result, "unexplained")
    assert len(found) == 1 and found[0]["cell"] == "с1к1" and "решатель не нашёл обоснования" in found[0]["text"]
    assert "угад" not in found[0]["text"].lower() and result["metrics"]["techniques"] == {}
    assert found[0]["technique"] is None and result["metrics"]["unexplained"] == 1
    source = Path(analysis.__file__).read_text(encoding="utf-8").lower()
    assert "угад" not in source and "guess" not in source      # the word is not in the code at all


def test_hinted_moves_are_not_my_finds():
    play = Play()
    first, second, third = sorted(play.singles())[:3]
    play.add("hint", first[0], payload={"kind": "reveal_cell", "digit": first[1]})
    play.board[first[0]] = str(first[1])
    play.add("hint", payload={"kind": "next_step", "stage": 2, "technique": "hidden_single_box", "cell": second[0],
                              "digit": second[1]})
    play.put(*second)                                          # the move the hint has just shown
    play.add("hint", kind="check_board", wrong_cells=[])
    play.put(*third)                                           # my own
    result = play.rest().run()
    metrics = result["metrics"]
    assert metrics["hints"] == {"reveal_cell": 1, "next_step": 1, "check_board": 1} and metrics["hinted_moves"] == 2
    assert metrics["moves"] == 57 and sum(metrics["techniques"].values()) == 56       # 58 − revealed − shown
    hints = of(result, "hint")
    assert [h["kind"] for h in hints] == ["reveal_cell", "next_step", "check_board"] and hints[0]["cell"] == f"с{first[0] // 9 + 1}к{first[0] % 9 + 1}"
    highlighted = Play().put(*first, checked=True).rest().run()
    assert highlighted["metrics"]["hints"] == {"highlight_errors": 1}


def test_tempo():
    play = Play()
    play.add("note_add", EMPTY[0], 1, dt=10)
    result = play.rest(dt=3).run()
    tempo = result["metrics"]
    assert tempo["first_digit_s"] == 13 and tempo["longest_gap_s"] == 10 and tempo["active_s"] == 10 + 58 * 3
    assert len(tempo["thirds_s"]) == 3 and sum(tempo["thirds_s"]) == tempo["active_s"]
    assert tempo["thirds_s"][1] == pytest.approx(57, abs=4)


def test_thresholds_come_from_settings(settings):
    assert settings.SUDOKU_ANALYSIS == {"stall_s": 45, "miss_s": 60, "idle_s": 20, "slip_s": 3}
    assert analysis.VERSION >= 3                               # the idle-time rule: older analyses are recomputed
    play = missed_nine(wait=50)
    assert of(play.run(), "miss") == [] and len(of(play.run(), "stall")) == 1
    assert of(play.run({"stall_s": 10, "miss_s": 40, "idle_s": 20, "slip_s": 3}), "miss") == []      # 30 s idle
    strict = play.run({"stall_s": 10, "miss_s": 40, "idle_s": 5, "slip_s": 3})
    assert [(m["cell"], m["digit"]) for m in of(strict, "miss")] == [("с3к7", 9)]
    assert of(play.run({"stall_s": 55, "miss_s": 60, "idle_s": 20, "slip_s": 3}), "stall") == []


def test_technique_wording_is_tentative():
    """How the player really reasoned is unknown: every text that names a technique says so."""
    texts = [f["text"] for f in missed_nine().run()["findings"] if f.get("technique")]
    assert texts and all("предположительно" in text for text in texts)


def test_wrong_digits_are_transparent_for_the_solver():
    """The solver looks at the board without the wrong digits, so a mistake does not make later moves «unexplained»."""
    a = EMPTY[0]
    play = Play().put(a, wrong_digit(a))
    play.board[a] = "0"                                        # for the helper: the cell still has to be solved
    result = play.rest().run()
    assert result["metrics"]["unexplained"] == 0 and result["metrics"]["errors"] == 1
    assert of(result, "error")[0]["fixed_after_s"] is not None


def test_analysis_is_plain_python():
    tree = ast.parse(Path(analysis.__file__).read_text(encoding="utf-8"))
    modules = [n.module or "" for n in ast.walk(tree) if isinstance(n, ast.ImportFrom)] + \
              [a.name for n in ast.walk(tree) if isinstance(n, ast.Import) for a in n.names]
    assert not [m for m in modules if m.startswith(("django", "core")) or m in ("models", "services")]
    assert isinstance(analysis.VERSION, int)
