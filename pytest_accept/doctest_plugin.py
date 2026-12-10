from __future__ import annotations

import ast
import inspect
import logging
import re
import textwrap
from dataclasses import dataclass
from doctest import DocTestFailure
from itertools import zip_longest
from pathlib import Path
from typing import Any

import pytest
from _pytest.doctest import DoctestItem, MultipleDoctestFailures

from . import DoctestChange, file_changes_key
from .common import (
    track_file_hash,
)

logger = logging.getLogger(__name__)

# StashKey-based state tracking replaces global dictionaries
# This provides proper isolation between test sessions and better testability


def pytest_collect_file(file_path, parent):
    """
    Store the hash of the file so we can check if it changed later
    """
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
    """Source location and cleaned text of a docstring node in a Python module."""

    span_start: int  # 0-indexed first line of the defining node (or first decorator)
    lineno: int  # 0-indexed start line of the docstring literal
    docstring: str  # cleaned docstring text (from ast.get_docstring)


def _parse_docstrings(
    original: list[str], doctest_changes: list[DoctestChange]
) -> list[_DocstringEntry]:
    filename = doctest_changes[0].failure.test.filename
    if not filename or Path(filename).suffix != ".py":
        return []
    try:
        tree = ast.parse("\n".join(original))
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
            )
        )
    return entries


def _resolve_docstring_lineno(
    entries: list[_DocstringEntry], failure: DocTestFailure
) -> int | None:
    """Resolve the 0-indexed start line of a doctest's docstring via AST.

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
            return by_doc[0].lineno

    # Disambiguate identical or runtime-modified docstrings via the pairwise-disjoint
    # [span_start, lineno] header-to-docstring intervals.
    if doctest_lineno is not None:
        in_span = [e for e in entries if e.span_start <= doctest_lineno <= e.lineno]
        if len(in_span) == 1:
            return in_span[0].lineno

    return doctest_lineno


def _snapshot_start_line(test_lineno: int, failure: DocTestFailure) -> int:
    """Calculate the line where doctest snapshot should start"""
    return (
        test_lineno + failure.example.lineno + len(failure.example.source.splitlines())
    )


def _apply_doctest_changes(
    original: list[str], doctest_changes: list[DoctestChange]
) -> list[str]:
    """Apply doctest plugin changes to file content"""
    if not doctest_changes:
        return original

    entries = _parse_docstrings(original, doctest_changes)

    resolved: list[tuple[int, Any]] = []
    for change in doctest_changes:
        test_lineno = _resolve_docstring_lineno(entries, change.failure)
        assert test_lineno is not None
        resolved.append((test_lineno, change.failure))

    resolved.sort(key=lambda item: (item[0], item[1].example.lineno))

    result: list[str] = []

    # Interleave original content with updated doctest outputs
    first_lineno, first_failure = resolved[0]
    next_start_line = _snapshot_start_line(first_lineno, first_failure)
    result.extend(original[:next_start_line])

    for (current_lineno, current), next_item in zip_longest(resolved, resolved[1:]):
        # Get indentation from the >>> source line of the current example,
        # not from next_start_line which may be an empty line (issue #296)
        source_line_idx = current_lineno + current.example.lineno
        match = re.match(r"\s*", original[source_line_idx])
        existing_indent = match.group() if match else ""
        snapshot_result = _to_doctest_format(current.got)
        indented = textwrap.indent(snapshot_result, prefix=existing_indent)
        result.extend(indented.splitlines())

        current_finish_line = _snapshot_start_line(current_lineno, current) + len(
            current.example.want.splitlines()
        )
        next_start_line = (
            _snapshot_start_line(next_item[0], next_item[1])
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
