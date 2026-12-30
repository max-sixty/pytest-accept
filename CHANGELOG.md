# Changelog

## [0.3.2] - 2026-12-29

### Fixed

- Fixed `--accept` overwriting a trailing blank `...` continuation line and
  leaving part of the old output behind (#351) — thanks to @DBrotkatze for the
  fix and @etienneschalk for reporting (#148)

## [0.3.1] - 2026-12-10

### Fixed

- Fixed docstring line lookup via AST for multiline signatures (such as
  `Literal[...]`), decorators, leading comments, duplicate nested class names,
  and `functools.cached_property` (#344) — thanks to @jorisvandenbossche for
  reporting (#343)
- Fixed backslash line continuations and inline `\n` escapes in non-raw
  docstrings (#345)
- Fixed in-place `--accept` under `pytest-xdist` by forwarding deterministic
  SHA-256 file hashes from workers to the controller and skipping file hashing
  when accept mode is inactive (#345)

## [0.3.0] - 2026-06-11

### Changed

- Dropped support for Python 3.9, which reached end-of-life in October 2025
  (#312). Python 3.10+ is now required.

## [0.2.4] - 2026-06-11

### Fixed

- Include the LICENSE file in sdists and wheels (#310) - @isuruf

## [0.2.3] - 2026-02-28

### Fixed

- Fixed doctest output indentation: now derives indentation from the `>>>` line
  rather than the output position, fixing cases where blank lines in docstrings
  caused output to be written at column 0 (#297) — thanks to @VeckoTheGecko for
  reporting (#296)
- Fixed Python 3.13 deprecation warning in assert plugin (#264)

### Changed

- Migrated type checking from mypy to ty (#283)

## [0.2.2] - 2025-08-19

### Fixed

- Fixed compatibility with Python 3.13+ by using `ExceptHandler.name` instead of
  deprecated `identifier` attribute (#261) - @dlax
- Fixed handling of `!=` operators and exceptions in assert plugin (#262) -
  @dlax
- Fixed compatibility with environments that don't have pytest-xdist installed
  (#259)

## [0.2.1] - 2025-08-13

### Fixed

- Re-release of 0.2.0 to fix PyPI publishing workflow issue
- No functional changes from 0.2.0

## [0.2.0] - 2025-08-04

### Added

- **Major Feature**: pytest-accept now supports standard `assert` tests as well
  as doctests! (#242)
  - The plugin can now automatically update assertion values in regular pytest
    test functions
  - Works alongside the existing doctest functionality
  - Thanks to @untitaker for the inspiration

For earlier changes, please see the git history.
