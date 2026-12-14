# ChartHarbor · Game Market Intelligence Agent

[![Tests](https://github.com/GeorgeBoxs/game-market-intelligence-agent/actions/workflows/test.yml/badge.svg)](https://github.com/GeorgeBoxs/game-market-intelligence-agent/actions/workflows/test.yml)
![Python 3.11+](https://img.shields.io/badge/Python-3.11%2B-34516b)
![SQLite](https://img.shields.io/badge/SQLite-local-12695c)
[![License](https://img.shields.io/badge/license-MIT-12695c)](LICENSE)

**When do players get to do what a mobile game ad shows?** ChartHarbor finds games climbing the charts, links specific ads to their store listings and turns product clues into manual playtests. Review the evidence in three offline reports or query it through seven read-only MCP tools.

The core runs on the Python standard library. The offline demo needs no account, network access, database server or model subscription.

## Try it in under a minute

```bash
git clone https://github.com/GeorgeBoxs/game-market-intelligence-agent.git
cd game-market-intelligence-agent
python3 -m chartharbor demo
python3 -m chartharbor --demo shortlist --end 2026-03-08
python3 -m chartharbor --demo ads report
python3 -m chartharbor --demo play report
```

Open the HTML path printed by the first command. In the fictional dataset, **Polar Parcels** rises from eighth to first in Canada and from seventh to first in the UK. The shortlist requires all eight daily observations in both countries. Remove one day in either market and this candidate drops out.

<p align="center"><img src="docs/demo.png" width="760" alt="Fictional ChartHarbor report showing Canadian game rankings, daily trend lines and separate provider estimates"></p>

## Collect real data for free

```bash
python3 -m chartharbor scout --country GB --country CA
python3 -m chartharbor charts
python3 -m chartharbor brief
python3 -m chartharbor report --days 1
```

`scout` reads Apple's current iPhone top-free Games and Strategy charts, then requests the last eight completed UTC days of general Games charts from [PastCharts](https://pastcharts.com/data/) for iOS and Android. Each source saves independently. A failed source produces a nonzero exit code and leaves the other results usable. Run the same command daily to build a history.

- **Brief** lists up to five weekly climbs when the exact comparison dates exist.
- **Shortlist** finds listings that appear every day and gain at least five positions in at least two markets. Choose a common end date from `charts`, then use `shortlist --end YYYY-MM-DD`. Tune `--days`, `--min-gain` and `--markets`.
- **Report** includes search, market selection, rank histories, coverage warnings and a separate estimates table. The HTML works offline.
- **Profile** combines the history and provider estimates for a single native store ID. Try `python3 -m chartharbor --demo profile android demo.6`.

A missing baseline is marked **Unknown**. **Entered** means the listing was outside the observed chart on the comparison date. Neither status establishes a release date. Chart ranks alone cannot measure downloads, profit or campaign performance.

## Investigate creatives

The [creative library](docs/creatives.md) keeps measurements from separate ad networks distinct. Try the fictional review queue, inspect the opening of a video and record a hypothesis for a gameplay test.

```bash
python3 -m chartharbor --demo ads list --store android --app-id demo.6
python3 -m chartharbor --demo ads history 1
python3 -m chartharbor ads providers
```

For real data, start with Apple Ad Repository or Snap Ads Gallery. Import Google Transparency data locally, add approved APIs as needed, or compare your own clips with the optional media extra. The report distinguishes empty searches, partial pages and failed requests. It never loads an external player or executes an ad.

## Test a gameplay hypothesis

The [playtest desk](docs/gameplay.md) separates a demonstration, a forced tutorial step and free control. In the demo a crate slides at 17 seconds. At 42 seconds the player follows a prescribed route. The player first chooses their own route at 74 seconds. Change the comparison window in the report to see how this affects the answer.

```bash
python3 -m chartharbor --demo play tasks --plan 1
python3 -m chartharbor --demo play compare --horizon 60
python3 -m chartharbor --demo play compare --horizon 180
```

Start with a question alone. Optionally add an authorized local APK, split APK set or IPA, reported SDKs or a reviewed ad. The offline editor supports manual observations and local video playback. Hypotheses stay separate from observed outcomes.

## Add data sources one at a time

| Use case | Keyless | Optional credentials |
|---|---|---|
| Current iPhone charts | Apple RSS | ASOMobile, AppstoreSpy |
| Current Android charts | — | Apify, ASOMobile, AppstoreSpy |
| Historical charts | PastCharts | AppstoreSpy |
| Download and revenue estimates | — | AppMagic, Appfigures, AppTweak, AppstoreSpy |
| Recent download estimates | — | AppBrain |
| Ad metadata | Apple, Snap, local Google and CSV imports | Meta, TikTok, AppMagic, MobileAction |
| Clip fingerprints and approximate cuts | Local OpenCV extra | — |
| Build and SDK references | Local package inventory | AppBrain libraries |
| Gameplay research | Rules, optional local Ollama, manual video review | — |

```bash
python3 -m chartharbor providers
python3 -m chartharbor collect apple --store ios --country GB --category strategy
python3 -m chartharbor enrich appmagic 123456789 --store ios --country GB
```

The last command shows a preview with a fictional ID. Credentialed integrations require **both** environment variables and an explicit `--execute`. The free scout never calls them. Paid adapters are tested against synthetic response contracts. Verify plan access and actual billing on a small request. [Provider setup and limits](docs/providers.md)

## Ask an assistant over MCP

Install the optional SDK in a virtual environment. The MCP client supplies the model.

```bash
python3 -m venv .venv
.venv/bin/python -m pip install '.[mcp]'
.venv/bin/chartharbor demo
```

Example stdio client configuration for the fictional dataset follows. Replace the executable path with the absolute path on your machine.

```json
{
  "mcpServers": {
    "chartharbor": {
      "command": "/absolute/path/to/.venv/bin/chartharbor",
      "args": ["--demo", "mcp"]
    }
  }
}
```

> Which games gained at least five places in two markets by March 8, 2026? Show the before and after ranks, check missing days and separate estimates from observations.

The tools are `list_charts`, `chart_movers`, `cross_market_movers`, `game_profile`, `market_brief`, `creative_evidence` and `gameplay_summary`. They accept no SQL, paths or credentials. They cannot invoke a provider or modify data. Creative evidence excludes search terms, analyst notes and clip fingerprints. Gameplay summaries exclude questions, notes, resource names and media fingerprints. Remove `--demo` only when you trust your MCP client and its model with the returned records. For strictly local processing, use the CLI or a local client with a local model.

## Data ownership and deployment

The default data folder is `~/.local/share/chartharbor/`. Each of `demo/` and `live/` has a separate `market.sqlite3`, `report.html`, `creative-report.html` and `gameplay-report.html` after report generation. Set `CHARTHARBOR_HOME` to change the parent folder. Keep it outside source control. The database, downloads and reports are plaintext. Provider calls send the chosen filters to the requested service.

```bash
docker build -t chartharbor:local .
docker run --rm -v chartharbor-data:/data chartharbor:local demo
docker run --rm -v chartharbor-data:/data chartharbor:local --demo brief
```

The base container runs the CLI as a non-root user and opens no network ports. Reuse the same volume for subsequent runs. The optional MCP extra is installed separately.

## Engineering notes

[Architecture and schema](docs/architecture.md) · [Provider guide](docs/providers.md) · [API contracts](docs/api.md) · [AppMagic](docs/appmagic.md)

```bash
python3 -m unittest discover -s tests -v
```

Tests use fictional records and mocked provider responses. The optional SDK tests run when the MCP extra is installed. Git and Docker use explicit file allowlists to keep local experiments out of releases. Add new source paths to those lists as needed.

Code is released under the [MIT license](LICENSE). Store listings, chart archives and licensed estimates remain subject to their respective terms. Historical chart data comes from [PastCharts](https://pastcharts.com/about/), which archives Apple and Google rankings.
