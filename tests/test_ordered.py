"""A list in the order its sort text says (``query.ordered``) — the ONE rule every app's list is sorted by.

The spelling is ``Portail.sortOf``'s: ``""`` (the list's own order), ``-`` (reversed), ``[-]<key>``, ``?<seed>``.
"""

from typing import Any, Dict, List

import pytest

from portail.query import QueryError, ordered


def rows(*values: Any) -> List[Dict[str, Any]]:
    return [{"id": f"r{place}", "v": value} for place, value in enumerate(values)]


def order(items: List[Dict[str, Any]], sort: str) -> List[Any]:
    return [row["v"] for row in ordered(items, sort, lambda row, key: row.get(key))]


class TestNoKey:
    def test_no_sort_is_the_lists_own_order(self) -> None:
        assert order(rows(3, 1, 2), "") == [3, 1, 2]

    def test_a_bare_minus_reverses_it(self) -> None:
        assert order(rows(3, 1, 2), "-") == [2, 1, 3]


class TestByAKey:
    def test_numbers_by_their_value_both_ways(self) -> None:
        assert order(rows(3, 10, 2), "v") == [2, 3, 10]
        assert order(rows(3, 10, 2), "-v") == [10, 3, 2]

    def test_a_number_written_as_text_is_a_number(self) -> None:
        assert order(rows("10", "9", 2.5), "v") == [2.5, "9", "10"]

    def test_texts_ignore_case(self) -> None:
        assert order(rows("b", "A", "c"), "v") == ["A", "b", "c"]
        assert order(rows("b", "A", "c"), "-v") == ["c", "b", "A"]

    def test_numbers_come_before_texts_whichever_the_direction(self) -> None:
        assert order(rows("b", 2, "a", 1), "v") == [1, 2, "a", "b"]
        assert order(rows("b", 2, "a", 1), "-v") == [2, 1, "b", "a"]

    def test_a_missing_or_empty_value_comes_last_whichever_the_direction(self) -> None:
        assert order(rows(None, 2, "", 1), "v") == [1, 2, None, ""]
        assert order(rows(None, 2, "", 1), "-v") == [2, 1, None, ""]

    def test_a_list_is_placed_by_its_first_value(self) -> None:
        assert order(rows([3, 0], [1, 9], []), "v") == [[1, 9], [3, 0], []]

    def test_true_and_false_are_numbers(self) -> None:
        assert order(rows(True, 0.5, False), "v") == [False, 0.5, True]

    def test_equal_values_keep_the_lists_order(self) -> None:
        items = rows(1, 1, 1)
        assert [row["id"] for row in ordered(items, "-v", lambda row, key: row[key])] == ["r0", "r1", "r2"]


class TestRandom:
    def test_a_seed_gives_the_same_order_again_and_a_filter_keeps_it(self) -> None:
        items = rows(*range(20))
        once = [row["id"] for row in ordered(items, "?7", lambda row, key: row[key], key=lambda row: row["id"])]
        kept = [row["id"] for row in ordered(items[::2], "?7", lambda row, key: row[key], key=lambda row: row["id"])]

        assert once != [row["id"] for row in items]
        assert kept == [ident for ident in once if int(ident[1:]) % 2 == 0]

    def test_a_seed_that_is_no_whole_number_is_refused(self) -> None:
        with pytest.raises(QueryError):
            ordered(rows(1), "?x", lambda row, key: row[key])
