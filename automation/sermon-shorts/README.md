# Sermon shorts: private admin review

See [AI_PIPELINE.md](AI_PIPELINE.md) for the implemented external-AI three-preview
workflow, safe provider configuration, public YouTube intake, cached music and
attribution, immutable selection, progress contract, and integration limitations.

Local implementation; these changes have **not been deployed**. Existing Sunday
collection/Telegram automation is unchanged. Explicit opt-in private YouTube uploads
are implemented; there is no public-publication step. See [YOUTUBE_UPLOAD.md](YOUTUBE_UPLOAD.md)
for browser-only STEP04/direct-final behavior, private OAuth, safe resumable upload,
migration and exact deployment files. See [CAPTION_CORRECTION.md](CAPTION_CORRECTION.md)
for internal conservative ASR correction and cache-only regeneration contracts.
Completed shorts are handed to the existing authenticated church
admin, not served from the public document root.

## New production flow

1. In the admin shorts tab, optionally save an ending message for **new jobs**.
   Saving a message does not start a render or alter an existing completed video.
2. Send an explicitly selected sermon excerpt. Instagram, carousel selection and
   title-card images are **not required** for this path.
3. A fixed-path privileged service snapshots the private admin setting into the
   new job. The renderer waits up to 90 seconds for this snapshot, then renders.
4. After FFprobe verifies dimensions/duration, the renderer persists the original
   completion clock. The service atomically publishes a complete private review
   bundle and removes the redundant generated file from the render job.
5. Admin listing/playback/download rejects expired files immediately. The cleanup
   service keeps the newest **20 completed outputs globally**, oldest completion
   first. There is no age-based access cutoff. Originals and inputs remain.

From the repository root:

```sh
python3 automation/sermon-shorts/send_sample.py /path/to/sermon.mp4 \
  --start 600 --duration 31 --title '설교 제목'
```

The default reads the admin message. `--ending-text '감사합니다'` explicitly
snapshots a CLI override; `--ending-text ''` explicitly disables the slide.
Repeat `--ending-slide 'message'` for an explicit ordered array of up to ten
slides (cannot be combined with `--ending-text`). Blank entries are skipped.
`--subtitles /path/to/clip.srt` accepts clip-relative SRT. Direct-render duration is
31–120 seconds (the 31-second legacy minimum is preserved). AI candidates require
36–120 seconds, exactly three distinct complete-sentence excerpts, without padding. Each nonblank ending adds four seconds;
blank or missing text adds **no** slide, pause, or duration. Sermon audio starts at zero;
the legacy ending is silent unless music is explicitly selected. The analyzed
workflow below supports real AI excerpt selection, cached licensed music, and
pitch-preserving 1×/1.1×/1.2× speed. Silence removal remains unsupported.

### Ending text and cached background

Canonical admin settings file:
`/home/xn--9d0b27ilqohhkr7l/admin-auth/shorts-settings.json`, containing
`{"endingText":"..."}`. The directory is site-account-owned 0700; file 0600.
The root bridge reads this exact file for each new admin-driven job, not a stale
shared cache. Genuine absence means an empty message. Invalid JSON, a missing
field, bad types, symlinks and read errors produce an error snapshot and fail the
render explicitly. There is no silent reuse of an old valid message.

New intake persists `useAdminEndingText: true` and UTC `requestedAt` in the
manifest. The bridge writes a once-only `ending-settings.json` with `id`,
`endingText`, and UTC `synchronizedAt` (or an explicit `error`). The renderer
requires the matching job ID and synchronization no earlier than the request and
no later than the current clock. Missing snapshots fail; unavailable bridge is
not interpreted as blank text. Retries intentionally reuse that immutable job
snapshot, even if the admin later edits the global message. New jobs pick up
changes at the next timer tick, normally within a minute. Keep host clocks synced.

Text is plain UTF-8, at most 300 Unicode characters before trimming. CRLF/CR are
normalized to LF; controls (including tabs) are rejected except LF. Korean/wide
characters count as two layout units, combining marks zero, other characters one;
lines wrap at 30 units with a maximum of 16 lines. Overflow fails explicitly.
Text is read from a file with FFmpeg expansion disabled, never interpolated into
a shell or filter expression. Optional global `fontId` defaults to `nanum-gothic`.
Allowed IDs and their exact installed files / ASS families are:

| fontId | File under `/usr/share/fonts/truetype/nanum/` | ASS family |
| --- | --- | --- |
| `nanum-gothic` | `NanumGothic.ttf` | `NanumGothic` |
| `nanum-myeongjo` | `NanumMyeongjo.ttf` | `NanumMyeongjo` |
| `nanum-square-round` | `NanumSquareRoundR.ttf` | `NanumSquareRound` |

The selected file must exist and appear in `fc-list :lang=ko`; missing files fail
explicitly instead of substituting a different font. Null/unknown IDs are rejected.
The selection applies to the title, intro, endings and subtitles. Fonts are copied
into an isolated `fonts/` directory so libass does not scan ASS files as fonts.

Nonblank endings use one curated cached photograph selected by `backgroundId`:
`sky`, `mountains`, `forest`, `river`, `sea`, `light` (sun rays), `prayer`
(clasped hands on a Bible), or `bible` (Gideon Bible).
An omitted ID defaults to `sky` for legacy callers;
explicit invalid IDs (including null, paths and URLs) are rejected even with blank
text. Ending photos are center cover-cropped to 1080×1920 with a 58% black overlay
and centered 54px white text. The global photo is the default; per-ending overrides
are described below. Blank endings need no asset. A missing selected asset fails
explicitly; no fallback is substituted.

The eight real JPEGs live in `assets/backgrounds/<backgroundId>.jpg`
(total about 2.24 MB). `assets/backgrounds/metadata.json` records the source page,
author, CC0-1.0 license URL, retrieval timestamp, transformations and SHA-256 for
each. Licenses were verified against Wikimedia Commons imageinfo metadata.
Sky is by Jeffrey Betts; mountains by Karthika Manikandan; forest by W.carter;
river by Brandonrush; sea by Frantzou Fleurine; sun rays by DimiTalen;
praying hands by James Chan; Gideon Bible by Dan Keck. Actual photos were inspected:
religious selections show a Bible/neutral clasped hands, not rosaries, Mary or saint
statues, crucifixes with a corpus, or Catholic-specific iconography.
These cached derivatives are freely reusable under CC0; retain metadata for
provenance. No API keys, search UI, random images, external URLs in manifests,
or runtime network downloads are involved.

### Existing caller compatibility

`build_composition(sermon)` and `build_composition(sermon, ending_text='...')`
produce the new no-Instagram manifest. `ending_texts=['first', 'second']` supports
ordered multiple slides. As before, the caller must supply selected `clip.source`,
`startSeconds`, `durationSeconds` before rendering.

### Explicit admin queue/render manifest contract

A queue can persist the following manifest; the renderer requires no Instagram
or shared settings lookup when `endingTexts` is present:

```json
{
  "status": "ready",
  "title": "설교 제목",
  "segments": [{"kind": "sermon"}],
  "clip": {
    "source": "/home/ubuntu/sermon-shorts-private/jobs/JOB_ID/source",
    "startSeconds": 0,
    "durationSeconds": 31
  },
  "endingTexts": ["첫 번째 멘트", "두 번째 멘트"],
  "backgroundId": "sky",
  "upload": {"privacyStatus": "private", "autoPublish": false}
}
```

`endingTexts` must be an array of at most ten strings (including blank entries
before filtering). Each string follows the same 300-character/wrapping rules.
An explicit array, including `[]`, takes precedence over legacy `endingText` and
bypasses the global-settings snapshot. `null`, non-string entries and >10 entries
are rejected, not coerced. The resulting duration is clip duration plus four
seconds per nonblank entry, in supplied order. Metrics include normalized
`endingTexts` and the effective `backgroundId`, with legacy `endingText` containing
the first message or blank. Intake validates and snapshots the selected background
into the immutable manifest; later admin selections do not affect existing jobs.

Optional `endingBackgroundIds` must be an array exactly as long as the **raw**
`endingTexts` array, before blank messages are skipped. Each value is an allowlisted
background ID from `ending_slide.BACKGROUND_PATHS`, or `null` to inherit the global
`backgroundId`. For example, texts `["first", " ", "last"]` with IDs
`["sea", "bible", null]` produce sea and global-background slides, not sea and bible.
Invalid IDs are rejected even beside blank messages. Missing arrays preserve legacy
all-global behavior; explicit null arrays or arrays without `endingTexts` fail.
Intake filters paired entries together and preserves nulls in the immutable snapshot.
Candidate previews, candidate metadata, final renders and every selected-candidate
child retain these settings. A final global-background change affects inherited
nulls but never explicit per-ending overrides. Metrics report resolved background IDs.

Optional boolean `introEnabled` defaults to false. When enabled, the one-second intro
always uses the global background (not an ending override), centered 90px text at
1080×1920, and 22-unit wrapping for the larger type. Ending text remains 54px.

Runtime files changed for this contract: `ending_slide.py`, `render.py`,
`queue_worker.py`, `candidate_pipeline.py`. No deployment is performed by these
changes. Local checks use `python3 -m unittest discover -q`; encoder stand-ins verify
snapshot/filter/ASS construction, not native font appearance. Server fontconfig and
actual FFmpeg render/visual checks must be verified separately.

The separate `queue_worker.py` now consumes the church-admin queue described
below. The review timer itself still does **not** start encoding. Do not grant the
web account a general sudo/shell permission. Upload UI, authentication and role
checks belong to the church-admin integration.

### Fixed-path admin upload queue

Queue root: `/home/xn--9d0b27ilqohhkr7l/shorts-queue`, site-owned 0700. PHP
publishes `<id>/` atomically from hidden `.upload-<id>/`, with `source` and
`request.json` containing
`{id,title,startSeconds,durationSeconds,endingTexts,backgroundId}`.
The current PHP IDs are 32 lowercase hex; the worker also accepts the existing
safe job-ID format. Source is bounded to 2 GiB. Title is a one-line string of at
most 200 characters with no control characters. Clip bounds and endings follow
the manifest contract above. Unknown source/path/command fields are never used.

The queue worker opens every path component without symlinks, validates the
request, then copies the original through a bounded descriptor into a hidden
ubuntu job, checks for changes during copy, and publishes the complete job by
rename. **Both the queue original and ubuntu's input copy are retained.** It
executes at most one job per tick, sequentially, using fixed root-owned code at
`/usr/local/lib/sermon-shorts-review/render_entry.py`; never code or commands from
the site/ubuntu input directories. The transient systemd render service runs as
ubuntu, with two CPU cores, 3 GiB RAM, 1000-second runtime limit and the shared
renderer lock. The queue supervisor has separate small resource limits. No new
sudo permission is granted to either web or ubuntu accounts.

`status.json` is atomically replaced (site-owned 0600) with `id`, `status` and UTC
`updatedAt`. Status values are `queued`, `rendering`, `completed`, `failed`.
Completed state includes `completedAt` and `expiresAt: null`; failure includes a bounded
`error` message. Missing status means pending intake. The worker skips terminal
states; an operator may explicitly reset a failed job to queued to resume its
immutable source/selection and persisted transcript cache, or create a new request.
It recovers an interrupted `rendering` state from a matching verified completion
and generated video without re-encoding. A completion clock without an actual
job/review video is not falsely reported as completed. It never infers success
merely from the existence of an input or an encoder exit code. Review publication
follows on the independent handoff tick, so completion can briefly precede review
availability. Failed requests preserve original inputs. A busy existing renderer
is an explicit failure, not an unbounded parallel render.

The old five-argument carousel composition call, legacy manifest layout and
optional sender `--title-card` plus 1–2 `--ending-card` inputs remain supported.
Those explicit legacy calls keep their old selection rules, including newest
post selection and Sunday-week validation. They are no longer prerequisites for
new admin-text jobs. The old `upload` manifest object is retained only for schema
compatibility/private-review intent; it does not perform a YouTube upload.

## Private handoff / retention contract

Render root: `/home/ubuntu/sermon-shorts-private`, ubuntu-owned 0700.
`incoming/<id>.part` is incomplete intake, atomically renamed into `jobs/<id>`
after transfer. Sender filenames are fixed; user filenames never become remote
shell arguments. `source`, optional cards/captions and `manifest.json` are inputs.
The reserved generated final filename is `jobs/<id>/preview.mp4`.

Review root: `/home/xn--9d0b27ilqohhkr7l/shorts-review`, site-account-owned 0700,
outside docroot. Every visible complete `<id>/` has mode 0700 and contains:

- `preview.mp4` (0600, site-account-owned)
- `review.json` (0600), fields `id`, `title`, `completedAt`, `expiresAt`

IDs match `[A-Za-z0-9][A-Za-z0-9_-]{0,95}`. Timestamps are ISO-8601 UTC ending in
`Z`; new `expiresAt` is null. Legacy expiry values are metadata only and must
not block access. The PHP reader must reject incomplete/malformed/symlinked
bundles and list only the latest twenty completed IDs independently of the timer. Nothing under either private root should be exposed by a static web alias.

The verified renderer persists `preview.completion.json` before final publication
and reuses it on retries. Completion is not the upload time, input file mtime,
admin approval time or handoff time. Retries cannot restart their completion clock.
Metrics retain the old `output` path and add completion and chosen text/music attribution.
The sender prints its compatible private result location plus the admin job ID;
the job MP4 path disappears after successful handoff.

Because the roots may reside on different filesystems, the worker copies through
a bounded no-follow descriptor into hidden `.pending-<id>`, fsyncs both files,
then atomically renames the directory. It checks that the source did not change
during copying, then unlinks only the reserved generated job MP4. A crash after
publication is idempotent; the next pass removes the redundant copy without
resetting completion time. An interrupted staging copy is discarded/retried, never listed.
Video size is bounded to 1 GiB and metadata/settings reads to small fixed limits.

Cleanup removes **only** reserved generated videos, never recursively deletes
job folders, and never follows symlinked directories/files. It orders all job and
review completion records globally by completion time (ID breaks ties), retaining
the latest twenty. It removes pruned final copies from jobs, review, queue and
`shorts-*` work directories, retaining metadata tombstones and original inputs.
Candidate MP4 copies are removed after final completion on the next cleanup tick;
active awaiting-selection previews are not age-expired or removed by final-output
retention. There are exactly three previews per active draft; abandoned originals
and active drafts need separate capacity monitoring/explicit administrative deletion. Old failed/legacy generated `preview.mp4` files without a
valid completion record, and crash leftovers `shorts-*/preview.mp4`, are removed
after seven days of file age; they are never auto-published. Legacy outputs need
an explicitly verified migration if they should appear in admin. Incomplete
input transfers, originals, cards, captions, metrics and metadata remain untouched.
Disk usage from retained originals therefore still needs separate monitoring.

Manual completed-output deletion uses a permanent marker in the site-owned review
root: `.deleted-<id>`, a single-link regular 0600 file containing exactly the eight
bytes `deleted\n`. The authenticated, CSRF-protected PHP deletion endpoint must
validate the ID with `[A-Za-z0-9][A-Za-z0-9_-]{0,95}` (whole-string match), write and
atomically publish the marker **before** unlinking site-owned generated copies,
and never remove the marker. Existing invalid/symlinked markers must fail closed,
not be followed or overwritten. GET listing and media delivery must deny an ID
whenever its marker exists, including malformed markers. A repeated/missing-ID
request may return idempotent success. Never delete completion/review metadata,
queue status/results receipts, inputs, or whole directories.

PHP may immediately unlink `shorts-review/<id>/preview.mp4` (and `final.mp4` if
present), checking that every directory is real, not a symlink. The existing root
review timer (60 seconds) removes `preview.mp4`, `final.mp4`, and `preview-1.mp4`
through `preview-3.mp4` for the marked ID across jobs, review, queue, and job
`shorts-*` work directories, without following directory symlinks. Persistent
markers block future handoffs and clean retry copies. Deletion does not change
the latest-twenty completion boundary or reset receipts. PHP should report the
request as accepted, not claim that inaccessible job copies were already erased.
Install the updated `review_handoff.py` as root-owned 0644 under
`/usr/local/lib/sermon-shorts-review/`; no additional runtime dependency, service
unit change, privileged PHP execution, or writable path is needed. Existing
review-root site ownership and 0700 permissions suffice. These are installation
instructions only; no deployment is performed by the local tests.

## Deployment artifacts — not executed

Review worker artifacts are in `deploy/`. This is a **root-owned scheduled pull**,
not a new ubuntu sudo helper permission. It accepts no path/command arguments and
never executes input strings. `python3 -I` plus a fixed root-owned module path
prevents privileged imports from the ubuntu-writable renderer tools directory.
Every directory component is opened with `O_NOFOLLOW`; symlink/hardlink media and
non-regular or oversized files are rejected. The systemd service limits writable
paths, privileges, CPU, memory, tasks and execution time.

After separate deployment authorization, the operator must:

- Provision the private roots with the ownership/modes above; confirm the site
  account is actually `xn--9d0b27ilqohhkr7l` before enabling the service.
- Provision the private queue root, site-owned 0700, alongside the review root.
- Install `deploy/worker.py`, `deploy/queue_entry.py`, `deploy/render_entry.py`,
  `deploy/pipeline_entry.py`, `review_handoff.py`, `queue_worker.py`, `render.py`,
  `ending_slide.py`, `ai_provider.py`, `candidate_pipeline.py`, `pipeline_queue.py`,
  `youtube_source.py`, `music_catalog.py` and `media_root.py` into
  `/usr/local/lib/sermon-shorts-review/`, root-owned and not group/world writable.
  Use a root-owned 0755 directory and root-owned 0644 modules so the unprivileged
  renderer can read them. Install all cached allowlisted JPEGs and `metadata.json` into
  `/usr/local/lib/sermon-shorts-review/assets/backgrounds/` (root-owned 0755
  directories, 0644 files). Keep this allowlisted asset directory non-writable by
  site/ubuntu accounts. Verify the installed JPEG hashes against metadata. The
  admin builder copies these same files to `DKEngine/shorts-backgrounds/`; never
  substitute different preview photos or download photos on the server.
- Install both service/timer pairs into `/etc/systemd/system`, review fixed paths,
  reload systemd and enable/start `sermon-shorts-review.timer` and
  `sermon-shorts-queue.timer` only when separately approved. The queue service
  needs access to the local systemd manager; it invokes only the fixed transient
  ubuntu render command. Validate these systemd hardening settings on the host.
- Update ubuntu's renderer tools with `render.py`, `review_handoff.py`,
  `ending_slide.py`, `run-limited.sh`, and `assets/`. Retain FFmpeg/FFprobe,
  fontconfig and an installed Korean font. No new Python dependencies are used.
- Deploy the separate church-admin authenticated review/settings endpoints before
  exposing the tab, using their own deployment and authentication instructions.
- Monitor `journalctl -u sermon-shorts-review.service`: malformed jobs are reported
  and skipped while other jobs continue. Verify timer health and disk capacity.

The existing bounded rendering wrapper still uses the pre-existing transient
systemd render permission, two CPU cores, 3 GiB RAM and a shared render lock.
This change grants **no additional sudo permission**. Audit that existing render
permission separately; do not grant unrestricted `sudo python`/shell access to
make the new review handoff work. A busy render is rejected rather than queued.

No remote jobs, originals, existing outputs, settings, services or permissions
were changed by this local implementation. No commit, push or deployment occurs.

## Verification and remaining integration

```sh
python3 -m unittest discover -s automation/sermon-shorts -v
```

Tests cover legacy compatibility, manual intake, blank/normal/invalid text,
private settings snapshots, stale/missing/error rejection, render publication
and failure paths, completion retries, no completed-output age cutoff, global
latest-twenty cleanup across generated copies, source preservation, interrupted
staging and symlink/hardlink defenses. AI/queue tests cover missing authorization,
invalid/overlapping candidate sets, three private preview copies, immutable
selection, speed/background/music allowlists and strict YouTube canonicalization.
The renderer execution unit tests use an encoder stand-in; they do **not** prove
actual FFmpeg appearance or audio. Actual native render checks require the cached
photo, Korean font, FFmpeg and FFprobe. Local runtime lacked FFmpeg/FFprobe at
implementation time; native/visual verification must be reported separately.

The fixed-path queue consumer is implemented locally here; admin original-video
upload, title/slide forms and role management belong to the separate church-admin
integration. Public YouTube ingestion and real external semantic excerpt selection
are implemented below; enabling them requires the documented dependencies and key. The renderer supports up to ten explicit ending messages as
well as the legacy single-message settings/sender path. The settings bridge alone
does not start a render; the separate queue timer does. No timer or queue has been
enabled on production by these changes. Saving text,
a ready manifest, a received input bundle and a verified completed video are
separate states. Human admin review is not YouTube publishing.
