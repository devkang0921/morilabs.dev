# Server-owned review preparation: PHP/UI integration

**Latest extension:** see `TELEGRAM_REVIEW_PHP.md` for the immutable full-video review snapshot and explicit Telegram approval-to-final-production bridge. Preparation itself still cannot finalize; the new human approval command can. That document supersedes the historical manual-browser-only boundary and hard-disabled deletion notes below. Current music deletion requires the existing backend capability and full shared-lock/reference-scan protocol; this UI/bridge change does not weaken either.

No deployment, credentials, paid AI calls, Telegram delivery or actual music collection/deletion were performed by this implementation. This document is an install/test handoff, not an automatic migration. Existing historical projects do not opt in.

## Runtime files

HTTP document-root `DKEngine/` changed/new files:

- `web/shorts-queue.php`
- `web/shorts-queue-lib.php`
- `web/shorts-projects-lib.php`
- **new** `web/shorts-preparation-lib.php`
- `web/shorts-admin.js`
- `web/shorts-panel.html` (the builder also embeds this in generated `admin.php`)
- **new** `web/shorts-music-library.php`
- **new** `web/shorts-music-maintenance-lib.php`

Keep existing `admin-auth.php`, `shorts-lib.php`, `shorts-settings-lib.php`, music/media endpoints and assets. `build_admin_patch.py` copies all web PHP/JS/HTML; it intentionally does NOT publish the CLI entry.

Install this separate fixed, root-owned directory outside the document root:

```
/usr/local/lib/sermon-shorts-review/                 root:root 0755
  review-bridge.php                                 root:root 0644 (from cli/)
  shorts-lib.php                                    root:root 0644 (from web/)
  shorts-queue-lib.php                              root:root 0644
  shorts-projects-lib.php                           root:root 0644
  shorts-preparation-lib.php                        root:root 0644
  shorts-settings-lib.php                          root:root 0644
```

Use `/usr/bin/php`, invoked **as the existing site UID**, by the backend worker's fixed argv/subprocess implementation. No shell, user-selected executable/path, extra privileges, HTTP action or credentials. The entry checks CLI SAPI, exact directory, real path/no symlink, root ownership/non-writable directory and files, nonroot effective UID and matching ownership of the fixed queue root. PHP needs existing mbstring/JSON plus POSIX for effective UID. No new package/runtime dependencies.

The fixed queue root remains `/home/xn--9d0b27ilqohhkr7l/shorts-queue`. Project storage is ALREADY inside it:

```
.drafts/<sha256('church-shorts-shared-v1')>/.lock
.drafts/<same>/projects/<projectId>/draft.json
.drafts/<same>/projects/<projectId>/usage.json
<jobId>/ai-design/<preparationId>/request.json
```

All bridge mutations use the same stable account `.lock` as the authenticated HTTP project API, the same owner resolver and durable usage ledger. Do not grant all-owner bypass or reset quota files. Existing worker sandbox `ReadWritePaths` for the queue root covers the draft store. Library files are read-only to the worker/site UID.

## Frozen CLI contract

```
/usr/bin/php /usr/local/lib/sermon-shorts-review/review-bridge.php scan
/usr/bin/php /usr/local/lib/sermon-shorts-review/review-bridge.php reserve
/usr/bin/php /usr/local/lib/sermon-shorts-review/review-bridge.php apply
/usr/bin/php /usr/local/lib/sermon-shorts-review/review-bridge.php fail
```

`scan` has no input. Every mutation accepts one JSON object on stdin (maximum 4096 bytes), no unknown keys:

```json
{"projectId":"<32 lowercase hex>","id":"<job 32hex>","preparationId":"<32hex>","candidateId":"2"}
```

`candidateId` is required only for `reserve`, omitted for `apply`. `fail` substitutes `error` with `recommendation_failed` or `design_failed`. An old preparationId must not be retried against a new preparation; it is rejected with conflict. Candidate IDs come from actual authoritative job candidates, never arbitrary path components.

Mutation output is the receipt directly (not an `item` wrapper):

```json
{"state":"design","projectId":"<32hex>","id":"<32hex>","title":"설교 제목","preparationId":"<32hex>"}
```

`scan` returns `{ "items": [receipt, ...] }`, at most 256 receipts and 60,000 encoded bytes. States: `analysis`, `recommendation`, `design`, `ready`, `failed`, `stale`, `cancelled`. No owner IDs, captions, paths, credentials or exception messages are emitted. CLI error stdout is only `{"error":"conflict"}` or `{"error":"bridge_rejected"}`, exit 1.

The **design revision equals preparationId**. Rank from the existing corrected candidate snapshots (`<jobId>/candidate-captions/<candidate>.json`) and underlying transcript using the backend's existing authority. Reserve checks all three candidates, all saved editable context and project revision again under lock. A rank failure calls `fail`; existing AI-design worker failures are also detected by scan. `apply` rechecks all guards, calls the same HTTP apply helper, and writes the applied draft plus ready state **in one atomic save**. Only the durable `ready` receipt permits ready-for-review Telegram. Durable `failed` supports a separate failure notification; stale/cancelled never mean ready. The backend owns notification deduplication/delivery.

## Explicit authorization and manual-final boundary

- New UI **AI 분석·검수 준비** submits existing authenticated/CSRF `action=analyze` with `prepareReview=true`, `projectId`, `projectRevision`, and the saved form context. It retains download-source reuse and existing analysis ledger, max 5/project.
- Existing download request stays `downloadSource` without preparation opt-in. Historic drafts are inert on scan/install/reload.
- Current-project regeneration is an explicit authenticated POST to `shorts-queue.php`:

```
action=startPreparation
csrf=<current authenticated CSRF>
projectId=<owned project>
projectRevision=<current durable revision>
id=<current analyzed job>
candidateId=<currently chosen candidate, OPTIONAL>
resetEndingStyle=true    # OPTIONAL; use for the requested current regeneration
```

With explicit candidateId, retain that candidate/corrections and reserve design immediately; without it, AI chooses ONE recommendation. A lost-response retry with the same original revision/candidate returns the same preparation, never another paid attempt. `resetEndingStyle` is applied only after a successful context-guarded design result, not at start.

`action=cancelPreparation` requires authenticated CSRF + projectId/current projectRevision. It prevents further automatic apply; it does not refund prior paid work or kill unrelated jobs. Explicit retry starts a new receipt and consumes an existing design quota slot. Quotas are shared with the manual AI button; no reset or separate allowance.

No preparation path publishes `selection.json`, manufactures `bodyPreviewRevision`, renders, uploads, or invokes finalization. Pending preparation blocks even an explicit final POST until completion/cancellation. Human final checking and the existing explicit final-render action remain mandatory. `autoUploadYoutube=false` is persisted for this flow. The explicit existing AI automation/design button remains available outside pending preparation.

Safe review URL: `admin.php?projectId=<32hex>` (`project`/`shortsProject` aliases accepted). The browser sanitizes the ID and resolves it through the authenticated owned-project GET. Clean editors restore new server revisions; unsaved edits or open editing dialogs are never overwritten. Browser polling is for display only, not orchestration or application.

## Style, text and preview audio

- New project default font: `nanum-barun-gothic`; existing explicit fonts are kept.
- Exact default/missing church header: `라이트하우스 순천 더교회`; explicit saved names remain unchanged.
- New/accepted AI ending alignment: left; legacy missing alignment: center. Width 920/x80 at 1080px.
- New ending body default: 65. New AI endings use a common result background. Explicit saved per-ending sizes/backgrounds survive unless `resetEndingStyle=true`; that reset also sets endingFontIds to Barun Gothic without replacing explicitly chosen body/global fonts.
- Ending overlay **0.45**; intro overlay **0.58** unchanged.
- AI ending BODY sentences receive idempotent `\n\n` paragraph spacing after title/body separation. Manual text and timed captions are not reformatted. Post-format combined title/body/newlines must fit 300 Unicode characters; overflow fails safely instead of truncating.
- Sequence speech uses a separate GainNode envelope: .08s fade-in/.15s fade-out in **output** time after selected playback speed, no trimming/seeking/normalization change. Unsupported/blocked WebAudio retains native speech (fade not guaranteed in that fallback).
- BGM has no forced seek at natural intro/body/ending transitions or pause/resume. Explicit seek/restart alone updates position; loop, normalization, volume, buffering pause and cleanup remain. DOM/audio doubles do not prove actual decoder sound or browser appearance.

## Parent-owned music backend integration boundary

Authenticated `shorts-music-library.php` GET/POST uses existing session/CSRF, never a user URL or shell. New UI includes confirmed delete, **더 다운받기**, status/failure, duplicate prevention and catalog refresh while retaining selected track/manual volume.

**Collection is disabled unless `capabilities.json.musicMaintenanceConfigured === true`. Physical delete publication is deliberately HARD disabled (`deletionConfigured:false`) until the parent proves the full writer-lock invariant. Do not flip a capability to bypass this hard gate.**

Fixed shared advisory flock:

```
SHORTS_QUEUE_ROOT/music-maintenance/.lock
```

On explicit collect, PHP takes that lock and atomically publishes:

```
music-maintenance/<revision>/request.json
music-maintenance/active.json
```

Both contain exactly `{"revision":"<32hex>","action":"collect","limit":3}`. An existing queued/processing operation or same revision is returned instead of publishing twice. Request revision is browser-generated cryptographic 32hex; no URL/command arguments accepted. Backend owns bounded fixed-approved CC0 provider collection, license evidence, decode verification, safe catalog publication and true readiness capability.

Worker writes per-revision `status.json`:

```json
{"status":"queued|processing|completed|failed"}
```

Optional backend `error` is not echoed verbatim; API supplies a safe failure label. Refresh `capabilities.json.music` only after successful verified files/catalog publication. API response includes `{configured,deletionConfigured,operation:{revision,action,status,error?},items:[...]}`. Never report deleted before actual verified backend success.

The reserved future delete request shape is `{revision,action:"delete",musicId}`; current PHP deliberately cannot publish it. PHP preflight recursively checks **all owners** under queue root (including `.drafts`, retained job/history requests and final selection/snapshots) plus `SHORTS_ROOT` completed reviews. Nested `musicId` references anywhere block; malformed/unreadable/oversized JSON, missing directories, symlinks or scan budget exhaustion block as unknown. This is NOT a claim that PHP sees private backend jobs/runs.

Parent must additionally check private backend jobs/runs, immutable render snapshots, active automation, queued designs and completed-reedit dependencies using actual backend roots. Backend must recheck references independently immediately before deletion under the same library lock. Every path publishing a music reference (draft save, AI apply, selections/final snapshots, automation) must acquire that library lock and validate current catalog/asset. Proposed consistent ordering: library lock before existing project/queue locks; audit all paths to avoid lock inversion. Until implemented/verified, deletion stays unavailable even for an apparently unused track. Current fail-closed behavior is safe under concurrent saves, but is NOT a live race-free deletion implementation.

## Native verification

Local (no network/runtime dependencies):

```
NODE_OPTIONS= node --check web/shorts-admin.js
for file in tests/*_ui.cjs; do NODE_OPTIONS= node "$file" || exit; done
python3 -m py_compile tests/verify_admin.py
```

`NODE_OPTIONS=` avoids this environment's unrelated external preload. All Node suites include `tests/preparation_ui.cjs`, which reuses the existing exported DOM harness. Node tests cover deep links, server-ready restore, no browser apply/final, stale local edits, terminal retry, font/church defaults, collection/confirmation/error/volume preservation and speech/BGM boundaries.

Parent-authorized existing PHP runner:

```
python3 tests/verify_admin.py --ssh
```

It syntax-checks all web PHP, and runs existing memory-filesystem native endpoint suites, now including `tests/preparation_native.php` and `tests/music_maintenance_native.php`. It performs no live AI or production project mutation. This child did NOT run SSH because the required key is outside the assigned workspace and PHP is absent locally. Parent must run it (the payload also lints the separate CLI entry and tests its HTTP/wrong-install rejection) and perform real browser/audio checks. New native cases cover explicit opt-in/source reuse, browser-closed transitions/reserve/apply, auth/CSRF/invalid input, duplicate retries/quota5, stale all-caption/edit/source/replacement/delete/cancel, no final/render/upload, style reset, and fail-closed music reference/deduplication cases.
