# Explicit manual review preparation (no automatic final render)

## Ownership and rollout

An authenticated PHP action must persist an explicit preparation opt-in. New
analyses may opt in; historical analyses are NEVER scanned/backfilled as work.
The current-project action may explicitly retain its selected candidate and
corrected captions, reserve a fresh design revision, and request
`resetEndingStyle=true`. Existing manual edits are not silently overwritten.

Flow: analysis -> recommend ONE of three -> PHP reserve/quota -> existing design
queue -> PHP apply/save -> review-ready Telegram. An explicit candidate skips
recommendation. PHP owns project drafts, stable account/project guards, usage and
quota **5**. Python never edits those files independently. The worker never writes
`selection.json`, starts a preview/final render, finalizes, or uploads. A human must
review the saved draft and explicitly request final rendering. The independent
hands-free automatic production workflow remains unchanged.

## Frozen PHP bridge

Fixed executable and installed root-owned helper, no shell or caller-supplied path:

```
/usr/bin/php /usr/local/lib/sermon-shorts-review/review-bridge.php scan
/usr/bin/php /usr/local/lib/sermon-shorts-review/review-bridge.php reserve
/usr/bin/php /usr/local/lib/sermon-shorts-review/review-bridge.php apply
/usr/bin/php /usr/local/lib/sermon-shorts-review/review-bridge.php fail
```

The root observer invokes PHP with the site's UID/GID, empty supplementary groups,
minimal PATH/LANG environment, no credentials in argv/stdout, and 15-second bound.
`scan` takes no stdin. Every mutation takes one JSON stdin object:

```json
{"projectId":"<32 lowercase hex>","id":"<32 lowercase hex>","preparationId":"<32 lowercase hex>"}
```

`reserve` additionally requires `candidateId` (`1|2|3`); `fail` additionally requires
`error` (`recommendation_failed|design_failed`). Mutations must carry the scanned
preparationId so delayed workers cannot affect a replacement preparation.

`scan` returns ONLY `{items:[receipt,...]}` (<=256 items, <=60KiB); mutations return
ONE receipt directly (no wrapper):

```json
{"state":"design","projectId":"<32hex>","id":"<32hex>","title":"설교 제목","preparationId":"<32hex>"}
```

Allowed states: `analysis|recommendation|design|ready|failed|stale|cancelled`.
Python caps stdout while reading at64KiB and rejects extra/duplicate keys, unsafe
IDs, oversized responses and changed identities. No URLs, process names, owner
secrets, project bodies or source/caption context are returned by this bridge.

PHP scan/reserve/apply revalidate explicit opt-in, shared workspace ownership,
project revision, selected source/job, deletion and every candidate's corrected
caption hash. Missing/edit/source/caption/preparation changes become stale or
cancelled, never applied. Design revision equals preparationId. `ready` is valid
only after durable PHP apply to the draft. Duplicate reserve/apply returns the
same stable receipt, never consumes another quota slot or applies twice.

## Runtime and sandbox installation inventory (not deployed)

Install together, root-owned/non-site-writable at
`/usr/local/lib/sermon-shorts-review/`:

New Python: `grounded_endings.py`, `review_preparation.py`,
`review_preparation_rank.py`, `review_preparation_entry.py`.
Changed Python: `ai_design.py`, `ai_design_queue.py`, `automation_rank.py`,
`automation_worker.py`, `analysis_notifications.py`, `ending_slide.py`, `render.py`,
`candidate_pipeline.py`. Keep the existing dependency closure, launchers and
`queue_worker.py`, `pipeline_queue.py`, `project_lifecycle.py`,
`candidate_captions.py`, `automation_pipeline.py`, `review_handoff.py`,
`ai_provider.py`, `body_edit.py`, music/render modules installed. No packages,
assets, credentials or model settings need changing.

Adjacent PHP bundle (root:root0644, directory0755): `review-bridge.php`,
`shorts-lib.php`, `shorts-queue-lib.php`, `shorts-projects-lib.php`,
`shorts-preparation-lib.php`, `shorts-settings-lib.php`. PHP CLI must have its posix
extension and the helper's site-UID gate. Do not expose this helper over HTTP.

The existing automation timer must be installed/runnable; its config file must
exist even if automatic production is disabled (existing systemd ConditionPath).
Manual preparation itself does NOT require enabled automation, OAuth or Telegram.
The root service must retain CAP_SETUID/CAP_SETGID for fixed site-UID PHP execution
and existing DAC/chown authority. Do not copy the manual render queue service's
narrow CapabilityBoundingSet without these capabilities. No shared worker is
stopped. Recommendations use a unique bounded transient unit
`sermon-shorts-review-rank-<preparationId>` as ubuntu, RuntimeMaxSec240, one provider
request, existing fixed `/etc/sermon-shorts/ai.env`; the launcher uses fixed
`queue_worker.JOBS` (`/home/ubuntu/sermon-shorts-private/jobs`).

Existing automation ReadWritePaths already cover jobs, shorts-queue and
shorts-automation. PHP draft/usage storage is INSIDE shorts-queue, not another
home root: `.drafts/<shared-owner-hash>/.lock` and
`.drafts/<shared-owner-hash>/projects/<projectId>/{draft.json,usage.json}`.
PHP alone uses that stable account lock and publishes design requests after its
ledger. Keep jobs private to renderer/root; public queue JSON remains site-owned.
Root observer receipts and `.review-preparation.lock` live in shorts-automation.
Networking belongs only to the existing bounded AI runner/Telegram sender; no
arbitrary URLs/commands are accepted. Missing helper/sandbox dependency reports
`manual-review: not_ready` but does not disable independent production workers.

## Receipts, waiting and failure delivery

`jobs/<id>/review-preparation/<preparationId>/` contains immutable request/input,
submission and result receipts. Request binds all three corrected captions plus
candidate/source hashes. Model uses complete original context and the corrected
clips. Snapshot publication briefly holds the queue lock; it is released BEFORE
PHP or AI execution. One recommendation per tick; a busy job lock or queued design
simply defers to the next existing timer tick, with no polling loop/held queue lock.
The normal ai-design worker consumes the PHP reservation independently.

Provider submission is fsynced BEFORE the one paid attempt. A saved result replays;
a submission without a validated result is ambiguous and fails without re-spend.
New v2 ending evidence is private `grounding.private.json`; old cached requests and
results are not invalidated/replayed under the new schema. Missing source context
or oversized full context fails honestly rather than truncating.

`manual-review-preparations.json` is a root-private persistent notification ledger.
Keys are `projectId:preparationId:ready|failed`. A durable `sending` record is saved
before transport. Restart/timeout/unknown delivery becomes `ambiguous`, never
blindly resent. Only definite Telegram rejection permits a bounded delayed retry
(max3 sends); no Telegram configuration leaves preparation/apply operational and
allows later delivery of the durable ready/failed receipt. A failed receipt sends
a safe Korean phase summary and fixed admin link with projectId; raw provider
errors, secrets or transcript are never included. Stale/cancelled is not ready and
does not send a misleading failure/ready notification. Both ready and failure are
freshly rechecked against PHP immediately before delivery. The older analysis
notice says analysis only, not review ready.

## Local verification and integration boundaries

Focused native Python tests (provider/encoder mocked; no paid/network calls):

```
python3 -m unittest test_grounded_endings test_ai_design test_review_preparation test_automation_pipeline test_automation_worker test_analysis_notifications test_slide_options test_render_execution test_intro_footer test_ending_titles test_body_edit test_audio_loudness test_caption_timing test_legacy_design_cache -q
python3 -m unittest discover -q
```

Tests cover opt-in, explicit current choice, full30min context, exact source/clip
anchors, private/public agreement, unsupported/generic outputs, spacing/limits,
paid replay/uncertain recovery, deletion/replacement/edit/caption guards, bounded
fixed bridge, independent readiness, failure/ready dedupe, no-render boundaries,
ASS geometry and one speech fade pair after atempo/compaction. The development
workspace lacks ffmpeg/ffprobe and deployed licensed media; these tests do NOT
prove pixels/audio or real PHP/Telegram/live AI behavior. Native FFmpeg/ASS and the
matching PHP native suite require an existing appropriately provisioned runner.
No install, deploy, media download, live AI or Telegram call was made here.

Parent-owned future music maintenance should add an independently caught observer
at `automation_worker.manual_observers()` (or adjacent in main before Worker.tick),
with its own stable library lock, never the automatic `.worker.lock` or prep lock.
This implementation adds NO music capability flag, maintenance queue handling,
collector/deletion or reference-lock changes; capability must remain unavailable
until that separate backend and all publication guards are verified.
