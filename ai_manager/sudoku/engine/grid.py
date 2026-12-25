"""Grid, candidates and the solver step format.

Cells are indexed 0..80 row by row; candidates are 9-bit masks (bit d-1 = digit d).
Names follow the owner's notation: «с3к7» = строка 3, колонка 7.
"""
from dataclasses import dataclass, field

ROW = [i // 9 for i in range(81)]
COL = [i % 9 for i in range(81)]
BOX = [(i // 27) * 3 + (i % 9) // 3 for i in range(81)]
ROWS = [tuple(range(r * 9, r * 9 + 9)) for r in range(9)]
COLS = [tuple(range(c, 81, 9)) for c in range(9)]
BOXES = [tuple(i for i in range(81) if BOX[i] == b) for b in range(9)]
UNITS = ROWS + COLS + BOXES                      # 0-8 rows, 9-17 columns, 18-26 boxes
PEERS = [tuple(sorted({j for u in (ROWS[ROW[i]], COLS[COL[i]], BOXES[BOX[i]]) for j in u} - {i})) for i in range(81)]
PEER_SETS = [frozenset(p) for p in PEERS]
ALL = 0x1FF
BIT = [0] + [1 << d for d in range(9)]           # BIT[d] for d in 1..9
DIGITS = [[d for d in range(1, 10) if mask & BIT[d]] for mask in range(512)]
COUNT = [len(ds) for ds in DIGITS]


def digits(mask):
    return DIGITS[mask]


def cell_name(i):
    return f"с{ROW[i] + 1}к{COL[i] + 1}"


def cell_names(cells):
    return ", ".join(cell_name(i) for i in cells)


def unit_name(u):
    return f"{('строка', 'столбец', 'квадрат')[u // 9]} {u % 9 + 1}"


def sees(a, b):
    return b in PEER_SETS[a]


def parse(text):
    """81 characters, digits with 0 or '.' for an empty cell → list of ints."""
    if not isinstance(text, str) or len(text) != 81:
        raise ValueError("Сетка должна быть строкой из 81 символа.")
    text = text.replace(".", "0")
    if not text.isdigit() or not text.isascii():
        raise ValueError("В сетке допустимы только цифры и точки.")
    return [int(ch) for ch in text]


@dataclass
class Step:
    """One solver step: what the technique found and what it changes."""
    technique: str
    placements: list = field(default_factory=list)      # [(cell, digit)]
    eliminations: list = field(default_factory=list)    # [(cell, digit)]
    cells: list = field(default_factory=list)           # cells that form the pattern
    digits: list = field(default_factory=list)
    area: str = ""                                      # «квадрат 3», «строка 1», «столбец 5»
    explanation: str = ""                               # Russian, for the hint and the analysis


class Grid:
    __slots__ = ("values", "cands")

    def __init__(self, values):
        self.values = list(values)
        self.cands = [0] * 81
        for i in range(81):
            if not self.values[i]:
                seen = 0
                for p in PEERS[i]:
                    seen |= BIT[self.values[p]]
                self.cands[i] = ALL & ~seen

    @classmethod
    def from_string(cls, text):
        return cls(parse(text))

    def copy(self):
        other = Grid.__new__(Grid)
        other.values = self.values[:]
        other.cands = self.cands[:]
        return other

    def to_string(self):
        return "".join(map(str, self.values))

    def solved(self):
        return 0 not in self.values

    def broken(self):
        """An empty cell without candidates: the position contradicts itself."""
        return any(not self.values[i] and not self.cands[i] for i in range(81))

    def has(self, i, d):
        return bool(self.cands[i] & BIT[d])

    def place(self, i, d):
        self.values[i] = d
        self.cands[i] = 0
        clear = ~BIT[d]
        for p in PEERS[i]:
            self.cands[p] &= clear

    def eliminate(self, i, d):
        if self.cands[i] & BIT[d]:
            self.cands[i] &= ~BIT[d]
            return True
        return False

    def places(self, unit, d):
        """Cells of a unit (tuple of cells) that still have candidate d."""
        bit = BIT[d]
        return [i for i in unit if self.cands[i] & bit]

    def apply(self, step):
        for i, d in step.placements:
            self.place(i, d)
        for i, d in step.eliminations:
            self.eliminate(i, d)
