# Explicit final rendering and private YouTube uploads

## Browser/final contract

Opening STEP04 is a browser sequence preview, not a renderer job. Do not create
`selection.json`, a body-preview request, or a final render merely by entering it.
On the explicit final action, write the immutable selection with the saved
speed/silence/background/music/design and authoritative `candidateOverrides`
(including `captionsRevision`), plus an explicit boolean `autoUploadYoutube`.

`bodyPreviewRevision` is optional. Omit it for browser-only previews: the worker
renders directly from the saved settings and snapshotted corrected captions. If
supplied, the existing strict ready/revision/fingerprint match remains mandatory.
Missing or stale authoritative corrected captions fail before the selection is
snapshotted; omitting the preview revision does **not** bypass that protection.
No new direct-render flag is required. Legacy explicit body previews still work.

## Private OAuth contract (not provisioned by this change)

Fixed directory, outside htdocs/Git:

```
/home/xn--9d0b27ilqohhkr7l/youtube-oauth/
  config.json
  tokens.json
  .lock
```

The site parent/operator provisions the directory and files. The directory must
not be group/world writable (0700 recommended); JSON files and stable `.lock`
must be regular, non-symlink, single-link mode **0600** files owned by the site
account. Never put these in a repository, public status, logs, command arguments,
or backups exposed through htdocs. The privileged worker reads them directly;
the sandboxed renderer receives none of them.

`config.json` fields:

- `client_id`, `client_secret`, `redirect_uri` (the exact registered HTTPS callback)
- `expected_channel_id` (the intended `UC…` channel ID)

`tokens.json` fields:

- `refresh_token` (required for durable readiness)
- `access_token` (string; empty is allowed when refresh is available)
- `expires_at` (**absolute Unix epoch seconds**, not a lifetime)
- `channel_id` (must match `expected_channel_id`), `channel_title`

PHP owns OAuth connect/disconnect, consent/state/PKCE/callback validation, and
initial channel selection. Request offline access and both
`https://www.googleapis.com/auth/youtube.upload` and
`https://www.googleapis.com/auth/youtube.readonly` (or an intentionally broader
compatible grant). The latter is used for `channels.list(mine=true)` verification.
The worker never opens an OAuth browser or handles an authorization code.

Both PHP and Python must `flock(LOCK_EX)` the **same stable `.lock` inode** around
credential reading, refreshing/replacing, connecting, or disconnecting. Do not
replace/delete the lock file on disconnect. Write tokens through a same-directory
temporary file with mode0600, fsync, atomic replace and directory fsync. Python
preserves token owner/group. It uses a nonblocking lock; a busy credential store
fails closed for that tick. PHP should handle contention visibly rather than
race a refresh. The lock is held for one bounded upload transaction (verification,
optional initialization, status probe, at most one 8 MiB chunk; each HTTPS socket
has a 30-second timeout), so a disconnect may need to retry while work is in flight.
A disconnect prevents subsequent transactions; it cannot recall already accepted
bytes/video creation in a request that was already in flight.

## Network/security behavior

- Refresh: fixed `https://oauth2.googleapis.com/token` only.
- Channel verification: fixed
  `https://www.googleapis.com/youtube/v3/channels?part=id,snippet&mine=true`.
- Initial insert: fixed
  `https://www.googleapis.com/upload/youtube/v3/videos?uploadType=resumable&part=snippet,status`.
- A resumable Location must be HTTPS, exact `www.googleapis.com` or
  `youtube.googleapis.com`, path `/upload/youtube/v3/videos`, with no userinfo,
  fragment, control characters, alternate port or other host/path. URLs and
  response bodies have finite size limits. Redirects are **not followed**.
- Python verifies the actual authenticated channel before each transaction and
  binds the receipt to that channel. Config/token identity alone is insufficient.
- Every insert explicitly supplies `status.privacyStatus = private`. There is no
  publication/update-to-public path. An uploaded response must itself confirm
  a valid video ID and `privacyStatus=private`.
- Provider bodies, OAuth values and resumable session URLs are never copied to
  browser status/errors. Error codes are fixed/sanitized. Receipts are private.

## Durable status, resume, migration, deletion

A newly created immutable selection with **literal boolean true** opt-in gets
`youtube-upload.intent.json` containing integration version and the selection
SHA-256. Existing snapshots/outputs are **not enrolled**, even if they already
contain `autoUploadYoutube: true`. Clone/re-edit does not copy this intent or any
upload receipts. A clone can upload only after its own explicit new final choice.
There is no automatic migration/backfill or CLI to upload old outputs. Do not
manually manufacture/delete intents or receipts to force retries.

Each final output has private `youtube-upload.receipt.json`, retained with the
renderer job (for multi-output jobs, in each child output directory). It binds the
immutable selection, file hash/size, verified channel, resumable URL and result.
A completed rendering job is revisited by the queue for uploads; rendering remains
`completed` regardless of upload errors. Status fields are `disabled`,
`not_configured`, `pending`, `uploading`, `uploaded`, or `failed`, always private.
Multi-output status is aggregated and per-result progress is stored. Success
includes `videoId`, `url`, `uploadedAt`; safe failures include `errorCode` and, if
retryable, an absolute `retryAt`. Capability `youtubeUploadConfigured` defaults
false and requires structurally valid, permission-safe matching config/tokens.
It is local readiness, not a guarantee a remote grant has not since been revoked.

Before the first insert, an `initiating` receipt is fsynced. If its Location is
lost or the process dies before recording it, retry is terminal/ambiguous: **never
blindly insert again**. With a recorded session, each subsequent attempt first
queries server status using `Content-Range: bytes */TOTAL`. Only the acknowledged
next byte is sent; at most one 8 MiB chunk is transferred per queue tick. A final
response lost in transit is recovered via that same status query, not a new video.
Known transient failures have bounded backoff/attempts. An expired session
(404/410), unsafe response, or uncertain completion is terminal; no replacement
insert is generated automatically. An operator must reconcile ambiguous failures
in the expected YouTube channel; there is deliberately no automatic duplicate-risk
"start over" action.

Only a valid renderer completion and its matching final media (local or retained
review copy) can upload. Deletion/cancellation/tombstones and file removal or
mutation are checked before every network step/chunk. Upload receipts do not
extend review retention, recreate deleted reviews, or republish project status
after deletion. Deleting a local project/review does **not** delete a video already
accepted privately by YouTube; no remote deletion/publication is automated.

## Deployment handoff

Integration installed the matching PHP/runtime modules and the optional
`deploy/youtube-upload.conf` service drop-in. The fixed OAuth directory is
site-owned mode0700, with a mode0600 config containing empty client credentials.
No OAuth tokens or Google account connection were created. Both public and
backend Nginx exact callback locations suppress query-bearing logs; a sentinel
callback test confirmed absence from the checked logs. Invalid callbacks and
unauthenticated status return 400/401; private config URLs return 404.
Live Google consent and private upload remain unverified.

The implementation handoff below describes prerequisites for other installations.

Changed runtime modules to ship together from this work:

- `youtube_oauth.py`, `youtube_upload.py` (new; root queue code, no third-party packages)
- `caption_correction.py` (new; renderer-side analysis code; see `CAPTION_CORRECTION.md`)
- `queue_worker.py`, `pipeline_queue.py`, `candidate_pipeline.py`
- `candidate_captions.py`, `source_analysis.py`, `project_lifecycle.py`

Existing entry points remain `deploy/queue_entry.py` and
`deploy/pipeline_entry.py`; no new entry point or installer dependency is needed.
The existing `deploy/sermon-shorts-queue.service` template currently restricts
address families to `AF_UNIX`. Before enabling real upload, the operator must
allow `AF_INET AF_INET6` for the **root queue service**, and add the exact private
OAuth directory to its `ReadWritePaths` (tokens and `.lock` are written). Keep the
renderer sandbox's `PrivateNetwork=yes` and its existing no-credential separation;
rendering itself needs no network. Ensure root's installed module directory has
all modules above and the site can lock/write its private OAuth files. This change
does not edit deployed units, create credentials, install packages, or call paid
services. Coordinate PHP callback/UI files with the church-admin change.

Offline verification uses native unittest mocks, never Google/OAuth credentials:
`python3 -m unittest test_youtube_upload test_caption_correction -q`.
Live consent, refresh, actual channel authorization, sandbox connectivity and
private YouTube upload remain **unverified** until the operator explicitly tests
them after deployment.

Official documentation consulted 2026-04-03:

- [Resumable upload protocol](https://developers.google.com/youtube/v3/guides/using_resumable_upload_protocol)
- [videos.insert](https://developers.google.com/youtube/v3/docs/videos/insert):
  the current English method page documents the dedicated **Video Uploads**
  quota bucket: **1 unit per call**, default **100 uploads/day** and
  **100/minute/project**; `youtube.upload` scope. Check the actual project's
  granted quotas/restrictions before enabling (older docs used different units).
- [channels.list](https://developers.google.com/youtube/v3/docs/channels/list):
  `mine=true` authenticated-channel check, **1 quota unit** per list request.
- [Web-server OAuth / offline access](https://developers.google.com/identity/protocols/oauth2/web-server#offline)
