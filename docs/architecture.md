# Architecture

ChartHarbor is a single-user research tool. It collects top-free game rankings, finds changes worth investigating and attaches third-party performance estimates to store IDs. Its default operating budget is zero recurring infrastructure fees on an existing computer.

```mermaid
flowchart LR
    A[Free scout] --> B[Apple and PastCharts]
    C[Explicit execution] --> D[Metered adapters]
    B --> E[Validate typed observations]
    D --> E
    E --> F[(Local SQLite)]
    F --> G[Rank comparisons]
    G --> H[Offline HTML and JSON]
    G --> I[Read-only MCP]
    I --> J[User-selected AI client]
    K[Ad libraries and local imports] --> E
    L[Authorized local clips] --> M[Optional visual signatures]
    M --> F
    F --> N[Creative evidence by listing and country]
    N --> H
    N --> I
    O[Local package signals] --> F
    F --> P[Versioned manual test plan]
    Q[Optional local classifier] --> P
    P --> R[Human observations and video timecodes]
    R --> F
    F --> S[Window and economy calculations]
    S --> H
    S --> I
```

## Boundaries

| Module | Responsibility |
|---|---|
| `cli` | Validate a command, preview a metered operation and select the demo or live workspace |
| `pipeline` | Route one request to a named provider and obtain only its credentials |
| `providers/`, `http` | Handle HTTPS, pagination limits, provider field mapping and scoped errors |
| `models` | Define typed, immutable snapshots, entries and estimates |
| `db`, `migrations/` | Own all dataset writes, uniqueness, transactional replacement and schema versions |
| `analysis` | Compute exact day differences and cross-market qualification using SQLite and Python |
| `report`, `mcp_server` | Present local observations in a private file or bounded, read-only tool results |
| `ad_cli`, `creatives` | Validate ad requests and normalize provider-specific metadata |
| `ad_db`, `ad_report` | Keep observation history, cross-reference listings and build the review queue |
| `media` | Decode local clips in an optional dependency and compare aligned visual samples |
| `build_inventory`, `play_video` | Read bounded package signals and container metadata without executing or copying the contents |
| `play_db`, `play_planner` | Freeze evidence and select manual checks with deterministic rules or a local classifier |
| `play_cli`, `play_session`, `play_report` | Route explicit requests, validate session revisions, measure events and render the offline editor |

The assistant can select questions and explain the evidence. Python and SQLite compute positions, coverage and qualifying entries. The MCP server uses stdio, read-only database connections and a fixed tool set. It never schedules a collection. All marketplace text is untrusted input. A remote model may receive whatever the user chooses to query through the client.

## Storage

```mermaid
erDiagram
    LISTINGS {
        INTEGER id "PK NOT NULL"
        TEXT store "NOT NULL"
        TEXT app_id "NOT NULL"
    }
    SNAPSHOTS {
        INTEGER id "PK NOT NULL"
        TEXT provider "NOT NULL"
        TEXT store "NOT NULL"
        TEXT country "NOT NULL"
        TEXT category "NOT NULL"
        INTEGER depth "NOT NULL"
        TEXT day "NOT NULL"
        TEXT captured_at "NOT NULL"
    }
    POSITIONS {
        INTEGER snapshot_id "PK FK NOT NULL"
        INTEGER listing_id "FK NOT NULL"
        INTEGER rank "PK NOT NULL"
        TEXT name "NOT NULL"
        TEXT publisher "NOT NULL"
    }
    ESTIMATES {
        INTEGER id "PK NOT NULL"
        INTEGER listing_id "FK NOT NULL"
        TEXT provider "NOT NULL"
        TEXT country "NOT NULL"
        TEXT start_day "NOT NULL"
        TEXT end_day "NOT NULL"
        TEXT metric "NOT NULL"
        REAL value "NOT NULL"
        TEXT unit "NOT NULL"
        TEXT captured_at "NOT NULL"
    }
    LISTINGS ||--o{ ESTIMATES : has
    LISTINGS ||--o{ POSITIONS : has
    SNAPSHOTS ||--o{ POSITIONS : has
```

A listing is unique by store and native ID. Localized names and publisher labels are observed on positions. An ID-only response cannot erase another provider's descriptions. Cross-store identity is intentionally left unresolved. Matching on title alone would join unrelated apps.

The application currently tracks top-free charts only. The snapshot key includes the provider, store, country, category, depth and UTC day. Adding paid or grossing collections requires a schema migration to include the collection in this key, the comparison queries and provider contracts.

- **Chart integrity.** Ranks must be contiguous from 1 through the requested depth, with a distinct ID at each position. Recollection replaces a complete same-day snapshot in a transaction. If a batch fails, the transaction rolls back and the CLI returns an error.
- **Estimate integrity.** Each observation keeps its provider, period, region, unit and metric. Repeating the same observation updates its value. Unknown currencies remain unknown. No interpolation or cross-provider sum is applied.
- **Missing history.** A brief compares exact endpoints. A shortlist also requires a position for each day in the interval and in every qualifying market. A chart entry can be a returning game. Position changes alone do not measure marketing impact.
- **Recovery.** Use SQLite's online backup API or close every connection before copying the database. The first writable command upgrades earlier schemas to version 3 in one immediate transaction. The read-only MCP server cannot migrate. Reverse migrations on disposable test databases in descending order. Reversing version 3 removes playtest data, version 2 removes creative data. Restore a backup to recover data.

### Creative observations

```mermaid
erDiagram
    AD_RUNS ||--o{ AD_OBSERVATIONS : collected
    CREATIVES ||--|{ AD_OBSERVATIONS : history
    AD_OBSERVATIONS ||--o{ AD_LISTINGS : identifies
    LISTINGS ||--o{ AD_LISTINGS : matches
    AD_OBSERVATIONS ||--o{ AD_ASSETS : references
    CREATIVES ||--o| CREATIVE_REVIEWS : explains
    CREATIVES ||--o{ CREATIVE_CLIPS : links
    CLIP_ANALYSES ||--o{ CREATIVE_CLIPS : describes
```

Each creative has a stable local reference keyed by provider, country and provider ID. Repeated searches append observations. An unfiltered view selects the latest observation per key. A game filter selects the latest observation matching that exact store and ID, even when the vendor has reused a media identifier across platforms. Metrics in history retain their original query scope. Reviews and manually associated clips belong to the creative.

Asset references use a composite key of observation, media kind and host/path digest. A reference can occur in many ads. Link digests omit query parameters and cannot establish content identity. Authorized local files are keyed separately by SHA-256. See the [creative workflow](creatives.md) for collection limits and interpretation.

### Gameplay observations

```mermaid
erDiagram
    LISTINGS ||--o{ PLAY_SOURCES : inventories
    LISTINGS ||--o{ PLAY_PLANS : identifies
    AD_LISTINGS o|--o{ PLAY_PLANS : anchors
    PLAY_PLANS ||--o{ PLAY_SESSIONS : tests
    PLAY_SESSIONS ||--o{ PLAY_EVENTS : confirms
```

Each AppBrain lookup reuses the same response for estimates and library inventory. One transaction writes both after validation. A plan stores a bounded JSON snapshot of the exact evidence and task wording. Its digest changes when the input or selected tasks change. This lets a later edit to an ad review coexist with the original hypothesis. A composite foreign key requires an exact observation and listing pair for linked ads. The planner checks the market and separates ad timing from session timing.

The [manual protocol](gameplay.md) orders events by session revision and sequence. Event codes can recur at the same instant. Revisions use an optimistic base revision check inside an immediate transaction. A content digest deduplicates retries. Recording hashes prevent the same file counting twice under one plan or crossing listings. A single recording may test multiple plans for the same listing. Count those as several hypotheses on one session when interpreting results.

## Operating assumptions

At two stores, two markets, two categories and 100 places per chart, a complete source provides up to 800 positions daily. A local file with WAL mode, indexed lookups and a single writer is sufficient at this scale. The unique snapshot key supports comparison by date. Listing-first indexes support game profiles and estimate history. Keep the database on a local disk or one container volume.

Each provider finishes its network work before opening the write transaction. Reads have timeouts and size limits. Metered operations do not retry automatically. A provider may bill an earlier request in a failed batch. The CLI shows per-source coverage, reports incomplete series and preserves prior successful results. The only persisted records are normalized observations and generated reports. No external analytics or model service is configured by default.

Move to a server database and a durable job queue if several writers need to operate concurrently or collectors run on multiple hosts. Until then, a process per invocation keeps failure recovery simple.

## Adding an adapter

1. Implement collection in `chartharbor/providers/`. Return `Snapshot` objects, a list of `Metric` values or an `AdBatch`. Keep transport and parsing out of the analysis layer.
2. Register the source and credential names in `pipeline.SOURCES` or `ad_cli.SOURCES`. Add dispatch, scope checks and a preview. Keep the free scout isolated from credentialed adapters.
3. Test missing values, zeros, duplicate IDs, wrong markets, malformed responses, quota behavior and periods with synthetic fixtures.
4. Update the provider guide and add only the intended source and test paths to the Git and Docker allowlists.
