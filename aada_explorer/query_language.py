"""
aada_explorer.query_language
===============================

Small boolean query language for the free-text search box: AND / OR
with the usual precedence (AND binds tighter than OR), parentheses for
explicit grouping, "quoted text" for case-sensitive matching, and '*'
as a wildcard (any sequence of characters, including none) inside
either a quoted or unquoted term.

WHY A CUSTOM PARSER INSTEAD OF, SAY, A REGEX ONE-LINER
------------------------------------------------------------
AND/OR/parentheses need real precedence and nesting (e.g. "axe AND
(bronze OR iron)" isn't expressible as a single regex), and case
sensitivity/wildcards need to be tracked per-term, not query-wide. This
module implements a minimal tokenizer + recursive-descent parser
producing a small AST (TermNode/AndNode/OrNode), each node exposing
mask(df, fields) -> a boolean pd.Series, so the caller (query.py)
never has to know about tokens or grammar -- just call parse_query()
once and call .mask() on the result.

BACKWARD COMPATIBILITY WITH THE OLD "WHOLE QUERY IS ONE SUBSTRING"
BEHAVIOUR
------------------------------------------------------------------------
A query with no AND/OR/quotes/parentheses/wildcards -- i.e. what every
search before this module existed looked like -- parses down to a
single TermNode holding the whole (trimmed) query text, case-insensitive,
substring-matched, OR'd across the requested fields: exactly the old
behaviour. Consecutive bare (unquoted, unparenthesised) words with no
AND/OR between them are merged into ONE multi-word term rather than
being treated as separate terms requiring an operator -- so a plain
phrase like `Comb ware` still works as a single phrase search without
needing quotes or an explicit AND, matching how the old search_text()
treated its whole query string as one substring. Quoting is therefore
needed only when case sensitivity actually matters, not merely to keep
a multi-word phrase together.

WHAT REQUIRES AN EXPLICIT AND/OR
-------------------------------------
Two TERMS (a quoted phrase and/or a parenthesised group) sitting
directly next to each other with no AND/OR between them is a
QuerySyntaxError rather than a silent guess -- e.g. `"Axe" bronze` or
`(axe) (spear)`. Plain unquoted words merge automatically (see above);
it's specifically a quoted or parenthesised term sitting next to
another term where the intended relationship (AND or OR?) can't be
inferred, so the parser asks for it explicitly instead of picking one.

WILDCARDS
-----------
'*' inside a term means "any sequence of characters, including none"
(the SQL LIKE / Lucene convention), unanchored -- i.e. still a
substring match unless the wildcard-expanded pattern happens to span
the whole value. `kirv*es` matches anything containing "kirv", then
anything, then "es". A term with no '*' behaves exactly like a plain
substring search (the common case, unaffected by any of this).

KM / ACCESSION NUMBER TERMS
--------------------------------
A bare (unquoted) term is additionally checked against
aada_explorer.km_number.parse_km_number_term() BEFORE falling back to
generic substring matching -- see that module's docstring. This is
what lets `KM 6746_3`, `6746`, etc. search Collection/Main
number/Subnumber directly instead of (unsuccessfully) substring-
matching against Type/Subtype/Site name/Municipality, which never
contain accession numbers. When a term parses as an accession-number
lookup, it is matched EXCLUSIVELY that way (not also substring-matched
against the selected search fields) -- combining both silently would
leave no way to tell which one actually explains a match. Quoted terms
skip this check entirely -- quoting is a request for a literal text
match, not a structured lookup.
"""

from __future__ import annotations

import re
from typing import List, Optional, Sequence

import pandas as pd

from .km_number import parse_km_number_term, km_number_mask


class QuerySyntaxError(ValueError):
    """
    Raised for any malformed search query (unbalanced quotes/parens, a
    dangling AND/OR, two terms with no operator between them, etc).
    Always carries a short, human-readable message suitable for
    showing directly in the UI -- dock_widget.py catches this and
    shows str(exc) rather than letting it propagate as an unhandled
    exception.
    """
    pass


_KIND_LABELS = {"LPAREN": "'('", "RPAREN": "')'", "AND": "AND", "OR": "OR"}

_TOKEN_PATTERN = re.compile(r'\(|\)|"[^"]*"|[^\s()"]+')


def _tokenize(raw_query: str):
    if raw_query.count('"') % 2 != 0:
        raise QuerySyntaxError('Unbalanced quotes (") in search query.')

    tokens = []
    for match in _TOKEN_PATTERN.finditer(raw_query):
        text = match.group(0)
        if text == "(":
            tokens.append(("LPAREN", None))
        elif text == ")":
            tokens.append(("RPAREN", None))
        elif text.startswith('"'):
            tokens.append(("QUOTED", text[1:-1]))
        elif text.upper() == "AND":
            tokens.append(("AND", None))
        elif text.upper() == "OR":
            tokens.append(("OR", None))
        else:
            tokens.append(("BARE", text))
    return tokens


def _group_terms(tokens):
    """
    Merge consecutive BARE tokens into a single multi-word TERM (case
    sensitive=False); each QUOTED token becomes its own TERM (case
    sensitive=True) rather than merging with neighbours -- see module
    docstring. Each grouped item is (kind, text, case_sensitive) with
    kind in {"TERM", "LPAREN", "RPAREN", "AND", "OR"}.
    """
    grouped = []
    bare_buffer: List[str] = []

    def flush_bare():
        if bare_buffer:
            grouped.append(("TERM", " ".join(bare_buffer), False))
            bare_buffer.clear()

    for kind, text in tokens:
        if kind == "BARE":
            bare_buffer.append(text)
        elif kind == "QUOTED":
            flush_bare()
            grouped.append(("TERM", text, True))
        else:
            flush_bare()
            grouped.append((kind, text, None))
    flush_bare()
    return grouped


def _compile_term_pattern(raw_term: str, case_sensitive: bool) -> re.Pattern:
    """'*' -> '.*' (any sequence, including none); everything else
    escaped literally. No '*' at all -> a plain substring pattern,
    identical in effect to the old str.contains(literal) search."""
    parts = raw_term.split("*")
    pattern_str = ".*".join(re.escape(part) for part in parts)
    flags = 0 if case_sensitive else re.IGNORECASE
    return re.compile(pattern_str, flags)


class TermNode:
    def __init__(self, text: str, case_sensitive: bool):
        self.text = text
        self.case_sensitive = case_sensitive
        # KM-number detection only applies to unquoted terms -- see
        # module docstring's "KM / ACCESSION NUMBER TERMS".
        self._km_query = None if case_sensitive else parse_km_number_term(text)
        self._pattern = None if self._km_query is not None else _compile_term_pattern(text, case_sensitive)

    def mask(self, df: pd.DataFrame, fields: Sequence[str]) -> pd.Series:
        if self._km_query is not None:
            return km_number_mask(df, self._km_query)

        combined = pd.Series(False, index=df.index)
        for field in fields:
            if field not in df.columns:
                raise KeyError(f"search field '{field}' not present in data")
            col = df[field].astype("string")
            combined = combined | col.str.contains(self._pattern, na=False)
        return combined


class AndNode:
    def __init__(self, left, right):
        self.left = left
        self.right = right

    def mask(self, df, fields):
        return self.left.mask(df, fields) & self.right.mask(df, fields)


class OrNode:
    def __init__(self, left, right):
        self.left = left
        self.right = right

    def mask(self, df, fields):
        return self.left.mask(df, fields) | self.right.mask(df, fields)


class _Parser:
    def __init__(self, grouped_tokens):
        self.tokens = grouped_tokens
        self.pos = 0

    def _peek(self):
        return self.tokens[self.pos] if self.pos < len(self.tokens) else None

    def _advance(self):
        token = self.tokens[self.pos]
        self.pos += 1
        return token

    def parse_or(self):
        node = self.parse_and()
        while self._peek() is not None and self._peek()[0] == "OR":
            self._advance()
            rhs = self.parse_and()
            node = OrNode(node, rhs)
        return node

    def parse_and(self):
        node = self.parse_primary()
        while self._peek() is not None and self._peek()[0] == "AND":
            self._advance()
            rhs = self.parse_primary()
            node = AndNode(node, rhs)

        next_token = self._peek()
        if next_token is not None and next_token[0] in ("TERM", "LPAREN"):
            raise QuerySyntaxError(
                "Two search terms are next to each other with no AND/OR "
                "between them (e.g. write 'axe AND bronze', not 'axe bronze' "
                "-- though plain words with no quotes or parentheses ARE fine "
                "together as one phrase; it's specifically a quoted or "
                "parenthesised term next to another term that needs an "
                "explicit AND or OR)."
            )
        return node

    def parse_primary(self):
        token = self._peek()
        if token is None:
            raise QuerySyntaxError("Search query ended unexpectedly -- check for a trailing AND/OR.")

        kind, text, case_sensitive = token
        if kind == "LPAREN":
            self._advance()
            node = self.parse_or()
            closing = self._peek()
            if closing is None or closing[0] != "RPAREN":
                raise QuerySyntaxError("Missing closing ')' in search query.")
            self._advance()
            return node
        elif kind == "TERM":
            self._advance()
            return TermNode(text, case_sensitive)
        else:
            raise QuerySyntaxError(
                f"Unexpected {_KIND_LABELS.get(kind, kind)} in search query -- "
                "expected a search term or '('."
            )


def parse_query(raw_query: str):
    """
    Parse `raw_query` into an AST (TermNode/AndNode/OrNode), each
    exposing mask(df, fields) -> boolean pd.Series. Returns None for
    an empty/whitespace-only query (caller's job to treat that as
    "zero rows", consistent with the old search_text() behaviour).
    Raises QuerySyntaxError with a human-readable message on anything
    malformed.
    """
    tokens = _tokenize(raw_query)
    grouped = _group_terms(tokens)
    if not grouped:
        return None

    parser = _Parser(grouped)
    node = parser.parse_or()

    if parser.pos < len(parser.tokens):
        trailing_kind = parser.tokens[parser.pos][0]
        raise QuerySyntaxError(
            f"Unexpected {_KIND_LABELS.get(trailing_kind, trailing_kind)} in "
            "search query -- check parentheses are balanced."
        )
    return node