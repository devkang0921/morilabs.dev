# Private Telegram project review / approval gate

This feature is **off by default**. It prepares an actual private MP4 from a saved
project, not a link or a final production artifact. Nothing in the new Python
worker publishes `selection.json`, invokes the final renderer, or enrolls uploads.
Only a validated human callback calls the site's fixed PHP approval command; the
existing final queue then does normal production and the saved upload opt-in.

## Frozen site bridge (unchanged contract)

Run as the configured site UID, with fixed argv:

```
/usr/bin/php /usr/local/lib/sermon-shorts-review/review-bridge.php telegram-snapshot
/usr/bin/php /usr/local/lib/sermon-shorts-review/review-bridge.php telegram-approve
/usr/bin/php /usr/local/lib/sermon-shorts-review/review-bridge.php telegram-reject
```

JSON stdin is `{projectId,id,preparationId}`. Approve/reject additionally require
`reviewHash` (lowercase 64 hex). Stdout is **only**
`{state,projectId,id,title,preparationId,reviewHash}`, with states
`snapshot-ready`, `approved`, `rejected`, or `stale`.

The site publishes its immutable snapshot at
`shorts-queue/<id>/telegram-review/<preparationId>/snapshot.json`:

```
{version:1,projectId,id,preparationId,reviewHash,selection:<exact final selection>}
```

The selection includes authoritative design/storyboard, corrected caption
`candidateOverrides`, speed/silence, body/slide fonts, intro/endings, music ID,
start/volume, and upload opt-in. PHP owns the canonical hash and lock-protected
saved-content/caption checks; Python does **not** recompute PHP numeric encoding.
Snapshot never creates `selection.json`. Approve revalidates unchanged content
and publishes that exact selection idempotently. Reject does not publish final
selection. The common lock order is library `music-maintenance/.lock`, then
account `.lock`; retain all existing queue/publication protections.

## Bounded renderer and durable state

* `review_preparation.process()` only enqueues newly ready projects; no rendering,
  HTTP calls, global-lock waiting loop, or final output happens in that stage.
* A separate finite observer starts one unique transient unit, without `--wait`
  or shared-unit kill commands. CPU 150%, RAM 3 GB, no swap, TasksMax 64,
  20-minute runtime bound, private network namespace, low CPU/I/O priority.
* Inputs, original SRT text, corrected captions and completed body-preview timing
  are frozen in `JOBS/<id>/telegram-review/<preparationId>/input.json`. Retained
  local source media is reused under the native project execution guard.
  No transcription, paid API calls or source download can run in the networkless
  render unit. Existing native `final_manifest` and `render` helpers are reused.
* Storyboard/font geometry and encoded output both remain **1080×1920**. Bounded H.264 bitrate, AAC, MP4 faststart; encoded dimensions,
  duration, byte size and SHA256 are verified. Video must be **under 49,000,000
  bytes**. There is no `.completion.json`, no final retention timestamp, no final
  queue copy and no review-site publication. `renderPurpose=telegram-review` is
  recorded separately.
* `sendVideo` sends the actual MP4 with exactly `[승인하고 제작]`,
  `[배경음악 변경]`, `[이 배경음악 제거하고 변경]`.
  Legacy reject callbacks remain guarded for older messages; no new main reject button exists.
  Opaque random callback mappings are durable; callback data is 37 ASCII bytes,
  not project IDs or a forgeable hash.
* `telegram-reviews.json` and `telegram-review-consumer.json` reside in the
  existing private automation state root. `.telegram-review-consumer.lock` is
  nonblocking and shared by enqueue and consumer. Atomic fsynced writes use that
  lock, not the long-running global automation/music lock.
* Each send has a write-ahead receipt. A crash/timeout/invalid response after an
  attempted send becomes `delivery-unknown`; it is **never retried**. Telegram
  lacks a sendVideo client idempotency key. Approval intent can be recovered via
  the idempotent PHP command. Confirmation, final render outcome and upload
  outcome notifications each have independent once-only durable receipts.
  Authorized button events send a durable chat acknowledgement before bridge work;
  stale, missing-alternative, cancellation and uncertain outcomes also receive chat
  responses. Event-ID receipts prevent duplicate delivery on replay.
* Before sending and approving, the site snapshot must still match saved content.
  Edited/deleted/stale/expired projects are not approved. Callbacks require exact
  chat, sender, bot, original video identity and message ID, an unedited accessible
  message, and a 48-hour live review. Only our own successfully receipted keyboard
  edit timestamps are accepted; caption/entities must still match the original.
  Ambiguous keyboard edits block callbacks until an explicit maintenance refresh.
  Private chat requires `from.id == chat.id`.
  Groups require explicit configured approver IDs; no implicit group approval.

## Automatic music replacement and exclusion (PHP integration contract)

Two additional fixed helper verbs use the same site UID, stdin transport, 15-second
bound, maximum 65,536-byte response, and exact-schema validation:

* `telegram-music-list`: stdin is `{projectId,id,preparationId,reviewHash}`.
  Stdout is the six existing receipt fields plus **only** `tracks` and `musicId`.
  `state` is `snapshot-ready` or `stale`; `tracks` is an array of at most 500
  `{id,label}` objects, with unique verified local catalog IDs. Labels are nonempty,
  at most 120 characters, without ASCII control characters. IDs match
  `[A-Za-z0-9][A-Za-z0-9_-]{0,99}`. No paths, URLs, downloads or client-owned metadata.
  Current `musicId` is a catalog ID or the string `none`. `none` is not a track row.
  A stale receipt still includes `tracks:[]` and `musicId:"none"`.
* `telegram-music-change`: stdin is
  `{projectId,id,preparationId,reviewHash,musicId,requestId,expiresAt}` with optional
  `excludeMusicId`. Absent keeps legacy callers compatible, including explicit
  `musicId:"none"`; the new Telegram buttons never automatically choose `none`.
  If supplied, `excludeMusicId` must be a non-`none` catalog ID exactly matching
  the current saved track and different from the replacement. `requestId` is 32 lowercase hex digits;
  `expiresAt` is a positive integer Unix timestamp copied from the original review.
  Successful stdout is the six existing receipt fields with `state:"music-changed"`
  and **only** one extra key, `replacement`:
  `{projectId:<same>,id:<same>,preparationId:<fresh 32hex>,state:"ready",title:<string>}`.
  Receipt identity and `reviewHash` refer to the OLD review. A rejected/stale/expired
  mutation returns `state:"stale",replacement:null`, with the old identity/hash.

PHP is authoritative: under the established library/account locks, revalidate
saved draft, captions, preparation, old review hash, deletion/approval state,
expiry, and the selected current verified local music asset. Reject unsafe,
removed, missing or invalid assets; do not silently select another track. Persist
request ID + exact payload + result durably. Replay a committed identical receipt
**before** stale/expiry checks, and reject request-ID reuse with differing input.
If no committed result exists and the supplied original expiry has passed, return
stale without mutation. Existing server-side expiry protections remain in force.
Mutation and replacement-preparation publication must be recoverable as one
idempotent operation: invalidate old approval, save only the chosen music change,
reuse completed AI/design/body/caption artifacts, and publish a new ready
preparation/snapshot through the existing workflow. Do not create final selection,
request AI, download audio, render a final video or implicitly approve.

The main buttons are exactly **승인하고 제작**, **배경음악 변경**, and
**이 배경음악 제거하고 변경**. Ordinary change immediately selects the first
eligible alternative from PHP's ranked list, with no chooser. The last button
opens an explicit removal confirmation/cancel keyboard. Confirmation means
**globally exclude from future automatic selection/list**, not delete audio.
Its opaque callbacks remain sender-bound and verify the original chat/bot/video/
message and saved snapshot; cancel restores the three-button keyboard.

PHP durably commits exclusion and draft replacement together under the library
lock, with recovery/replay intent. The shared ledger is
`queue/music-maintenance/excluded.json`, exactly
`{"version":1,"excluded":["sorted-unique-music-ids"]}`. Python reads each atomic
ledger afresh (including cached catalog processes); malformed ledgers fail closed.
Exclusion does not affect full `tracks()`, saved approval, or audio rendering.
Physical deletion remains exclusively in the existing reference-safe maintenance
path; this flow never unlinks media.

Eligible automatic tracks require license/evidence/content-hash verification,
a file-hash-bound native decode report with positive duration, and descriptive
metadata (not title/ID) identifying piano/ambient plus warm/gentle/hopeful/peaceful
or similarly positive mood. Sad/dark/dramatic/vocal/percussive/retro categories
and tempos above 120 BPM are rejected conservatively. Rank prefers curated
`cc0-jb-`, then modern/contemporary, warm/hopeful/uplifting, piano, and stable ID.
This is metadata-based suitability, not an unverifiable claim of audition.
Python public catalogs and AI catalogs also apply the exclusion/suitability gate.

The per-review durable history follows each replacement, avoiding the current
and every already-used track. No eligible alternative produces an explicit
failure and preserves settings (and does not exclude anything). Mutation intent,
including optional exclusion ID, is persisted before PHP. Lost results/restarts
replay exactly that request; the fresh preparation is enqueued atomically with
invalidation of the old local review. Normal bounded immutable rendering and
once-only delivery apply; only approval of the new review authorizes production.
Existing deployed legacy chooser callbacks cannot select a track in this flow.

### Explicit pending-keyboard maintenance (parent/operator only)

With the existing private service environment loaded, the installed entry supports:

```
/usr/bin/python3 -I /usr/local/lib/sermon-shorts-review/telegram_review_entry.py --refresh-keyboard <32hex-project-id>
```

This takes the existing consumer lock, checks feature/consumer/webhook guards,
requires exactly one unexpired pending review in the configured chat, and verifies
its authoritative unchanged snapshot. It rotates opaque baseline callbacks and
edits **that original video's keyboard only**. It does not poll updates, send or
resend a video, launch a renderer, approve, mutate music or alter final selection.
The edit response must retain the bot/video/message identity and exact original
caption. `keyboard-updated` is the confirmed result; `keyboard-unknown` fails closed.
A stale, expired, deleted, already approved or nonunique pending review is not
updated. Parent may use this for the existing pending message 14 only after PHP
integration/QA; no live maintenance was executed during implementation.

## Consumer safety and activation

Existing credentials stay only in `/etc/sermon-shorts/automation.env` (0600).
Do not put a token in argv, repository, QA output, URLs in logs, or new files.
The service also reads existing `ai.env` for the identical private media-root
configuration; the render unit has no network.

Before enabling, the **parent/operator** must inspect the existing bot's webhook
and all possible getUpdates consumers, including other machines. The worker
cannot prove the absence of a remote consumer. Set these only after that audit:

```
SERMON_TELEGRAM_REVIEW_ENABLED=1
SERMON_TELEGRAM_REVIEW_CONSUMER_CONFIRMED=1
```

The existing `SERMON_AUTOMATION_TELEGRAM_TOKEN` and
`SERMON_AUTOMATION_TELEGRAM_CHAT_ID` are reused. For a group, also set comma-separated
positive `SERMON_TELEGRAM_REVIEW_APPROVER_IDS`. Do not create a replacement bot.

Each tick calls `getWebhookInfo` before `getUpdates`. Any nonempty webhook or a
409 consumer conflict latches `consumer_conflict`, without sending videos or
approving. **No deleteWebhook/setWebhook call exists.** Conflict recovery is an
explicit operator action only after re-auditing ownership: stop this timer, retain
its offset and review ledger, remove only the private consumer receipt's
`conflict` field atomically, then restart. Never erase the offset/mappings to
resolve a conflict. getUpdates uses timeout 0, limit 10, callback queries only,
and persists each processed update offset after durable action intent.

Legacy ready projects/ready notification receipts are not bulk resent. To enqueue
exactly one currently ready project, run the installed entry with the service's
private environment loaded, **not** a token on the command line:

```
/usr/bin/python3 -I /usr/local/lib/sermon-shorts-review/telegram_review_entry.py --enqueue-current <32hex-project-id>
```

The same preparation is idempotent, including unknown delivery. An uncertain send
must be investigated, not reset or blindly retried. A genuinely revised project
needs a new preparation ID/snapshot through the existing site workflow.

## Exact deployment set / QA handoff

No deployment, real messages, approval, uploads, downloads or userdata mutations
were performed by this implementation task.

Install these source modules root-owned into `/usr/local/lib/sermon-shorts-review`:

* `telegram_review.py`, `telegram_review_render.py` (new)
* `review_preparation.py`, `candidate_pipeline.py`, `render.py` (updated)
* `music_maintenance.py`, `collect_music.py`, `music_catalog.py` (updated music work)
* `curated_music.py` (creator-hosted fixed CC0 shortlist)
* `pipeline_queue.py` (explicit Telegram review capability)
* `deploy/telegram_review_entry.py` → `telegram_review_entry.py` (new)
* `deploy/telegram_review_render_entry.py` → `telegram_review_render_entry.py` (new)

Install `deploy/sermon-shorts-telegram-review.service` and `.timer` in
`/etc/systemd/system`, daemon-reload, and enable only after the preflight audit.
Existing Python dependencies/native fonts/FFmpeg are unchanged. Consumer service
needs existing automation-state, queue and private-jobs write paths; render units
write only their job directory and the existing `/home/ubuntu/.sermon-shorts-render.lock`
file. Provision that regular ubuntu-owned lock before starting units. The
root-owned `/etc/sermon-shorts/telegram-review.enabled` marker publishes
`telegramReviewConfigured` for the authenticated STEP04 send button; create it
only after the consumer audit. Existing music capability markers remain unchanged.
Deploy the peer's PHP bridge/account-lock changes at the same time.

`sendTelegramReview` enrolls current saved edits without another AI request. Its
private `queue/<id>/telegram-review-request.json` must match the bridge's exact
project/job/preparation identity. This explicit marker allows the observer to
enqueue a ready receipt; an unmarked historic ready receipt is still not sent.

Offline contract checks (all network/AI/production boundaries mocked):

```
python3 -m unittest test_telegram_review test_review_preparation test_candidate_pipeline test_render_execution test_music_reliability test_music_maintenance test_music_processing -q
python3 -m unittest test_final_caption_contract test_caption_timing test_body_edit test_body_fonts test_storyboard test_audio_loudness -q
```

Parent/native QA must additionally run the PHP bridge fixtures under the site UID,
then render a disposable saved-project snapshot on Linux with installed FFmpeg
and fonts, before any real send. Verify ffprobe 720×1280 and expected native timing,
file size <49 MB, intro/body/endings/corrected captions/speed/fonts/BGM, no final
selection/completion artifacts before approval, exact one selection after a
mocked authorized approval, and final/upload notices. A test encoder's command
assertions do **not** prove visual/video playback quality. The local task host
has no ffmpeg/ffprobe, so actual encoding remains parent/native QA.

## Official API limits checked

* https://core.telegram.org/bots/api/methods/sendvideo.md — MPEG4 video, currently
  50 MB public Bot API upload limit (checked 2026-08-07).
* https://core.telegram.org/bots/api/types/inlinekeyboardbutton.md — callback_data
  1–64 bytes.
* https://core.telegram.org/bots/api/methods/getupdates.md — durable offset and
  getUpdates/webhook mutual exclusion.
