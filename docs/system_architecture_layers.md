# System Architecture

`anychart` is a pipeline of four stages: **extract → stats → render → push**. A single command line drives it, and two kinds of callers use it the same way:

* **People:** by hand, from saved recipes, or on a schedule (cron or systemd timers).
* **Claude:** through the [clair-anybot](https://github.com/pennslip-labs/clair-anybot) plugin, which runs `anychart` and reads its JSON output.

Every stage is a plain module with no knowledge of the command line, so the same code serves both callers. For the phases that build each stage, see [`ROADMAP.md`](ROADMAP.md).

---

## Components

```mermaid
flowchart TD
    subgraph Callers
        People["People<br/>anychart ... / cron"]
        Plugin["clair-anybot plugin<br/>anytype-chart skill"]
    end

    subgraph CLI["cli.py + output.py"]
        Cmd["Commands<br/>doctor, demo (Phase 0)<br/>extract, stats, chart, push, run (later)"]
        Out["JSON envelopes on stdout<br/>messages on stderr<br/>exit codes"]
    end

    subgraph Core["Core modules"]
        Extract["extract.py (Phase 1)<br/>list objects, normalise values"]
        Stats["stats.py (Phase 2)<br/>count, sum, avg, buckets"]
        Render["render.py<br/>Chart.js config + Renderer"]
        Push["push.py<br/>upload, patch block, verify"]
    end

    subgraph Base["Foundation (Phase 0)"]
        Config["config.py<br/>settings from env"]
        Client["client.py<br/>/v2 client + write-space guard"]
        Http["http.py<br/>urllib transport"]
        Errors["errors.py<br/>error types, exit codes"]
    end

    People --> Cmd
    Plugin --> Cmd
    Cmd --> Extract --> Stats --> Render --> Push
    Cmd --> Out
    Extract --> Client
    Push --> Client
    Client --> Http
    Client --> Config
    Render --> Http
    Http -->|"/v2 JSON API"| Anytype[("Anytype desktop :31009<br/>or anytype-cli :31012")]
    Render -->|"chart data"| QC["QuickChart"]
```

| Module | Status | Responsibility |
| :--- | :--- | :--- |
| `config.py` | Built | Reads settings from environment variables (see [setup guide §3](bot_api_setup_guide.md#3-configuring-anychart)). Keeps the key out of `repr`. Compares the two spellings of a space id. |
| `http.py` | Built | The only place a network connection is made. A *transport* is a function from request to response, so tests swap in a fake one. Builds multipart uploads. |
| `client.py` | Built | The `/v2` client: auth headers, pagination, error parsing, upload, `If-Match` patches, response recording, and the **write-space guard**. |
| `errors.py` | Built | Error types and the exit codes they map to. |
| `output.py` | Built | Output conventions: JSON envelopes, table view, error envelope. |
| `render.py` | Built | The sample Chart.js config and the `Renderer` interface. `QuickChartRenderer` is the only renderer so far, and it asks QuickChart for Chart.js 4. |
| `push.py` | Built | Puts a PNG on a page: check the write space, read the page, check the target block, upload, patch, read back. |
| `cli.py` | Built | The `anychart` command (`--version`, `doctor`, `demo` so far). |
| `extract.py` | Phase 1 | Lists objects by type, Query or Collection, and normalises property values to plain JSON. |
| `stats.py` | Phase 2 | Pure functions from rows to `{labels, values, meta}`. |

---

## Anytype API routes

anychart uses only `/v2`, the API the app documents: it serves its OpenAPI spec at `/docs/openapi.json`, and that spec lists only `/v2`. A copy captured from anytype-cli v0.5.4 is in the clair-anybot repo at `test-runs/2026-11-25-bot/openapi-2025-11-08.json`.

| Route | Used by | Phase |
| :--- | :--- | :--- |
| `GET /v2/auth/whoami` | `doctor`: what the key can reach | 0 |
| `GET /v2/spaces` | `doctor`, write-space guard | 0 |
| `GET /v2/spaces/{space}/objects/{id}` | `push`: read the page's blocks and etag | 0 |
| `POST /v2/spaces/{space}/files` | `push`: upload the PNG (multipart `file` field, returns `id`) | 0 |
| `PATCH /v2/spaces/{space}/objects/{id}` | `push`: `update_block` or `insert_blocks`, with `If-Match` | 0 |
| `GET /v2/spaces/{space}/types`, `/properties` | `types`, `props` | 1 |
| `GET /v2/spaces/{space}/objects` | `extract --type` | 1 |
| `GET /v2/spaces/{space}/queries/{id}/objects` | `extract --list` (Query) | 1 |
| `GET /v2/spaces/{space}/collections/{id}/objects` | `extract --list` (Collection) | 1 |

### API behaviour the client accounts for

These come from the clair-anybot probe round of 2026-11-25 (`notes/2026-11-25-probe-round.md` in that repo):

* **List parameters must be comma-joined.** `fields=a,b` works; the `fields[]=a` form is silently ignored and rows come back without properties. `client.encode_params` always joins lists with commas.
* **Space ids come in two spellings,** compact (`lr5sfu`) and full (`<cid>.<replicationKey>`), and both are accepted. The write-space guard compares them with `config.same_space`.
* **Writes can succeed with warnings.** Patch responses carry `warnings` and `diff_stats`. `push` passes the warnings on, and it reads the page back rather than trusting a 200.
* **Values are not type-checked on write.** For example, `"abc"` is accepted into a number property. This doesn't affect image pushes. It matters for Phase 4b, where anychart writes back to Chart Recipe objects, so values must be checked before sending.
* **A bot key gets 401 from the desktop app** (and the reverse). Error hints point at `ANYTYPE_API_BASE_URL`.

---

## The push flow

```mermaid
sequenceDiagram
    autonumber
    participant CLI as anychart
    participant G as Write-space guard
    participant API as Anytype /v2
    participant QC as QuickChart

    CLI->>QC: POST chart config (Chart.js 4)
    QC-->>CLI: PNG
    CLI->>G: may we write to this space?
    G-->>CLI: yes (or stop: exit 4)
    CLI->>API: GET page (blocks + etag)
    CLI->>CLI: check the target block exists and is an image
    CLI->>API: POST files (multipart PNG)
    API-->>CLI: file id
    CLI->>API: PATCH page, If-Match: etag<br/>update_block / insert_blocks
    API-->>CLI: etag, warnings, diff_stats
    CLI->>API: GET page again
    CLI->>CLI: is the new file id on an image block? (or exit 5)
```

The block is checked **before** the upload, so a mistyped `--block` leaves no stray file in the space. `If-Match` makes Anytype refuse the patch with 409 if the page changed between the read and the write.

---

## Contracts

These are what callers, including the clair-anybot plugin, depend on. Changing one means a new version number in its schema name.

### Output envelope

Every command prints one JSON document on stdout:

```json
{ "schema": "anychart.<name>/1", "...": "..." }
```

| Schema | Command | Phase |
| :--- | :--- | :--- |
| `anychart.doctor/1` | `doctor` | 0 |
| `anychart.demo/1` | `demo` | 0 |
| `anychart.error/1` | any command that fails | 0 |
| `anychart.rows/1` | `extract` | 1 |
| `anychart.stats/1` | `stats` | 2 |
| `anychart.recipe/1` | recipe files | 4 |

The fields of each are documented in [`CLI.md`](CLI.md). The planned ones are drafted in [`ROADMAP.md`](ROADMAP.md).

### Exit codes

| Code | Meaning |
| :--- | :--- |
| 0 | Success |
| 1 | Unexpected error |
| 2 | Usage or configuration error |
| 3 | The Anytype API could not be reached or returned an error |
| 4 | A write was refused by the write-space guard |
| 5 | Anytype accepted a change, but reading it back did not show it |
| 6 | The chart renderer failed |

---

## Testing

Tests never need a live Anytype. `tests/conftest.py` provides `FakeAnytype`, a transport that answers registered routes and records every request, so a test can assert both what anychart sent and what it did with the answer. For Phase 1, `ANYCHART_RECORD_DIR` captures real responses from a test space; they become fixtures replayed through the same fake.

---

## Later

* **Offline renderer:** a second `Renderer`, using Playwright and a bundled Chart.js, so chart data never leaves the machine.
* **Interactive shell:** the `cmd.Cmd` REPL from the original plan. In the meantime, Claude does the interactive part through clair-anybot.
