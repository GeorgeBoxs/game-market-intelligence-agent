# Gameplay intelligence

The unit of analysis is a target action on one native store listing in one market. The playtest desk measures when a person saw the action, followed a prompt and performed it freely. Build labels and SDK references only select questions. A person records the answers.

## First run

```bash
python3 -m chartharbor demo
python3 -m chartharbor --demo play report
python3 -m chartharbor --demo play compare --horizon 60
```

Open the printed HTML file in a current desktop browser. Try the 60, 180 and 600 second windows. The fictional session includes a demonstration at 17 seconds, a guided input at 42 seconds and a free action at 74 seconds. A free repeat follows a completed delivery. The tester requested the repeat, so it only establishes that another attempt was possible.

Create a new live plan with any store ID you are studying. The commands below use fictional examples. Replace the ID, target and file paths for your own tests.

```bash
python3 -m chartharbor play queue --country CA --limit 20
python3 -m chartharbor play plan --store android --app-id org.example.route --country CA \
  --target "Can I choose a path and change where the parcel lands?" --baseline
python3 -m chartharbor play report
```

A baseline excludes build and SDK observations. A plan works without ads, charts, accounts or a model. Save the returned plan number. Use `play tasks --plan 1` to see the frozen evidence, expected outcomes, alternatives and fallbacks. An identical request returns the same plan while its inputs are unchanged.

## Add evidence before generating the next plan

| Evidence | What it can support | Limit |
|---|---|---|
| Local package | Declared package, version when readable, Unity and backend markers, sampled SDK and gameplay references | References can be dormant, renamed or incomplete |
| AppBrain | Reported library identifiers and optional rolling downloads from one response | A reported SDK cannot establish whether a feature is enabled |
| Ad observation | One ad, market, run and store mapping | A link alone says nothing about the content of a video |
| Manual session | Timestamped controls, actions, choices, resource changes and blockers | A single playtest cannot establish retention, player conversion or revenue |

### Local builds

Use only files you are authorized to inspect. Supply the base APK and matching splits together, or a single IPA.

```bash
python3 -m chartharbor play scan --store android --app-id org.example.route base.apk config.arm64.apk
python3 -m chartharbor play sources --store android --app-id org.example.route
python3 -m chartharbor play plan --store android --app-id org.example.route --country CA \
  --target "Can I choose a path and change where the parcel lands?"
```

The scanner accepts classic ZIP containers, up to 32 APK parts and 2 GiB total. It checks declared Android package and split version consistency, reads up to 2 MiB per manifest and samples up to 64 MiB across selected entries. The scanner recognizes binary or plain Android manifest XML. It looks for a small vocabulary of known references in DEX, Unity metadata, managed assemblies and text. It never installs an app, reconstructs source code or writes archive contents to disk. The inventory stores a set fingerprint, normalized version, engine and backend hints, and controlled labels. Coverage remains partial or unknown. The declared identity check does not authenticate signatures. A numeric iOS store ID cannot be verified from an IPA bundle ID, so the association remains unverified.

### SDK inventory

```bash
python3 -m chartharbor play sdk --store android --app-id org.example.route
```

This prints a preview. Set `APPBRAIN_KEY` outside the repository and add `--execute` only when ready to authorize one lookup. [AppBrain getapp](https://www.appbrain.com/docs/api/specification) may include `libraries`, `versionString` and `estimatedRecentDownloads`. Check [current credit terms](https://www.appbrain.com/docs/api/pricing). A normal `enrich appbrain` call already saves the same information. Running both commands would request it twice. The adapter makes no automatic library dictionary lookup. A complete inventory means the provider's list was readable, including an explicit empty list. Missing data remains unknown.

The planner uses the most recently captured build and AppBrain inventory for that store ID. Pin a specific build with `--build-id`. When reported versions differ, the planner excludes the provider's SDK hints. Unknown versions and unverified IPA associations require manual review. Up to 20 library identifiers per source enter the planner, prioritizing ad and purchase references. Check the full normalized inventory with `play sources`.

### Review an ad

Inspect `ads list` and `ads history` first. Add `--creative-ref 1 --run-id 2` to the plan command to freeze a matching observation and current review. Use the actual pair from your database. The country, store and native ID must match. Only after watching the exact material, include both `--surface video --ad-at-ms 1500` to attest that you saw the target action at 1.5 seconds in that video. Supported surfaces are video, playable and image when recorded among the observation's assets. Make separate plans for different surfaces. The ad clock never offsets the session clock.

### Plan selection

By default, rules select up to ten manual checks. Optional [Ollama structured outputs](https://docs.ollama.com/capabilities/structured-outputs) add a classifier. Use an installed local model supporting JSON schemas. For local-only operation [disable cloud features](https://docs.ollama.com/faq#how-do-i-disable-ollamas-cloud-features) with `OLLAMA_NO_CLOUD=1` on the daemon and restart it.

```bash
python3 -m chartharbor play plan --store android --app-id org.example.route --country CA \
  --target "Can I move while energy refills?" --model example:4b
```

Replace the model name. Preview first, then add `--execute` to contact the local daemon at `127.0.0.1:11434`. Only bounded question, review, ad text and gameplay labels enter the classifier. There is no model download, device control, binary upload or fallback to another service. The response can select known topics and evidence IDs. It cannot supply commands or observations. Incorrect classifications are possible. Inspect the selected checks.

For a human-authored guide pass `--brief /path/to/brief.json`. This replaces generated checks. Use 1–10 distinct categories from the event table. Each text field accepts up to 400 characters.

```json
{"tasks":[{"category":"action","basis":"Question from a review","hypothesis":"A route can be selected.","alternative":"The scene plays automatically.","instruction":"Try the second route.","expected":"The parcel lands elsewhere.","fallback":"Mark a forced route as guided."}]}
```

## Observe play

Open `play report` after changing plans. The report lists up to 50 plans and 100 recent session revisions. Use `--plan 1` to focus on one. Video playback uses a local browser object URL. Drafts live only in the open tab. Save a separate JSON file for each new session. Reload the report before starting another session for the same plan.

1. Choose a plan. The first visible app frame is time zero. If footage begins earlier, set **Video start** to the offset in seconds. Click **Use playhead** or enter seconds manually. Clicking a draft timestamp seeks within the attached recording.
2. Add confirmed events with an outcome. Several codes can share a timestamp. Never enter private account information, links or credentials.
3. Enter total duration, the continuous interval from launch and the interval reviewed from launch. Leave uncertain coverage blank. Record the actual country, build, account state, launch route, language, UTC start and reason for stopping.
4. Download the session JSON and run the import command shown by the report. Supply the correct video path if attaching a recording. Rebuild the report to see the measurement.

```bash
python3 -m chartharbor play import /path/to/session.json --video /path/to/recording.mp4
python3 -m chartharbor play compare --plan 1 --horizon 180
python3 -m chartharbor play report
```

Omit `--video` for manual observations without an offset. Local MP4 and MOV attachments support up to 2 GiB and two hours. The import validates the container duration, a video track and a nonempty media box. Playback depends on your browser. The database retains the SHA-256 and duration without a file path or a media copy. Keep the original file locally. There is no automatic video interpretation.

### JSON protocol

For a terminal workflow use `play template --plan 1` for a new session. For corrections use `play export 1` with the **session** number. Save the printed JSON outside the checkout. Preserve the plan hash, session key, revision, listing identity and protocol. Set `observed_at` to an ISO timestamp with UTC offset. All JSON times use integer milliseconds. Supply a UTF-8 file up to 2 MiB with at most 1,000 chronological events. An identical import is a no-op. Editing the latest revision appends a new one. Supply the same recording again when revising an attached session.

Each event requires `code`, `elapsed_ms`, `agency` and `note`. Agency is `shown`, `guided`, `free` or `unknown`. Only mark an `action` when the specific target and its result are visible.

| Code | Observation |
|---|---|
| input | Gameplay input with feedback. Exclude menu dismissals |
| action | Target demonstrated, guided, independently performed or unclear |
| choice | Free choice with the other available option in `alternative` |
| cycle, repeat | Use the same short `cycle` identifier for a completed loop and a later attempt. Mark `prompted` on the repeat if requested by the test |
| source, sink | Use `resource` with paired `before` and `after` balances or a displayed `price`. Use whole units such as cents. Net balance change can include simultaneous rewards |
| block | A barrier to progress with optional `end_ms`. Overlaps count once. Missing ends leave coverage partial |
| offer, switch | An offer or a change of task. Supply the boolean `mandatory` if known |

The following event includes a simultaneous reward.

```json
{"code":"sink","elapsed_ms":84000,"agency":"free","note":"Paid for a move and collected a pickup.","resource":"water","before":8,"after":5,"price":4}
```

Here the net change is −3 and the displayed price is 4. A repeat must follow a completed cycle of the same type before a confirmed mandatory switch. A target at the exact horizon counts. Incomplete review or an ambiguous earlier action can leave the first time unknown. The absence of a free action is reported only inside a continuously reviewed window. An ad verdict also requires a reviewed surface, a matching country and a fresh account launched from the icon.
