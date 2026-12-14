"""Offline creative library. All source and analyst text is untrusted."""

import json
from html import escape

from . import ad_db
from .report import _digest


def _metrics(ad):
    metrics = []
    if ad["impressions"] is not None:
        metrics.append(f"{ad['impressions']:,} impressions")
    lo, hi = ad["impressions_low"], ad["impressions_high"]
    if lo is not None or hi is not None:
        metrics.append(
            f"{lo if lo is not None else '?'}–{hi if hi is not None else '?'} impressions"
        )
    if ad["reach"] is not None:
        metrics.append(f"Reach · {escape(ad['reach'])}")
    if ad["score"] is not None:
        metrics.append(f"Vendor score · {ad['score']:g}")
    return "<br>".join(metrics) or "No metric"


def _card(ad):
    source, market, identifier = (escape(ad[x]) for x in ("provider", "country", "ad_id"))
    kinds = ad["assets"]
    flags = [
        *kinds,
        "matched" if ad["listings"] else "unlinked",
        "reviewed" if ad["hook"] else "pending",
    ]
    if {"video", "playable"} <= set(kinds):
        flags.append("both")
    badges = "".join(f'<b class="tag {k}">{k}</b>' for k in kinds)
    name = next((x["chart_name"] for x in ad["listings"] if x["chart_name"]), None)
    title = name or ad["title"] or ad["advertiser"] or identifier
    subtitle = " · ".join(
        dict.fromkeys(x for x in (ad["advertiser"], ad["title"]) if x and x != title)
    )
    listings = " · ".join(f"{x['store']} {x['app_id']}" for x in ad["listings"])
    dates = []
    for field, start, end in (
        ("Seen", "first_seen", "last_seen"),
        ("Campaign", "start_date", "end_date"),
    ):
        if ad[start] or ad[end]:
            dates.append(f"{field} · {ad[start] or '?'} → {ad[end] or '?'}")
    review = ""
    if ad["hook"]:
        review = (
            '<div class="review">'
            + "".join(
                f"<p><strong>{label}</strong> {escape(ad[key])}</p>"
                for label, key in (
                    ("Opening", "hook"),
                    ("Mechanic", "mechanic"),
                    ("Test", "hypothesis"),
                )
            )
            + "</div>"
        )
    evidence = " · ".join(filter(None, [ad["network"], ad["format"], ad["cta"], ad["status"]]))
    link = {
        "apple": f"https://adrepository.apple.com/api/v1/ad-repository-ads/{identifier}?datePreset=LAST_90_DAYS",
        "snap": f"https://adsapi.snapchat.com/v1/ads_library/ads/{identifier}",
        "meta": f"https://www.facebook.com/ads/library/?id={identifier}",
    }.get(source)
    if link:
        identifier = (
            f'<a href="{link}" rel="noreferrer noopener" target="_blank">{identifier} ↗</a>'
        )
    clips = " ".join(x[:12] for x in ad["clips"])
    return f"""<article data-source="{source}" data-flags="{" ".join(flags)}">
    <div class="line"><small>#{ad["ref"]} &nbsp; {source} / {market}</small>
    <div>{badges or '<b class="tag">metadata only</b>'}</div></div>
    <h3>{escape(title)}</h3><div class="muted">{escape(subtitle)}</div>
    <p>{escape(evidence)}</p><code>{escape(listings) or "Store ID unknown"}</code>
    {review}<div class="tail"><strong>{_metrics(ad)}</strong><div>{"<br>".join(dates)}</div></div>
    <details><summary>Evidence · {ad["observations"]} observation(s)</summary>
    <code>{identifier}</code><p>{escape(ad["scope"])}</p>
    <p>{ad["captured_at"]} UTC · {ad["outcome"]} · {len(ad["paths"])} asset paths</p>
    <code>{"Clips · " + clips if clips else "No local clip linked"}</code>
    </details></article>"""


def _clips(conn):
    parts = []
    for row in conn.execute(
        """SELECT sha256,features FROM clip_analyses ORDER BY analyzed_at DESC,sha256 LIMIT 100"""
    ):
        f = json.loads(row["features"])
        parts.append(
            f"<p><code>{row['sha256'][:12]}</code> · {f['width']} × {f['height']}"
            f" · {f['duration']} s · {len(f['frames'])} samples · {len(f['cuts'])} possible cuts</p>"
        )
    if not parts:
        return ""
    return (
        '<details class="box"><summary>Local clip signatures · latest 100</summary>'
        + "".join(parts)
        + "</details>"
    )


def render(conn) -> str:
    conn.execute("SAVEPOINT report_snapshot")
    try:
        ads = ad_db.library(conn, limit=1000, details=True)
        total = conn.execute("SELECT count(*) FROM creatives").fetchone()[0]
        runs = ad_db.runs(conn)
        clips = _clips(conn)
    finally:
        conn.execute("RELEASE report_snapshot")
    providers = sorted({ad["provider"] for ad in ads})
    stats = (
        ("Ad records", len(ads)),
        ("Video links", sum("video" in a["assets"] for a in ads)),
        ("Video + playable", sum({"video", "playable"} <= set(a["assets"]) for a in ads)),
        ("Distinct video paths", len({v for a in ads for k, v in a["paths"] if k == "video"})),
        ("Reviewed", sum(bool(a["hook"]) for a in ads)),
    )
    numbers = "".join(f"<div><dt>{label}</dt><dd>{n:,}</dd></div>" for label, n in stats)
    options = "".join(f"<option>{escape(p)}</option>" for p in providers)
    rows = "".join(
        f"<tr><td>{r['captured_at']}</td><td>{escape(r['provider'])} · {escape(r['country'])}</td>"
        f"<td>{escape(r['scope'])}</td><td>{r['result_count']}</td><td>{r['outcome']}</td></tr>"
        for r in runs
    )
    incomplete = sum(r["outcome"] == "partial" for r in runs)
    failed = sum(r["outcome"] == "failed" for r in runs)
    missing = sum(r["outcome"] == "empty" for r in runs)
    intro = "Fictional demo" if "demo" in providers else "Private local report"
    return f"""<!doctype html>
<html lang="en"><head><meta charset="utf-8"><meta name="viewport" content="width=device-width, initial-scale=1">
<meta http-equiv="Content-Security-Policy" content="default-src 'none'; base-uri 'none'; form-action 'none';
script-src 'sha256-{_digest(_JS)}'; style-src 'sha256-{_digest(_CSS)}'">
<title>ChartHarbor · Creative intelligence</title><style>{_CSS}</style></head>
<body><header><div class="wrap"><nav><strong>ChartHarbor</strong><span>02 &nbsp; / &nbsp; {intro}</span></nav>
<h1>Creative intelligence</h1><p>Latest {len(ads):,} of {total:,} ad records · One per source, market and ad ID</p>
</div></header><main class="wrap">
<dl>{numbers}</dl>
<details class="box"><summary>Source coverage &nbsp; · &nbsp; {len(runs)} recent runs &nbsp; / &nbsp; {incomplete} partial &nbsp; / &nbsp; {failed} failed &nbsp; / &nbsp; {missing} empty</summary>
<p>Complete refers to the requested query. Empty searches can miss ads. Partial results may have more pages.
A sample covers only the selected file or demo.</p>
<div class="scroll"><table><thead><tr><th>Collected UTC</th><th>Source</th><th>Query</th><th>Ads</th><th>Coverage</th></tr></thead>
<tbody>{rows}</tbody></table></div></details>{clips}
<h2>Review queue</h2>
<p class="muted">Asset links are metadata. Repeated paths can point to different edits. Exposure, reach and vendor scores do not establish profit.</p>
<section hidden id="filters">
<input id="search" type="search" placeholder="Find game, studio, ID or review" aria-label="Search">
<select id="source" aria-label="Source"><option value="">All sources</option>{options}</select>
<select id="kind" aria-label="Evidence"><option value="">All evidence</option><option value="video">Video</option>
<option value="playable">Playable</option><option value="both">Video + playable</option>
<option value="matched">Store ID present</option><option value="unlinked">Store ID unknown</option>
<option value="reviewed">Reviewed</option><option value="pending">Awaiting review</option></select>
<output aria-live="polite"></output></section>
<div class="grid">{"".join(_card(ad) for ad in ads)}</div>
<p id="empty" {"hidden" if ads else ""}>No matching ads. Check the filters and source coverage.</p>
<footer>Local snapshot · Opening a linked source ID contacts that platform.</footer>
</main><script>{_JS}</script></body></html>"""


_JS = """
const bar=document.querySelector('#filters'), cards=[...document.querySelectorAll('article')];
const q=bar.querySelector('input'), source=bar.querySelector('#source'), kind=bar.querySelector('#kind');
function update(){
  let count=0;
  const term=q.value.trim().toLowerCase();
  for(const item of cards){
    item.hidden=(source.value && item.dataset.source!==source.value) ||
      (kind.value && !item.dataset.flags.split(' ').includes(kind.value)) ||
      !item.textContent.toLowerCase().includes(term);
    if(!item.hidden) count++;
  }
  bar.querySelector('output').textContent=count+' of '+cards.length;
  document.querySelector('#empty').hidden=count>0;
}
bar.addEventListener('input',update);
bar.addEventListener('change',update);
bar.hidden=false;
update();
"""

_CSS = """
*{box-sizing:border-box}[hidden]{display:none!important}
body{margin:0;background:#f2f6f7;color:#152f43;font:14px/1.5 system-ui,sans-serif}
.wrap{width:min(1120px,93%);margin:auto}header{background:#102e42;color:white;padding:22px 0 62px}
nav,.line,.tail,section{display:flex;align-items:center;justify-content:space-between;gap:12px;flex-wrap:wrap}
nav strong{font-size:20px;letter-spacing:-.7px}nav span,header p{color:#a5e8db}
h1,h2,h3{letter-spacing:-.04em;line-height:1.16}h1{font-size:clamp(29px,5vw,48px);margin:38px 0 8px}
h2{font-size:26px;margin:32px 0 4px}h3{font-size:21px;margin:21px 0 5px}
p{margin:7px 0}dl,article,.box,section{background:white;border:1px solid #dfe7ea;border-radius:14px}
dl{display:grid;grid-template-columns:repeat(5,1fr);margin:-40px 0 18px;padding:22px 0}
dl div{padding:0 20px;border-left:1px solid #dfe7ea}dl div:first-child{border:0}
dt,small{font-size:11px;letter-spacing:.07em;color:#476378;font-weight:700;text-transform:uppercase}
dd{font-size:29px;font-weight:700;margin:3px 0 0;letter-spacing:-1px}
.muted,footer{color:#546e7f}.box{padding:16px 21px;margin:12px 0}
summary{cursor:pointer;font-weight:600;color:#16675d}.scroll{overflow:auto;max-height:340px}
table{width:100%;text-align:left;border-collapse:collapse;font-size:13px}
th,td{border-bottom:1px solid #e3eaed;padding:9px;white-space:nowrap}td:last-child{font-weight:600}
section{padding:12px 16px;margin:18px 0}input,select{font:inherit;color:inherit;background:white;
padding:10px 12px;border:1px solid #b9c9d0;border-radius:8px;max-width:100%}input{flex:1;min-width:200px}
output{font-weight:650;font-size:13px;min-width:75px;text-align:right}
.grid{display:grid;grid-template-columns:repeat(auto-fit,minmax(min(100%,340px),1fr));gap:16px}
article{display:flex;flex-direction:column;padding:21px;overflow-wrap:anywhere;min-width:0}
article p{margin:12px 0}.line{gap:6px}.tag{display:inline-block;padding:3px 7px;border-radius:5px;
margin:2px;background:#edf2f6;color:#415d6c;font-size:11px;text-transform:capitalize}
.video{color:#006752;background:#d9f6ec}.playable{color:#5144a2;background:#efedff}
code{font:12px/1.6 ui-monospace,monospace;color:#456178}article>code{margin-bottom:20px}
.tail{margin-top:auto;border-top:1px solid #e3eaed;padding:14px 0 0;color:#526b7a;font-size:12px;gap:5px}
.tail strong{color:#243f52}article details{font-size:12px;margin-top:12px}a{color:#16675d}
.review{background:#f1faf6;padding:1px 14px;border-radius:8px;margin-bottom:16px;font-size:13px}
footer{text-align:center;padding:32px 0}
@media(max-width:700px){dl{grid-template-columns:1fr 1fr;gap:12px}dl div{border:0}
input{flex-basis:100%}section{gap:6px}select{flex:1}output{width:100%}article{padding:17px}}
"""
