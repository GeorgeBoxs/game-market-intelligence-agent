# Provider setup

Choose a single chart source and a single market first. Use `python3 -m chartharbor providers` to see which integrations have credentials. This checks only whether the variables exist.

## Free collection

| Provider | Coverage | Caveat |
|---|---|---|
| [Apple RSS](https://itunes.apple.com/gb/rss/topfreeapplications/limit=100/genre=6014/json) | Current iPhone top-free Games and Strategy charts | Legacy public feed. Only complete snapshots are accepted. |
| [PastCharts](https://pastcharts.com/data/) | Daily top-free Games history for iOS and Android | Monthly archives can have gaps. Use only covered dates. [Source and reuse](https://pastcharts.com/about/) |

```bash
python3 -m chartharbor collect apple --store ios --country CA --category games --depth 50
python3 -m chartharbor collect pastcharts --store android --country CA --start 2026-11-08 --end 2026-11-15
```

Use the same depth on each run. Charts at different depths remain separate series. The CLI accepts depths from 1 through 100. Archive calls default to today if you omit dates. For an ongoing free workflow, `scout` requests the preceding eight completed days instead.

## Optional sources

Supply credentials through the process environment or a secret manager. ChartHarbor never reads an environment file from the checkout. Avoid writing keys into commands, shell history or MCP configuration.

| Source | Variables | Request scope |
|---|---|---|
| [Apify](https://apify.com/edgar-sargsyan/google-play-game-charts-tracker) | `APIFY_TOKEN` | One Android chart, top 100 maximum. Requests a $0.10 ceiling per run. A timeout can leave a job running. |
| [ASOMobile](https://asomobile.net/en/api/) | `ASOMOBILE_TOKEN` | Current chart. Category lookup and bounded ticket polling. |
| [AppstoreSpy](https://api.appstorespy.com/pricing.json) | `APPSTORESPY_KEY` | Single dated chart or worldwide calendar-month estimates. |
| [AppBrain](https://www.appbrain.com/docs/api/specification) | `APPBRAIN_KEY` | One lookup per native ID. Both `enrich appbrain` and `play sdk` retain available 30-day download estimates and [library identifiers](gameplay.md). |
| [AppMagic](appmagic.md) | `APPMAGIC_LOGIN`, `APPMAGIC_PASSWORD` | API login and password. One daily-history request per ID. Country or GLOBAL. |
| [Appfigures](https://docs.appfigures.com/reference/estimates/) | `APPFIGURES_TOKEN` | [Personal access token](https://docs.appfigures.com/guides/authentication/personal-access-tokens/). One country and explicit product mappings. Requires public data access. |
| [AppTweak](https://developers.apptweak.com/reference/app-metrics-history) | `APPTWEAK_KEY` | Up to five IDs, daily history for one market. Requires estimate permissions. |

Each command below previews a metered request. Replace the fictional identifiers and dates, review the scope, then append `--execute` only to the desired call. A provider may count requests against a free allowance or charge your account. No adapter retries a metered job automatically.

```bash
python3 -m chartharbor collect apify --store android --country CA --category strategy
python3 -m chartharbor collect asomobile --store ios --country GB --category games
python3 -m chartharbor collect appstorespy --store android --country CA --end 2026-03-08

python3 -m chartharbor enrich appbrain org.example.orbit --store android
python3 -m chartharbor enrich appstorespy 123456789 --store ios --end 2026-03-08
python3 -m chartharbor enrich appmagic 123456789 --store ios --country GB --start 2026-03-01 --end 2026-03-08
python3 -m chartharbor enrich appfigures 34567=123456789 --store ios --country GB --end 2026-03-08
python3 -m chartharbor enrich apptweak org.example.orbit --store android --country CA --end 2026-03-08
```

For Appfigures, the left side is an [Appfigures product ID](https://docs.appfigures.com/guides/products/) and the right side is the native listing ID. Check each pair before execution. The mapping is supplied by the caller.

## Reading the results

Use `profile` with the native store ID or run `report` again after enrichment. A zero is saved as a measurement. A missing field stays missing. The response schema determines period, market and currency. Some providers return a full calendar month even when a shorter date interval is requested. Never aggregate overlapping windows or assume a currency for an unknown unit.

Keep paid data for authorized internal use. Provider access, endpoint schemas and charges may change independently. [Contract details](api.md)
