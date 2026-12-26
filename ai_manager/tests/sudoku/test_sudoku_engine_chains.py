from sudoku.engine.chains import simple_coloring, xy_chain
from sudoku.engine.grid import COLS, ROWS, Grid
from sudoku.engine.singles import hidden_single_box, hidden_single_line, naked_single
from tests.sudoku.conftest import cell

# Generated offline (seeded): brute.random_solution(rng), then digits removed in random order while the
# solution stays unique. Kept: puzzles where both techniques fire when only singles are applied in between.
PUZZLES = [
    ("400910000000000400050000080006002800130000062020000537910040050003000710600071000",
     "468917325391528476752436189576392841134785962829164537917243658283659714645871293"),
    ("800050710014600000000030002003060050020000000007000031000080007200000000780500429",
     "862954713314627598975138642193762854528341976647895231451289367239476185786513429"),
    ("000053087007000000000720000050001300620000004000000801703195000010080000804000030",
     "142953687987416523536728419458671392621839754379542861763195248215384976894267135"),
    ("530409010809000000020000400300180200000000004007000109000304050000700800000000006",
     "536429718849517623721638495394185267182976534657243189278364951963751842415892376"),
    ("045900001020000950000000003806010504000480000050006700000700000000008600400000098",
     "345962871721834956968571423896217534273485169154396782682749315539128647417653298"),
    ("060000020000040786000030400270600100509000008000000900005980070800400005030002000",
     "164879523392145786758236419273698154549317268681524937415983672827461395936752841"),
    ("100090306900004700050007000000070005503001000000340207000900860006000000004000001",
     "147592386968134752352687149421879635573261498689345217715923864296418573834756921"),
    ("090007000040801600005000200050000780700600012000023090000300000100006000070000100",
     "391267854247851639865439271652194783739685412418723596526318947184976325973542168"),
    ("000800400680002000000000030400501200000060004000970060100090000090010820030000005",
     "975836412683142759241759638469581273517263984328974561152698347794315826836427195"),
    ("007402000040130000108000900004000061006050030000200007000000000421000500000540010",
     "657492183942138675138675924574983261216754839389216457795821346421367598863549712"),
]
SINGLES = (hidden_single_box, hidden_single_line, naked_single)
CHAINS = (simple_coloring, xy_chain)


def cells(*names):
    return [cell(name) for name in names]


def board(keep):
    """Empty grid where the named cells keep only the listed candidates: {"с1к1": "12"}."""
    g = Grid.from_string("0" * 81)
    for name, digits in keep.items():
        for d in range(1, 10):
            if str(d) not in digits:
                g.eliminate(cell(name), d)
    return g


def drop(g, digit, *names):
    for name in names:
        g.eliminate(cell(name), digit)
    return g


def pair(g, digit, unit, *names):
    """Make `names` the only two places of the digit in the unit (a conjugate pair)."""
    for i in unit:
        if i not in cells(*names):
            g.eliminate(i, digit)
    return g


def snapshot(g):
    return g.values[:], g.cands[:]


# ---------- Simple Colouring ----------

def trap_board():
    """Digit 5: с1к1 = с1к5 = с6к5 = с6к2 (three conjugate pairs in a row); colours А: с1к1, с6к5; Б: с1к5, с6к2."""
    g = Grid.from_string("0" * 81)
    pair(g, 5, ROWS[0], "с1к1", "с1к5")
    pair(g, 5, COLS[4], "с1к5", "с6к5")
    return pair(g, 5, ROWS[5], "с6к5", "с6к2")


TRAPPED = ("с2к2", "с3к2", "с4к1", "с5к1")      # they see с1к1 (colour А) and с6к2 (colour Б)


def test_simple_coloring_trap_cell_sees_both_colours():
    step = simple_coloring(trap_board())
    assert step.technique == "simple_coloring" and step.placements == []
    assert step.cells == cells("с1к1", "с6к5", "с1к5", "с6к2") and step.digits == [5]
    assert step.eliminations == [(i, 5) for i in cells(*TRAPPED)]
    for name in ("с1к1", "с6к5", "с1к5", "с6к2") + TRAPPED:
        assert name in step.explanation
    assert "5" in step.area


def test_simple_coloring_wrap_two_cells_of_one_colour_see_each_other():
    # one more pair in column 2 gives с2к2 colour А — in the same box as с1к1 (also А): colour А is false
    g = pair(trap_board(), 5, COLS[1], "с6к2", "с2к2")
    step = simple_coloring(g)
    assert step.technique == "simple_coloring" and step.placements == []
    assert step.cells == cells("с1к1", "с2к2", "с6к5", "с1к5", "с6к2") and step.digits == [5]
    assert step.eliminations == [(i, 5) for i in cells("с1к1", "с2к2", "с6к5")]
    for name in ("с1к1", "с2к2", "с6к5", "с1к5", "с6к2"):
        assert name in step.explanation


def test_simple_coloring_absent_or_useless():
    assert simple_coloring(Grid.from_string("0" * 81)) is None
    assert simple_coloring(Grid.from_string("1" + "0" * 80)) is None
    # a single pair is left to locked candidates, although с2к1… see both its cells
    assert simple_coloring(pair(Grid.from_string("0" * 81), 5, ROWS[0], "с1к1", "с1к2")) is None
    assert simple_coloring(drop(trap_board(), 5, *TRAPPED)) is None        # coloured, but nothing to remove


def test_simple_coloring_does_not_mutate():
    g = trap_board()
    before = snapshot(g)
    assert simple_coloring(g) is not None and snapshot(g) == before


# ---------- XY-Chain ----------

FOUR = {"с1к1": "12", "с1к5": "23", "с5к5": "34", "с5к2": "14"}
FOUR_TARGETS = ("с1к2", "с2к2", "с3к2", "с4к1", "с5к1", "с6к1")
# eight links with eight different digits: no shortcut is possible
EIGHT = {"с1к1": "12", "с1к4": "23", "с4к4": "34", "с4к7": "45", "с7к7": "56", "с7к2": "67", "с5к2": "78", "с5к3": "18"}
NINE = {**EIGHT, "с5к3": "89", "с6к3": "19"}


def test_xy_chain_of_four_cells():
    step = xy_chain(board(FOUR))
    assert step.technique == "xy_chain" and step.placements == []
    assert step.cells == cells("с1к1", "с1к5", "с5к5", "с5к2") and step.digits == [1, 2, 3, 4]
    assert step.eliminations == [(i, 1) for i in cells(*FOUR_TARGETS)]
    for name in ("с1к1", "с1к5", "с5к5", "с5к2") + FOUR_TARGETS:
        assert name in step.explanation
    assert step.area == "с1к1 → с1к5 → с5к5 → с5к2"


def test_xy_chain_prefers_the_shortest_chain():
    # a three-cell chain on 5 further down the board wins over the four-cell chain that starts at с1к1
    step = xy_chain(board({**FOUR, "с7к4": "57", "с7к8": "67", "с8к7": "56"}))
    assert step.cells == cells("с7к4", "с7к8", "с8к7") and step.digits == [5, 7, 6]
    assert step.eliminations == [(i, 5) for i in cells("с7к7", "с7к9", "с8к4", "с8к5", "с8к6")]


def test_xy_chain_length_cap_is_eight_cells():
    step = xy_chain(board(EIGHT))
    assert step.cells == cells(*EIGHT) and step.digits == [1, 2, 3, 4, 5, 6, 7, 8]
    assert step.eliminations == [(i, 1) for i in cells("с1к3", "с2к3", "с3к3", "с4к1", "с5к1", "с6к1")]
    assert xy_chain(board(NINE)) is None           # the same idea with nine cells is over the cap


def test_xy_chain_absent_or_useless():
    assert xy_chain(Grid.from_string("0" * 81)) is None
    assert xy_chain(board({**FOUR, "с5к5": "35"})) is None     # the link on 4 is broken
    assert xy_chain(board({**FOUR, "с5к2": "45"})) is None     # the last cell has no 1
    assert xy_chain(board({"с1к1": "12", "с1к5": "23", "с5к5": "34", "с9к9": "14"})) is None   # last cell is not linked
    assert xy_chain(drop(board(FOUR), 1, *FOUR_TARGETS)) is None       # the chain is there, nothing to remove


def test_xy_chain_does_not_mutate():
    g = board(FOUR)
    before = snapshot(g)
    assert xy_chain(g) is not None and snapshot(g) == before


# ---------- soundness on real puzzles ----------

def test_chains_never_remove_a_solution_digit():
    fired = {f.__name__: 0 for f in CHAINS}
    for puzzle, solution in PUZZLES:
        g = Grid.from_string(puzzle)
        seen = set()
        while True:
            while step := next((s for s in (f(g) for f in SINGLES) if s), None):
                g.apply(step)
            steps = [s for s in (f(g) for f in CHAINS) if s]
            if not steps:
                break
            for step in steps:
                assert step.eliminations and not step.placements
                for i, d in step.eliminations:
                    assert solution[i] != str(d), (step.technique, puzzle, step.cells, i, d)
                seen.add(step.technique)
                g.apply(step)
        for name in seen:
            fired[name] += 1
    assert all(count >= 10 for count in fired.values()), fired
