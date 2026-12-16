# Command Line Reference

```text
anychart [--format json|table] [--base-url URL] <command> [options]
anychart --version
```

Settings come from environment variables (see the [setup guide](bot_api_setup_guide.md#3-configuring-anychart)). This page lists the commands available now (Phase 0). The commands planned for later phases are listed in [`ROADMAP.md`](ROADMAP.md).

## Conventions

* **stdout** gets exactly one JSON document per run, starting with a `schema` field such as `"anychart.doctor/1"`. The number after the slash only changes when the shape changes incompatibly.
* **stderr** gets progress messages, warnings and readable errors. It is not meant to be parsed.
* **`--format table`** prints a plain-text view of the same result instead of JSON.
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
