from __future__ import annotations

import ast
import inspect
import io
import logging
import re
import textwrap
import tokenize
from dataclasses import dataclass
from doctest import DocTestFailure
from itertools import zip_longest
from pathlib import Path
from typing import Any

import pytest
from _pytest.doctest import DoctestItem, MultipleDoctestFailures

from . import DoctestChange, file_changes_key
from .common import (
    is_accept_mode,
    track_file_hash,
)

logger = logging.getLogger(__name__)

# StashKey-based state tracking replaces global dictionaries
# This provides proper isolation between test sessions and better testability


def pytest_collect_file(file_path, parent):
    """
    Store the hash of the file so we can check if it changed later
    """
    if is_accept_mode(parent.config):
        track_file_hash(file_path, parent.session)


@pytest.hookimpl(hookwrapper=True, tryfirst=True)
def pytest_runtest_makereport(item, call):
    # Returning this is required by pytest.
    outcome = yield

    if not isinstance(item, DoctestItem) or not call.excinfo:
        return

    # Submit failures to unified change collection
    file_changes = item.session.stash.setdefault(file_changes_key, {})

    exc_value = call.excinfo.value
    if isinstance(exc_value, DocTestFailure):
        failures = [exc_value]
    elif isinstance(exc_value, MultipleDoctestFailures):
        # Don't include tests that fail because of an error setting the test.
        failures = [f for f in exc_value.failures if isinstance(f, DocTestFailure)]
    else:
        failures = []

    for failure in failures:
        path = Path(failure.test.filename)
        file_changes.setdefault(path, []).append(
            DoctestChange(
                priority=2,  # Doctest changes run after assert changes
                failure=failure,
            )
        )

    return outcome.get_result()


@dataclass(frozen=True)
class _DocstringEntry:
    """Source location, cleaned text, and logical-to-physical line map of a docstring."""

    span_start: int  # 0-indexed first line of the defining node (or first decorator)
    lineno: int  # 0-indexed start line of the docstring literal
    docstring: str  # cleaned docstring text (from ast.get_docstring)
    line_map: list[int]  # logical line offset inside docstring -> 0-indexed file line


def _build_line_map(source: str, doc_node: ast.Constant) -> list[int]:
    """Map 0-indexed logical lines inside a docstring literal to physical file lines.

    Handles backslash line continuations (collapsed into one logical line in __doc__),
    escaped newlines (expanded into multiple logical lines), and implicitly concatenated
    string literals.
    """
    doc_start = doc_node.lineno - 1
    raw = ast.get_source_segment(source, doc_node)
    assert raw is not None

    line_map: list[int] = []
    at_line_start = True
    phys_line = doc_start
    # Wrap in parens so ragged-indented concatenated literals don't emit INDENT/DEDENT.
    for tok in tokenize.generate_tokens(io.StringIO(f"({raw})").readline):
        if tok.type != tokenize.STRING:
            continue
        phys_line = doc_start + tok.start[0] - 1
        token_str = tok.string
        quote_idx = 0
        while token_str[quote_idx] not in ("'", '"'):
            quote_idx += 1
        is_raw = "r" in token_str[:quote_idx].lower()
        quote = token_str[quote_idx : quote_idx + 3]
        if quote not in ('"""', "'''"):
            quote = token_str[quote_idx]
        body = token_str[quote_idx + len(quote) : -len(quote)]

        i = 0
        while i < len(body):
            ch = body[i]
            if ch == "\n":
                if at_line_start:
                    line_map.append(phys_line)
                phys_line += 1
                at_line_start = True
                i += 1
            elif not is_raw and ch == "\\":
                nxt = body[i + 1]
                if nxt == "\n":
                    phys_line += 1
                elif nxt == "n":
                    if at_line_start:
                        line_map.append(phys_line)
                    at_line_start = True
                else:
                    if at_line_start:
                        line_map.append(phys_line)
                        at_line_start = False
                i += 2
            else:
                if at_line_start:
                    line_map.append(phys_line)
                    at_line_start = False
                i += 1

    if at_line_start:
        line_map.append(phys_line)
    return line_map


def _parse_docstrings(
    original: list[str], doctest_changes: list[DoctestChange]
) -> list[_DocstringEntry]:
    filename = doctest_changes[0].failure.test.filename
    if not filename or Path(filename).suffix != ".py":
        return []
    source = "\n".join(original)
    try:
        tree = ast.parse(source)
    except SyntaxError:
        return []

    entries: list[_DocstringEntry] = []
    for node in ast.walk(tree):
        if not isinstance(
            node, ast.Module | ast.ClassDef | ast.FunctionDef | ast.AsyncFunctionDef
        ):
            continue
        doc = ast.get_docstring(node)
        if doc is None:
            continue
        doc_stmt = node.body[0]
        assert isinstance(doc_stmt, ast.Expr)
        assert isinstance(doc_stmt.value, ast.Constant)
        if isinstance(node, ast.Module):
            span_start = 0
        else:
            first_line = (
                node.decorator_list[0].lineno if node.decorator_list else node.lineno
            )
            span_start = first_line - 1
        entries.append(
            _DocstringEntry(
                span_start=span_start,
                lineno=doc_stmt.value.lineno - 1,
                docstring=doc,
                line_map=_build_line_map(source, doc_stmt.value),
            )
        )
    return entries


def _resolve_docstring_entry(
    entries: list[_DocstringEntry], failure: DocTestFailure
) -> _DocstringEntry | None:
    """Resolve the AST docstring entry for a doctest failure.

    stdlib doctest.DocTestFinder._find_lineno has three failure modes:
    - scans forward from co_firstlineno with a quote-matching regex, falsely matching
      string literals in multiline signatures (e.g. Literal[...]), decorators, or
      comments before a module docstring;
    - locates classes with a first-match regex on the file, misattributing nested
      classes that share a name;
    - returns None for functools.cached_property.

    Matching by cleaned docstring text handles all three; the header-to-docstring
    span fallback handles identical or runtime-templated docstrings (e.g. @doc).
    """
    doctest_lineno: int | None = failure.test.lineno
    # Python 3.13+ dedents __doc__ at compile time, so compare cleaned text.
    if failure.test.docstring is not None:
        cleaned = inspect.cleandoc(failure.test.docstring)
        by_doc = [e for e in entries if e.docstring == cleaned]
        if len(by_doc) == 1:
            return by_doc[0]

    # Disambiguate identical or runtime-modified docstrings via the pairwise-disjoint
    # [span_start, lineno] header-to-docstring intervals.
    if doctest_lineno is not None:
        in_span = [e for e in entries if e.span_start <= doctest_lineno <= e.lineno]
        if len(in_span) == 1:
            return in_span[0]

    return None


def _physical_line(
    entry: _DocstringEntry | None, failure: DocTestFailure, logical_offset: int
) -> int:
    """Convert a 0-indexed logical line offset within a docstring to a physical file line."""
    if entry is None:
        assert failure.test.lineno is not None
        return failure.test.lineno + logical_offset
    if logical_offset < len(entry.line_map):
        return entry.line_map[logical_offset]
    return entry.line_map[-1] + (logical_offset - len(entry.line_map) + 1)


def _source_line_count(
    original: list[str],
    entry: _DocstringEntry | None,
    failure: DocTestFailure,
) -> int:
    """Count logical source lines for a doctest example.

    stdlib doctest.Example.__init__ only appends a trailing newline to `source`
    when it does not already end with one. When an example ends with a blank PS2
    continuation line (`...` or `... `), `"\n".join(source_lines)` already ends
    with `"\n"`, leaving `len(source.splitlines())` short by 1.
    """
    count = len(failure.example.source.splitlines())
    next_phys = _physical_line(entry, failure, failure.example.lineno + count)
    if next_phys < len(original) and original[next_phys].strip() == "...":
        count += 1
    return count


def _snapshot_start_line(
    original: list[str],
    entry: _DocstringEntry | None,
    failure: DocTestFailure,
) -> int:
    """Calculate the physical line where doctest snapshot output should start"""
    return _physical_line(
        entry,
        failure,
        failure.example.lineno + _source_line_count(original, entry, failure),
    )


def _apply_doctest_changes(
    original: list[str], doctest_changes: list[DoctestChange]
) -> list[str]:
    """Apply doctest plugin changes to file content"""
    if not doctest_changes:
        return original

    entries = _parse_docstrings(original, doctest_changes)

    resolved: list[tuple[_DocstringEntry | None, Any]] = [
        (_resolve_docstring_entry(entries, change.failure), change.failure)
        for change in doctest_changes
    ]
    resolved.sort(
        key=lambda item: _physical_line(item[0], item[1], item[1].example.lineno)
    )

    result: list[str] = []

    # Interleave original content with updated doctest outputs
    first_entry, first_failure = resolved[0]
    next_start_line = _snapshot_start_line(original, first_entry, first_failure)
    result.extend(original[:next_start_line])

    for (current_entry, current), next_item in zip_longest(resolved, resolved[1:]):
        # Get indentation from the >>> source line of the current example,
        # not from next_start_line which may be an empty line (issue #296)
        source_line_idx = _physical_line(current_entry, current, current.example.lineno)
        match = re.match(r"\s*", original[source_line_idx])
        existing_indent = match.group() if match else ""
        snapshot_result = _to_doctest_format(current.got)
        indented = textwrap.indent(snapshot_result, prefix=existing_indent)
        result.extend(indented.splitlines())

        current_finish_line = _physical_line(
            current_entry,
            current,
            current.example.lineno
            + _source_line_count(original, current_entry, current)
            + len(current.example.want.splitlines()),
        )
        next_start_line = (
            _snapshot_start_line(original, next_item[0], next_item[1])
            if next_item is not None
            else len(original)
        )

        result.extend(original[current_finish_line:next_start_line])

    return result


def pytest_addoption(parser):
    """Add pytest-accept options to pytest"""
    group = parser.getgroup("accept", "accept test plugin")
    group.addoption(
        "--accept",
        action="store_true",
        default=False,
        help="Accept the output of doctests, overwriting python files with generated results.",
    )
    group.addoption(
        "--accept-copy",
        action="store_true",
        default=False,
        help="Write a copy of python file named `.py.new` with the generated results of doctests.",
    )


def pytest_configure(config):
    """Sets doctests to continue after first failure"""
    config.option.doctest_continue_on_failure = True


def _to_doctest_format(output: str) -> str:
    """
    Convert a string into a doctest format.

    For example, this requires `<BLANKLINE>`s:
    >>> print(
    ...     '''
    ... hello
    ...
    ... world
    ... '''
    ... )
    <BLANKLINE>
    hello
    <BLANKLINE>
    world

    Here, we have a doctest confirming this behavior (but we have to add a prefix, or
    it'll treat it as an actual blank line! Maybe this is pushing doctests too far!):
    >>> for line in _to_doctest_format(
    ...     '''
    ... hello
    ...
    ... world
    ... '''
    ... ).splitlines():
    ...     print(f"# {line}")
    # <BLANKLINE>
    # hello
    # <BLANKLINE>
    # world

    """

    lines = output.splitlines()
    blankline_sentinel = "<BLANKLINE>"
    transformed_lines = [line if line else blankline_sentinel for line in lines]
    # In some pathological cases, really long lines can crash an editor.
    shortened_lines = [
        line if len(line) < 1000 else f"{line[:50]}...{line[-50:]}"
        for line in transformed_lines
    ]
    # Again, only for the pathological cases.
    if len(shortened_lines) > 1000:
        shortened_lines = shortened_lines[:50] + ["..."] + shortened_lines[-50:]
    output = "\n".join(shortened_lines)
    return _redact_volatile(output)


def _redact_volatile(output: str) -> str:
    """
    Replace some volatile values, like temp paths & memory locations.

    >>> _redact_volatile("<__main__.A at 0x10b80ce50>")
    '<__main__.A at 0x...>'

    >>> _redact_volatile("/tmp/abcd234/pytest-accept-test-temp-file-0.py")
    '/tmp/.../pytest-accept-test-temp-file-0.py'

    """
    mem_locations = re.sub(r" 0x[0-9a-fA-F]+", " 0x...", output)
    temp_paths = re.sub(r"/tmp/[0-9a-fA-F]+", "/tmp/...", mem_locations)
    return temp_paths


# pytest_sessionfinish removed - unified writer handles all file operations
