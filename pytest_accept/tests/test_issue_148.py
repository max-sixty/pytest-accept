from __future__ import annotations

import pytest


def test_trailing_ellipsis_replaces_output_without_duplication(
    pytester: pytest.Pytester,
) -> None:
    """Issue #148: a trailing blank '...' continuation line must not duplicate the old output."""
    test_file = pytester.makepyfile(
        negate='''
def negate(value: bool) -> bool:
    """This function negates its input

    >>> negate(True)
    ...
    True
    """
    return not value
'''
    )

    result = pytester.runpytest("--doctest-modules", "--accept")
    result.assert_outcomes(failed=1)

    content = test_file.read_text()
    expected = '''
def negate(value: bool) -> bool:
    """This function negates its input

    >>> negate(True)
    ...
    False
    """
    return not value
'''.lstrip("\n")
    assert content == expected

    # Second run should pass cleanly
    result2 = pytester.runpytest("--doctest-modules")
    result2.assert_outcomes(passed=1)


def test_multiline_statement_with_trailing_ellipsis(
    pytester: pytest.Pytester,
) -> None:
    """Issue #148: multi-line doctest with trailing blank '...' and double '...'."""
    test_file = pytester.makepyfile(
        multiline='''
def add(a: int, b: int) -> int:
    """Add two numbers.

    >>> (
    ...     add(1, 2)
    ... )
    ...
    999

    >>> add(2, 3)
    ...
    ...
    888
    """
    return a + b
'''
    )

    result = pytester.runpytest("--doctest-modules", "--accept")
    result.assert_outcomes(failed=1)

    content = test_file.read_text()
    expected = '''
def add(a: int, b: int) -> int:
    """Add two numbers.

    >>> (
    ...     add(1, 2)
    ... )
    ...
    3

    >>> add(2, 3)
    ...
    ...
    5
    """
    return a + b
'''.lstrip("\n")
    assert content == expected

    result2 = pytester.runpytest("--doctest-modules")
    result2.assert_outcomes(passed=1)
