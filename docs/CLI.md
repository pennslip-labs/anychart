# Command Line Reference

```text
anychart [--format json|table|csv] [--base-url URL] <command> [options]
anychart --version
```

Settings come from environment variables (see the [setup guide](bot_api_setup_guide.md#3-configuring-anychart)). This page lists the commands available now (Phases 0 to 2). The commands planned for later phases are listed in [`ROADMAP.md`](ROADMAP.md).

## Conventions

* **stdout** gets exactly one JSON document per run, starting with a `schema` field such as `"anychart.doctor/1"`. The number after the slash only changes when the shape changes incompatibly.
* **stderr** gets progress messages, warnings and readable errors. It is not meant to be parsed.
* **`--format table`** prints a plain-text view of the same result instead of JSON.
* **`--format csv`** prints the result's main list as CSV: the rows for `extract`, the properties for `props`, the groups for `stats`, and so on. Lists in a cell are joined with `; `, and a linked object is written as its name. Errors print nothing on stdout in this format; read stderr and the exit code.
* **`--base-url`** overrides `ANYTYPE_API_BASE_URL` for one run.
* Global options can go before or after the command name.

## Exit codes

| Code | Meaning | Error `kind` |
| :--- | :--- | :--- |
| 0 | Success | |
| 1 | Unexpected error | `error` |
| 2 | Usage or configuration error (missing key, bad option, bad block id) | `config` |
| 3 | The Anytype API could not be reached or returned an error | `api` |
| 4 | A write was refused by the write-space guard | `write_refused` |
| 5 | Anytype accepted a change, but reading it back did not show it | `verify` |
| 6 | The chart renderer failed | `render` |

Argument errors detected by the parser itself (an unknown option, for example) also exit with 2, but print argparse's usage message instead of an error envelope.

## Errors: `anychart.error/1`

```json
{
  "schema": "anychart.error/1",
  "error": {
    "kind": "api",
    "message": "GET /v2/spaces/lr5sfu/objects/abc failed with HTTP 404: object not found",
    "exit_code": 3,
    "hint": "...",
    "method": "GET",
    "path": "/v2/spaces/lr5sfu/objects/abc",
    "status": 404,
    "code": "not_found",
    "issues": [{ "path": "/object_id", "message": "unknown id" }]
  }
}
```

`hint`, `method`, `path`, `status`, `code` and `issues` appear only when they apply. The API key never appears in any output.

---

## `anychart doctor`

Checks the settings and the connection, and shows what the key can reach. It only reads; nothing is written.

```bash
anychart doctor [--format table]
```

Checks, in order: the API key is set → the API answers `whoami` → the key's spaces can be listed → the write space is visible. Each check is `ok`, `warn` or `fail`. A `fail` stops the remaining checks and sets the exit code: 2 for a missing key, 3 for an API problem. Warnings don't change the exit code.

```json
{
  "schema": "anychart.doctor/1",
  "ok": true,
  "anychart_version": "0.1.0.dev0",
  "base_url": "http://127.0.0.1:31012",
  "api_version": "2025-11-08",
  "checks": [
    { "check": "api key", "status": "ok", "detail": "ANYTYPE_API_KEY is set" },
    { "check": "connection", "status": "ok", "detail": "reached http://127.0.0.1:31012 (API 2025-11-08)" },
    { "check": "spaces", "status": "ok", "detail": "the key can see 2 space(s)" },
    { "check": "write space", "status": "ok", "detail": "writes go to 'claude testing grounds' only" }
  ],
  "server": {
    "api_version": "2025-11-08",
    "key_status": "scoped",
    "restricted": false,
    "all_spaces": true,
    "permission": "rw"
  },
  "spaces": [
    { "id": "lr5sfu", "name": "claude testing grounds" },
    { "id": "x7k2pq", "name": "pennslip-labs" }
  ],
  "write_space": {
    "id": "lr5sfu",
    "source": "configured",
    "visible": true,
    "name": "claude testing grounds"
  }
}
```

`write_space.source` is `"configured"` (from `ANYTYPE_WRITE_SPACE_ID`), `"only-space"` (not set, and the key can see exactly one space), or `null` (not set, so writes are refused).

---

## `anychart demo`

Renders the sample bar chart, and optionally puts it on a page. This shows the render-and-push pipeline working end to end, until Phase 3 adds the general `chart` and `push` commands.

```bash
anychart demo [--out PATH] [--title TEXT] [--push --page ID [--space ID] [--block ID]]
```

| Option | Meaning |
| :--- | :--- |
| `--out PATH` | A `.png` file, or a folder to put `anychart-demo.png` in. Default: `./anychart-demo.png`. |
| `--title TEXT` | Chart title. |
| `--push` | Upload the PNG and show it on `--page`. |
| `--page ID` | The page to update (required with `--push`). |
| `--space ID` | The page's space. Default: the write space. |
| `--block ID` | The image block to update. Default: the page's first image block, or a new image block if the page has none. |

Rendering sends the chart config to QuickChart (Chart.js 4).

Pushing goes through these steps:

1. The write-space guard checks the space.
2. The page is read, and `--block` is checked (it must exist and be an image block) before anything is uploaded.
3. The PNG is uploaded.
4. The block is updated with `If-Match`, so a page edited in between is refused rather than overwritten.
5. The page is read back to confirm the new image is on it.

```json
{
  "schema": "anychart.demo/1",
  "renderer": "quickchart",
  "image": { "path": "/home/me/charts/anychart-demo.png", "bytes": 26604 },
  "push": {
    "space_id": "lr5sfu",
    "page_id": "bafyrei...",
    "file_id": "bafyrei...",
    "block_id": "6a1f2c",
    "action": "replaced",
    "verified": true,
    "warnings": []
  }
}
```

| Field | Meaning |
| :--- | :--- |
| `push` | `null` without `--push`. |
| `push.action` | `"replaced"` (an existing block was updated) or `"inserted"` (a new block was added). |
| `push.warnings` | Anything Anytype reported while accepting the change. These are also printed to stderr. |

---

## Reading commands

These only read. `--space ID` picks the space to read; the default is the write space (or the key's only space). Reading from another space is allowed, because the write-space guard only limits writes.

The type's own properties are the only keys a type search accepts, so `props` and `extract --type` ask for those. If Anytype still refuses some requested properties as unknown, anychart leaves them out, retries once, and says so in the warnings.

### `anychart spaces`

```bash
anychart spaces
```

```json
{
  "schema": "anychart.spaces/1",
  "spaces": [
    { "id": "lr5sfu", "name": "claude testing grounds", "write_space": true },
    { "id": "2gj6ou", "name": "pennslip-labs", "write_space": false }
  ]
}
```

### `anychart types`

```bash
anychart types [--space ID]
```

```json
{
  "schema": "anychart.types/1",
  "space": "lr5sfu",
  "types": [{ "key": "task", "name": "Task" }, { "key": "page", "name": "Page" }]
}
```

The `key` is what `--type` takes elsewhere. A type's name also works, ignoring case, when only one type has that name.

### `anychart props`

Shows what a type's objects actually hold, so you can choose what to chart.

```bash
anychart props --type KEY [--sample N] [--space ID] [--out PATH]
```

| Option | Meaning |
| :--- | :--- |
| `--type KEY` | The type, by key or name. |
| `--sample N` | How many of its objects to look at. Default: 200. |
| `--out PATH` | Save the output instead of printing it (see `extract`). In a folder, the file is named `<type>-props.<ext>`. |

```json
{
  "schema": "anychart.props/1",
  "space": "lr5sfu",
  "type": { "key": "task", "name": "Task" },
  "sampled": 3,
  "truncated": false,
  "properties": [
    {
      "key": "status", "name": "Status", "format": "select",
      "declared": true, "filled": 2, "fill_rate": 0.667, "skipped": 0,
      "samples": ["Done", "Open"]
    }
  ],
  "warnings": []
}
```

| Field | Meaning |
| :--- | :--- |
| `declared` | The type lists this property. Undeclared properties appear when the sampled objects have values for them. |
| `filled` / `fill_rate` | How many sampled objects have a usable value, and the share of the sample. |
| `skipped` | Values present but unusable for the format, such as `"abc"` in a number. |
| `samples` | Up to five distinct values, after normalising. Linked objects show their name, or their id. |

### `anychart extract`

Reads objects as flat rows: the `anychart.rows/1` standard that the later `stats` and `chart` commands build on.

```bash
anychart extract (--type KEY | --list ID [--view ID]) [--props A,B] [--limit N] [--no-resolve] [--space ID] [--out PATH]
```

| Option | Meaning |
| :--- | :--- |
| `--type KEY` | Every object of this type (key or name). |
| `--list ID` | The rows of a query (set) or collection. anychart tries the query route first, then the collection route. |
| `--view ID` | With `--list`: a stored view, whose filters and sorts apply. Without it, a query uses its first view and a collection returns all its members. |
| `--props A,B` | The columns, by key or name, in this order. Default: the properties the type declares; for `--list`, every property the rows have. Either way, bookkeeping properties (`backlinks`, `links`, `mentions`, `creator`, `last_modified_by`, `last_opened_date`, `added_date`, …) are left out unless named here. |
| `--limit N` | At most N rows. `meta.truncated` says whether more were left. |
| `--out PATH` | Save the output to a file instead of printing it. Give a file (`tasks.csv`) or a folder (`exports/`), where the file is named after the type (`task.csv`) or the list (`query-<last 6 of id>.csv`). The extension follows `--format`: `.json`, `.csv` or `.txt`. Relative paths start from the current folder, missing folders are created, and the full path is printed to stderr. |
| `--no-resolve` | Don't look up the names of linked objects (saves one request per linked object; at most 200 are looked up). |

Each value becomes a flat value by its property's format:

| Format | Becomes |
| :--- | :--- |
| `select` | The option name |
| `multi_select` | A list of option names |
| `date` | An ISO 8601 string in UTC (`"2026-12-01T00:00:00Z"`), or `"2026-12-01"` for a date-only value |
| `number` | A number (numeric text such as `"42"` is accepted) |
| `checkbox` | `true` or `false` |
| `objects`, `files` | A list of `{ "id", "name" }` |
| `text`, `url`, `email`, `phone` | A string |

Missing values are `null`. Anytype stores values without checking them, so a value that doesn't fit its format (`"abc"` in a number, `"tomorrow"` in a date) also becomes `null`, and is counted in `meta.skipped` and listed in `meta.skipped_values` (the first 100).

```json
{
  "schema": "anychart.rows/1",
  "source": { "kind": "type", "space": "lr5sfu", "type": "task", "name": "Task" },
  "fetched_at": "2026-12-16T20:49:21Z",
  "columns": [
    { "key": "status", "name": "Status", "format": "select" },
    { "key": "assignee", "name": "Assignee", "format": "objects" }
  ],
  "rows": [
    { "id": "bafyrei...", "name": "Write docs", "type": "task", "status": "Done", "assignee": [{ "id": "bafyrei...", "name": "Sam" }] }
  ],
  "meta": {
    "count": 1,
    "limit": null,
    "truncated": false,
    "skipped": 0,
    "skipped_values": [],
    "unnamed_references": 0,
    "fallback": null,
    "warnings": []
  }
}
```

| Field | Meaning |
| :--- | :--- |
| `source.kind` | `type`, `query` or `collection`. For a list, `source.id` and `source.view` replace `source.type`. |
| `meta.unnamed_references` | Linked objects whose name could not be found (`null` with `--no-resolve`). |
| `meta.fallback` | `"get-object"` when the list came back without values and each object was read on its own (seen in the clair-anybot probe, H3). |
| `meta.warnings` | Anytype's warnings (such as which of a query's views was applied) and anychart's own. They are also printed to stderr. |

For a spreadsheet: `anychart extract --type task --format csv --out ~/exports/`, which saves `~/exports/task.csv`. Without `--out`, the output goes to the terminal, so `> tasks.csv` also works.

## Stats

### `anychart stats`

Groups objects by one property and counts them, or sums, averages, or takes the minimum or maximum of a number property in each group: the `anychart.stats/1` standard that the later `chart` command draws. The grouping and arithmetic make no API calls, so they are fully covered by unit tests.

```bash
anychart stats (--type KEY | --list ID [--view ID] | --rows FILE) --group-by PROP
               [--agg count|sum|avg|min|max] [--value PROP] [--bucket day|week|month|year]
               [--top N] [--sort desc|asc|label] [--fallback LABEL] [--limit N] [--space ID] [--out PATH]
```

| Option | Meaning |
| :--- | :--- |
| `--type`, `--list`, `--view` | Read from Anytype, as for `extract`. Only the `--group-by` and `--value` properties are requested. |
| `--rows FILE` | Read saved `anychart.rows/1` output instead (`-` reads stdin), with no API calls: `anychart extract --type task > task.json`, then `anychart stats --rows task.json ...`. |
| `--group-by PROP` | The property to group by, by key or name. `type` and `name` also work. |
| `--agg` | `count` (default) counts objects. `sum`, `avg`, `min` and `max` need `--value`. |
| `--value PROP` | The number property to aggregate. Objects where it is empty are left out of the aggregate and counted in `meta.skipped`. |
| `--bucket` | Group a date property by `day` (the default for dates), ISO `week` (`2026-W51`), `month` (`2026-12`) or `year`. Dates are bucketed by their UTC day. Refused for other formats. |
| `--top N` | Keep only the N largest groups. `meta.dropped_groups` and `meta.dropped_objects` say what was left out. |
| `--sort` | `desc` (largest first) or `asc` by value, or `label` (dates in date order, numbers in number order). Default: `label` for dates, otherwise `desc`. Ties are ordered by label. |
| `--fallback LABEL` | The group for empty values (default `Uncategorized`). It sorts last among equal values and in label order. |
| `--limit N` | Read at most N objects. The stats then cover only part of the source, and a warning says so. |
| `--out PATH` | As for `extract`; the file is named like `task-by-status.json`. |

How values are grouped:

* `select` and text values group by their text; `checkbox` as `Yes` and `No`; numbers by their value.
* `multi_select` and `objects` (linked objects, by name) add the object to **each** of its groups, so group counts can add up to more than `meta.total_objects`. With `sum`, the object's whole value goes to each group. A warning says when this applies.
* Empty values, empty lists, and values the normaliser rejected go into the fallback group.

```json
{
  "schema": "anychart.stats/1",
  "labels": ["Open", "Done", "Uncategorized"],
  "values": [2, 1, 1],
  "groups": [
    { "label": "Open", "value": 2, "objects": 2 },
    { "label": "Done", "value": 1, "objects": 1 },
    { "label": "Uncategorized", "value": 1, "objects": 1 }
  ],
  "meta": {
    "agg": "count",
    "group_by": { "key": "status", "name": "Status", "format": "select" },
    "value": null,
    "bucket": null,
    "sort": "desc",
    "top": null,
    "fallback": "Uncategorized",
    "total_objects": 4,
    "skipped": 0,
    "skipped_ids": [],
    "dropped_groups": 0,
    "dropped_objects": 0,
    "source": { "kind": "type", "space": "lr5sfu", "type": "task", "name": "Task" },
    "fetched_at": "2026-12-16T20:49:21Z",
    "warnings": []
  }
}
```

| Field | Meaning |
| :--- | :--- |
| `labels`, `values` | Parallel lists, in order, ready for a chart. Counts are whole numbers; other aggregates are rounded to 6 decimal places. |
| `groups` | The same with each group's object count; this is what `--format table` and `--format csv` show. |
| `meta.skipped_ids` | The first 100 objects left out because `--value` was empty. |
| `meta.source`, `meta.fetched_at` | Copied from the rows, so a chart can say where its numbers came from. |
