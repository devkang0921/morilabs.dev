# AI design / explicit analysis UI handoff

## Scope and deployment ownership

Implemented in **church-admin only**. No commit, production deployment, worker execution,
paid model call, media installation, or browser visual claim was made by this child.
The parent owns combined worker integration, build, production deployment, and real-browser checks.

Changed deployable sources / generated destinations:

| Source | Deployment destination |
| --- | --- |
| `web/shorts-panel.html` | embedded into generated `/admin.php`; copied to `/DKEngine/shorts-panel.html` |
| `web/shorts-admin.js` | `/DKEngine/shorts-admin.js` |
| `web/shorts-queue.php` | `/DKEngine/shorts-queue.php` |
| `web/shorts-queue-lib.php` | `/DKEngine/shorts-queue-lib.php` |
| `web/shorts-projects-lib.php` | `/DKEngine/shorts-projects-lib.php` |
| `web/shorts-latest-lib.php` | `/DKEngine/shorts-latest-lib.php` |
| `web/shorts-videos.php` | `/DKEngine/shorts-videos.php` |

Use the existing `build_admin_patch.py`; do not deploy test fixtures or this document.
`shorts-latest.php` remains unchanged: automatic latest-single-video behavior still uses RSS.
No new PHP endpoint file, Composer/npm package, database migration, or runtime install is required.
Existing PHP 8.1+ functionality, curl **including curl_multi**, JSON, and SimpleXML are used;
curl_multi was exercised on the existing server. No yt-dlp/shell execution is added to PHP.
Python worker modules/executor modes are owned by the backend child/parent, not this patch.

## STEP03 AI 적용

The existing sparkle button is renamed **AI 적용**, first/leftmost before 공통 설정,
with a distinct purple treatment. There is no new confirmation modal. The inline live
status reports saving, queued, processing, saved success, stale edits, and errors. A
project-wide `AI 적용 N/5회` count is visible. Manual background/music/ending settings
remain available, and STEP02 remains speech-only playback.

The browser saves pending edits before requesting AI, rejects unsaved caption edits,
disables duplicate requests, and polls every 2.5 seconds. It resumes a server-owned
pending reference after refresh without submitting another paid request. A persisted
`applied` reference never reapplies on refresh.

Local generation, project, job, selected candidate, captions revision, project revision,
and local edit revision are checked both before and after asynchronous responses.
Edits made while waiting are never replaced. Open card/music/common/photo dialogs defer
application until closed. Server optimistic guards remain authoritative across tabs.
Errors retain the existing settings; network polling is recoverable and stale apply
conflicts are not automatically retried.

### Locked immutable request/status contract

`queue/<jobId>/ai-design/<32-lowercase-hex revision>/request.json`:

```json
{
  "revision": "32lowerhex",
  "candidateId": "1|2|3",
  "captionsRevision": 0,
  "candidateOverrides": [],
  "projectId": "32lowerhex",
  "projectRevision": 1
}
```

`candidateOverrides` is the existing authoritative array, empty when unedited. Posted
caption/text/background/music overrides are not accepted as AI output. The request's
`projectRevision` is the new revision containing its saved pending reference
(incoming revision + 1). The pending draft is saved before request publication.
The request is immutable, root-job-owned, `awaiting_selection`, with no final/delete
marker. At most 20 revision directories/job, one active revision/job; other active
project designs also prevent a new paid request. Matching duplicate/old-revision
retries reuse the active request rather than consuming another attempt.

Worker `status.json` retains exactly:

```text
revision
status: queued | processing | completed | failed
error?: safe Korean
result?: {
  backgroundId, musicId, musicStartSeconds,
  endingTexts: 2–3 nonempty Korean strings (<=300 characters each),
  endingBackgroundIds: same-count known background IDs,
  reason: string <=500 characters,
  model: string
}
```

Only completed results carry `result`. The worker never writes the PHP draft.
Missing status means queued. Malformed/invalid completed results become safe failed
responses. Raw worker errors, request paths, prompts, and diagnostic secrets are not
returned to the browser. Result catalogs, music duration/start, text shapes, and bounds
are revalidated by PHP when applying, not trusted from the browser.

Endpoints (existing `/DKEngine/shorts-queue.php`):

* Owned+CSRF `POST requestAiDesign`: `projectId`, `projectRevision`, `id`,
  `candidateId`, `captionsRevision`; returns `{draft,reused?}` (202).
* Owned `GET aiDesignStatus&id=...&revision=...`: returns `{id,revision,status,error?,result?}`.
* Owned+CSRF `POST applyAiDesign`: `projectId`, `projectRevision`, `id`, `revision`.
  Atomically applies the authoritative validated worker result only to the matching
  unchanged pending draft/context; returns `{draft,reason}`. Conflicts return 409.

Normalized server-owned draft reference:

```text
aiDesign: {id,revision,candidateId,captionsRevision,projectRevision,status}
status: queued | applied | stale
```

A subsequent ordinary draft save makes a queued reference stale. Failed worker requests
stay non-applied, can be redisplayed after refresh, and consume their accepted attempt.
Successful application sets global/intro backgrounds, per-ending backgrounds, selected
music/start, and 2–3 ending texts, explicitly enabling endings. It preserves title,
speed, manual `musicVolume` (including mute/zero), intro toggle/font/timing, transitions
and retained ending styles/order. AI output never sets `musicVolume`. New
ending slots get existing defaults. Body-preview revision is invalidated only when
background/music/start changes; ending-only changes retain a compatible body preview.

## STEP02 source, analysis, counters and history

Separate **영상 다운로드** and **AI 분석 / AI 재분석** buttons. Download has no AI
credential requirement and never starts analysis automatically. Analysis is disabled
until source completion and is capped at **five accepted starts per saved project**,
including the first. `AI 분석 N/5회` remains visible. Each batch produces the existing
three candidates, with **one** candidate selected.

Manifest contract agreed with backend:

```text
queue/<id>/request.json
phase: analyze                     # legacy compatibility
requestPhase: download | analysis
projectId: owning saved project
sourceJobId: immutable source ID    # analysis only
analysisBatch: project-global 1..5  # analysis only
```

Download mode only downloads/probes and optionally obtains free captions. It MUST NOT
run paid ASR/selection/design. It finishes with `status:source_ready`. First explicit
analysis may obtain ASR once if needed. Later analysis of that source reuses source and
transcript caches without redownload/re-ASR. Source-change/first-analysis receipts are
worker-owned; PHP does not implement transcription.

New POST actions: `downloadSource`, existing `analyze`, and `selectAnalysis` all retain
owned project/context and CSRF guards. `selectAnalysis` also receives immutable batch
`id`. Existing `retry` is a compatibility alias through the same download/analysis
checks, never a quota or explicit-paid-analysis bypass.

Durable project files:

```text
accounts/<owner>/projects/<projectId>/usage.json
  analyses: [{id,sourceJobId,batch,createdAt}]
  designs: [{id,revision}]
accounts/<owner>/projects/<projectId>/history/<jobId>.json
  saved batch editing state, not counters/current optimistic revision
```

The ledger is independent of replaceable/resettable draft fields. Reservations and the
new draft context are durable before worker-visible publication. Duplicate/in-flight
clicks do not consume another attempt. Previous batch snapshots, job artifacts and
candidate-captions files remain associated with their immutable job IDs. The history
picker restores the selected batch's selection/editor state and corrected captions.
Refreshing, resetting the editor, or choosing old history cannot refund attempts.
Changing a source invalidates readiness/current selection but preserves counts/history.
Legacy owned jobs migrate into history/counts; completed legacy analysis can supply a
reusable source. A blocked/corrupt usage ledger fails closed with a safe message.

## STEP01 latest up to 30

The list endpoint no longer depends solely on the usually 15-entry YouTube RSS feed.
It reads the **fixed channel uploads playlist**, deduplicates up to 30 candidate IDs,
and obtains missing exact public titles/publication dates using bounded parallel
metadata requests. Fixed-host HTTPS only, no redirects or caller-supplied URLs,
6 concurrent requests, bounded time and response sizes. Channel/video identity is
verified, future/live/upcoming/invalid metadata is rejected, and results are sorted
newest-first/deduplicated/capped at 30.

Some server IPs receive a playback login gate. Public watch-page primary metadata still
provides title/date/owner without logging in; this safe metadata-only fallback is used.
When the source provides only a calendar day it is encoded as that day at `00:00:00Z`;
no exact upload time is invented. Upstream failure returns only genuine verified
entries (possibly fewer than 30), never filler records. UI shows actual returned count.
The existing title/date/link selection and text-only escaping are preserved.

Remote read-only live metadata evidence: **30 records, 30 unique URLs, 4.02 seconds**,
first publication `2026-11-29T10:59:09+00:00`, last `2025-03-23T00:00:00Z`.

## Verification and limits

* `node --check web/shorts-admin.js` — exits 0.
* `node tests/background_ui.cjs` — existing DOM suite passes, including newly added
  download-first/no-auto-analysis, counters, AI loading/duplicate/polling/errors,
  refresh/no-reapply, delayed request/edit/candidate/caption/project isolation,
  preserved styles/order, latest30 selection, and HTML/text escaping checks.
* `python3 tests/verify_admin.py --ssh` — isolated stdin PHP harness, **1653 assertions**,
  plus builder/source guards. No remote files/production DB are written by this harness.
  Covers 0/1/5/6 usage, missing/invalid/unauthorized input, duplicate requests,
  source_ready gating, immutable batch/source/caption identity, history/reset/source
  change retention, AI authoritative snapshots/result validation/stale guards.

New tests: `tests/ai_design_native.php`, `tests/source_analysis_native.php`,
`tests/latest30_native.php`. Extended existing `background_ui.cjs`, `admin_native.php`,
`wizard_native.php`, and `verify_admin.py` without adding dependencies.
DOM doubles and PHP tests are **not real-browser visual/audio evidence**. Parent must
verify button color/order/loading visually, source-to-analysis workflow, history and
refresh in the deployed application, and combined worker/music/render behavior using
existing licensed assets. No paid AI call or production generation was run here.
