# anychart

**Automated, cross-platform data visualization charts for Anytype.**

`anychart` queries your local Anytype vault, models object properties on a case-by-case basis, renders high-DPI **Chart.js** graphs (bar, pie, doughnut, line), and updates native **Image blocks** in-place on your Anytype pages—syncing seamlessly across both **Anytype Desktop** and **Anytype Mobile**.

---

## Why `anychart` Exists (The Pitch)

Anytype is built around a **local-first, end-to-end encrypted (E2EE)** architecture. While this guarantees privacy and data ownership, it also means Anytype does not support third-party cloud plugins or browser-style extensions, and native database analytics remain limited:

1. **No Native Collection Analytics Charts:** Anytype's built-in *Graph View* visualizes node-link relationships between objects rather than quantitative bar or pie charts. Grid views only offer basic column footer totals, and Kanban boards only group by a single Select property.
2. **Broken & Desktop-Only `/chart` Embeds:** Anytype's experimental `/chart` embed block is **not supported on Anytype Mobile** (displaying an *"unsupported block"* placeholder) and frequently renders as a blank white canvas on Desktop builds.
3. **Mermaid Limitations:** While `/mermaid` blocks render across Desktop and Mobile, Mermaid lacks universal native bar chart support—forcing awkward Gantt-chart workarounds for basic category counts.
4. **Page Clutter from Manual Exports:** Exporting CSVs to external spreadsheets or generating new Anytype pages on every script run breaks live dashboard workflows.

### How `anychart` Solves This

Instead of relying on fragile embed blocks or external cloud dashboards, `anychart` treats **native Anytype Image blocks** as dynamic chart canvases:

* **True Chart.js Fidelity:** Renders crisp bar, pie, line, and doughnut charts (Chart.js 4, via QuickChart for now; an offline renderer is planned).
* **100% Desktop & Mobile Parity:** Standard Image blocks live inside your encrypted Anytype vault and render natively on macOS, Windows, Linux, iOS, and Android.
* **In-Place Updates:** Updates an existing Image block on a dashboard page in place (a named block, or the page's first image block), then reads the page back to confirm the new chart is there. No duplicate blocks or broken links.
* **For people and for Claude:** One `anychart` command with JSON output, which you can run by hand or from cron, and which the [clair-anybot](https://github.com/pennslip-labs/clair-anybot) Claude plugin uses as its standard way to extract Anytype data, compute stats and put charts on pages.

---

## How It Works

```mermaid
flowchart LR
    subgraph Anytype["Local Anytype API (/v2)"]
        DB[(Spaces, Types,<br/>Queries & Collections)]
        Page[Dashboard page<br/>Image block]
    end

    subgraph Anychart["anychart"]
        Extract["extract<br/>(Phase 1)"]
        Stats["stats<br/>(Phase 2)"]
        Render["render<br/>(QuickChart)"]
        Push["push<br/>(upload, patch, verify)"]
    end

    People["People: anychart command,<br/>recipes, cron"] --> Anychart
    Claude["Claude: clair-anybot plugin"] --> Anychart
    DB --> Extract --> Stats --> Render --> Push --> Page
```

Every command prints one JSON document (`{"schema": "anychart.<name>/1", ...}`) and exits with a documented code, so scripts and the clair-anybot plugin can rely on its output. See [`docs/CLI.md`](docs/CLI.md).

---

## Project Status

anychart is working towards its MVP in phases; see **[`docs/ROADMAP.md`](docs/ROADMAP.md)**.

| Phase | What | Status |
| :--- | :--- | :--- |
| **0. Foundation** | Package, `/v2` client, write-space guard, output and error contracts, `doctor` and `demo` commands, CI | **Done** (awaiting a check against a live Anytype) |
| **1. Extraction** | `spaces`, `types`, `props`, `extract`: the data standard | **Done** (run against a live Anytype) |
| **2. Stats** | `stats`: count, sum, average and time buckets | **Done** (run against a live Anytype) |
| **3. Render & push** | `chart`, `push --page --block` | Planned |
| **4. Recipes** | Recipe files and an in-space Chart Recipe type | Planned |
| **5. clair-anybot** | The `anytype-chart` skill (the MVP line) | Planned |

---

## Repository Structure

```text
anychart/
├── pyproject.toml           # Package metadata; no required dependencies
├── src/anychart/
│   ├── cli.py               # The `anychart` command
│   ├── config.py            # Settings from environment variables
│   ├── client.py            # Anytype /v2 client and write-space guard
│   ├── http.py              # Standard-library HTTP transport
│   ├── extract.py           # Objects as flat rows (anychart.rows/1)
│   ├── normalise.py         # Property values to plain JSON values
│   ├── stats.py             # Grouping and aggregates (anychart.stats/1), no API calls
│   ├── render.py            # Chart.js configs and the QuickChart renderer
│   ├── push.py              # Upload, update the image block, verify
│   ├── output.py            # JSON envelopes and table output
│   └── errors.py            # Error types and exit codes
├── tests/                   # pytest suite with a fake Anytype API
├── docs/
│   ├── ROADMAP.md           # Phases to the MVP
│   ├── CLI.md               # Commands, output envelopes, exit codes
│   ├── bot_api_setup_guide.md
│   ├── system_architecture_layers.md
│   └── workflows_examples.md
└── CHANGELOG.md
```

---

## Quickstart

### Prerequisites

* Python 3.10+ (nothing else to install)
* Either the **Anytype desktop app** (API at `http://127.0.0.1:31009`) or **anytype-cli** (`anytype serve`, API at `http://127.0.0.1:31012`), signed in
* An API key for that same app. A key made for the anytype-cli bot gets HTTP 401 from the desktop app, and the other way round.

### Install

```bash
git clone https://github.com/pennslip-labs/anychart.git
cd anychart
pip install -e .            # add ".[dev]" for the test tools
```

### Configure

anychart reads the same environment variables as the clair-anybot plugin:

```bash
export ANYTYPE_API_KEY="your_api_key"
export ANYTYPE_API_BASE_URL="http://127.0.0.1:31012"   # anytype-cli; default is 31009 (desktop app)
export ANYTYPE_WRITE_SPACE_ID="lr5sfu"                 # the only space anychart may write to
```

See [`docs/bot_api_setup_guide.md`](docs/bot_api_setup_guide.md) to set up a dedicated bot account and key.

### Check the connection

```bash
anychart doctor                 # JSON; add --format table for a readable view
```

`doctor` checks the key, reaches the API, lists the spaces the key can see, and shows which space writes go to.

### Render and push the demo chart

```bash
anychart demo --out charts/                                   # render only
anychart demo --push --page <page_id> [--block <block_id>]    # and put it on a page
```

> **Privacy note:** rendering uses [QuickChart](https://quickchart.io), which receives the chart's labels and values. Nothing else about your space leaves your machine. An offline renderer is planned after the MVP.

### Run the tests

```bash
pip install -e ".[dev]"
pytest
```

---

## Documentation

* **[Roadmap (`docs/ROADMAP.md`)](docs/ROADMAP.md):** The phases to the MVP, recipes, and open decisions.
* **[Command line (`docs/CLI.md`)](docs/CLI.md):** Every command, its JSON output and the exit codes.
* **[Setup & bot authentication (`docs/bot_api_setup_guide.md`)](docs/bot_api_setup_guide.md):** Running `anytype serve`, creating a dedicated bot account and key, and configuring anychart.
* **[Architecture (`docs/system_architecture_layers.md`)](docs/system_architecture_layers.md):** The modules, the API routes they use, and the JSON contracts.
* **[Workflows & examples (`docs/workflows_examples.md`)](docs/workflows_examples.md):** The commands in use today, how Claude will use anychart, and scheduled recipes.
* **[Changelog (`CHANGELOG.md`)](CHANGELOG.md)**
