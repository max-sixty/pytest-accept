"""
These tests are in the form of doctests.

On reflection, that was a bit ambitious, particularly for new contributors, and so new
tests could be written in a more standard form of pytest tests.
"""


def add_example():
    """

    Setup:

    >>> pytester = getfixture("pytester")
    >>> if sys.platform == "win32":
    ...     pytest.skip("Paths differ on windows")
    >>> pytester.copy_example("add.py")
    PosixPath('.../pytest_accept.tests.test_doctest.add_example0/add.py')

    Running the first time fails:

    >>> result = pytester.runpytest("--doctest-modules", "--accept")
    ========================...
    add.py F
    ...
    005     >>> add(1, 1)
    Expected:
        3
    Got:
        2
    ...
    008     >>> add("ab", "c")
    Expected:
        'cab'
    Got:
        'abc'
    ...
    ========================...
    FAILED add.py::add.add
    ========================...

    But since we ran with `--accept`, the file has now changed to have correct values:

    >>> print((pytester.path / "add.py").read_text())
    def add(x, y):
    ...>>> add(1, 1)
    2
    ...>>> add("ab", "c")
    'abc'
    ...

    And the tests now pass:

    (For some reason we need to delete the pyc file, TODO: work out why upstream
    >>> for f in pytester.path.glob(r"**/*.pyc"):
    ...     f.unlink()

    >>> result = pytester.runpytest("--doctest-modules", "--accept")
    =====...==== test session starts ====...====
    platform ... -- Python ..., pytest-..., pluggy-...
    rootdir: ...
    plugins: ...
    collected 1 item
    <BLANKLINE>
    add.py .                                                                 [100%]
    <BLANKLINE>
    =====...==== 1 passed in ...s =====...====

    """


def no_overwrite_example():
    """

    pytest-accept won't overwrite the file if its contents change between the time of
    running the test and writing the generated values.

    >>> pytester = getfixture("pytester")

    >>> pytest.skip(
    ...     "I can't seem to work out a good way of testing this, since it "
    ...     "requires adjusting files midway through the test. So skipping for now."
    ... )

    >>> if sys.platform == "win32":
    ...     pytest.skip("Paths differ on windows")
    >>> path = pytester.copy_example("add.py")

    Collect the tests, to simulate starting the tests:
    >>> (item,), rec = pytester.inline_genitems("--doctest-modules", "--accept")
    ===...
    ...
    ===...
    >>> item
    <DoctestItem add.add>

    Now change the file:
    >>> path.open("w+").write(" ")
    1

    # TODO: Is there a way to run the test like this?
    # >>> item.runtest()
    # >>> item.runner.run()
    Now the file should _not_ be overwritten:
    >>> print((pytester.path / "add.py").read_text())

    """


def linebreak():
    """
    Setup:

    >>> pytester = getfixture("pytester")
    >>> pytester.copy_example("linebreak.py")
    PosixPath('.../pytest_accept.tests.test_doctest.linebreak0/linebreak.py')
    >>> result = pytester.runpytest("--doctest-modules", "--accept")
    ========================...
    linebreak.py F
    ...
    010     >>> add(1, 1)
    Expected:
        3
    Got:
        2
    ...
    013     >>> add("ab", "c")
    Expected:
        'cab'
    Got:
        'abc'
    ...
    ========================...
    FAILED linebreak.py::linebreak.add
    ========================...

    >>> print((pytester.path / "linebreak.py").read_text())
    \"\"\"
    ...
    def add(x, y):
    ...>>> add(1, 1)
    2
    ...>>> add("ab", "c")
    'abc'
    ...
    """


def test_literal_signature_docstring_lineno(pytester):
    """Regression test for #343: multiline Literal[...] signature before docstring."""
    source = (
        "from typing import Literal\n"
        "\n"
        "\n"
        "def func(\n"
        "    kwarg: Literal[\n"
        '        "string", "options"\n'
        '    ] = "string",\n'
        "):\n"
        '    """Dummy docstring.\n'
        "\n"
        "    Examples\n"
        "    --------\n"
        "    >>> l1 = [1, 2, 3]\n"
        "    >>> len(l1)\n"
        "    4\n"
        "\n"
        '    """\n'
        "    pass\n"
    )
    path = pytester.makepyfile(repro=source)

    result = pytester.runpytest("--doctest-modules", "--accept")
    result.assert_outcomes(failed=1)

    assert path.read_text() == source.replace("    4\n", "    3\n")


def test_docstring_lineno_resolution_variants(pytester):
    """AST lookup handles module comments, templated/decorated defs, async defs, nested classes, and cached_property."""
    source = (
        '# Header comment: "quoted"\n'
        '"""Module docstring.\n'
        "\n"
        ">>> 1 + 1\n"
        "99\n"
        '"""\n'
        "import functools\n"
        "from typing import Literal\n"
        "\n"
        "\n"
        "def doc(*args, **kwargs):\n"
        "    def decorator(fn):\n"
        "        fn.__doc__ = fn.__doc__.format(**kwargs)\n"
        "        return fn\n"
        "    return decorator\n"
        "\n"
        "\n"
        "@doc(\n"
        '    "decorator string",\n'
        '    klass="GeoSeries",\n'
        ")\n"
        "def templated_decorated(\n"
        "    mode: Literal[\n"
        '        "a", "b"\n'
        '    ] = "a",\n'
        "):\n"
        '    """Overlay {klass} with multiple failing examples.\n'
        "\n"
        "    >>> 2 + 2\n"
        "    99\n"
        "    >>> 3 + 3\n"
        "    99\n"
        '    """\n'
        "    pass\n"
        "\n"
        "\n"
        "async def async_fn(\n"
        "    x: Literal[\n"
        '        "x"\n'
        '    ] = "x",\n'
        "):\n"
        '    """Async function docstring.\n'
        "\n"
        "    >>> 4 + 4\n"
        "    99\n"
        '    """\n'
        "    pass\n"
        "\n"
        "\n"
        "class OuterA:\n"
        "    class Inner:\n"
        '        """OuterA.Inner docstring.\n'
        "\n"
        "        >>> 5 + 5\n"
        "        99\n"
        '        """\n'
        "\n"
        "    @functools.cached_property\n"
        "    def cached(\n"
        "        self,\n"
        "    ) -> Literal[\n"
        '        "c"\n'
        "    ]:\n"
        '        """Cached property docstring.\n'
        "\n"
        "        >>> 6 + 6\n"
        "        99\n"
        '        """\n'
        '        return "c"\n'
        "\n"
        "\n"
        "class OuterB:\n"
        "    class Inner:\n"
        '        """OuterB.Inner docstring.\n'
        "\n"
        "        >>> 7 + 7\n"
        "        99\n"
        '        """\n'
    )
    path = pytester.makepyfile(variants=source)

    result = pytester.runpytest("--doctest-modules", "--accept")
    result.assert_outcomes(failed=6)

    expected = source
    for expr, answer in [
        (">>> 1 + 1\n99", ">>> 1 + 1\n2"),
        (">>> 2 + 2\n    99", ">>> 2 + 2\n    4"),
        (">>> 3 + 3\n    99", ">>> 3 + 3\n    6"),
        (">>> 4 + 4\n    99", ">>> 4 + 4\n    8"),
        (">>> 5 + 5\n        99", ">>> 5 + 5\n        10"),
        (">>> 6 + 6\n        99", ">>> 6 + 6\n        12"),
        (">>> 7 + 7\n        99", ">>> 7 + 7\n        14"),
    ]:
        expected = expected.replace(expr, answer)

    assert path.read_text() == expected


def test_standalone_text_doctest_file(pytester):
    """Standalone text doctest files skip AST parsing and update at line 0."""
    source = '# Heading\n"""\n>>> 1 + 1\n99\n\n"""\n'
    path = pytester.makefile(".txt", test_doc=source)

    result = pytester.runpytest("--accept", str(path))
    result.assert_outcomes(failed=1)

    assert path.read_text() == '# Heading\n"""\n>>> 1 + 1\n2\n\n"""\n'


def test_backslash_line_continuations_in_docstring(pytester):
    """Backslash line continuations, escaped newlines, raw docstrings, and ragged concatenation."""
    source = (
        "def with_continuations():\n"
        '    """\\\n'
        "    Line one \\\n"
        "    continued \\\n"
        "    twice.\n"
        "    Literal backslash at end \\\\\n"
        "    Inline escaped\\nnewline.\n"
        "\n"
        "    >>> 1 + 1\n"
        "    99\n"
        "\n"
        "    Another \\\n"
        "    continuation.\n"
        "\n"
        "    >>> 2 + 2\n"
        "    99\n"
        '    """\n'
        "    pass\n"
        "\n"
        "\n"
        "def raw_docstring():\n"
        '    r"""\n'
        "    Trailing backslash in raw string \\\n"
        "    is literal, not a continuation.\n"
        "\n"
        "    >>> 3 + 3\n"
        "    99\n"
        '    """\n'
        "    pass\n"
        "\n"
        "\n"
        "def ragged_concatenated():\n"
        '    ("abc\\n"\n'
        '        "def\\n"\n'
        '      "ghi\\n")\n'
        "    pass\n"
    )
    path = pytester.makepyfile(continuations=source)

    result = pytester.runpytest("--doctest-modules", "--accept")
    result.assert_outcomes(failed=2)

    expected = (
        source.replace(">>> 1 + 1\n    99", ">>> 1 + 1\n    2")
        .replace(">>> 2 + 2\n    99", ">>> 2 + 2\n    4")
        .replace(">>> 3 + 3\n    99", ">>> 3 + 3\n    6")
    )
    assert path.read_text() == expected
