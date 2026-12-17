# Changelog

All notable changes to anychart. Versions follow [semantic versioning](https://semver.org). Output schemas (`anychart.<name>/N`) and exit codes are versioned separately and only change incompatibly with a new schema number.

## [Unreleased] — Phase 2: Stats

### Added
- `anychart stats`: group objects by a property and `count`, `sum`, `avg`, `min` or `max` them (`anychart.stats/1`), with `--bucket` for dates, `--top`, `--sort` and `--fallback`.
- `--rows FILE` (or `-` for stdin) runs stats on saved `anychart.rows/1` output with no API calls.
- Multi-select and linked-object values count toward each of their groups; empty `--value` properties are left out and counted in `meta.skipped`.

## Phase 1: Extraction

### Added
- `anychart spaces` and `anychart types` (`anychart.spaces/1`, `anychart.types/1`).
- `anychart props --type`: a type's properties with format, fill rate, skipped values and samples (`anychart.props/1`).
- `anychart extract (--type | --list [--view])`: objects as flat rows (`anychart.rows/1`), with `--props`, `--limit` and `--no-resolve`. Lists try the query route, then the collection route.
- The normaliser: one flat value per property format. Values that don't fit their format become `null` and are counted in `meta.skipped`.
- Falls back to reading each object when a list answers without values (the probe's H3).
- When Anytype refuses requested properties as unknown keys, they are left out and the read is retried once, with a warning.
- `--format csv`, for every command, and `--out PATH` on `props` and `extract` to save to a file or folder.
- `FakeAnytype.replay()` in the tests, to answer from responses saved with `ANYCHART_RECORD_DIR`.

### Changed
- `--format table` shows lists and linked objects as plain text instead of JSON.

## Phase 0: Foundation

### Added
- Installable package (`pip install -e .`) with **no required dependencies**, and an `anychart` command (also `python -m anychart`).
- `anychart doctor`: checks the key, the connection (`/v2/auth/whoami`), the visible spaces and the write space (`anychart.doctor/1`).
- `anychart demo`: renders the sample chart and, with `--push`, puts it on a page (`anychart.demo/1`). `--block` targets a specific image block.
- Standard-library `/v2` client with pagination, multipart upload, `If-Match` patches, readable API errors and hints (for example the 31009/31012 port mix-up behind a 401).
- **Write-space guard:** every write is checked against `ANYTYPE_WRITE_SPACE_ID`, accepting either spelling of a space id. Without one, writes are allowed only when the key sees exactly one space.
- Versioned JSON output on stdout, `--format table`, the `anychart.error/1` envelope and documented exit codes (0–6).
- `ANYCHART_RECORD_DIR` saves API responses, without the key, for use as test fixtures.
- Tests with a fake Anytype API (no live server needed), and CI on Python 3.10–3.14 plus a check that installing pulls in no other packages.
- `docs/CLI.md` and this changelog.

### Changed
- Settings use the clair-anybot variable names: `ANYTYPE_API_KEY`, `ANYTYPE_API_BASE_URL` (`ANYTYPE_API_URL` still works), `ANYTYPE_API_VERSION`, `ANYTYPE_WRITE_SPACE_ID`. The default address is `http://127.0.0.1:31009` (desktop app).
- Everything goes through `/v2`. The `/v1` calls and the `anytype-client` and `requests` dependencies are gone.
- The interactive "export folder" prompt is replaced by `--out`, which defaults to the current folder.
- Pushing checks the target block before uploading, surfaces Anytype's warnings, and reads the page back to confirm the new image.
- Docs rewritten for the new layout (README, setup guide, architecture, workflows).

### Fixed
- QuickChart now renders with Chart.js 4. Before, it used its Chart.js 2 default, which silently ignored the title, legend and y-axis options.

### Removed
- `src/block_update.py`, the earlier Mermaid approach, which asked for interactive login as soon as it was imported.
- The committed `.pyc` file.
