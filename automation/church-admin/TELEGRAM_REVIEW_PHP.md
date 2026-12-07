# Immutable Telegram full-video review: PHP handoff

## Runtime changes

- `web/shorts-telegram-lib.php` is a new CLI bridge helper. Add it to the existing fixed root-owned `/usr/local/lib/sermon-shorts-review/` bundle alongside the existing libraries and updated `cli/review-bridge.php`. The builder copies web assets but intentionally does not install the CLI entry.
- `web/shorts-queue-lib.php` exposes the shared authoritative final-selection/design construction. `web/shorts-queue.php` uses it for browser `finalizeDirect`, retaining its existing guards and optional validated body-preview revision.
- `web/shorts-admin.js`, `web/shorts-panel.html` clarify music selection, per-track listen/delete, selected/muted/missing music, count, collection status and explicit catalogue refresh. Listening does not save a selection. Applying explicitly saves it. Delete confirmation names the track and never removes it optimistically.

No deployment, Telegram send, paid AI, production approval, collection or physical deletion is performed by these changes. Native checks only pass source into the existing isolated PHP fixture runner.

## Frozen commands

The existing fixed CLI bootstrap, site UID, root-owned library integrity and stdin-size checks remain. Existing `scan`, `reserve`, `apply`, `fail` remain compatible.

```
/usr/bin/php /usr/local/lib/sermon-shorts-review/review-bridge.php telegram-snapshot
/usr/bin/php /usr/local/lib/sermon-shorts-review/review-bridge.php telegram-approve
/usr/bin/php /usr/local/lib/sermon-shorts-review/review-bridge.php telegram-reject
```

Snapshot input is exactly `{projectId,id,preparationId}` (each lowercase 32hex). Approve/reject additionally require `reviewHash` (lowercase 64hex). Unknown keys, caller selections and paths are rejected. No HTTP approval endpoint is added.

Snapshot requires the current saved authoritative ready preparation, owned project/job association, current all-candidate captions hash and valid saved selection. It stages only:

```
queue/<id>/telegram-review/<preparationId>/snapshot.json
```

Directory mode 0700; file mode 0600. File schema:

```json
{
  "version": 1,
  "projectId": "<32hex>",
  "id": "<32hex>",
  "preparationId": "<32hex>",
  "reviewHash": "<64hex>",
  "selection": {
    "candidateId": "1",
    "candidateOverrides": [{"id":"1","captions":[],"captionsRevision":0}],
    "captionsRevision": 0,
    "speed": 1.6,
    "backgroundId": "sky",
    "musicId": "none",
    "musicVolume": 0.25,
    "musicStartSeconds": 0,
    "autoUploadYoutube": false,
    "design": {}
  }
}
```

The sample selection is illustrative, not a schema permitting empty captions/design. Actual `selection` is the EXACT immutable production payload: current authoritative captions even at revision zero, saved validated design including candidate settings, optional saved silence removal, and saved boolean `autoUploadYoutube`. It excludes `bodyPreviewRevision` and never manufactures one.

Hash: SHA256 of recursively object-key-sorted compact PHP JSON core `{version,projectId,id,preparationId,selection}`; Unicode and slashes unescaped, list order preserved, `reviewHash` excluded. Backend treats PHP hash as opaque rather than reserializing numbers in Python. Project revision/step bookkeeping is not part of the core. View-only navigation remains stable.

Stdout is only the bounded safe receipt, never snapshot content:

```json
{"state":"snapshot-ready","projectId":"<32hex>","id":"<32hex>","title":"title ≤100 chars","preparationId":"<32hex>","reviewHash":"<64hex>"}
```

States: `snapshot-ready`, `approved`, `rejected`, `stale`. On stale with no valid snapshot/hash, `reviewHash` is an empty string and title is empty; consumers must require `snapshot-ready` plus a valid lowercase64 hash before rendering/sending. Existing bootstrap errors stay `{error:"conflict"|"bridge_rejected"}` with exit 1. The backend reads the private file, renders/sends full preview separately, binds callback to the opaque context/hash and rechecks PHP before delivery/approval. PHP snapshot itself creates no selection, preview, rendering or upload request.

## Mutation safety

Lock order is `queue/music-maintenance/.lock` then the existing shared-account `.drafts/<owner>/.lock`. The backend deletion protocol holds the same library lock first; existing queue/account/automation writer guards and backend reference scanning are unchanged. A missing library lock directory fails closed. New snapshot files contain `musicId` and remain visible to recursive reference scans.

Approve validates the same hash/current design/music/all captions/preparation under both locks, rejects delete/cancel/stale context, then atomically publishes the stored exact `selection` to `queue/<id>/selection.json`, advances the saved project to step4, and writes private `decision.json`. It does not allocate AI/quota/body-preview work. Existing final production consumes that selection. Saved `autoUploadYoutube` is not silently changed.

Reject writes only immutable `decision.json` with state/hash; no draft edits or selection publication. Rejected decisions cannot be reversed. Approved duplicates return the same receipt without a new selection or render. A crash after exact selection publication can resume bookkeeping idempotently; a different preexisting final selection is stale. Changed settings or captions after a video snapshot cannot approve unseen content; a fresh review preparation is required.

## Verification and remaining live proof

`python3 tests/verify_admin.py --ssh` runs PHP via stdin only, using the existing authorized runner and isolated memory filesystem (no production DB/files). Latest run passed 2,438 PHP assertions, including new `tests/telegram_native.php` and actual music GET/POST auth/CSRF/catalogue/queue checks in `tests/music_maintenance_native.php`. It covers normal/missing/invalid, cross-project/owner/hash, stale edits/captions/music/delete/cancel, view navigation, reject, exact approval boundary, duplicate/crash recovery and no AI-spend changes.

`env -u NODE_OPTIONS node --check web/shorts-admin.js` and all `tests/*_ui.cjs` pass with the existing DOM/audio doubles. The music cases exercise the actual app script, endpoint URL, restored selection/manual volume, explicit listen, confirmed CSRF delete, queue status, refreshed count, missing selected track, malformed catalogue retention and mute labels. Doubles do NOT establish decoder audibility or browser appearance.

Parent owns deployment, real browser screenshot/audio checks, actual curated licensed music import, Telegram send/callback integration and any user-approved live finalization. No evidence here establishes that the user's saved track files were missing; production diagnosis provided 50 verified tracks. Candidate/source review previews are not proof of final mixed BGM. The saved selection → authenticated `/DKEngine/shorts-music.php?id=<musicId>` path is preserved and visibly inspectable through per-track Listen.
