# anychart Roadmap: Path to MVP

This document records a change in direction for `anychart` and the phases to a minimal MVP.

## The change in direction

**Before:** `anychart` was planned as a standalone tool. It would have four layers (Fetcher, Modeler, Renderer/Pusher, Interface) and an interactive `cmd.Cmd` REPL as the main way to use it. It would talk to Anytype through `charlesneimog/anytype-client`.

**Now:** `anychart` becomes a **small, installable Python package with a command-line tool that prints JSON**. It serves two users:

1. **People:** one command, or a saved recipe file, renders a chart and updates it on an Anytype page.
2. **Claude, through the [`clair-anybot`](https://github.com/pennslip-labs/clair-anybot) plugin:** the plugin calls the `anychart` command from a new skill. anychart's JSON output becomes the **standard format for extracting Anytype data and computing stats**, and its recipe format becomes the **standard way charts are added to pages**.

### What changes as a result

| Area | Before | After | Why |
|---|---|---|---|
| Primary interface | Interactive REPL (`shell.py`) | `anychart` command with JSON output and recipe files | Claude, through clair-anybot, now does the conversational part. A JSON command is easy for both people and the plugin to use. The REPL moves to after the MVP. |
| Anytype access | `anytype-client`, with patches to its auth internals | A small standard-library HTTP client calling `/v1` and `/v2` directly | `src/chart_push.py` already calls `/v2` directly. The plugin's scripts use only the standard library, so anychart can be a dependency-free install. |
| Configuration | `ANYTYPE_API_URL`, default `:31012` | `ANYTYPE_API_KEY`, `ANYTYPE_API_BASE_URL`, `ANYTYPE_API_VERSION`, `ANYTYPE_WRITE_SPACE_ID` (same as clair-anybot). `ANYTYPE_API_URL` is accepted as an alias. | The plugin's SessionStart hook already exports these variables, so anychart works inside Claude with no extra setup. |
| Write target | First image block on the page | An explicit `--page` and `--block`. Any space other than `ANYTYPE_WRITE_SPACE_ID` is refused. | Supports several charts per page and matches the plugin's write-space safety rule. |
| Output contracts | Informal | Versioned JSON contracts (`anychart.rows/1`, `anychart.stats/1`, `anychart.recipe/1`) | Gives the plugin and scripts a stable interface to depend on. |
| Packaging | Loose scripts under `src/` | `pyproject.toml`, `src/anychart/` package, `anychart` command, CI | Lets anyone install it with `pip install git+...@vX.Y`, including the plugin's setup skill. |

### MVP definition

> A user tells Claude *"chart my tasks by status on my Dashboard page"*. The clair-anybot plugin then:
> 1. Discovers the data.
> 2. Shows the stats table and a preview PNG.
> 3. After confirmation, updates a **specific** image block on that page and reads the page back to check the result.
>
> A human can do the same with one `anychart run recipe.json` command, including from cron.
>
> Recipes can also live **inside the Anytype space** as *Chart Recipe* objects, using a ready-made type this repo provides as an import bundle. clair-anybot can then find and refresh every chart in a space without access to local files.

---

## Recipes

A **recipe** is a small JSON file that saves one chart's full definition: where the data comes from, how it's counted, how it's drawn, and which block it goes into. Running it again later reproduces the same chart from fresh data, so nobody has to choose the data and options by hand each time.

### What one contains (`anychart.recipe/1`, draft)

```json
{
  "schema": "anychart.recipe/1",
  "name": "Sprint tasks by status",
  "space_id": "bafyrei...space",
  "source": { "list": "bafyrei...query", "view": null },
  "model":  { "group_by": "status", "agg": "count", "sort": "desc", "fallback": "Uncategorized" },
  "chart":  { "type": "bar", "title": "Sprint Task Breakdown" },
  "target": { "page_id": "bafyrei...dashboard", "block_id": "bafyrei...imageblock" }
}
```

| Section | Command it replaces | What it answers |
|---|---|---|
| `source` | `anychart extract --type/--list` | Which objects to read: a type (`"type": "task"`), or a Query or Collection you already filter in Anytype (`"list"`) |
| `model` | `anychart stats --group-by --agg ...` | How to turn objects into numbers |
| `chart` | `anychart chart --type --title` | How to draw it |
| `target` | `anychart push --page --block` | Which image block on which page to update in place |

`anychart run recipe.json` runs extract → stats → chart → push in one step. `--dry-run` stops before writing to Anytype and only prints the stats table and saves the PNG.

### What recipes are for

1. **Ease of use for people.** A full chart refresh is one command instead of four commands with ten options. A folder of recipes (`anychart run recipes/`) refreshes a whole dashboard, and cron or a systemd timer can run it.
2. **The handover between Claude and automation.** In the clair-anybot `anytype-chart` skill, Claude explores the data with `props` and `stats`, then *writes a recipe* as the result of the conversation. The user reviews it, Claude dry-runs it, and once confirmed it's saved. From then on the chart refreshes without Claude.
3. **The standard format for adding charts to pages.** The plugin and people use one checked format (`schemas/recipe.schema.json`, `anychart validate`) instead of each writing their own push logic. Each recipe declares its exact target block, which makes several charts per page safe. The write-space guard checks `space_id` before anything is written.
4. **Something to review and version.** It's plain JSON, so it can sit in git, be compared in a diff, and be read before it touches a space.

### Where recipes live (decided)

| Form | When | Used by |
|---|---|---|
| **JSON file** (`recipes/*.json`) | From the start; the main form while anychart is in development | People, cron, CI, and clair-anybot when it has file access |
| **Chart Recipe object in an Anytype space** | Part of the MVP (Phase 4b) | People editing recipes in the Anytype app, and clair-anybot reading recipes straight from the space |

The JSON file is the **canonical format**. A Chart Recipe object is read by converting it to `anychart.recipe/1` and passing it through the same validation, so both forms behave identically when run.

---

## Phases

### Phase 0: Foundation
**Status: done.**

- [x] Add `pyproject.toml`. Define the `src/anychart/` package and an `anychart` command entry point (also `python -m anychart`). No required dependencies.
- [x] Split `src/chart_push.py` into modules:
  - `config.py`: settings.
  - `http.py`: transport.
  - `client.py`: `/v2` client and write-space guard.
  - `render.py`: Chart.js config and the renderer.
  - `push.py`: upload, patch and verify.
  - `output.py`: output envelopes.
  - `errors.py`: error types and exit codes.
  - `cli.py`: the command line.
- [x] Move `src/image_block.py` into `push.py`. Its six tests carry over unchanged.
- [x] Remove the `input()` prompt for the export folder. Replace it with an `--out` option.
- [x] Remove `src/block_update.py`.
- [x] Remove the committed `src/tests/__pycache__/*.pyc`, and extend `.gitignore`.
- [x] Use the same environment variable names as clair-anybot, and send the `Anytype-Version` header.
- [x] Drop the `anytype-client` and `requests` dependencies. Move everything to `/v2`, including the multipart upload.
- [x] Move tests to `tests/`, with a fake Anytype transport (`tests/conftest.py`).
- [x] Add a GitHub Actions workflow: `pytest` on Python 3.10–3.14, and a check that a plain install pulls in no other packages.
- [x] Reconcile the docs (see [Documentation changes](#documentation-changes)), and add `docs/CLI.md` and `CHANGELOG.md`.
- [x] *(clair-anybot repo)* Commit the plugin source (v0.5.1). It's on that repo's `import-synced-plugin` branch, with the probe notes and test runs, **but is not merged into `main` yet**.
- [x] **Run `anychart doctor` and `anychart demo --push` once against a live Anytype**, using the bot on 31012 and a page in the write space. Done on 2026-12-16: the chart appeared on the page.

Groundwork added beyond the original list, because Phase 1 and later phases depend on it:

- **Contracts:** versioned JSON envelopes (`anychart.<name>/1`) on stdout, `--format table`, the `anychart.error/1` envelope, and exit codes 0–6 (see [`CLI.md`](CLI.md)).
- **Write-space guard:** lives in the client, so no command can skip it. It treats the compact (`lr5sfu`) and full spellings of a space id as the same space. The plugin's plain string comparison would not.
- **Fixture recording:** `ANYCHART_RECORD_DIR` saves API responses without the key, ready for Phase 1 fixtures.
- **Rendering fix:** QuickChart now gets Chart.js 4. Its default, Chart.js 2, silently ignored the title, legend and y-axis options.
- **Commands:** `anychart doctor` (connection and grant check) and `anychart demo` (the old push script, now built on the new modules).

### Phase 1: Extraction (the data standard)
**Status: built.** First live run on 2026-12-16 found that a type search refuses property keys the type doesn't have; fixed. Recording real responses for the tests is optional and deferred (see below).

- [x] `anychart spaces`, `anychart types`.
- [x] `anychart props --type <key>`: lists each property with its key, name, format, how often it is filled, and sample values.
- [x] `anychart extract (--type <key> | --list <query/collection id> [--view <id>]) [--limit N]`. Add `csv` to the global `--format` option (`json|table|csv`), rather than giving `extract` its own `--format`.
- [x] Normaliser: turn every property format into a flat value.

  | Format | Becomes |
  |---|---|
  | select | the option name |
  | multi_select | a list of option names |
  | date | an ISO 8601 string |
  | number | a float |
  | checkbox | a boolean |
  | objects | a list of `{id, name}` |
  | text, url, email | a string |

  Missing values become `null`.
- [x] Output contract `anychart.rows/1`: `{schema, source, fetched_at, columns: [{key, name, format}], rows: [{id, name, type, ...props}]}`.
- *Optional, deferred:* record real API responses (`ANYCHART_RECORD_DIR`) and replay them in tests through `FakeAnytype`. Recordings are only for development and testing: they make the tests answer with real response shapes. They'll be worth recording once later phases have put richer data in the write space (selects, dates, numbers, linked objects).
- [x] Account for what the clair-anybot probe round found (`notes/2026-11-25-probe-round.md` there):
  - Request properties with `fields=a,b`. `client.encode_params` already does this. The `fields[]=` form is silently ignored.
  - If list rows still come back without values, fall back to `GET` on each object.
  - Stored values are not type-checked, so `"abc"` can sit in a number property. The normaliser must count such values in `meta.skipped` rather than crash or count them as numbers.

### Phase 2: Stats (the stats standard)
**Status: built.** First live run on 2026-12-17: `anychart stats --type page --group-by created_date` grouped the space's pages by creation day as expected (date bucketing, label sort, source and `fetched_at` carried through).

- [x] `anychart stats <source options> --group-by <prop> --agg count|sum|avg|min|max [--value <prop>] [--bucket day|week|month] [--top N] [--sort asc|desc|label] [--fallback "Uncategorized"]`. Also `--bucket year`, and `--rows FILE|-` to run on saved `extract` output.
- [x] Output contract `anychart.stats/1`: `{schema, labels, values, meta: {agg, group_by, value, total_objects, skipped, source}}`. Also `groups` (label, value and object count, for table and CSV output) and `meta.dropped_groups` for `--top`.
- [x] Each multi-select option counts toward its own group. Rows missing the `--value` property are left out of sums and averages and counted in `meta.skipped`.
- [x] Keep the stats code free of API calls, so it can be fully unit-tested (`src/anychart/stats.py`). Claude will use this for every count or total instead of counting search results by hand.

### Phase 3: Render and push
- [ ] `anychart chart <stats options> --type bar|line|pie|doughnut --title ... [--out chart.png]`: builds a Chart.js config from `anychart.stats/1` output, with the default palette and high-DPI output.
- [ ] Rendering backend: QuickChart for the MVP, behind a renderer interface so an offline backend can be added later.
- [ ] `anychart push --page <id> --block <id> --image chart.png`: upload the image, then update that block, or insert a new image block when `--block` is omitted and `--insert` is given.
- [ ] Write-space guard, then read the page back to confirm the image is on it. That second step already exists in `chart_push.py`.

### Phase 4: Recipes (the "easy to use" part)

#### 4a. Recipe files
- [ ] A JSON schema for `anychart.recipe/1` in `schemas/recipe.schema.json`, based on the draft in [Recipes](#recipes).
- [ ] `anychart validate <recipe>`.
- [ ] `anychart run <recipe | dir> [--dry-run]`: a dry run prints the stats and writes the PNG without writing to Anytype.
- [ ] Example recipes in `recipes/examples/`, and cron/systemd timer examples in the docs.

#### 4b. The Chart Recipe type for Anytype (in-space recipes)
A ready-made **AnyBlock v2 import bundle** in this repo (`anytype/chart-recipe/`) that adds a *Chart Recipe* type to a space. Users import it once, through Space Settings → Import → Any-Block or clair-anybot's `anytype-build-import` skill. After that, recipes can be created and edited as ordinary Anytype objects.

- [ ] Bundle layout, matching the plugin's AnyBlock authoring format: `index.json`, `properties.json`, `types/chart-recipe.json` (with a table view of all recipes), and one example object.
- [ ] The type's properties map one-to-one onto `anychart.recipe/1`. The space is implied by where the object lives. Names carry a `Chart` prefix so they don't clash with users' existing properties such as `Status` or `Source`. The plugin reports a conflict when a property already exists with a different format.

  | Property | Format | Recipe field |
  |---|---|---|
  | Name | text (title) | `name` |
  | Chart source | objects (a Query or Collection) | `source.list` |
  | Chart source type | text (type key) | `source.type` (alternative to Chart source) |
  | Chart group by | text (property key) | `model.group_by` |
  | Chart aggregation | select: count, sum, avg, min, max | `model.agg` |
  | Chart value property | text (property key) | `model.value` |
  | Chart time bucket | select: none, day, week, month | `model.bucket` |
  | Chart sort | select: desc, asc, label | `model.sort` |
  | Chart top N | number | `model.top` |
  | Chart type | select: bar, line, pie, doughnut | `chart.type` |
  | Chart title | text | `chart.title` |
  | Chart target page | objects | `target.page_id` |
  | Chart target block | text (block id) | `target.block_id` |
  | Chart enabled | checkbox | skipped by `run --space` when off |
  | Chart last run | date | written back after a run (optional, write space only) |
  | Chart last result | text | `ok`, or the error message (optional, write space only) |

- [ ] `anychart recipe from-object <object id>` converts a Chart Recipe object to `anychart.recipe/1` JSON. `anychart recipe to-bundle <recipe.json>` produces an AnyBlock object file, so a file recipe can be imported into a space.
- [ ] `anychart run --space <id> [--dry-run]` runs every enabled Chart Recipe in a space.
- [ ] Check the bundle with the plugin's `validate_bundle.py` in CI.
- [ ] Before relying on it, verify the import with clair-anybot's probe. Rows I1–I3 of the verified-behaviour ledger cover whether types, properties and select options import as declared, and are still untested.
- [ ] Tag release `v0.1.0`.

### Phase 5: clair-anybot integration (the MVP line)
- [ ] New `anytype-chart` skill in clair-anybot. Its workflow:
  1. Run `anychart props`.
  2. Propose a recipe.
  3. Show the output of `anychart stats` and a preview from `anychart run --dry-run`.
  4. Ask the user to confirm.
  5. Run `anychart run`, which pushes the chart and reads the page back.
  6. Save the recipe as a file, or as a Chart Recipe object in the space, whichever the user prefers.
- [ ] The `anytype-chart` skill can also list and refresh the Chart Recipe objects already in a space ("refresh my dashboard charts"), offering to import the Chart Recipe bundle first if the type is missing.
- [ ] `anytype-summarize`: get any count or total from `anychart stats` rather than counting by hand.
- [ ] `anytype-setup`: check that `anychart --version` matches the pinned version, and install it with `pip install git+https://github.com/pennslip-labs/anychart@v0.1.0` if missing.
- [ ] Add rows to the plugin's `verified-behaviour.md` ledger for file upload, `/v2` page updates (`update_block`/`insert_blocks`), and reading the objects in a list view. Test them with the existing `anytype_probe.py`.

### After the MVP
- An offline renderer (Playwright with a bundled `chart.umd.min.js`), so no data leaves the machine.
- Several charts per page, driven by a single recipe set.
- Optional: an MCP server, if calling the command line becomes limiting.
- Optional: the interactive REPL shell from the original plan.

---

## Documentation changes

> **Phase 0 status:** every *Update* and *Remove* item below is done, and `docs/CLI.md` and `CHANGELOG.md` are added. The README now links to the current file names, so the files were not renamed. `CLI.md` and `CHANGELOG.md` grow with each phase. The other *Add* items arrive with the phases that need them: `CONTRACTS.md` and `CLAIR_ANYBOT.md` by Phase 5, and `RECIPES.md`, the recipe schema and the bundle in Phase 4.

### Update
| File | Change |
|---|---|
| `README.md` | Fix the broken doc links (`ARCHITECTURE.md`, `SETUP_AND_BOT.md` and `WORKFLOWS.md` don't exist under those names). Replace the status table with the phases above. Fix "working code is in `src/tests/test_chart_push.py`"; it is in `src/chart_push.py`. Update the repository tree, prerequisites (no `anytype-client`) and quickstart (`pip install`, `anychart run --dry-run`). Note that QuickChart sends chart data to quickchart.io. Add a "Use with Claude (clair-anybot)" section. |
| `docs/bot_api_setup_guide.md` | Replace §3, *"Critical `anytype-client` Authentication Notes"* (patching `_apiEndpoints` and `_headers`), with the plain header-based setup: `Authorization: Bearer` and `Anytype-Version`. Rename variables to `ANYTYPE_API_BASE_URL` and add `ANYTYPE_WRITE_SPACE_ID`. Show both the desktop (`:31009`) and command-line (`:31012`) setups. Keep §§1, 2 and 4. |
| `docs/system_architecture_layers.md` | Redraw the diagram as extract → stats → render → push, with the command line and the plugin as entry points. Replace the `space.get_listviews()`, `space.get_objects()` and `block.target_object_id` examples with the actual HTTP calls. Add the three JSON contracts. Mark the REPL as post-MVP. |
| `docs/workflows_examples.md` | Replace §1 (the `anytype-client` script) with `anychart` command examples. Replace §2 (the REPL transcript) with an example Claude conversation using clair-anybot. Keep §3 (the recipe and cron example), updated to the final recipe schema and command names. |

~~**Optional:** rename the three docs to the names the README already uses.~~ **Decided:** the README now links to the current file names.

### Remove
| Item | Reason |
|---|---|
| Every mention of `charlesneimog/anytype-client` and the `@auth_required` workaround | The dependency is being dropped. |
| The REPL commands and transcript as the main workflow | Moved to after the MVP. Claude now fills the conversational role. |
| "Replaces the first image block" wording | Pushes now target a specific block. |

### Add
| File | Content |
|---|---|
| `docs/ROADMAP.md` | This document. |
| `docs/CLI.md` | Reference for every command and option, with exit codes. |
| `docs/CONTRACTS.md` | The `anychart.rows/1`, `anychart.stats/1` and `anychart.recipe/1` formats, with examples, how they are versioned, and the compatibility promise to clair-anybot. |
| `docs/CLAIR_ANYBOT.md` | How the plugin installs, finds and calls anychart; the environment variables they share; and the write-space safety rule. |
| `schemas/recipe.schema.json` | The schema `anychart validate` checks against (Phase 4a). |
| `docs/RECIPES.md` | A user guide to recipes: both forms, every field, examples and scheduling. Built out from the [Recipes](#recipes) section above. |
| `anytype/chart-recipe/` | The Chart Recipe AnyBlock v2 import bundle (Phase 4b), with a short README on how to import it. |
| `CHANGELOG.md` | Starts at `v0.1.0`. |

---

## Open decisions

1. **QuickChart and privacy:** QuickChart receives the chart's labels and values. Is that acceptable for the MVP, or should the offline renderer move before the MVP?
2. **Dependence on the `/v2` API:** updating page blocks needs the pre-release `/v2` API, which is still untested in the plugin's ledger (D10). Is that acceptable, or do we need a `/v1` fallback, such as inserting a new image and deleting the old one?
3. **How the plugin gets anychart:** install a pinned git tag (recommended) or copy the code into the plugin.
4. ~~**Where recipes live.**~~ **Decided:** JSON files during development and as the canonical format, plus a Chart Recipe type, shipped as an import bundle in this repo, for in-space recipes in the MVP. See [Recipes](#recipes).
