"""Self-contained, offline market report. Dynamic data is escaped into HTML text only."""

import base64
import sqlite3
from collections import defaultdict
from datetime import date
from hashlib import sha256
from html import escape

from .analysis import latest

_STORES = {"ios": "iPhone", "android": "Android"}
_ESTIMATE_LIMIT = 250


def _label(chart: dict) -> str:
    parts = (
        chart["country"],
        _STORES[chart["store"]],
        chart["category"].title(),
        f"Top {chart['depth']}",
        chart["provider"],
    )
    return escape(" · ".join(parts))


def _history(conn, chart):
    """Keep actual calendar offsets, including holes in a chart's history."""
    rows = conn.execute(
        """SELECT s.day, l.app_id, p.rank
           FROM snapshots s JOIN positions p ON p.snapshot_id=s.id
           JOIN listings l ON p.listing_id=l.id
           WHERE s.provider=:provider AND s.store=:store AND s.country=:country
             AND s.category=:category AND s.depth=:depth
             AND s.day BETWEEN :baseline AND :day
           ORDER BY s.day""",
        chart,
    )
    series = defaultdict(list)
    observed = set()
    start = date.fromisoformat(chart["baseline"])
    for day, app_id, rank in rows:
        offset = (date.fromisoformat(day) - start).days
        series[app_id].append((offset, rank))
        observed.add(day)
    return series, len(observed)


def _spark(points, days, depth):
    # A missing chart or unranked app breaks the line. Never interpolate a gap.
    if not points:
        return "—"
    commands = []
    previous = -2
    for offset, rank in points:
        x = 4 + 108 * offset / days
        y = 4 + 26 * (rank - 1) / max(depth - 1, 1)
        point = f"{x:.1f} {y:.1f}"
        if offset == previous + 1:
            commands.append(f"L{point}")
        else:
            commands.append(f"M{point}l.1 0")
        previous = offset
    return (
        '<svg class="spark" viewBox="0 0 116 34" aria-hidden="true">'
        '<path d="M4 17H112" stroke="#d8e1e4" stroke-dasharray="2 3"/>'
        f'<path d="{" ".join(commands)}" fill="none" stroke="currentColor" '
        f'stroke-width="2.3" stroke-linecap="round" stroke-linejoin="round"/>'
        f'<circle cx="{x:.1f}" cy="{y:.1f}" r="3" fill="currentColor"/></svg>'
    )


def _movement(item):
    if item["status"] == "entered":
        return "new", "Entered"
    if item["status"] == "no_baseline":
        return "unknown", "Unknown"
    gain = item["gain"]
    if not gain:
        return "flat", "0"
    return ("up" if gain > 0 else "down"), f"{gain:+d}"


def _panel(conn, chart, days):
    history, count = _history(conn, chart)
    rows = []
    for item in chart["entries"]:
        state, delta = _movement(item)
        spark = _spark(history[item["app_id"]], days, chart["depth"])
        rows.append(f"""<tr data-state="{state}">
          <td class="rank">{item["rank"]}</td>
          <td><strong>{escape(item["name"])}</strong><small>{escape(item["app_id"])}</small>
          <span class="mobile">{escape(item["publisher"])}</span></td>
          <td class="wide">{escape(item["publisher"]) or "—"}</td>
          <td class="wide">{item["previous_rank"] or "—"}</td>
          <td><span class="chip {state}">{delta}</span></td>
          <td class="wide {state}">{spark}</td></tr>""")
    missing = days + 1 - count
    note = "Complete history"
    if missing:
        note = f"{missing} missing day{'s' if missing > 1 else ''}"
    if not chart["comparable"]:
        note += " · No baseline"
    coverage = "warning" if missing else "good"
    return f"""<section class="panel" aria-label="{_label(chart)}">
      <div class="scope"><b>{_label(chart)}</b>
        <span>{escape(chart["baseline"])} → {escape(chart["day"])}</span>
        <span class="{coverage}">{count}/{days + 1} days · {note}</span>
      </div>
      <table aria-label="Rankings for {_label(chart)}">
        <thead><tr><th>Rank</th><th>Game</th><th class="wide">Publisher</th>
          <th class="wide">Prior rank</th><th>Change</th><th class="wide">Daily rank</th></tr></thead>
        <tbody>{"".join(rows)}</tbody>
      </table>
      <p class="empty" hidden>No matching rankings. Try another name or change filter.</p>
    </section>"""


def _estimates(conn):
    entries = conn.execute(
        """SELECT l.store, l.app_id, COALESCE((
                SELECT p.name FROM positions p JOIN snapshots s ON s.id=p.snapshot_id
                WHERE p.listing_id=l.id AND p.name!=l.app_id AND p.name!=''
                ORDER BY s.day DESC, s.id DESC LIMIT 1
           ), l.app_id), e.provider, e.country, e.start_day, e.end_day,
           e.metric, e.value, e.unit
           FROM estimates e JOIN listings l ON l.id=e.listing_id
           ORDER BY e.end_day DESC, e.id DESC LIMIT ?""",
        (_ESTIMATE_LIMIT + 1,),
    ).fetchall()
    if not entries:
        return '<p class="empty">No estimates saved. Chart tracking works without an API key.</p>'
    rows = []
    for store, app_id, name, source, country, start, end, metric, value, unit in entries[
        :_ESTIMATE_LIMIT
    ]:
        period = start if start == end else f"{start} → {end}"
        amount = f"{value:,.0f}" if value == int(value) else f"{value:,}"
        rows.append(f"""<tr>
          <td><strong>{escape(name)}</strong><small>{escape(app_id)}</small></td>
          <td>{_STORES[store]} · {escape(country)}</td>
          <td>{escape(metric.title())}</td>
          <td><strong>{amount}</strong> {escape(unit)}</td>
          <td>{escape(period)}</td><td>{escape(source)}</td></tr>""")
    note = (
        f"Showing the {_ESTIMATE_LIMIT} most recent rows. "
        if len(entries) > _ESTIMATE_LIMIT
        else ""
    )
    return f"""<div class="scroll"><table aria-label="Estimated performance">
      <thead><tr><th>Game</th><th>Market</th><th>Metric</th><th>Value</th>
      <th>Period</th><th>Source</th></tr></thead><tbody>{"".join(rows)}</tbody></table></div>
      <p class="note">{note}Each estimate retains its source, region, period and unit.
      Overlapping windows can count the same download more than once.</p>"""


def _digest(content):
    return base64.b64encode(sha256(content.encode()).digest()).decode()


def render(conn: sqlite3.Connection, days: int = 7) -> str:
    """Return a standalone UTF-8 document with only local, read-only interactions."""
    if type(days) is not int or not 1 <= days <= 365:
        raise ValueError("Select a comparison window of 1 to 365 days.")
    charts = latest(conn, days)
    games, publishers = set(), set()
    options, panels = [], []
    for i, chart in enumerate(charts):
        for item in chart["entries"]:
            games.add((chart["store"], item["app_id"]))
            if item["publisher"].strip():
                publishers.add(item["publisher"].strip().casefold())
        options.append(f'<option value="{i}">{_label(chart)}</option>')
        panels.append(_panel(conn, chart, days))
    data = (
        ("Chart series", len(charts)),
        ("Store listings", len(games)),
        ("Named publishers", len(publishers)),
        ("With baseline", f"{sum(c['comparable'] for c in charts)}/{len(charts)}"),
    )
    stats = "".join(f"<div><dt>{label}</dt><dd>{value}</dd></div>" for label, value in data)
    latest_day = escape(charts[0]["day"]) if charts else "None"
    demo = conn.execute(
        """SELECT EXISTS(SELECT 1 FROM snapshots WHERE provider='demo')
           OR EXISTS(SELECT 1 FROM estimates WHERE provider='demo')"""
    ).fetchone()[0]
    source = "Includes fictional demo data" if demo else "Local snapshot"
    empty = (
        ""
        if charts
        else '<p class="empty">No charts saved. Collect a snapshot to start tracking ranks.</p>'
    )
    script = f"<script>{_JS}</script>" if charts else ""
    return f"""<!doctype html>
<html lang="en"><head><meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1">
<meta http-equiv="Content-Security-Policy" content="default-src 'none'; base-uri 'none';
 form-action 'none'; script-src 'sha256-{_digest(_JS)}'; style-src 'sha256-{_digest(_CSS)}'">
<title>ChartHarbor · Market pulse</title><style>{_CSS}</style></head>
<body><header><div class="wrap">
  <nav><strong><svg width="29" height="25" viewBox="0 0 29 25" aria-hidden="true">
    <path d="M4 13V9m8 4V3m8 10V6M2 19q5 4 12 0t13 0"
      stroke="#83e9cf" stroke-width="4" stroke-linecap="round" fill="none"/></svg>ChartHarbor</strong>
    <a href="#estimates">Estimates ↓</a></nav>
  <div class="intro"><div><div class="source">{source}</div><h1>Market pulse</h1>
    <p>{days}-day comparison &nbsp;·&nbsp; Latest chart {latest_day}</p></div>{_LIGHTHOUSE}</div>
</div></header>
<main class="wrap">
  <dl aria-label="All latest charts">{stats}</dl>
  <h2>Chart movement</h2>
  <div class="card">
    <div id="controls" hidden>
      <select id="charts" aria-label="Choose a chart">{"".join(options)}</select>
      <input id="query" type="search" placeholder="Find game, ID or publisher" aria-label="Search rankings">
      <select id="status" aria-label="Filter by rank change">
        <option value="">All changes</option><option value="up">Rising</option>
        <option value="down">Falling</option><option value="flat">Unchanged</option>
        <option value="new">Entered</option><option value="unknown">Unknown</option>
      </select>
    </div>
    {empty}{"".join(panels)}
  </div>
  <p class="note">Positive changes mean a better rank. Entered means outside this chart on the
    baseline date. Unknown means the baseline chart is missing. Gaps in daily ranks are left open.</p>
  <h2 id="estimates">Provider estimates</h2><section class="card">{_estimates(conn)}</section>
  <footer>ChartHarbor · Offline report · Dates in UTC · Keep this file private</footer>
</main>{script}</body></html>"""


_JS = """
const charts = document.getElementById('charts');
const query = document.getElementById('query');
const statusFilter = document.getElementById('status');
const panels = document.querySelectorAll('.panel');
function refresh() {
  const phrase = query.value.trim().toLowerCase();
  panels.forEach((panel, i) => {
    panel.hidden = i !== charts.selectedIndex;
    if (panel.hidden) return;
    let matches = 0;
    for (const row of panel.querySelectorAll('tbody tr')) {
      row.hidden = (statusFilter.value && row.dataset.state !== statusFilter.value)
        || !row.cells[1].textContent.toLowerCase().includes(phrase);
      if (!row.hidden) matches++;
    }
    panel.querySelector('.empty').hidden = matches > 0;
  });
}
document.getElementById('controls').hidden = false;
charts.addEventListener('change', refresh);
query.addEventListener('input', refresh);
statusFilter.addEventListener('change', refresh);
refresh();
"""

_LIGHTHOUSE = """<svg class="coast" viewBox="0 0 420 150" fill="none" aria-hidden="true">
<path d="M34 79L309 35V43L34 97Z" fill="#eddd9a" opacity=".16"/>
<circle cx="356" cy="50" r="37" fill="#f3c477"/>
<path d="M207 120L247 101L286 99L316 83L394 95L420 120Z" fill="#28736e"/>
<path d="M299 100L307 44H322L330 100" fill="#eef2dc"/>
<path d="M302 80L326 70L325 59L304 68Z" fill="#e58961"/>
<path d="M298 45H331M300 32L314 22L329 32Z" stroke="#a3e4d7" stroke-width="4"/>
<path d="M306 35H323V43H306Z" fill="#f8d888"/>
<path d="M183 109H416M79 119H380M111 128H248M324 128H405M226 137H335"
 stroke="#80c7c1" stroke-width="2" opacity=".72"/>
<path d="M163 35q8 0 13 7q4-8 13-9M200 25q7 0 10 5q5-7 12-6"
 stroke="#bce3d6" stroke-width="2"/></svg>"""

_CSS = """
*{box-sizing:border-box}
[hidden],.mobile{display:none!important}
body{margin:0;background:#f4f6f7;color:#152e40;font:14px/1.5 system-ui,sans-serif;font-variant-numeric:tabular-nums}
.wrap{width:min(1120px,93%);margin:auto}
header{background:#0e2b3d;color:#fff;padding-bottom:58px}
nav,nav strong,.intro,#controls,.scope{display:flex;align-items:center;gap:14px}
nav,.intro{justify-content:space-between}
nav{height:64px;border-bottom:1px solid #ffffff20}
nav strong{font-size:19px;letter-spacing:-.7px;gap:10px}
nav a{color:#d9e8ea;text-decoration:none}
nav a:hover{text-decoration:underline}
.intro{padding-top:18px}
.source,th,dt{font-weight:650;font-size:11px;text-transform:uppercase;letter-spacing:1.1px}
.source{color:#91dec8}
h1,h2,p,dd{margin:0}
h1{font-size:clamp(34px,4vw,48px);letter-spacing:-2px;line-height:1.3}
h2{margin:28px 0 12px;font-size:21px;letter-spacing:-.55px}
.intro p{color:#c6d9e3;margin-top:5px}
.coast{width:min(38%,420px)}
.card,dl{background:white;border:1px solid #dfe5e7;border-radius:15px;box-shadow:0 3px 6px #10273405}
dl{display:grid;grid-template-columns:repeat(4,1fr);margin:-40px 0 0;padding:20px 0}
dl div{padding:0 10%;border-left:1px solid #e4e9ec}
dl div:first-child{border:0}
dt,th,.note,small,.mobile,footer{color:#516575}
dd{font-size:27px;font-weight:650;letter-spacing:-.8px}
.card{overflow:hidden}
#controls{padding:16px 21px;flex-wrap:wrap}
input,select{background:#fff;color:inherit;font:inherit;border:1px solid #c8d3d9;border-radius:8px;
 padding:8px 12px;min-height:40px;max-width:100%;min-width:0}
#charts{background:#edf6f5;color:#085e5c;border-color:#c5e1dc;font-weight:600;margin-right:auto}
input{width:242px}
:focus-visible{outline:3px solid #2687a3;outline-offset:2px}
.scope{padding:12px 21px;font-size:13px;border-top:1px solid #e5eaec;flex-wrap:wrap;gap:8px 15px}
#controls:not([hidden])~.panel .scope b{display:none}
.scope span:last-child{margin-left:auto;font-weight:600}
.warning{color:#9e510a}
.good{color:#117061}
table{width:100%;border-spacing:0;text-align:left}
td,th{padding:10px 21px;border-top:1px solid #e6eaed;overflow-wrap:anywhere}
th{background:#f6f9fa;white-space:nowrap;letter-spacing:.7px}
tbody tr:hover{background:#f6fbfb}
.rank{width:8%;color:#526a79;font-weight:650;font-size:16px}
.panel td:nth-child(2){width:29%}
small{display:block;font:12px/1.5 ui-monospace,monospace}
.chip{display:inline-block;white-space:nowrap;padding:3px 9px;border-radius:7px;min-width:44px;text-align:center;
 font-size:13px;font-weight:650;background:#eff2f5}
.up{color:#00725c}.chip.up{background:#def6eb}
.down{color:#a64436}.chip.down{background:#ffede8}
.new{color:#3651a5}.chip.new{background:#edf0ff}
.flat,.unknown{color:#54697a}
.spark{display:block;width:116px}
.note,footer,.empty{font-size:13px;padding:13px 3px}
.empty,.card .note{padding:20px}
.scroll{overflow-x:auto}
.scroll table{min-width:760px}
footer{text-align:center;padding:32px 0}
@media(max-width:850px){
  td,th{padding:10px 12px}
  .wide{display:none}.mobile{display:block!important;font-size:12px}
  .panel td:nth-child(2){width:auto}
  .panel td:last-child,.panel td:nth-child(5){width:20%}
  #controls{gap:9px;padding:14px}
  #charts{width:100%}input{flex:1}
  .scope{padding:10px 14px}.scope span:last-child{margin:0}
  .intro{padding:24px 0 12px}
}
@media(max-width:590px){
  .coast{display:none}
  dl{grid-template-columns:1fr 1fr;gap:16px 0;padding:16px 0}
  dl div:nth-child(odd){border:none}
  dt{font-size:10px;letter-spacing:.55px}dd{font-size:22px}
  body{font-size:13px}h2{font-size:19px}
  .intro p{font-size:12px}
  .scroll table,.scroll tbody,.scroll tr,.scroll td{display:block;min-width:0}
  .scroll thead{display:none}
  .scroll tr{padding:12px 16px;border-bottom:1px solid #e4e9ec}
  .scroll td{padding:2px 0;border:none}
  .scroll td:nth-child(3),.scroll td:nth-child(4){display:inline-block;padding-right:6px}
  .scroll td:last-child:before{content:"Source · ";color:#516575}
}
@media print{
  #controls,nav a,.coast{display:none!important}
  .scope b{display:block!important}
  header{background:white;color:black}
  .intro p,.source{color:#455}
  .wrap{width:100%}tr{break-inside:avoid}
}
"""
