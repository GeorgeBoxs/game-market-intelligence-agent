"""Plan a manual playtest, annotate a recording and review the evidence locally."""

import json
from contextlib import closing
from pathlib import Path

from . import db, play_db, play_session
from .build_inventory import inspect_build
from .creatives import validate_listing


def register(sub, country_type, depth_type):
    root = sub.add_parser("play", help="Investigate a build and test a gameplay hypothesis")
    actions = root.add_subparsers(dest="action", required=True)

    def command(name, help_text, *, listing=False):
        p = actions.add_parser(name, help=help_text, allow_abbrev=False)
        if listing:
            p.add_argument("--store", choices=("ios", "android"), required=True)
            p.add_argument("--app-id", required=True)
        return p

    queue = command("queue", "List games with local market, ad or playtest evidence")
    queue.add_argument("--country", type=country_type)
    queue.add_argument("--limit", type=depth_type, default=50)
    scan = command(
        "scan", "Inventory an authorized APK set or IPA without running it", listing=True
    )
    scan.add_argument("files", type=Path, nargs="+")
    command("sources", "View up to 100 recent build and SDK inventories", listing=True)
    sdk = command("sdk", "Preview one AppBrain lookup for libraries and downloads", listing=True)
    sdk.add_argument("--execute", action="store_true")
    plan = command("plan", "Freeze a target action and generate a manual test plan", listing=True)
    plan.add_argument("--country", required=True, type=country_type)
    plan.add_argument(
        "--target", "--question", required=True, help="What should a player be able to do?"
    )
    plan.add_argument("--name", help="Local display title")
    plan.add_argument("--creative-ref", type=int)
    plan.add_argument("--run-id", type=int)
    plan.add_argument(
        "--surface", choices=("video", "playable", "image"), help="Only after manual review"
    )
    plan.add_argument("--ad-at-ms", type=int, help="Timestamp of reviewed action within this ad")
    inputs = plan.add_mutually_exclusive_group()
    inputs.add_argument(
        "--baseline", action="store_true", help="Exclude build and SDK observations"
    )
    inputs.add_argument("--build-id", type=int, help="Pin an inventory from play sources")
    mode = plan.add_mutually_exclusive_group()
    mode.add_argument("--brief", type=Path, help="Use a manually authored JSON task list")
    mode.add_argument("--model", help="Installed local Ollama model for evidence classification")
    plan.add_argument("--execute", action="store_true", help="Authorize local model classification")
    for action, help_text in (
        ("tasks", "Show a frozen plan"),
        ("template", "Print a blank JSON session"),
        ("compare", "Compare the latest revisions"),
        ("report", "Write the offline session editor"),
    ):
        p = command(action, help_text)
        p.add_argument("--plan", type=int, required=action in ("tasks", "template"))
        if action in ("compare", "report"):
            p.add_argument("--horizon", type=int, default=600, help="Observation window in seconds")
    load = command("import", "Save a completed JSON session, optionally with a local video")
    load.add_argument("file", type=Path)
    load.add_argument("--video", type=Path)
    export = command("export", "Print an editable copy of an existing session revision")
    export.add_argument("session_id", type=int)


def _unique_fields(pairs):
    result = dict(pairs)
    if len(result) != len(pairs):
        raise ValueError("Duplicate JSON fields")
    return result


def _load(path):
    if not path.is_file() or path.suffix.lower() != ".json":
        raise ValueError("Select a local JSON file")
    with path.open("rb") as stream:
        raw = stream.read(2**21 + 1)
    if len(raw) > 2**21:
        raise ValueError("Use JSON up to 2 MiB")
    try:
        return json.loads(raw.decode("utf-8-sig"), object_pairs_hook=_unique_fields)
    except (ValueError, RecursionError):
        raise ValueError("Invalid UTF-8 session or brief JSON") from None


def run(a, path):
    from .cli import _print, write_report

    if hasattr(a, "app_id"):
        validate_listing(a.store, a.app_id, metered=a.action == "sdk")
    if a.action == "sdk":
        if a.demo:
            raise ValueError("Use the live workspace for metered lookups")
        if not a.execute:
            _print(
                dict(
                    preview=True,
                    provider="appbrain",
                    env="APPBRAIN_KEY",
                    requests=1,
                    store=a.store,
                    app_id=a.app_id,
                    authorize="--execute",
                )
            )
            return 0
    if a.action == "plan":
        if a.model is not None and not a.model.strip():
            raise ValueError("Specify a local model name")
        if a.model and not a.execute:
            _print(
                dict(
                    preview=True,
                    provider="local Ollama",
                    model=a.model,
                    input="Bounded question, review, ad text and build labels",
                    authorize="--execute",
                )
            )
            return 0
        if a.execute and not a.model:
            raise ValueError("--execute applies only to --model for plan generation")
    with closing(db.connect(path)) as conn:
        if a.action == "scan":
            data = inspect_build(a.files, a.store, a.app_id)
            _print(dict(source_id=play_db.save_build(conn, a.store, a.app_id, data), **data))
        elif a.action == "sdk":
            _print(play_db.appbrain(conn, a.store, [a.app_id]))
        elif a.action == "sources":
            _print(play_db.inventories(conn, a.store, a.app_id))
        elif a.action == "queue":
            _print(play_db.queue(conn, a.country, a.limit))
        elif a.action == "plan":
            ref = play_db.create_plan(
                conn,
                a.store,
                a.app_id,
                a.country,
                target=a.target,
                name=a.name,
                creative_ref=a.creative_ref,
                run_id=a.run_id,
                surface=a.surface,
                ad_at_ms=a.ad_at_ms,
                baseline=a.baseline,
                build_id=a.build_id,
                model=a.model,
                brief=_load(a.brief) if a.brief else None,
            )
            _print(play_db.get_plan(conn, ref))
        elif a.action == "tasks":
            _print(play_db.get_plan(conn, a.plan))
        elif a.action == "template":
            _print(play_session.template(play_db.get_plan(conn, a.plan)))
        elif a.action == "import":
            _print(play_session.save(conn, _load(a.file), a.video))
        elif a.action == "export":
            data = play_session.read(conn, a.session_id)
            data.pop("video")
            _print(data)
        elif a.action == "compare":
            _print(play_session.compare(conn, a.plan, a.horizon))
        elif a.action == "report":
            from .play_report import render

            write_report(
                path.parent / "gameplay-report.html", render(conn, a.plan, a.horizon, demo=a.demo)
            )
    return 0
