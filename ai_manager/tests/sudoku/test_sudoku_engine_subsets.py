import pytest

from sudoku.engine.grid import Grid
from sudoku.engine.singles import hidden_single_box, hidden_single_line, naked_single
from sudoku.engine.subsets import hidden_pair, hidden_quad, hidden_triple, naked_pair, naked_quad, naked_triple
from tests.sudoku.conftest import REF_STUCK

NAKED = {naked_pair: [(1, 2), (1, 2)], naked_triple: [(1, 2), (2, 3), (1, 3)],
         naked_quad: [(1, 2), (2, 3), (3, 4), (1, 4)]}
HIDDEN = {hidden_pair: 2, hidden_triple: 3, hidden_quad: 4}
BOX1_REST = [9, 10, 11, 18, 19, 20]


def keep_only(g, i, digits):
    for d in range(1, 10):
        if d not in digits:
            g.eliminate(i, d)


def naked_position(find):
    """Empty board, the first cells of row 1 hold the subset: с1к1 = {1,2}, с1к2 = {2,3}, …"""
    g = Grid.from_string("0" * 81)
    for i, digits in enumerate(NAKED[find]):
        keep_only(g, i, digits)
    return g


def hidden_position(find):
    """Empty board, digits 1..n are removed from row 1 everywhere except its first n cells."""
    g = Grid.from_string("0" * 81)
    for i in range(HIDDEN[find], 9):
        keep_only(g, i, range(HIDDEN[find] + 1, 10))
    return g


def position(find):
    return naked_position(find) if find in NAKED else hidden_position(find)


def unchanged(find, g):
    values, cands = g.values[:], g.cands[:]
    step = find(g)
    assert g.values == values and g.cands == cands
    return step


@pytest.mark.parametrize("find, name", [(naked_pair, "naked_pair"), (naked_triple, "naked_triple"),
                                        (naked_quad, "naked_quad")])
def test_naked_subset(find, name):
    n = len(NAKED[find])
    cells, digits = list(range(n)), list(range(1, n + 1))
    g = naked_position(find)
    step = find(g)
    assert step.technique == name and not step.placements
    assert step.cells == cells and step.digits == digits and step.area == "строка 1"
    assert step.eliminations == [(i, d) for i in range(n, 9) for d in digits]
    assert ", ".join(f"с1к{c + 1}" for c in cells) in step.explanation and "с1к9" in step.explanation
    g.apply(step)
    if n < 4:                                    # the pair and the triple also sit inside box 1: the next find
        step = find(g)
        assert step.cells == cells and step.digits == digits and step.area == "квадрат 1"
        assert step.eliminations == [(i, d) for i in BOX1_REST for d in digits]
        g.apply(step)
    assert find(g) is None                       # the subset is still there, nothing left to remove


def test_naked_pair_in_a_column_comes_before_the_box():
    g = Grid.from_string("0" * 81)
    keep_only(g, 0, (4, 7))
    keep_only(g, 9, (4, 7))
    step = naked_pair(g)
    assert step.technique == "naked_pair" and step.area == "столбец 1"
    assert step.cells == [0, 9] and step.digits == [4, 7]
    assert step.eliminations == [(i, d) for i in range(18, 81, 9) for d in (4, 7)]
    assert "с1к1, с2к1" in step.explanation and "4 из с3к1" in step.explanation


def test_naked_subset_absent():
    assert naked_pair(Grid.from_string("0" * 81)) is None
    assert naked_pair(naked_position(naked_triple)) is None      # three cells, each pair of them has 3 digits
    assert naked_triple(naked_position(naked_quad)) is None
    assert naked_quad(Grid.from_string("1" + "0" * 80)) is None
    g = Grid.from_string("0" * 81)                               # {1,2} and {1,2} that do not see each other
    keep_only(g, 0, (1, 2))
    keep_only(g, 40, (1, 2))
    assert naked_pair(g) is None


def test_naked_subset_needs_other_empty_cells_in_the_unit():
    # row 1 has two empty cells with {1,2} — nothing else is empty there, column and box give nothing either
    g = Grid.from_string("003456789" + "0" * 72)
    for i in BOX1_REST:
        g.eliminate(i, 1)
        g.eliminate(i, 2)
    assert g.cands[0] == g.cands[1] == 0b11
    assert naked_pair(g) is None


@pytest.mark.parametrize("find, name", [(hidden_pair, "hidden_pair"), (hidden_triple, "hidden_triple"),
                                        (hidden_quad, "hidden_quad")])
def test_hidden_subset(find, name):
    n = HIDDEN[find]
    cells, digits = list(range(n)), list(range(1, n + 1))
    g = hidden_position(find)
    step = find(g)
    assert step.technique == name and not step.placements
    assert step.cells == cells and step.digits == digits and step.area == "строка 1"
    assert step.eliminations == [(i, d) for i in cells for d in range(n + 1, 10)]
    assert ", ".join(f"с1к{c + 1}" for c in cells) in step.explanation and "9 из с1к1" in step.explanation
    g.apply(step)
    assert find(g) is None                       # the digits are still confined, the cells are already clean


def test_hidden_pair_in_a_box():
    # box 1: 5 and 6 are shut out of row 3 and column 3, с1к2 and с2к1 are givens → only с1к1 and с2к2 are left,
    # and those two share neither a row nor a column, so only the box shows the pair
    g = Grid.from_string("010000000" + "200000000" + "000000056" + "0" * 36 + "005000000" + "006000000")
    assert naked_pair(g) is None
    step = hidden_pair(g)
    assert step.technique == "hidden_pair" and step.area == "квадрат 1"
    assert step.cells == [0, 10] and step.digits == [5, 6]
    assert step.eliminations == [(i, d) for i in (0, 10) for d in (3, 4, 7, 8, 9)]
    assert "с1к1, с2к2" in step.explanation and "5, 6" in step.explanation


def test_hidden_subset_absent():
    assert hidden_pair(Grid.from_string("0" * 81)) is None
    assert hidden_pair(hidden_position(hidden_triple)) is None   # each of 1, 2, 3 has three places
    assert hidden_triple(hidden_position(hidden_quad)) is None
    assert hidden_quad(Grid.from_string("1" + "0" * 80)) is None


@pytest.mark.parametrize("find", [*NAKED, *HIDDEN])
def test_grid_is_not_changed(find):
    assert unchanged(find, position(find)) is not None
    unchanged(find, Grid.from_string(REF_STUCK))
    for givens, _ in PUZZLES[:5]:
        unchanged(find, Grid.from_string(givens))


def test_soundness_on_real_puzzles():
    fired = set()
    for givens, solution in PUZZLES:
        g = Grid.from_string(givens)
        while True:
            single = naked_single(g) or hidden_single_box(g) or hidden_single_line(g)
            steps = [single] if single else [step for step in (find(g) for find in (*NAKED, *HIDDEN)) if step]
            if not steps:
                break
            for step in steps:                   # every technique is checked on the same stuck position
                if step.placements:
                    continue
                fired.add(step.technique)
                assert step.eliminations and step.eliminations == sorted(set(step.eliminations))
                for i, d in step.eliminations:
                    assert g.has(i, d), (givens, step)
                    assert solution[i] != str(d), (givens, step)
            for step in steps:
                g.apply(step)
    assert fired == {"naked_pair", "naked_triple", "naked_quad", "hidden_pair", "hidden_triple", "hidden_quad"}


PUZZLES = [                                       # (givens, solution): random.Random(20261225), minimal puzzles
    ("050000180030000020000000706000500210000037400007640000672004000010080600804005000",
     "756423189931876524248951736463598217529137468187642953672314895315789642894265371"),
    ("008107000000500000009040008000200400200090807030070206600000009004850100010060000",
     "568137924423589671179642538857216493246395817931478256685721349794853162312964785"),
    ("090000000050080001100930006000000968016000750000000000000302000080600004400870310",
     "298164537653287491147935826724513968916428753835796142571342689389651274462879315"),
    ("300000004002380000040070100600701000008000060000030500050090000023000870070000000",
     "387519624162384795549276138635741289718952463294638517856197342923465871471823956"),
    ("300850701000020000200060080040300006002000000086000050000090017000614090000500000",
     "364859721978421635215763984149385276532976148786142359653298417827614593491537862"),
    ("009000006507006000000000914200008609000200000300700041704000000030020000000900075",
     "849312756517496823623875914271548639496231587358769241784653192935127468162984375"),
    ("200019805000000000100048930090003100000005700650000004000807329000000000700030008",
     "274319865938256471165748932897423156412685793653971284541867329386192547729534618"),
    ("000000048000206003020900017950001060800000079060003000700002001010060000000500090",
     "679135248148276953325948617957821364832654179461793825796482531514369782283517496"),
    ("803000700700005010000000902000080020530492000008300000051040009090000040000600500",
     "823961754749235618165874932974186325536492187218357496351748269697523841482619573"),
    ("005060309360100000008035070010000200000007064000280501500041000031070000000000700",
     "145768329367129458928435176814653297253917864796284531579341682631872945482596713"),
    ("000010529000040001200039000004000610009000000007002000060000080803000700010900004",
     "438617529596248371271539846324895617689371452157462938962754183843126795715983264"),
    ("090040000003700001000000020036001000009000000005060042000100000060009205200007908",
     "192546783583792461647813529436251897829374156715968342978125634361489275254637918"),
    ("060032080080600900100000050000004000802000009001080703700000530000007000300100000",
     "965732481483651972127498356639274815872513649541986723716829534254367198398145267"),
    ("050007100030000807006309200000690000000000302068034900603050000500000001024000000",
     "259847136431562897876319254312695748945178362768234915683751429597423681124986573"),
    ("000145700002070600000000081075034000000006009006850300008000000730000020400000007",
     "863145792142978635597623481975234816384716259216859374628597143739461528451382967"),
    ("800000002005001309009200000600700001000604207000002060080079030067005000000000050",
     "836957412245861379719243685623798541158634297974512863582479136367185924491326758"),
    ("020000040180000500000609080907000006000030400030000100003040620000200900002080070",
     "526318749189472563374659281957124836261835497438796152813947625745263918692581374"),
    ("006010000000500800200036140900000004001000950053047000700350080000002007000000005",
     "396418572147529863285736149962185734471263958853947621719354286538692417624871395"),
    ("010003000000080000706140500950000004000895700000400600060500091000000400200009000",
     "418753926325986147796142538957621384634895712182437659863574291579218463241369875"),
    ("714083006300005000009000000500007001068000000400000800600070000092038700000020960",
     "714983526386215479259746318523897641968154237471362895635479182192638754847521963"),
    ("000700000260000040070020050000580070006000504100002006009004100700309000000600005",
     "548763219261895743973421658324586971896137524157942836639254187785319462412678395"),
    ("430000020600980000000000001003205006800060002000090400000700000014630705709000034",
     "437156928621983547598472361943215876875364192162897453356748219214639785789521634"),
    ("800000090050000000090450010000000560008040030007608901080900206000000003004803000",
     "841732695756189324293456817412397568968541732537628941385914276179265483624873159"),
    ("060740000004000605090000070000200043210000007008000920327000000006001000000480200",
     "162745398734892615895136472679218543213954867548673921327569184486321759951487236"),
    ("300000006000091000000020000502000630030700049009400000750000800906300000000210000",
     "315874296264591378897623451542189637138762549679435182751946823926358714483217965"),
    ("039000007082007003600800009001400080000701000000300600000000040560000000040060758",
     "139245867482697513675813429791426385356781294824359671217538946568974132943162758"),
    ("900010005100007080230086000470000902000000000000200071002700154800600007000005800",
     "987312645156947283234586719473851962621479538598263471362798154815624397749135826"),
    ("000000060075000010000007003004086050700009080000000300008000006060500034001804009",
     "492138765375692418816457293124386957753249681689715342548973126967521834231864579"),
    ("020090000056003100000080200300000509000000368900400000100500000007000900000008410",
     "723194856856273194419685237361827549274951368985436721138549672647312985592768413"),
    ("000000070060008005300052400010040007040060000000001200800600500000000026900370000",
     "154936872762418395398752461219843657543267918687591243871624539435189726926375184"),
]
