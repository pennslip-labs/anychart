# Workflows & Usage Examples

This document shows what works today (Phase 0) and how the planned workflows will look. Command details are in [`CLI.md`](CLI.md); the phases are in [`ROADMAP.md`](ROADMAP.md).

---

## 1. Today: check the connection and push the demo chart

### Configure once

```bash
export ANYTYPE_API_KEY="your_api_key"
export ANYTYPE_API_BASE_URL="http://127.0.0.1:31012"   # anytype-cli; the desktop app is 31009
export ANYTYPE_WRITE_SPACE_ID="lr5sfu"
```

### Check everything is reachable

```console
$ anychart doctor --format table
ok: yes
anychart_version: 0.1.0.dev0
base_url: http://127.0.0.1:31012
api_version: 2025-11-08
checks:
  check        status  detail
  api key      ok      ANYTYPE_API_KEY is set
  connection   ok      reached http://127.0.0.1:31012 (API 2025-11-08)
  spaces       ok      the key can see 2 space(s)
  write space  ok      writes go to 'claude testing grounds' only
...
```

Without `--format table`, the same result is printed as `anychart.doctor/1` JSON.

### Render the demo chart, then put it on a page

```bash
# Render only: writes ./charts/anychart-demo.png
anychart demo --out charts/

# Render and update the page's first image block (or add one if there is none)
anychart demo --push --page <page_id>

# Update one particular image block
anychart demo --push --page <page_id> --block <block_id>
```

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

`verified: true` means anychart read the page back and found the new image on it. If something goes wrong, the output is `anychart.error/1` and the exit code says what kind of failure it was (see [`CLI.md`](CLI.md#exit-codes)).

### Use it from Python

The same building blocks can be used in code:

```python
from pathlib import Path

from anychart.client import Client
from anychart.config import Settings
from anychart.push import push_image
from anychart.render import QuickChartRenderer

client = Client(Settings.from_env())
png = QuickChartRenderer().render({
    "type": "pie",
    "data": {"labels": ["Done", "To Do"], "datasets": [{"data": [18, 15]}]},
})
Path("status.png").write_bytes(png)
result = push_image(client, client.write_space(), "<page_id>", Path("status.png"))
print(result.to_dict())
```

---

## 2. Planned: charting with Claude (clair-anybot, Phase 5)

With the clair-anybot plugin installed, the conversation replaces the interactive shell from the original plan. Claude runs the `anychart` commands and shows you the results before writing anything:

```text
You:    Chart my tasks by status on my Dashboard page.

Claude: (runs `anychart props --type task`)
        Your tasks have Status (select: Done, In Progress, To Do), Priority,
        Estimate (number) and Due date. I'll count them by Status.

        (runs `anychart stats --type task --group-by status --agg count`)
        | Status      | Count |
        | Done        | 18    |
        | To Do       | 15    |
        | In Progress | 9     |

        (runs `anychart run sprint-tasks.json --dry-run`)
        Here's the preview [chart image]. Shall I put it on Dashboard,
        replacing the image block under "Sprint"?

You:    Yes, and keep it updated.

Claude: (runs `anychart run sprint-tasks.json`)
        Done: the chart is on Dashboard, confirmed by reading the page back.
        I saved the recipe as a Chart Recipe in your space, so
        `anychart run --space <id>` (or asking me) refreshes it.
```

---

## 3. Planned: recipes and scheduled refreshes (Phase 4)

A recipe saves one chart's full definition, so it can be refreshed without choosing the data again. Recipes are described in full in [`ROADMAP.md`](ROADMAP.md#recipes).

### Example recipe (`recipes/sprint_tasks.json`, `anychart.recipe/1` draft)

```json
{
  "schema": "anychart.recipe/1",
  "name": "Sprint tasks by status",
  "space_id": "lr5sfu",
  "source": { "list": "YOUR_QUERY_OR_COLLECTION_ID", "view": null },
  "model":  { "group_by": "status", "agg": "count", "sort": "desc", "fallback": "Uncategorized" },
  "chart":  { "type": "bar", "title": "Sprint Task Breakdown" },
  "target": { "page_id": "YOUR_DASHBOARD_PAGE_ID", "block_id": "YOUR_IMAGE_BLOCK_ID" }
}
```

```bash
anychart validate recipes/sprint_tasks.json
anychart run recipes/sprint_tasks.json --dry-run   # stats + PNG, nothing written
anychart run recipes/                              # refresh every chart in the folder
```

```mermaid
sequenceDiagram
    autonumber
    participant Cron as Cron / systemd timer
    participant CLI as anychart run
    participant API as Anytype /v2
    participant QC as QuickChart
    participant Page as Dashboard page

    Cron->>CLI: anychart run recipes/
    CLI->>API: list objects (Query, Collection or type)
    API-->>CLI: objects
    CLI->>CLI: stats (group, count/sum/avg)
    CLI->>QC: render Chart.js 4 config
    QC-->>CLI: PNG
    CLI->>API: upload + patch image block (If-Match)
    CLI->>API: read the page back
    API-->>Page: synced to desktop and mobile
```

### Scheduling with cron

With `anytype serve` running for the bot account:

```cron
# Refresh every dashboard chart every 30 minutes.
# Put the key in an env file only you can read (chmod 600), not in the crontab.
*/30 * * * * cd /path/to/anychart && . ./anychart.env && anychart run recipes/ >> /tmp/anychart.log 2>&1
```
