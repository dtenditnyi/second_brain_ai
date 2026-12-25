from sudoku.engine.brute import count_solutions, solve
from tests.sudoku.conftest import REF_GIVENS, REF_SOLUTION


def test_reference_has_exactly_one_solution_and_it_matches_the_spec():
    assert count_solutions(REF_GIVENS) == 1
    assert solve(REF_GIVENS) == REF_SOLUTION


def test_two_solutions_are_counted_up_to_the_limit():
    loose = REF_GIVENS.replace("9", "0", 1)
    many = "0" * 81
    assert count_solutions(many, limit=2) == 2 and count_solutions(many, limit=5) == 5
    assert count_solutions(loose, limit=3) >= 1


def test_contradiction_has_no_solution():
    assert count_solutions("99" + "0" * 79) == 0
    assert solve("99" + "0" * 79) is None
    assert count_solutions("123456780" + "000000009" + "0" * 63) == 0     # с1к9 has no candidate left
