# AI-assisted three-preview pipeline (local implementation, not deployed)

## Disk contract

Private roots remain `/home/ubuntu/sermon-shorts-private/jobs` (renderer) and
`/home/xn--9d0b27ilqohhkr7l/shorts-queue` (site). No web/static alias may expose them.
PHP owns draft persistence and authentication. The worker never accepts a source
path, executable, FFmpeg arguments, arbitrary URL, or music filename from PHP.

`queue/<id>/request.json` is atomically published after the source upload:

```json
{"id":"job-123","phase":"analyze","title":"설교","endingTexts":["감사합니다"],"backgroundId":"sky","sourceType":"upload"}
```

The original file is the fixed `queue/<id>/source`. For `sourceType: "youtube"`,
`youtubeUrl` replaces the upload; the worker retains downloaded `jobs/<id>/source`.
Only HTTPS single public watch/shorts/youtu.be video IDs are accepted; playlist,
userinfo, port, arbitrary-host and fragment URLs are rejected. YouTube cookies,
user-supplied configuration and YouTube account authentication are disabled;
RapidAPI service authentication is configured privately as described below.
Legacy yt-dlp metadata rejects live/upcoming streams; RapidAPI intake validates
the resulting bounded media and probed duration, without a separate live-status
metadata claim. Public videos can still fail due to platform restrictions. Safe
errors distinguish retryable failures from uncertain paid submissions requiring
operator reconciliation. No access-control bypass or downloader installation is
performed by the worker.

`status.json` always has `id,status,stage,progress`, plus bounded `error` on failure.
Statuses: `queued`, `analyzing`, `awaiting_selection`, `rendering`, `completed`,
`failed`. Unmeasured API stages have `progress: null`; RapidAPI source preparation
and known-length transfer report measured phase progress as described below.
Transcription reports chunk counts, and FFmpeg stages report **actual encoded
timestamps**, not timer percentages.
The three candidates are not advertised ready until all three actual MP4s have
been rendered/FFprobed and privately copied/fsynced/atomically renamed into the
queue bundle:

```json
{"id":"1","startSeconds":120,"durationSeconds":40,"previewFile":"preview-1.mp4","musicId":"none","speed":1,"backgroundId":"sky","reason":"독립적으로 이해할 수 있는 메시지"}
```

The filenames are exactly `preview-1.mp4`, `preview-2.mp4`, `preview-3.mp4`; the PHP
endpoint must derive them from validated candidate ID and authenticate ownership.
Candidates use 36–120 source seconds so 1.2× remains at least 30 seconds even without
ending slides. Exactly three distinct, non-overlapping, complete-sentence excerpts are
required. The 120-second limit is a ceiling, never a padding target; existing cached
36–51-second selections remain valid and are not regenerated. Audio-only uploads render the selected cached background for their video body
plus configured ending slides; uploaded video keeps its source imagery. A
background selection controls audio-only body/ending-slide photographs, **not
replacement of uploaded sermon video imagery**.

PHP atomically publishes `selection.json` with **only** these fields:

```json
{"candidateId":"2","speed":1.1,"backgroundId":"forest","musicId":"none"}
```

The worker validates all allowlists and writes one durable, private
`selection.snapshot.json`; that snapshot wins across retries even if the site
selection changes. Final rendering uses the original source excerpt, not a
re-encoded preview. `atempo` changes speech speed without shifting pitch. The
first successful completion timestamp is retained across retries. Completed
review metadata includes `musicId` and `musicAttribution`; active CC0 tracks do
not require attribution, so the latter is empty. Status also includes it.
Legacy requests without `phase` continue their existing direct-render workflow.

## Real external provider and private configuration

OpenRouter is supported using Python's standard-library HTTPS client; no OpenAI,
OpenRouter, requests, or dotenv package is required. Set `AI_PROVIDER=openrouter`:

* `https://openrouter.ai/api/v1/audio/transcriptions`: multipart upload,
  `openai/whisper-large-v3` by default, `verbose_json`, segment timestamps.
  This is the **documented dedicated STT endpoint**, not a chat-audio prompt or
  an assumed OpenAI-only Whisper endpoint. Both stages use `OPENROUTER_API_KEY`;
  an OpenAI account/key is not required. The upstream model is open-source Whisper.
  Missing/malformed timestamp segments fail explicitly; timestamps are never invented.
* `https://openrouter.ai/api/v1/responses`: `openai/gpt-4.1` by default,
  strict JSON schema, `provider.require_parameters:true`, `store:false`.
  The entire timed transcript is analyzed to select three coherent, distinct,
  non-overlapping complete thoughts; source bounds and non-overlap are validated.
  Content coherence remains a model judgment; all three real previews require
  human review before finalization. Unusable AI output is an explicit failure,
  never synthetic evenly spaced "AI" candidates.

Official documentation and unauthenticated model discovery checked:

* https://openrouter.ai/docs/guides/overview/multimodal/speech-to-text
* https://openrouter.ai/docs/guides/features/structured-outputs
* https://openrouter.ai/docs/api/reference/overview
* https://openrouter.ai/api/v1/models/openai/whisper-large-v3/endpoints
  (DeepInfra, Together, Groq were listed; availability/routing can change.)
* https://github.com/yt-dlp/yt-dlp#usage-and-options

Private configuration target: `/etc/sermon-shorts/.env`, **outside htdocs and Git**,
root:root, mode **0600**, parent directory root:root **0700**. Preserve all existing
values when provisioning; do not overwrite the current environment file with the
example. If `ai.env` already exists, move its contents intact to `.env` only when
`.env` does not already exist, then keep `/etc/sermon-shorts/ai.env` as a symlink
to `.env`. If both files exist, reconcile privately rather than overwriting either.
Both queue and transient pipeline services continue reading the existing fixed
`ai.env` EnvironmentFile, so the compatibility symlink avoids service changes.
This child did not provision the production file; parent verification is required.

`deploy/ai.env.example` contains blank-key, systemd-compatible configuration:
`AI_PROVIDER=openrouter`, `OPENROUTER_API_KEY=`, optional
`OPENROUTER_SELECTION_MODEL`, `OPENROUTER_TRANSCRIPTION_MODEL`, and
`SERMON_SHORTS_MEDIA_ROOT`. Do not use `export`; systemd loads the file, not Python.
Never put real keys into manifest, request, status, browser, CLI arguments, Git,
logs, or deployment examples. No credentials were read, printed, or tested.

Legacy compatibility: `AI_PROVIDER=openai` uses the original OpenAI endpoints,
`OPENAI_API_KEY`, `OPENAI_SELECTION_MODEL` (default `gpt-4.1-mini`) and
`OPENAI_TRANSCRIPTION_MODEL` (default `whisper-1`). Without `AI_PROVIDER`, a
nonempty OpenRouter key selects OpenRouter; otherwise existing OpenAI behavior
is retained. Explicit OpenRouter selection never silently falls back to OpenAI.
Invalid provider/key formats fail before network calls. Model availability, paid
quota, actual authentication, Korean ASR quality, and real rendering require a
credentialed production smoke test after deployment; mocked tests prove contracts,
not upstream availability or semantic quality.

The root worker publishes safe `queue/capabilities.json`:
`{aiConfigured:boolean,music:[{id,label,license?,licenseUrl?,attributionRequired?}],musicUnavailableReason}`.
The boolean only means a key is configured, **not that quota/auth/network was
successfully verified**. Error responses never include provider payload bodies.

## Bounds, recovery and costs

* Source: 108 seconds–4 hours, maximum 2 GiB. YouTube ingestion is capped at
  20 minutes, 4 MiB/s, one fragment at a time, two retries, 30-second sockets.
  A file-size rlimit also protects streams lacking Content-Length.
* ASR: sequential 10-minute, mono 16 kHz / 48 kbps MP3 chunks (~3.6 MB each), below
  the provider's 25 MB upload limit. Each FFmpeg extraction is capped at 10 minutes.
  Timestamped usable YouTube captions are preferred; otherwise actual ASR runs.
* Maximum response body: 8 MiB; analysis transcript: 900 KB; selection output:
  2,500 tokens. Network socket timeout 180 seconds; selection submits only once.
  Transcription uses at most three attempts for
  timeout/429/transient server errors; bounded Retry-After/backoff. Redirects are
  disabled for provider requests. `store:false` is not a guarantee of zero provider
  retention; provider policies and approved audio/transcript transfer still apply.
* Per-chunk transcript and chosen excerpt JSON caches are atomically persisted.
  Successful work is reused after crashes. Stable `Idempotency-Key` values are
  sent, but provider deduplication is not assumed: an ambiguous timeout or crash
  between billing and cache persistence **can still incur duplicate charges**.
* One queue job per tick, one fixed transient worker, sequential candidates;
  CPUQuota=200%, MemoryMax=3G, MemorySwapMax=0, TasksMax=64, RuntimeMaxSec=10800.
  Final encodes have a 900-second deadline. Worker binaries/imports are fixed
  root-owned paths, never queue-provided paths. No install or deployment occurs.
* Retry a failed job by explicitly resetting its site status to queued using an
  authenticated administrative operation; keep its original immutable request.
  Transcript caches and first selection snapshot are preserved. A new source or
  changed semantic selection requires a new job ID. UI draft state stays separate.

## External photos and no-attribution music

**Yes: pre-download/cache media before rendering.** Runtime rendering never fetches
music or photos. Both resolve only from operator-configured
`SERMON_SHORTS_MEDIA_ROOT`, not request input:

* Production: `/home/ubuntu/sermon-shorts-media`.
* Local macOS: `/Users/devkang/Documents/sermon-shorts-media`.
* `backgrounds/{allowlistedId}.jpg` plus `backgrounds/metadata.json`: the existing
  96 CC0 photographs, IDs unchanged. All photo metadata/licenses move with them.
* `music/metadata.json`, music files, individual source-license evidence and hashes.
* `quarantine/cc-by-incompetech/`: previous CC-BY downloads/evidence, **not active**.

No media belongs under htdocs, a static build directory or GitHub. The existing
photo bytes are preserved, not replaced. The runtime has **no repository-assets
fallback**. Without the external cache, the music catalog exposes only `none` and
an explicit unavailable reason; rendering a required missing photo fails clearly.
The parent owns migration/removal of older church-admin generated copies under
`DKEngine/shorts-backgrounds` and replacement with authenticated media delivery.

`collect_music.py` now accepts **only CC0**, with the latest requested minimum of
**50 distinct compositions**. It no longer collects/advertises CC-BY. **50 active
tracks (124,384,430 bytes)** were actually obtained, license-evidence/hash verified,
and fully native-decoded in scoped `media-staging/music`, awaiting the parent-owned
external move. Examples:

* `cc0-slow-piano-intermission`: OGG, 1,176,612 bytes, Spring Spring;
  https://opengameart.org/content/slow-piano-intermission
* `cc0-calm-piano-1-vaporware`: MP3, 6,604,773 bytes, The Cynic Project;
  https://opengameart.org/content/calm-piano-1-vaporware

All 50 individual source pages explicitly link CC0. The actual downloaded source
HTML, source/download URLs, author, license URL, evidence hash, file hash and byte
count are retained per track. Author/attribution notices on the source pages are
preserved as provenance; the explicitly selected CC0 grant does not impose a
publication-credit condition. CC0's official deed was checked at
https://creativecommons.org/publicdomain/zero/1.0/. This is verification of the
publisher's license declaration, not a warranty of third-party rights or absence
of mistaken Content ID claims. Source descriptions indicate calm piano/ambient;
listening review is still recommended. One audio encode per source composition is
selected; duplicate file hashes/title variants are excluded. Native normalized
PCM hashes are also distinct for all 50. This does not claim a musicological or
perceptual-similarity analysis. Full source/verification lists are in the private
`metadata.json` and `decode-report.json`, not a fabricated target count. FreePD.com was checked but is permanently
closed; no files or unsupported claims were taken from it.

Each active entry is `{id,label,license:'CC0-1.0',licenseUrl:
'https://creativecommons.org/publicdomain/zero/1.0/',attributionRequired:false}`.
IDs match `^cc0-[a-z0-9][a-z0-9-]{1,63}$`; `none` is always available. Only complete
checksum-verified assets enter the runtime catalog. **All `inc-*` / CC-BY assets
are rejected**, even if accidentally left in active metadata. The final
`musicAttribution` string is empty: copying/publishing credits is not required.

Music is looped/trimmed, reduced to 10% gain, faded in/out and mixed under speech
with a limiter. It is not generatively composed or guaranteed to be perceptually
loudness-normalized across tracks. The collector is resumable, capped at four concurrent downloads and 20 MiB/file,
with 12-second sockets and three attempts. It discovers CC0 source pages, excludes
loud/vocal/scary themes and ambiguous required-credit notices, and takes one file
per composition. Finite batches default to 12 entries. It performs no installs.
`verify_music.py` uses existing FFmpeg or Apple afconvert for full decode; local
Apple afconvert verified **50/50, failed 0**, with all decoded PCM hashes distinct.

Operator usage (not executed outside the assigned workspace by this child):

```sh
python3 migrate_media.py --destination /Users/devkang/Documents/sermon-shorts-media
# Review the dry-run. Parent/operator alone executes the actual move:
python3 migrate_media.py --destination /Users/devkang/Documents/sermon-shorts-media --apply
SERMON_SHORTS_MEDIA_ROOT=/Users/devkang/Documents/sermon-shorts-media python3 collect_music.py --target 50
python3 verify_music.py --root /Users/devkang/Documents/sermon-shorts-media/music
```

The helper migrates `assets/backgrounds` -> external `backgrounds`, the existing
59 CC-BY MP3s plus pending download/evidence files in `assets/music` -> external
`quarantine/cc-by-incompetech`, and `media-staging/music` -> external active `music`.
It checks hashes before removing a source copy, refuses symlinks/conflicts/htdocs,
and is a dry-run without `--apply`. It deliberately does not touch church-admin or
build copies outside this child's ownership. All source-license metadata moves
with its media. No outside-workspace move or production deployment was performed
by this child. Parent must also configure directory/group permissions so the
unprivileged renderer and authenticated PHP reader can read the private media.

For authenticated media delivery, resolve photos only via the fixed 96-ID allowlist
and music only via the validated external manifest; never accept filenames/paths
from a client, never return an unguarded filesystem URL, and never copy these
assets into the static admin build. The parent owns endpoint/browser integration.

## Retention and dependencies

Completed outputs have **no seven-day expiry**. New `expiresAt` is null. The review
worker retains the newest twenty distinct completed IDs globally, ordering by the
original completion timestamp then ID. It deletes older generated final copies
across jobs, review, queue and reserved work directories, not original sources.
Candidate copies are removed after final completion; active unselected candidates
are never touched by final-output cleanup (three files per active draft). Invalid
or incomplete reserved final/work files retain their separate seven-day crash-file
cleanup rule. Source/active draft disk usage needs separate capacity monitoring.

Required runtime: Linux/systemd, Python 3 standard library, FFmpeg/FFprobe with
libx264/AAC, fontconfig/Korean font, installed allowlisted photo/music assets.
Production YouTube ingestion uses the explicitly configured RapidAPI provider
below; it does **not** require yt-dlp or a JavaScript extractor runtime. Only the
legacy default (`YOUTUBE_DOWNLOAD_PROVIDER` unset or `yt-dlp`) requires a current
root-owned, non-writable `/usr/local/bin/yt-dlp` and its supported JS runtime.
Unknown/empty provider settings fail closed. Legacy backend file ingestion remains
compatible. No package was installed here.

For the legacy yt-dlp provider, video download is independent of optional JSON3 caption downloads (each language
has a 120-second timeout). Korean captions are preferred, then English; manual
and automatic captions are requested. A language download failure does not abort
video intake or prevent trying the other language. Caption tracks must contain
finite numeric timestamps and string text, with usable segments reaching at least
80% of the probed duration; malformed, missing, or insufficient tracks fall back
to the existing ASR path. This endpoint-coverage heuristic does not prove full
transcript coverage or semantic quality. No real YouTube/network or paid AI call
is part of the mocked regression checks.
Service artifacts include the additional queue writable path for completed
candidate cleanup and the fixed private EnvironmentFile. Operator authorization
and host hardening/native checks are required before any deployment.

## RapidAPI YouTube production integration

Install these changed runtime files together, root-owned and non-site-writable,
under `/usr/local/lib/sermon-shorts-review/`: **`youtube_source.py`,
`rapidapi_youtube.py`, `candidate_pipeline.py`**. Existing queue/entrypoint modules
continue to work unchanged. `test_rapidapi_youtube.py` is a local regression test,
not an installed runtime dependency. No new Python package is required.

Preserve all existing secrets/settings in the private `/etc/sermon-shorts/.env`
(root:root 0600); the existing `/etc/sermon-shorts/ai.env` compatibility symlink
must resolve there for both queue and transient pipeline EnvironmentFile reads.
Merge the exact settings illustrated in `deploy/ai.env.example`:

```ini
YOUTUBE_DOWNLOAD_PROVIDER=rapidapi
RAPIDAPI_KEY=<existing approved subscription key, supplied privately>
```

Do not copy that placeholder as a real key. **Do not change/reuse
`RAPIDAPI_YOUTUBE_HOST`**: it belongs to another service and is ignored here.
The only authenticated endpoint is fixed in code:
`GET https://youtube-info-download-api.p.rapidapi.com/ajax/download.php`, with
`format=1080` and `url=<canonical HTTPS YouTube watch URL>` query parameters and
`x-rapidapi-key` / `x-rapidapi-host` headers. No automatic authenticated redirect,
retry, yt-dlp fallback, or second paid submission occurs.

The response's `progress_url` is polled without authentication. Only public HTTPS
`savenow.to` and its subdomains are accepted for polling, source URLs and up to
three CDN redirects. Every hop validates DNS, rejects private/reserved/mixed
answers, pins the validated address, and verifies the original hostname with TLS.
Proxy environment variables are not used. Keys are sent only to the fixed API
host, never to a CDN; response strings/URLs are never copied into public status
or exception messages.

A private 0600 `jobs/<id>/youtube-preparation.json` records durable submission
intent **before** the paid request, then the returned progress URL **before**
polling, then the ready download URL **before** transfer. A per-job nonblocking
file lock prevents concurrent submissions. Crashes/retries reuse preparing/ready
receipts, including after transfer failures. A timeout, malformed response, or
crash between submitting and persisting the receipt leaves an uncertain intent:
`youtube_submission_uncertain` stops automatic resubmission, even when the site
retry action is used. Operator must reconcile the original request with the
provider; restore a verified receipt or explicitly authorize a new paid request
only after reconciliation. **Do not automatically delete receipts on retry**.
Expired signed URLs fail safely without silently purchasing another conversion.
Receipt URLs are sensitive: never publish receipts, include them in logs, or
copy them into queue request/status artifacts.

Limits: 1 MiB JSON bodies, 30-second DNS/socket timeouts, 1,200-second preparation
and transfer deadlines per worker invocation (a socket-shutdown watchdog also
interrupts slow-drip headers/bodies), 3-second polling cadence, 2 GiB maximum source.
Content-Length is checked when present and truncated responses fail. Unknown
length and chunked bodies are counted and capped while streaming. A private
same-directory temporary file is fsynced and atomically renamed to `source`
only after successful completion; failures never replace an existing source.
FFprobe still validates duration (108 seconds–4 hours) and audio at the existing
`inspecting_source` stage. Preparation does not establish media validity.

`preparing_source` reports provider measurements `progress / 10` for numeric
0..1000 responses, never elapsed-time estimates. `downloading_source` reports
bytes received / Content-Length only when a valid length exists; otherwise its
progress stays null. These are separate phase percentages, not an overall ETA.
RapidAPI supplies **no captions in this integration**. The existing local caption
lookup may run; absent usable captions, the configured ASR actually runs. Neither
a successful download nor a caption-lookup stage claims subtitles were retrieved.

Focused offline check:
`python3 -m unittest test_rapidapi_youtube test_youtube_source test_candidate_pipeline -q`.
Mocked transport checks cover headers, receipts/restart reuse, provider and local
errors, redirects, private/mixed DNS, TLS address pinning, measured progress,
truncation and bounds; they do not prove current subscription, upstream schema,
real file compatibility or native queue success. Parent owns deployment and the
credentialed **native queue end-to-end** check: preparation → transfer → FFprobe →
ASR when captions are absent → candidate analysis → actual previews. Do not claim
completion from a provider-only download. No deployment or credential access was
performed by this implementation task.

## STEP02 body-only previews and caption corrections (v2)

STEP02 files contain only the original selected body at **1.0x**: no intro,
ending, title overlay, background music, silence removal or burned captions.
`previewVersion: 2`, `speed: 1`, `captionsRevision: 0` and `captions` are emitted
per candidate. Caption cues are `{start,end,text}` in **clip-relative, unsped
seconds** (not full-source or browser-playback seconds). Browser review defaults
to 1.2x; new body-preview/final requests also default to 1.2x. All backend speed
validators accept numeric 1.0..1.8 in 0.1 steps, reject booleans/string/other
fractions, and preserve explicit 1.0. Legacy direct render manifests without a
speed retain 1.0. At speeds above 1.2, a 36-second candidate can be under 30 output
seconds; it is not lengthened/padded to conceal that. Final title/intro/ending
settings stay in the original immutable manifest/design and are not changed by
STEP02 rendering.

The owner/CSRF-protected site endpoint saves the private record
`queue/<jobId>/candidate-captions/<candidateId>.json` atomically:

```json
{"candidateId":"1","captions":[{"start":0.25,"end":2.5,"text":"교정된 말씀"}],"captionsRevision":1}
```

Revision is an integer optimistic-concurrency token (initial 0, increment on
save). No caption hash contract is used. Site saves, body-preview submissions and
final submissions share `queue/.drafts/<owner>/.lock`; `owner` is the validated
opaque 64-hex `request.json` owner. Corrections are limited to 512 cues, nonempty
text of at most 2,000 characters each / 100,000 total, finite numeric
`0 <= start < end <= candidate.durationSeconds`, with nondecreasing starts.
`[]` explicitly removes captions. Cues are never trusted as filesystem paths.
Caption-bearing JSON readers have a 4 MiB bound to accommodate Unicode and
multi-candidate snapshots.

Body-preview requests and final selections embed corrections for selected
candidates only, with the optional field:

```json
{"candidateOverrides":[{"id":"1","captions":[{"start":0.25,"end":2.5,"text":"교정된 말씀"}],"captionsRevision":1}]}
```

The worker validates bounds, identity, revision and exact saved cue content
before the **first** durable body/final snapshot. A saved correction cannot be
silently ignored by a request omitting overrides. Retries use the frozen snapshot
without rereading mutable correction files. Final/body revision matching includes
both cue content and revision; stale edits require a fresh preview. Per-candidate
batch final jobs receive only their own override. SRT is generated privately from
the immutable override before body silence/speed retiming. An empty override
removes subtitle burning rather than feeding an invalid empty subtitle stream.

### Cache-only regeneration / integration command

Install the changed worker modules together (no mixed revision contract):
`candidate_pipeline.py`, `candidate_captions.py`, `body_preview.py`, `body_edit.py`,
`render.py`, `ai_provider.py`, `music_catalog.py`, `pipeline_queue.py`,
`queue_worker.py`, `regenerate_candidates.py`, plus `deploy/pipeline_entry.py`
and `deploy/regenerate_entry.py` by their basenames. These modules remain
root-owned/non-site-writable under `/usr/local/lib/sermon-shorts-review`.
No credentials or dependency installations are required by regeneration itself.
The parent/operator, after installing and reviewing the matching UI, can run:

```sh
sudo /usr/bin/python3 -I /usr/local/lib/sermon-shorts-review/regenerate_entry.py candidate6e96fb89578478bc2e4e90726b7aaad9
```

This command validates the job and owner, takes the existing queue flock and PHP
owner draft lock, rejects already-selected/final-snapshotted jobs, and invokes the
normal bounded transient pipeline with mode `regenerate`. It uses **only** retained
`source`, `candidates.json`/`chosen.json`, existing subtitle/JSON3/transcript caches
(or already-exported cue metadata). It never invokes download, AI selection,
ASR, or provider configuration checks. Missing usable caches fail closed; do not
delete source/chosen/transcript/provider receipts to force regeneration. Old
unversioned previews render into private `.step02-v2` staging before atomic
replacement; private queue preview files/status are then republished. Fresh
analysis also refuses to reuse unversioned previews. Browser media URLs must
revalidate or include `previewVersion` to avoid old cached bytes. Refresh the
review after maintenance and create a fresh body revision before finalizing.
Successful command output is shaped as:
`{"id":"candidate...","previewVersion":2,"candidates":3}`.

### Audio evidence and remaining native verification

The previous ASR extraction and silence detector relied on FFmpeg automatic
audio stream selection, while renderer filters used the first audio stream.
For multi-audio sources those can select different tracks (FFmpeg automatic
audio selection favors the most channels). ASR/detection/render now explicitly
use `0:a:0`; ASR's final chunk is bounded to the remaining source duration.
Detection and silence-cut graphs reset incoming timestamps **before** applying
clip-relative ranges. The old graph applied `atrim`/`trim` first, so a retained
nonzero input PTS could select the wrong interval or drop it. Normal no-silence
rendering retains the original speech and uses pitch-preserving `atempo` only
for an explicitly sped body/final, never for STEP02. Render publication now
rejects an output with no audio stream (presence alone does not prove audibility).

Offline tests assert actual constructed commands/graphs, first-stream selection,
last-chunk bounds, clip-relative cues, normal/missing/invalid edits, immutable
retry behavior, final-design preservation and cache-only republishing. They do
**not** establish the audible root cause for the production candidate: local
FFmpeg is unavailable. Parent owns native source/preview stream/PTS inspection,
exact-range audio extraction/volume and loudness comparison, listening to speech,
and authenticated browser playback. Do not claim the reported sound bug fixed
until those measurements agree; single-track inputs may never exhibit the stream
selection discrepancy, and ordinary input seeking may already zero timestamps.

Focused offline check:
`python3 -m unittest test_step02 test_candidate_pipeline test_body_edit test_ai_provider test_render_execution -q`.

## Verification boundary

`SERMON_SHORTS_MEDIA_ROOT=/path/to/private/media python3 -m unittest discover -q` covers existing legacy behavior and new contracts,
allowlists, real catalog hash/no-attribution checks, mocked pipeline sequence, private
publication, missing key, invalid selections, no age cutoff and latest-twenty
cleanup retaining sources. Mocked encoder/provider tests are not proof of native
media or semantic quality. Local FFmpeg/FFprobe are unavailable. Apple afconvert successfully decoded all
50 music files, but does not validate the FFmpeg video/filter pipeline; actual provider
calls (no credentials), Linux transient units, YouTube ingestion, native candidate
renders/audio mixes, and authenticated browser playback remain integration checks
for the parent/operator. No production files or services were modified.

## Parent-owned production integration/install checklist

The parent subsequently received deployment authorization; this child still made
**no production changes**. Install together, not a mixed old/new UI/worker release.

1. Move local caches with `migrate_media.py` as above. Preserve originals and the
   quarantined CC-BY evidence. Parent separately removes/migrates every previous
   public/static build photo copy. Do not upload media to GitHub.
2. Provision external server media at `/home/ubuntu/sermon-shorts-media` with
   `backgrounds/` and `music/` metadata/evidence. Keep any legacy CC-BY material in
   `quarantine/`, never the active manifest. Give only renderer/authenticated PHP
   appropriate group read/traverse access; do not make a public alias.
3. Install root-owned, non-site-writable runtime files together under
   `/usr/local/lib/sermon-shorts-review/`:
   `review_handoff.py`, `queue_worker.py`, `render.py`, `ending_slide.py`,
   `ai_provider.py`, `candidate_pipeline.py`, `pipeline_queue.py`,
   `youtube_source.py`, `rapidapi_youtube.py`, `music_catalog.py`, `media_root.py`, plus
   `deploy/worker.py`, `deploy/queue_entry.py`, `deploy/render_entry.py`,
   `deploy/pipeline_entry.py` installed by their basenames. The collectors,
   migration/audit helpers and tests are development/operator tools, not privileged
   queue executables. No module may be loaded from a user queue directory.
4. Review/install `deploy/sermon-shorts-queue.service`, its `.timer`,
   `deploy/sermon-shorts-review.service`, and its `.timer`. Queue service now reads
   the fixed private EnvironmentFile and permits the three-hour bounded phase.
   Review service needs queue write access solely for completed-candidate cleanup.
   Parent handles daemon reload/start/verification; no deployment commands ran here.
5. Privately provision `/etc/sermon-shorts/ai.env` root-owned 0600: required
   `OPENAI_API_KEY` for real AI, optional `OPENAI_SELECTION_MODEL`, and
   `SERMON_SHORTS_MEDIA_ROOT=/home/ubuntu/sermon-shorts-media`. Missing key remains
   actionable/visible rather than producing synthetic candidates. No secret belongs
   in site JSON, repository, command arguments or this documentation.
6. Verify Python3, FFmpeg/FFprobe/libx264/AAC, fontconfig/Korean font and systemd.
   The YouTube-only UI requires root-owned `/usr/local/bin/yt-dlp` plus
   whichever supported JS runtime its current extractor requires. Legacy backend
   uploads remain supported. Provision dependencies only under parent authorization.
7. Deploy the matching admin contract: CC0 IDs and canonical CC0 license URL,
   `attributionRequired:false`, authenticated external photo/media delivery,
   `expiresAt:null`/no old expiry cutoff and latest-twenty listing. Old `inc-*`
   selected drafts must choose `none` or a CC0 track; the worker rejects them.
   Legacy direct-render requests remain supported.
8. Run local/native contract checks using the external media environment, then
   parent-owned full integration: actual authorized upload + AI call, three
   FFmpeg-rendered previews, reload/selection, pitch-preserving final/music,
   authentication/Range endpoints and count-based cleanup. Model output quality and
   final audiovisual results need human review; mocked tests do not prove them.
