# Headless Daemon, Bot Setup & API Authentication

`anychart` communicates with Anytype exclusively over the **local HTTP JSON API** (`/v2`). Nothing leaves your machine except the chart itself (labels and values), which is sent to QuickChart to be rendered. An offline renderer is planned after the MVP.

---

## 1. Local API Endpoints

Anytype exposes two separate local HTTP port ranges so the GUI app and headless CLI daemon can run side-by-side without port collisions:

| Runtime | Default URL | Port Range | Best Used For |
| :--- | :--- | :--- | :--- |
| **Anytype Desktop App** | `http://127.0.0.1:31009` | `31007–31009` | Interactive desktop testing while the GUI app is open. |
| **Anytype CLI (`anytype serve`)** | `http://127.0.0.1:31012` | `31010–31012` | Background automation, cron jobs, and dedicated bot accounts. |

> **A key works only on the app it was made for.** A key created for the anytype-cli bot gets **HTTP 401** from the desktop app on 31009, and a desktop key is rejected on 31012. If `anychart doctor` reports a 401, check `ANYTYPE_API_BASE_URL` before suspecting the key.

---

## 2. Setting Up a Dedicated Headless Bot Account

Running a dedicated bot identity via `anytype-cli` isolates automation credentials from your primary account while allowing the bot to act as an **Editor** in shared spaces.

```mermaid
sequenceDiagram
    autonumber
    participant T1 as Terminal 1 (Daemon)
    participant T2 as Terminal 2 (Bot CLI)
    participant DT as Anytype Desktop (Main Account)

    T1->>T1: anytype --data-dir ~/.anytype-bot serve
    T2->>T2: anytype auth create anychart-bot
    Note right of T2: Save 12-word recovery phrase!
    T2->>T2: anytype auth apikey create chart-v1 --all-spaces --read-write
    DT->>DT: Space Settings -> Members -> Create Invite Link (Editor)
    DT-->>T2: Copy anytype://invite/... link
    T2->>DT: anytype space join "<invite_link>"
    Note over T2,DT: Both peers online for P2P E2EE handshake
    DT->>DT: Approve join request (if required)
    T2->>T2: anytype space list (Verify Space ID)
```

### Step-by-Step Setup

1. **Start the isolated headless server (Terminal 1):**
   ```bash
   anytype --data-dir ~/.anytype-bot serve
   ```
   *(Using `--data-dir` keeps the bot's encrypted keys separate from any other CLI profile on your machine.)*

2. **Create the bot identity and save its recovery phrase (Terminal 2):**
   ```bash
   anytype --data-dir ~/.anytype-bot auth create anychart-bot
   ```
   > **Important:** Immediately copy and store the **12-word recovery phrase** printed in the output. Because Anytype is end-to-end encrypted, there is no way to recover a bot identity if the local data directory is wiped without those 12 words.

3. **Generate an unscoped `/v1` API key:**
   ```bash
   anytype --data-dir ~/.anytype-bot auth apikey create chart-v1 --all-spaces --read-write
   ```
   Save the generated `anytype_...` token in your `.env` file or environment variables.

4. **Invite the bot to your target Space:**
   * Open **Anytype Desktop** (logged into your main account) and navigate to the target Space.
   * Open **Space Settings $\rightarrow$ Members $\rightarrow$ Invite Member $\rightarrow$ Create Invite Link**.
   * Set the role to **Editor** (required so the bot can upload PNG files and update blocks) and copy the `anytype://invite/...` link.
   * With Anytype Desktop still open so both peers can complete the P2P handshake, run in Terminal 2:
     ```bash
     anytype --data-dir ~/.anytype-bot space join "<paste_invite_link_here>"
     ```
   * Verify access with:
     ```bash
     anytype --data-dir ~/.anytype-bot space list
     ```

---

## 3. Configuring anychart

anychart reads its settings from environment variables. They are the same names the [clair-anybot](https://github.com/pennslip-labs/clair-anybot) plugin exports, so inside a Claude Code session with that plugin, anychart needs no extra setup.

| Variable | Meaning | Default |
| :--- | :--- | :--- |
| `ANYTYPE_API_KEY` | The API key. Never printed or logged. | required |
| `ANYTYPE_API_BASE_URL` | The API address. `ANYTYPE_API_URL` is accepted as an older alias. | `http://127.0.0.1:31009` |
| `ANYTYPE_API_VERSION` | Sent as the `Anytype-Version` header. | `2025-11-08` |
| `ANYTYPE_WRITE_SPACE_ID` | The **only** space anychart may write to. | unset |
| `ANYCHART_RECORD_DIR` | Save every API response here (without the key), for test fixtures. | unset |

For the bot setup above:

```bash
export ANYTYPE_API_KEY="anytype_..."                 # from step 3; better kept in a secrets manager than in a shell file
export ANYTYPE_API_BASE_URL="http://127.0.0.1:31012"
export ANYTYPE_WRITE_SPACE_ID="<space id from: anytype space list>"
anychart doctor --format table
```

Every request carries two headers, nothing more:

```http
Authorization: Bearer <ANYTYPE_API_KEY>
Anytype-Version: 2025-11-08
```

### The write space

Every request that changes something (uploads, page updates) is checked before it is sent:

* If `ANYTYPE_WRITE_SPACE_ID` is set, writes may go **only** to that space. Anything else stops with exit code 4.
* If it is not set, writes are allowed only when the key can see exactly one space, and go to that space.
* Reads are allowed in every space the key can see.

The bot can read every space it has joined, so set the write space whenever it has joined more than one.

---

## 4. Extracting Space, Query, and Page IDs

Anytype object links follow the structure:
```text
anytype://object/<OBJECT_ID>?spaceId=<SPACE_ID>
```

* **`PAGE_ID` / `QUERY_ID`:** The `bafyrei...` string immediately following `anytype://object/` and before `?`.
* **`SPACE_ID`:** The `bafyrei...` string following `spaceId=`.

> **Tip:** Never pass the full `anytype://` or `https://object.any.coop/` URL to anychart (`--page`, `--block`, `--space`). Pass **only** the extracted ID string.

### Space ids have two spellings

The `/v2` API returns a space's **compact** id by default: the last six characters of the first half of its full id (for example `lr5sfu` for `bafyrei...lr5sfu.17lnep2udt5yl`). It accepts either spelling on every route, and so does anychart: `ANYTYPE_WRITE_SPACE_ID` can be either, and the write-space check treats the two spellings as the same space.
