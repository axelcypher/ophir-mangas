"""What the search box takes as an expression (search.py), and that every expression is done soon."""
import time

import pytest

from conftest import ophir_mangas

search = ophir_mangas.search


@pytest.mark.parametrize("query, text, found", [
    ("Rem|Ram", "Twins: Ram", True), ("^rem", "figma Rem", False), ("(größe|höhe) [0-9]+$", "HÖHE 24", True), ("^初音", "初音ミク", True),
    ("a+(b", "x A+(B", True), ("a+(b", "aab", False),                     # no expression: as typed
    ("(?=rem)", "Rem", False), ("(?=rem)", "x(?=Rem)", True),             # neither is one with a lookahead
])
def test_an_expression_ignores_case_and_else_counts_as_typed(query, text, found):
    assert (search.score(query, text, search.NAME) > 0) is found


@pytest.mark.parametrize("query", ["([a-z ]+)+\\d$x", "(a|a)" * 20 + "$x", ".*a.*a.*a.*a.*x$", "a?" * 60 + "a" * 60 + "$x"])
def test_an_expression_is_done_soon_whatever_it_is(query):
    started = time.monotonic()
    assert search.score(query, "a " * 2000, search.TEXT) == 0
    assert time.monotonic() - started < 2
