# Creative intelligence

Use this module to investigate how a game is presented, identify variations and decide what to test. The standard library runs the metadata collector, SQLite storage and offline report. The optional media extra only processes local files.

## Start with one listing

Run `python3 -m chartharbor demo` once. The following commands inspect fictional records.

```bash
python3 -m chartharbor --demo ads list --store android --app-id demo.6 --country CA
python3 -m chartharbor --demo ads review 2 --hook "A fork in the route at 0:01" --mechanic "Drag a crate" --hypothesis "Test a visible destination in the opening frame"
python3 -m chartharbor --demo ads report
```

Open the printed path. Search the review queue by title, advertiser, native ID or note. Select **Video + playable** to find records containing references to both assets. A record with a video format may have no asset link. Counts refer to records in the report, including different markets for the same ad. Filters change the queue and its result count. The top totals always describe the entire report sample.

## Collect without keys

Replace the example ID and advertiser below with a real iOS ID from your market shortlist and a known paying advertiser. These two commands send live requests.

```bash
python3 -m chartharbor ads collect apple --app-id 123456789 --country DE
python3 -m chartharbor ads collect snap --advertiser "Example Studio" --country DE --limit 10
python3 -m chartharbor ads runs
python3 -m chartharbor ads list --country DE --limit 100
python3 -m chartharbor ads report
```

- [Apple Ad Repository](https://developer.apple.com/support/downloads/Ad-Repository.pdf) uses an iOS ID and one EU country. The collector requests LAST_90_DAYS and reads default asset references. The date of the first impression can predate the window. Coverage is confined to App Store advertising.
- [Snap Ads Gallery](https://developers.snap.com/marketing-api/Ads-Gallery-Api/using-the-api) searches by payer in one EU country. A single payer can promote several apps. Snap's campaign dates, country impressions and references in composite stories are handled separately. There is no automatic name-based app match.

Both collectors stop at the requested limit (1–100) or ten pages. They pause between pages and retry HTTP 429 once per page for short waits. Longer throttling stops the collection. Inspect `ads runs` before trying again. A failure leaves earlier successful observations intact.

## Import files locally

[Google Ads Transparency](https://storage.googleapis.com/ads-transparency-center/api-data/README.txt) publishes regional data. Choose a permitted `creative_stats` JSON Lines file, optionally gzip compressed, and an exact advertiser ID. Each import covers one file and one EEA country or Turkey. The reader processes at most 2 GiB uncompressed with a 1 MiB line limit. It ignores regional aggregates and preserves impression bounds. Google may clip earlier start dates to March 1, 2023.

```bash
python3 -m chartharbor ads import-google /path/to/creative_stats.jsonl.gz --advertiser-id AR1234 --country DE
python3 -m chartharbor ads import-csv /path/to/export.csv --source studio-review --country DE
```

For other permitted exports use a UTF-8 CSV with the first four columns below required and the rest optional. Keep one ad per row and one market per file. Omit links, secrets and any unrelated columns. Use up to 1,000 records and 4 MiB. The source label gets an `import-` prefix to keep manual observations separate from platform responses.

```csv
ad_id,advertiser,title,format,store,app_id,network,cta,first_seen,last_seen
sample-1,Example Studio,Find the route,Video,android,org.example.route,Example Network,Play,2026-03-01,2026-03-05
```

## Add a credentialed library

`python3 -m chartharbor ads providers` reports the environment requirements and whether they are present. It makes no requests and never tests account permissions. Each command below **only previews** a query. Use recent ISO dates in the provider's allowed window. Append `--execute` to authorize one page from one source. There are no automatic retries or follow-up calls for credentialed libraries. A failed request may still consume credits.

```bash
python3 -m chartharbor ads collect meta --country DE --keyword "Example Studio" --start 2026-12-01 --end 2026-12-07
python3 -m chartharbor ads collect tiktok --country DE --keyword "Example Studio" --start 2026-12-01 --end 2026-12-07
python3 -m chartharbor ads collect appmagic --store ios --app-id 123456789 --country DE --start 2026-12-01 --end 2026-12-07
python3 -m chartharbor ads collect mobileaction --store android --app-id org.example.route --country DE --start 2026-12-01 --end 2026-12-07
```

| Adapter | Contract | Interpretation |
|---|---|---|
| [Meta Ad Library](https://business-auth.facebook.com/ads/library/api) | User token with access to ads_archive. One EU country, keyword, up to 100 ads | Page name and copy. EU reach is region-wide. Token-bearing snapshot URLs are excluded |
| [TikTok Commercial Content API](https://developers.tiktok.com/docs/en/commercial-content-api-query-ads) | Approved client token with research.adlib.basic. One exact phrase, past year, 1–10 ads | Targeting filter and reported reach. No automatic app attribution |
| [AppMagic Ad Intelligence](https://api.appmagic.rocks/swagger.json) | API Basic authentication and ad entitlement. One native listing, 1–100 results | Provider creation date maps to first seen. Score is vendor-defined. A full page is treated as potentially partial |
| [MobileAction Get Creatives](https://docs.mobileaction.co/ad-intelligence/ad-intelligence-services) | API token, 1–50 results and up to 30 inclusive days. Check the listed 200-credit request fee | Uses startDate and endDate per parameter table. Confirm these with the provider before a large run. A fractional impression field of unclear units is omitted |

The adapters are tested with synthetic contracts. Check permission for the intended use and retention before importing vendor data. Keep credentials out of shell history, URLs in logs and client configuration. MobileAction requires its token in the outgoing query string. A subscription to a dashboard may require additional API rights.

## Compare clips and record decisions

Install the optional extra in a virtual environment. Select an authorized local MP4 or MOV clip and an existing reference from `ads list`. Omit `--ref` to compare a standalone file.

```bash
python3 -m pip install '.[media]'
python3 -m chartharbor ads analyze /path/to/clip.mp4 --ref 1
python3 -m chartharbor ads history 1
python3 -m chartharbor ads review 1 --hook "Choice at 0:02" --mechanic "Draw a route" --hypothesis "Measure time to the first real choice in play"
python3 -m chartharbor ads report
```

- The analyzer checks a local file header and limits inputs to 256 MiB, 180 seconds, 10,800 frames and a 4K pixel budget. Use trusted files. OpenCV runs in the local process.
- It stores a SHA-256 digest, dimensions, approximate duration, cut times and visual samples. The first three seconds use four samples per second, then one per second. It keeps no filenames or raw frames. An identical file reports `known`. The three closest other clips are ranked by aligned visual similarity on a 0–1 scale. Retiming, overlays and cuts can affect the result. Audio and semantics require separate review.
- Review notes describe an opening, a mechanic and a test. Repeating `review` replaces those three fields for that reference. An analyst should verify the actual footage and gameplay. A metadata link alone does not establish a match.
- The HTML report contains up to 1,000 ad records, 100 recent searches and 100 clip summaries. It loads offline. Clicking a linked source ID opens that platform. Do not share reports containing private reviews or licensed data. The read-only MCP tool `creative_evidence` returns up to 25 ads per call without review notes, query scope or media fingerprints.

A complete result only describes that particular query. Empty searches do not establish that a game has no campaigns. The latest view never sums repeated impression counts. Compare time windows, geography and sources separately. Measure clicks, installs and return on ad spend with your own campaigns.
