from sudoku.engine.grid import COLS, Grid
from sudoku.engine.singles import hidden_single_box, hidden_single_line, naked_single
from sudoku.engine.wings import w_wing, xy_wing, xyz_wing
from tests.sudoku.conftest import cell

# Generated offline (seeded): brute.random_solution(rng), then digits removed in random order while the
# solution stays unique. Kept: puzzles where all three wings fire when only singles are applied in between.
PUZZLES = [
    ("530409010809000000020000400300180200000000004007000109000304050000700800000000006",
     "536429718849517623721638495394185267182976534657243189278364951963751842415892376"),
    ("900200710000081050050000092000036000049005000830000000065000030001000045490000600",
     "983254716726981354154367892512836479649175283837492561265749138371628945498513627"),
    ("031000020400060085000005000003090410000200000009640000050014600090000000007000100",
     "531489726472163985986725341623598417745231869819647532258914673194376258367852194"),
    ("300000001000300200050000470800690000020008004001050000070060500002910000100005060",
     "347526981918347256256189473834691725625738194791254638473862519562913847189475362"),
    ("004600000050700090090301800000207086003000100000900500001000050009000700700080060",
     "374698215158724693296351847415237986963845172827916534681472359549163728732589461"),
    ("601500090700090000030400000000100402302000005050600000090070004000300060000001007",
     "641587293785293146239416578967158432312749685854632719196875324578324961423961857"),
    ("807062000050104000000070600000910008603000000000008060000200050200400037045000100",
     "817562943956134782432879615524916378683745291791328564178293456269451837345687129"),
    ("200000000000930008340508097700000060005600000060059030030000006000070012000100900",
     "289467351576931248341528697793214865415683729862759134134892576958376412627145983"),
    ("900038000400706000008002500001060040002000000305000800000903060000500074000007080",
     "956138427423756918178492536891365742742819653365274891287943165639581274514627389"),
    ("300040010000000980000230000000000000760300005000005030006070000007401820102000054",
     "378946512624157983915238467853624179761389245249715638486572391537491826192863754"),
]
SINGLES = (hidden_single_box, hidden_single_line, naked_single)
WINGS = (xy_wing, xyz_wing, w_wing)


def board(cells):
    """Empty grid where the named cells keep only the listed candidates: {"с1к1": "12"}."""
    g = Grid.from_string("0" * 81)
    for name, keep in cells.items():
        for d in range(1, 10):
            if str(d) not in keep:
                g.eliminate(cell(name), d)
    return g


def drop(g, digit, *names):
    for name in names:
        g.eliminate(cell(name), digit)
    return g


def snapshot(g):
    return g.values[:], g.cands[:]


# ---------- XY-Wing ----------

XY = {"с1к1": "12", "с1к5": "13", "с2к2": "23"}
XY_TARGETS = ("с1к2", "с1к3", "с2к4", "с2к5", "с2к6")


def test_xy_wing_removes_z_from_cells_that_see_both_pincers():
    step = xy_wing(board(XY))
    assert step.technique == "xy_wing" and step.placements == []
    assert step.cells == [cell("с1к1"), cell("с1к5"), cell("с2к2")] and step.digits == [3, 1, 2]
    assert step.eliminations == [(cell(name), 3) for name in XY_TARGETS]
    for name in ("с1к1", "с1к5", "с2к2") + XY_TARGETS:
        assert name in step.explanation
    assert "с1к1" in step.area


def test_xy_wing_absent_or_useless():
    assert xy_wing(Grid.from_string("0" * 81)) is None
    assert xy_wing(board({**XY, "с2к2": "24"})) is None        # pincers do not share z
    assert xy_wing(board({**XY, "с2к2": "13"})) is None        # both pincers hang on the same pivot digit
    assert xy_wing(board({**XY, "с1к1": "123"})) is None       # the pivot is not bivalue
    assert xy_wing(board({"с1к1": "12", "с1к5": "13", "с9к9": "23"})) is None   # second pincer does not see the pivot
    assert xy_wing(drop(board(XY), 3, *XY_TARGETS)) is None    # the wing is there, nothing to remove


def test_xy_wing_does_not_mutate():
    g = board(XY)
    before = snapshot(g)
    assert xy_wing(g) is not None and snapshot(g) == before


# ---------- XYZ-Wing ----------

XYZ = {"с1к1": "123", "с1к5": "13", "с2к2": "23"}


def test_xyz_wing_removes_z_from_cells_that_see_all_three():
    step = xyz_wing(board(XYZ))
    assert step.technique == "xyz_wing" and step.placements == []
    assert step.cells == [cell("с1к1"), cell("с1к5"), cell("с2к2")] and step.digits == [3, 1, 2]
    assert step.eliminations == [(cell("с1к2"), 3), (cell("с1к3"), 3)]      # с2к4… do not see the pivot
    for name in ("с1к1", "с1к5", "с2к2", "с1к2", "с1к3"):
        assert name in step.explanation


def test_xyz_wing_absent_or_useless():
    assert xyz_wing(Grid.from_string("0" * 81)) is None
    assert xyz_wing(board(XY)) is None                         # pivot with two candidates is an XY-Wing
    assert xyz_wing(board({**XYZ, "с2к2": "24"})) is None      # pincer has a digit the pivot lacks
    assert xyz_wing(board({**XYZ, "с2к2": "13"})) is None      # equal pincers
    assert xyz_wing(board({"с1к1": "123", "с1к5": "13", "с5к5": "23"})) is None
    assert xyz_wing(drop(board(XYZ), 3, "с1к2", "с1к3")) is None


def test_xyz_wing_does_not_mutate():
    g = board(XYZ)
    before = snapshot(g)
    assert xyz_wing(g) is not None and snapshot(g) == before


# ---------- W-Wing (the shape of the owner's example, docs/specs/sudoku.md section 5) ----------

W_TARGETS = ("с1к4", "с2к4", "с3к4", "с4к6", "с5к6", "с6к6")      # cells that see both с1к6 and с4к4


def w_board(a="с1к6", b="с4к4", link_col=5, link=("с2к5", "с4к5")):
    g = board({a: "47", b: "47"})
    for i in COLS[link_col - 1]:
        if i not in (cell(link[0]), cell(link[1])):
            g.eliminate(i, 7)
    return g


def test_w_wing_owner_example():
    g = drop(w_board(), 4, *W_TARGETS[1:])         # as in the owner's game: only с1к4 still holds a 4
    step = w_wing(g)
    assert step.technique == "w_wing" and step.placements == []
    assert step.cells == [cell("с1к6"), cell("с4к4"), cell("с2к5"), cell("с4к5")] and step.digits == [4, 7]
    assert step.eliminations == [(cell("с1к4"), 4)]
    for name in ("с1к6", "с4к4", "с2к5", "с4к5", "с1к4"):
        assert name in step.explanation


def test_w_wing_lists_every_cell_that_sees_both_ends():
    assert w_wing(w_board()).eliminations == [(cell(name), 4) for name in W_TARGETS]


def test_w_wing_absent_or_useless():
    assert w_wing(Grid.from_string("0" * 81)) is None
    assert w_wing(board({"с1к6": "47", "с4к4": "47"})) is None             # no strong link on 7
    assert w_wing(w_board(link_col=9, link=("с2к9", "с4к9"))) is None      # с2к9 does not see с1к6
    assert w_wing(w_board(b="с1к4")) is None                               # the two cells see each other: naked pair
    g = w_board()
    g.eliminate(cell("с4к4"), 4)
    g.cands[cell("с4к4")] |= 1 << 7                                        # {7, 8}: different pairs
    assert w_wing(g) is None
    assert w_wing(drop(w_board(), 4, *W_TARGETS)) is None                  # the wing is there, nothing to remove


def test_w_wing_does_not_mutate():
    g = w_board()
    before = snapshot(g)
    assert w_wing(g) is not None and snapshot(g) == before


# ---------- soundness on real puzzles ----------

def test_wings_never_remove_a_solution_digit():
    fired = {f.__name__: 0 for f in WINGS}
    for puzzle, solution in PUZZLES:
        g = Grid.from_string(puzzle)
        seen = set()
        while True:
            while step := next((s for s in (f(g) for f in SINGLES) if s), None):
                g.apply(step)
            steps = [s for s in (f(g) for f in WINGS) if s]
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
