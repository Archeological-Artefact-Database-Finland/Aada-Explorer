"""
tests/test_query_language.py
================================
Unit tests for aada_explorer.query_language: the boolean query parser
(AND/OR/parentheses, quoted case-sensitivity, '*' wildcards) used by
aada_explorer.query.search_text().

Run with: pytest tests/test_query_language.py -v
"""

import pandas as pd
import pytest

from aada_explorer.query_language import (
    parse_query,
    QuerySyntaxError,
    TermNode,
    AndNode,
    OrNode,
)


def _sample_df():
    return pd.DataFrame({
        "Type": ["Axe", "Comb ware", "Palstave"],
        "Municipality": ["Espoo", "Turku", "Vantaa"],
    })


FIELDS = ["Type", "Municipality"]


# --- parse_query(): AST shape -------------------------------------------------

def test_empty_query_returns_none():
    assert parse_query("") is None
    assert parse_query("   ") is None


def test_single_bare_word_is_a_term_node():
    node = parse_query("axe")
    assert isinstance(node, TermNode)
    assert node.text == "axe"
    assert node.case_sensitive is False


def test_consecutive_bare_words_merge_into_one_term():
    node = parse_query("comb ware")
    assert isinstance(node, TermNode)
    assert node.text == "comb ware"


def test_quoted_term_is_case_sensitive():
    node = parse_query('"Axe"')
    assert isinstance(node, TermNode)
    assert node.text == "Axe"
    assert node.case_sensitive is True


def test_and_produces_and_node():
    node = parse_query("axe AND comb")
    assert isinstance(node, AndNode)


def test_or_produces_or_node():
    node = parse_query("axe OR comb")
    assert isinstance(node, OrNode)


def test_and_or_keywords_are_case_insensitive():
    assert isinstance(parse_query("axe AND comb"), AndNode)
    assert isinstance(parse_query("axe and comb"), AndNode)
    assert isinstance(parse_query("axe And comb"), AndNode)
    assert isinstance(parse_query("axe OR comb"), OrNode)
    assert isinstance(parse_query("axe or comb"), OrNode)


def test_and_binds_tighter_than_or():
    # "a AND b OR c" -> Or(And(a, b), c), so the TOP-level node is Or.
    node = parse_query("a AND b OR c")
    assert isinstance(node, OrNode)
    assert isinstance(node.left, AndNode)
    assert isinstance(node.right, TermNode)


def test_parentheses_override_precedence():
    # "a AND (b OR c)" -> the top-level node is And, with an Or nested
    # on the right, rather than the AND-binds-tighter default shape.
    node = parse_query("a AND (b OR c)")
    assert isinstance(node, AndNode)
    assert isinstance(node.right, OrNode)


def test_deeply_nested_parentheses_parse():
    node = parse_query("((a OR b) AND (c OR (d AND e)))")
    assert isinstance(node, AndNode)
    assert isinstance(node.left, OrNode)
    assert isinstance(node.right, OrNode)
    assert isinstance(node.right.right, AndNode)


# --- evaluating masks ----------------------------------------------------------

def test_term_mask_matches_expected_rows():
    node = parse_query("axe")
    mask = node.mask(_sample_df(), FIELDS)
    assert list(mask) == [True, False, False]


def test_and_mask_intersects():
    node = parse_query("comb AND turku")
    mask = node.mask(_sample_df(), FIELDS)
    assert list(mask) == [False, True, False]


def test_or_mask_unions():
    node = parse_query("axe OR palstave")
    mask = node.mask(_sample_df(), FIELDS)
    assert list(mask) == [True, False, True]


def test_and_of_disjoint_terms_matches_nothing():
    node = parse_query("axe AND palstave")
    mask = node.mask(_sample_df(), FIELDS)
    assert not mask.any()


def test_term_mask_raises_key_error_for_unknown_field():
    node = parse_query("axe")
    with pytest.raises(KeyError):
        node.mask(_sample_df(), ["Not A Real Column"])


def test_term_mask_with_empty_fields_matches_nothing():
    node = parse_query("axe")
    mask = node.mask(_sample_df(), [])
    assert not mask.any()


# --- case sensitivity ------------------------------------------------------------

def test_unquoted_term_is_case_insensitive():
    df = pd.DataFrame({"Type": ["Axe", "axe"], "Municipality": ["A", "B"]})
    node = parse_query("axe")
    mask = node.mask(df, FIELDS)
    assert list(mask) == [True, True]


def test_quoted_term_is_case_sensitive_when_evaluated():
    df = pd.DataFrame({"Type": ["Axe", "axe"], "Municipality": ["A", "B"]})
    node = parse_query('"Axe"')
    mask = node.mask(df, FIELDS)
    assert list(mask) == [True, False]


# --- wildcards -----------------------------------------------------------------

def test_wildcard_expands_to_any_sequence():
    # "Axe", "Comb ware", and "Palstave" all coincidentally contain an
    # 'a' followed eventually by an 'e' -- a loose "a*e" wildcard would
    # match all three, which doesn't actually demonstrate anything
    # about wildcard behaviour. Use data where only a genuine middle-
    # wildcard match succeeds.
    df = pd.DataFrame({
        "Type": ["kirveskappale", "kirja", "veitsi"],
        "Municipality": ["A", "B", "C"],
    })
    node = parse_query("kirv*kappale")
    mask = node.mask(df, FIELDS)
    # "kirveskappale" contains "kirv", then "es", then "kappale" --
    # satisfies "kirv" + (any sequence) + "kappale". "kirja" doesn't
    # even contain "kirv"; "veitsi" matches neither part.
    assert list(mask) == [True, False, False]


def test_wildcard_alone_matches_everything():
    node = parse_query("*")
    mask = node.mask(_sample_df(), FIELDS)
    assert mask.all()


def test_special_regex_characters_are_escaped_not_interpreted():
    df = pd.DataFrame({"Type": ["a.e", "axe"], "Municipality": ["X", "Y"]})
    node = parse_query("a.e")
    mask = node.mask(df, ["Type", "Municipality"])
    # Without escaping, "." would match any character and "axe" would
    # also satisfy the pattern "a.e" as a regex -- confirm only the
    # LITERAL "a.e" row matches, proving the dot is treated literally.
    assert list(mask) == [True, False]


def test_wildcard_inside_quoted_term_stays_case_sensitive():
    df = pd.DataFrame({"Type": ["Axehead", "axehead"], "Municipality": ["A", "B"]})
    node = parse_query('"Ax*"')
    mask = node.mask(df, FIELDS)
    assert list(mask) == [True, False]


# --- syntax errors ---------------------------------------------------------------

def test_unbalanced_quote_raises():
    with pytest.raises(QuerySyntaxError):
        parse_query('"axe')


def test_missing_closing_paren_raises():
    with pytest.raises(QuerySyntaxError):
        parse_query("(axe AND comb")


def test_unexpected_closing_paren_raises():
    with pytest.raises(QuerySyntaxError):
        parse_query("axe)")


def test_empty_parens_raise():
    with pytest.raises(QuerySyntaxError):
        parse_query("()")


def test_dangling_and_raises():
    with pytest.raises(QuerySyntaxError):
        parse_query("axe AND")


def test_dangling_or_raises():
    with pytest.raises(QuerySyntaxError):
        parse_query("axe OR")


def test_leading_and_raises():
    with pytest.raises(QuerySyntaxError):
        parse_query("AND axe")


def test_lone_and_raises():
    with pytest.raises(QuerySyntaxError):
        parse_query("AND")


def test_quoted_term_next_to_bareword_with_no_operator_raises():
    with pytest.raises(QuerySyntaxError):
        parse_query('"Axe" comb')


def test_bareword_next_to_quoted_term_with_no_operator_raises():
    with pytest.raises(QuerySyntaxError):
        parse_query('comb "Axe"')


def test_two_parenthesised_groups_with_no_operator_raises():
    with pytest.raises(QuerySyntaxError):
        parse_query("(axe) (comb)")


def test_parenthesised_group_next_to_bareword_with_no_operator_raises():
    with pytest.raises(QuerySyntaxError):
        parse_query("(axe) comb")


def test_error_messages_are_nonempty_human_readable_strings():
    with pytest.raises(QuerySyntaxError) as excinfo:
        parse_query("axe AND")
    message = str(excinfo.value)
    assert isinstance(message, str)
    assert len(message) > 0


# --- what does NOT require an explicit operator -------------------------------

def test_plain_multiword_phrase_needs_no_and_or_quotes():
    # The whole point of merging consecutive bare words: a simple
    # multi-word search still works exactly like the pre-existing
    # "whole query is one substring" behaviour, no boolean syntax
    # required at all.
    node = parse_query("comb ware bowl fragment")
    assert isinstance(node, TermNode)
    assert node.text == "comb ware bowl fragment"