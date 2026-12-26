import pytest

from sudoku.engine.fish import skyscraper, swordfish, x_wing
from sudoku.engine.grid import COLS, ROWS, Grid
from sudoku.engine.singles import hidden_single_box, hidden_single_line, naked_single
from tests.sudoku.conftest import cell

D = 5                                            # the digit of every hand-built position


def cells(*names):
    return [cell(name) for name in names]


def board(*lines):
    """Empty board where D is left only in the named cells of each given line: (unit, "с2к3", "с2к8")."""
    g = Grid.from_string("0" * 81)
    for unit, *names in lines:
        for i in unit:
            if i not in cells(*names):
                g.eliminate(i, D)
    return g


def drop(g, *names):
    for name in names:
        assert g.eliminate(cell(name), D)
    return g


def rest(*skip):
    return [k for k in range(1, 10) if k not in skip]


def gone(rows, cols):
    """Eliminations of D from every cell of the given rows × columns."""
    return sorted((cell(f"с{r}к{c}"), D) for r in rows for c in cols)


def empty():
    return Grid.from_string("0" * 81)


def x_rows():
    return board((ROWS[1], "с2к3", "с2к8"), (ROWS[6], "с7к3", "с7к8"))


def x_cols():
    return board((COLS[2], "с2к3", "с7к3"), (COLS[7], "с2к8", "с7к8"))


def sword_rows():
    return board((ROWS[1], "с2к1", "с2к4"), (ROWS[4], "с5к4", "с5к9"), (ROWS[7], "с8к1", "с8к9"))


def sword_cols():
    return board((COLS[1], "с1к2", "с4к2", "с7к2"), (COLS[4], "с1к5", "с4к5", "с7к5"), (COLS[7], "с4к8", "с7к8"))


def sky_rows():
    return board((ROWS[1], "с2к3", "с2к8"), (ROWS[6], "с7к3", "с7к9"))


def sky_cols():
    return board((COLS[1], "с3к2", "с8к2"), (COLS[6], "с3к7", "с9к7"))


X_CELLS = ("с2к3", "с2к8", "с7к3", "с7к8")


# ---------------------------------------------------------------- X-Wing

def test_x_wing_rows():
    g = drop(x_rows(), "с4к3")                   # a candidate that is already gone is not reported
    step = x_wing(g)
    assert step.technique == "x_wing" and step.placements == [] and step.digits == [D]
    assert step.cells == cells(*X_CELLS) and step.area == "строки 2 и 7"
    assert step.eliminations == [e for e in gone(rest(2, 7), (3, 8)) if e != (cell("с4к3"), D)]
    assert len(step.eliminations) == 13
    assert all(name in step.explanation for name in X_CELLS + ("с1к3", "с9к8", "столбцах 3 и 8"))
    assert "с4к3" not in step.explanation


def test_x_wing_columns():
    step = x_wing(x_cols())
    assert step.technique == "x_wing" and step.digits == [D]
    assert step.cells == cells(*X_CELLS) and step.area == "столбцы 3 и 8"
    assert step.eliminations == gone((2, 7), rest(3, 8)) and len(step.eliminations) == 14
    assert all(name in step.explanation for name in X_CELLS + ("с2к1", "с7к9", "строках 2 и 7"))


def test_x_wing_absent_or_useless():
    assert x_wing(empty()) is None
    assert x_wing(board((ROWS[1], "с2к3", "с2к8"), (ROWS[6], "с7к3", "с7к9"))) is None            # different columns
    assert x_wing(board((ROWS[1], "с2к3", "с2к8"), (ROWS[6], "с7к3", "с7к8", "с7к9"))) is None    # three places
    assert x_wing(sword_rows()) is None
    # the pattern is there, but columns 3 and 8 have no other 5 left
    assert x_wing(board((ROWS[1], "с2к3", "с2к8"), (ROWS[6], "с7к3", "с7к8"),
                        (COLS[2], "с2к3", "с7к3"), (COLS[7], "с2к8", "с7к8"))) is None


# ---------------------------------------------------------------- Swordfish

def test_swordfish_rows():
    step = swordfish(sword_rows())
    names = ("с2к1", "с2к4", "с5к4", "с5к9", "с8к1", "с8к9")
    assert step.technique == "swordfish" and step.placements == [] and step.digits == [D]
    assert step.cells == cells(*names) and step.area == "строки 2, 5 и 8"
    assert step.eliminations == gone(rest(2, 5, 8), (1, 4, 9)) and len(step.eliminations) == 18
    assert all(name in step.explanation for name in names + ("с1к1", "с9к9", "столбцах 1, 4 и 9"))


def test_swordfish_columns_with_three_places_in_a_line():
    step = swordfish(sword_cols())
    names = ("с1к2", "с1к5", "с4к2", "с4к5", "с4к8", "с7к2", "с7к5", "с7к8")
    assert step.technique == "swordfish" and step.digits == [D]
    assert step.cells == cells(*names) and step.area == "столбцы 2, 5 и 8"
    assert step.eliminations == gone((1, 4, 7), rest(2, 5, 8))
    assert len(step.eliminations) == 18
    assert all(name in step.explanation for name in names + ("с1к1", "с7к9", "строках 1, 4 и 7"))


def test_swordfish_absent_or_useless():
    assert swordfish(empty()) is None
    assert swordfish(x_rows()) is None
    # the three rows need four columns
    assert swordfish(board((ROWS[1], "с2к1", "с2к4"), (ROWS[4], "с5к4", "с5к9"), (ROWS[7], "с8к1", "с8к8"))) is None
    # the pattern is there, but columns 1, 4 and 9 have no other 5 left
    assert swordfish(board((ROWS[1], "с2к1", "с2к4"), (ROWS[4], "с5к4", "с5к9"), (ROWS[7], "с8к1", "с8к9"),
                           (COLS[0], "с2к1", "с8к1"), (COLS[3], "с2к4", "с5к4"), (COLS[8], "с5к9", "с8к9"))) is None


def test_swordfish_is_not_an_x_wing_with_a_third_row():
    g = board((ROWS[1], "с2к1", "с2к2"), (ROWS[4], "с5к1", "с5к2"), (ROWS[7], "с8к2", "с8к3"))
    assert swordfish(g) is None
    assert x_wing(g).cells == cells("с2к1", "с2к2", "с5к1", "с5к2")


# ---------------------------------------------------------------- Skyscraper

def test_skyscraper_rows():
    step = skyscraper(sky_rows())
    names = ("с2к3", "с2к8", "с7к3", "с7к9")     # base с2к3, с7к3 in column 3; roof с2к8, с7к9
    assert step.technique == "skyscraper" and step.placements == [] and step.digits == [D]
    assert step.cells == cells(*names) and step.area == "строки 2 и 7"
    assert step.eliminations == [(i, D) for i in cells("с1к9", "с3к9", "с8к8", "с9к8")]
    assert all(name in step.explanation for name in names + ("с1к9", "с3к9", "с8к8", "с9к8", "столбец 3"))


def test_skyscraper_columns():
    step = skyscraper(sky_cols())
    names = ("с3к2", "с3к7", "с8к2", "с9к7")     # base с3к2, с3к7 in row 3; roof с8к2, с9к7
    assert step.technique == "skyscraper" and step.digits == [D]
    assert step.cells == cells(*names) and step.area == "столбцы 2 и 7"
    assert step.eliminations == [(i, D) for i in cells("с8к8", "с8к9", "с9к1", "с9к3")]
    assert all(name in step.explanation for name in names + ("с8к8", "с8к9", "с9к1", "с9к3", "строка 3"))


def test_skyscraper_absent_or_useless():
    assert skyscraper(empty()) is None
    assert skyscraper(x_rows()) is None and skyscraper(x_cols()) is None     # both columns shared: an X-Wing
    assert skyscraper(board((ROWS[1], "с2к3", "с2к8"), (ROWS[6], "с7к4", "с7к9"))) is None      # no shared column
    assert skyscraper(board((ROWS[1], "с2к3", "с2к8"), (ROWS[6], "с7к3", "с7к8", "с7к9"))) is None
    # the pattern is there, but no cell that sees both roof cells still has 5
    assert skyscraper(drop(sky_rows(), "с1к9", "с3к9", "с8к8", "с9к8")) is None


# ---------------------------------------------------------------- common

@pytest.mark.parametrize("technique, position", [
    (x_wing, x_rows), (x_wing, x_cols), (swordfish, sword_rows), (swordfish, sword_cols),
    (skyscraper, sky_rows), (skyscraper, sky_cols), (x_wing, empty), (swordfish, empty), (skyscraper, empty),
])
def test_grid_is_not_mutated(technique, position):
    g = position()
    values, cands = g.values[:], g.cands[:]
    technique(g)
    assert (g.values, g.cands) == (values, cands)


# Random minimal puzzles (unique solution) where the techniques fire after the singles run out; found by a seeded
# search: brute.random_solution(rng), then digits removed in random order while count_solutions(...) == 1.
PUZZLES = [
    ("500400000060000100300100025000001209020070040001004030470050000000200300000003060",
     "519482673862735194347196825734561289628379541951824736473658912196247358285913467"),
    ("000020407700001000004500900402160000001000230090000000000870003008006070200030800",
     "856329417729641358134587962482163795571498236693752184915874623348216579267935841"),
    ("000000000028100030000703809070009000600010073800000092005001060000030100407050000",
     "793568214528194736164723859372649581659812473841375692235481967986237145417956328"),
    ("520040600000060100060180000090700520800000030000009000300001005004005003050000067",
     "521943678738562149469187352693718524847256931215439786376821495984675213152394867"),
    ("600000080504008000000190002000500009000000100300007000003400200010050400800003070",
     "691742385524638917738195642182564739475389126369217854953471268217856493846923571"),
    ("001003090000000001720008600080090030000000708004050020010030200009040000600007000",
     "561473892948265371723918654286791435195324768374856129417539286839642517652187943"),
    ("001049070580006000009020001000054089000001200020000700100500004400090000070008000",
     "261349578583716492749825361317254689895671243624983715138567924456192837972438156"),
    ("000300200708000000000907060016000070800400000300070601045000300190020800000000010",
     "951346287768152943432987165516239478879461532324875691645718329197623854283594716"),
    ("000002901600000005000009030702000000040000000030081070056300002309040008000600500",
     "573862941691734825284519637762953184148276359935481276856397412329145768417628593"),
    ("406070900900000000007200010000300008000190700700080000080900100600035000002800300",
     "416573982925418673837269415169357248258194736743682591384926157691735824572841369"),
    ("500000090400102000006000008000031000000640020300000007008760005070200803200005000",
     "583476192497182536126359478762531984859647321341928657918763245675294813234815769"),
    ("000003008002680010000000405090302700001090000200500006000701000000000009048060370",
     "479153268352684917816927435695312784781496523234578196963741852127835649548269371"),
    ("000380005301000000000000020003002601009007000000109000000004008280700006070050040",
     "427381965361925784598476123753842691819567432642139857935614278284793516176258349"),
    ("071506000600040003000000400005203000000009070030005006309000080084007000010600000",
     "471536829692841753853972461745263198126489375938715246369124587584397612217658934"),
    ("634500000000000030500208000060000402000403600009000000105080004040000709007010005",
     "634579128982146537571238946763851492258493671419762853125987364846325719397614285"),
    ("000005006010003704000200030000900650001700003300060120002400000003090000080000070",
     "739145286215683794846279531428931657961752843357864129592417368673598412184326975"),
    ("003400060910000304000000002859640000002089000040000500000200609000100050086000000",
     "723491865915826374468753912859647123132589746647312598571234689394168257286975431"),
    ("009000000013700040000091700000000000400060000020050100050002068000006009670400050",
     "769348512813725946245691783587913624491267835326854197954172368132586479678439251"),
    ("402600005000030046000100000009003500000200070000400300103000009086000002000040030",
     "432678915518932746697154283869713524354289671271465398143527869786391452925846137"),
    ("009038010000500008006100090600000207037050000500007100000000080020000601100900400",
     "279438516314596728856172394681349257437251869592867143743615982925784631168923475"),
    ("800001000000000090000953100081002600000004000400790500000010200230400005090000406",
     "869271354315648792742953168981532647576184923423796581654817239237469815198325476"),
    ("000000073907036004000000800050043000814050006006000000003000090000710000500080640",
     "648591273927836514135427869752643981814952736396178425483265197269714358571389642"),
    ("002006000709300002800000005900000300078002060004007010000010008007000000500900100",
     "432856791759341682861279435915468327378192564624537819246713958197685243583924176"),
    ("000000000040007200502041800000600000000020090700530040050000107027800035600000000",
     "879265314146387259532941876293674581465128793781539642358492167927816435614753928"),
    ("068000000307060804000050000200408007100000000000030105000300720009040050000007000",
     "968174532357269814412853976235418697174596283896732145641385729729641358583927461"),
    ("021807000000040000806030000603000000000002009000006450000000507000054021307000000",
     "421867935539241876876539142693475218145382769782916453214693587968754321357128694"),
    ("000008600070005000000490073000070000000509000003040501049000030108000002000200806",
     "931728654472365918685491273524176389816539427793842561249687135168953742357214896"),
    ("000702000620000019000030005006400080080001000050000076000097000890020000017805002",
     "549712638623548719178936245236479581784651923951283476362197854895324167417865392"),
    ("009605003000010600001004000000001079400020850000000100600900700080000230005200000",
     "829675413574312698361894527258461379413729856796538142642953781987146235135287964"),
]


def test_eliminations_never_remove_the_solution_digit():
    fired = {"x_wing": 0, "swordfish": 0, "skyscraper": 0}
    for puzzle, solution in PUZZLES:
        g = Grid.from_string(puzzle)
        seen = set()
        while True:
            step = hidden_single_box(g) or hidden_single_line(g) or naked_single(g)
            if not step:
                steps = [s for s in (x_wing(g), swordfish(g), skyscraper(g)) if s]
                if not steps:
                    break
                for s in steps:
                    seen.add(s.technique)
                    assert s.eliminations == sorted(set(s.eliminations)) and not s.placements
                    for i, d in s.eliminations:
                        assert g.has(i, d), (puzzle, s)
                        assert solution[i] != str(d), (puzzle, s)
            for s in [step] if step else steps:
                g.apply(s)
        for name in seen:
            fired[name] += 1
    assert min(fired.values()) >= 10, fired
