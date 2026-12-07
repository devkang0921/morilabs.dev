# Shorts wizard integration contract — local artifacts only

No production deployment, configuration write, credential installation, or live AI request was performed by the admin implementation. Browser appearance, real multipart uploads and actual worker-produced candidate playback remain integration checks owned by the parent.

## STEP03 background music (current contract)

- Optional `musicVolume` is a finite JSON number **0..1**, default **0.25 only when absent**. PHP normalizes numeric form strings; explicit null, booleans, nonfinite and out-of-range values fail validation rather than clipping. The labeled 0–100% number/range controls edit transactionally with Apply/Cancel/Escape. The selected value, including zero, persists across candidate changes, drafts, reload, reedit, body requests and immutable final snapshots. AI design may change the music track/start but must preserve manual volume. A volume-only change invalidates body compatibility; legacy missing values match 0.25. Direct finalization freezes the revision-locked persisted volume, not a conflicting POST value.
- Optional candidate `speechLoudnessDb` and capability music-track `loudnessDb` are finite JSON numbers (integrated LUFS). PHP projects only validated numbers; absent/invalid/silent measurements are omitted, never invented. Track measurements are native full-track, SHA-bound backend metadata. With both measurements, music preview and final-sequence preview use `min(4, 10 ** ((speechLoudnessDb - 3 - loudnessDb) / 20) * (musicVolume / 0.25))`; zero remains exact mute. Missing measurements use the old manual gain and explicitly show measurement unavailable. The 25% manual default means the automatic −3dB baseline, not a fixed amplitude across tracks; this deliberately stronger music can mask speech. Browser amplification uses one reusable WebAudio source/GainNode per music element and an audio context activated only by user controls; unsupported/blocked amplification falls back to manual gain with an honest warning. No autoplay. These values never replace persisted manual `musicVolume` or alter speech audio.
- Browser final-sequence music uses the same resulting gain uniformly for intro, body and endings, with no speech ducking. STEP02 candidate playback stays speech-only. Browser body title uses `top:17%; transform:translateY(-50%)` in the actual preview frame, mirroring lower-band captions at 83%; multiline title blocks center as a whole. This changes browser preview title positioning only, not final renderer placement.

- Display STEP03 as **인트로·엔딩·배경음악**, preserving the four-step ordering and internal step IDs. Project stage labels use the same text. The **♫ 배경음악 선택** button immediately follows **전체 이미지에서 선택**. Its native dialog lists the supplied cached licensed catalog plus `none`, supports authenticated native audio controls/seek, numeric and range start-position selection, and transactional Apply/Cancel/Escape. Nothing auto-plays. Closing or changing tracks stops/releases audio. The former body-modal music dropdown is replaced with a synchronized read-only summary; STEP02/body candidate media remain music-free.
- Optional `musicStartSeconds` is finite numeric **0..86400** seconds. Missing means zero; explicit valid offsets are preserved in selected state, saved draft selection, immutable body request, final selection snapshot and matching checks. Choosing a different track may explicitly reset to zero. Invalid values are rejected rather than clipped, including `offset >= durationSeconds` when a finite positive verified track duration is known. A changed offset invalidates the body revision just like `musicId`; missing offsets in old snapshots match only zero.
- Optional catalog `durationSeconds` comes from the worker's SHA-bound native `music/decode-report.json`. The browser can also validate duration using `loadedmetadata`. The duration display sums active ordered intro/body/nonblank enabled endings, applies final speed only to the body, then subtracts **0.4s for each non-last active card whose outgoing transition is not `none`**. Per-card effects override the global transition. Completed body status may expose finite positive `bodyDurationSeconds` (already trimmed and sped); this replaces the pre-trim estimate only for matching candidate/speed/silence/caption settings. Otherwise the UI explicitly labels the estimate. A short selected music tail produces a loop warning; the renderer plays that tail first and then loops the full track.
- New deployable web file: **`DKEngine/shorts-music.php`**, copied automatically by the existing builder. It supports authenticated GET/HEAD/single byte ranges and closes the PHP session before media I/O. Fixed private root: `/home/xn--9d0b27ilqohhkr7l/sermon-shorts-media/music`. Only CC0 catalog metadata IDs with a safe `.mp3`/`.ogg`/`.wav` basename, matching native decode-report SHA and positive duration are served. Symlink ancestors/files, traversal, missing/invalid metadata, unsupported methods and malformed/multipart ranges fail closed. No filenames/paths, keys, music assets or directory listing are published; no external request is made. PHP validates the trusted metadata/report and safe file path without hashing entire audio per request.
- `tests/background_ui.cjs` covers modal transactions, seek, invalid/missing/bound offsets, persistence, loop/timing estimates, measured body replacement, and stale offsets using DOM doubles. `tests/music_native.php` is included in the existing `tests/verify_admin.py` runner for native selection/body/final/API/auth/range/path cases. Real browser appearance/audio and native PHP/media checks remain integration responsibilities; no deployment is performed by this implementation.

## Current STEP02 review contract (supersedes historical candidate controls below)

- Exactly **one of three** body-only candidates is selected. New worker metadata includes `previewVersion:2`, `speed:1`, and `captions:[{start,end,text}]`; caption timestamps are **clip-relative, unsped media seconds**, not sermon-global or browser-rate-adjusted. STEP02 media has no burnt captions, intro, ending slides or background music. The authenticated video remains native `controls`, explicitly unmuted with normal volume. Review playback defaults to **1.2×**, supports **1.0–1.8× in 0.1 steps**, and clamps native playback-menu changes into that range. It is independent of final rendering speed.
- A black caption area below each video follows `currentTime` on time/seek/rate events. Expanded review controls edit cue start/end/text, seek to a cue, and add/delete cues. Unsaved edits prevent advancing/rendering and warn before leaving; polling does not replace dirty editors. Caption text is inserted as text, never HTML.
- `POST action=saveCandidateCaptions` takes `id`, singular `candidateId`, `captions` (JSON array), and required optimistic `captionsRevision` (integer, initially `0`). Login, CSRF, strict current-draft role/account ownership and awaiting-selection state are required. Only IDs `1..3` are accepted. Maximum 512 cues; each cue has finite numeric `0 <= start < end <= durationSeconds`, nondecreasing starts, nonblank text of at most 2000 Unicode characters, and at most 100000 total characters. `[]` intentionally clears captions; missing/null/non-array input is invalid (422).
- Save atomically writes **exactly** `{candidateId,captions,captionsRevision}` to private `queue/<id>/candidate-captions/<candidateId>.json`, increments revision and returns the same object. Directory/file permissions are 0700/0600. GET overlays this file onto worker metadata and returns `captionsRevision` (default 0), restoring corrections on refresh. Symlink/corrupt corrections are not exposed. Stale revisions return 409, preserving the first writer. All saves/body/final requests share `queue/.drafts/<owner>/.lock`; corrections are blocked after `selection.json` exists.
- Body preview and final requests carry `captionsRevision`; PHP rejects stale selection revisions and builds selected-only `candidateOverrides:[{id,captions,captionsRevision}]` from the authoritative private file, never a client-supplied override. Unedited candidates retain the legacy no-override path. Body request JSON includes the immutable override; finalization requires the completed body request's override to match and freezes it again in `selection.json`. Editing captions invalidates the previous body preview. Final retries consume the frozen snapshot.
- Body/final speed accepts **1.0–1.8× in 0.1 steps**, defaults to **1.2× for new selections**, and retains valid existing saved choices. Rendered body/final previews play at 1× to avoid double speeding. Background choices remain in the body-design modal; music selection/start position now live in STEP03's dedicated music dialog (above); all other intro/ending/font/order/duration/transition/upload settings remain unchanged.
- Source inspection found the former candidate UI forced `video.playbackRate = 1`; no `muted` defaults existed. This UI change does **not** establish the production clip's audio-stream cause or prove audible playback. Worker/media inspection and real-browser/native PHP checks belong to integration; DOM-double tests are behavior coverage, not visual/audio proof.

## Four-step UI (historical baseline; current review contract above takes precedence)

1. Title plus a public single-video YouTube URL, with fixed-channel latest-video autofill for empty/new drafts. No upload input or source switch is shown; saved legacy uploads remain usable and the API still supports uploads. Save-and-next waits for source-reference persistence. Metadata edits autosave every two seconds; unsaved edits warn before navigating away. See the latest-video endpoint contract below.
2. Optional **1-second intro**: show the existing title on the selected background immediately before the video. New/reset drafts default `introEnabled:true`; existing drafts missing this field remain false. A dedicated title-on-background canvas updates with title/background edits and hides when disabled; it is a layout reference, not rendered media. Intro uses global `backgroundId` (including final selection overrides); each ending defaults to inheriting it but may select its own catalog background. No independent image upload or intro duration input. Ordered ending texts, maximum ten / 300 Unicode characters each. Every raw ending has a dedicated preview; add/remove/up/down controls carry its background selection with the text. Blank entries remain in the immutable queued request so raw indices stay aligned; the renderer skips blank text/background pairs together. Trusted 96-photo catalog, centered cover and black 58% canvas overlay. The canvas is an approximation of ending layout, not an AI video preview. Failed image loads block analysis.
3. Only worker-produced, distinct three-candidate descriptors **and all three existing private video files** produce video controls. No fabricated clips, heuristic client-side excerpts or fallback thumbnails. Select 1–3 candidates (or select all); each produces a separate short. Speed 1 / 1.1 / 1.2, trusted background and server-catalog music are shared across all selections; controls on each card stay synchronized. Speed affects browser playback immediately; background/music changes apply to final rendering, explicitly not to the already-rendered candidate. Selected options survive refresh. Missing AI configuration is explicit; original/draft saving remains available.
4. Finalization writes immutable selection for the worker. UI progress is numeric only when the worker reports a finite 0–100 value; unknown progress is an indeterminate progress element. No invented percentages, timers or pretend completion.

The completed tab displays the latest 20 metadata records, without seven-day expiry. Physical pruning remains authoritative in the worker. The legacy global ending setting endpoint remains for existing integrations but the wizard uses explicit ordered texts.

## Optional ending slides

`endingEnabled` is a strict boolean snapshot field, defaulting to `true` only when absent for compatibility. HTTP form values are exactly `true`/`false`; native booleans are also accepted by validation. Null, integers, other strings, arrays and objects are rejected. It is persisted in draft, immutable analysis request and final `selection.design` (including retry snapshots).

The global **엔딩 사용** checkbox controls inclusion in final output. Off leaves raw ending texts, all background/font/duration/transition overrides, and every `storyboardOrder` token intact. Cards remain editable but dimmed, with a visible `미사용 · 설정 보관` status and descriptive accessibility labels. Re-enabling restores the exact saved arrangement. The worker filters disabled endings only from the active rendering timeline; UI previews of retained cards are editing references, not a claim they will appear in output.

## Production queue visibility and failed-job retry

The bottom queue UI has been removed. `완성된 쇼츠보기` now combines active **final-production** cards and existing finished-review cards. Queue responses add `productionPhase` (`analysis`/`final`) and `finalProducing`. An `analyze` request becomes final production only when its durable `selection.json` exists; queued analysis and unselected `awaiting_selection` jobs are excluded. A final selection still waiting for worker pickup is shown with indeterminate progress, never reused analysis percentages. Final cards use supplied finite progress only and otherwise an indeterminate HTML progress element. The open completed tab refreshes every five seconds. `sourceJobId` links review outputs to jobs (with manifest parent/status-result fallback), suppressing the producing card at publication while retaining existing video DOM elements between polls.

`POST shorts-queue.php action=cancelProduction&id=<32 lowercase hex>` is the **explicit destructive producing-card action**, protected by login, CSRF, and strict role/account ownership even for full admins. Only final-production jobs are accepted, including a job that completed between confirmation and the POST. It atomically persists `queue/<id>/delete-request.json` with `{id,requestedAt,deleteOutputs:true}` before hiding output; replay preserves the timestamp. It then attempts to tombstone/unlink only correlated review output videos; the worker owns asynchronous job/output cleanup. Success returns `{deleted:true,cleanupPending:true}`. The job state becomes `canceled`, not a project deletion: the project remains retained/editable. Legacy project deletion/pruning still writes only `{id,requestedAt}` and retains its previous completed-output semantics. Only the literal boolean `true` enables the destructive contract.

Review list/video/download paths independently consult that durable marker, denying late publications immediately and using the existing exact `.deleted-<reviewId>` tombstone: single-link regular file, mode 0600, exactly eight bytes `deleted\\n`. The queue `finalPreview` endpoint also denies explicit destructive cancellations. Candidate/queue caches and source cleanup are worker-owned; PHP never sweeps other projects or shared assets. Full-admin visibility does not grant destructive ownership of another account's job.

- Queue list visibility is separate from completed-video retention/deletion. `completed` entries are omitted when `queue/<id>/dismissed.json` exists or when completion age is **>= 86400 seconds**. `status.json.completedAt` is authoritative; only an absent key permits fallback to persisted `status.json.updatedAt`. Invalid/null timestamps remain visible; future timestamps remain visible until their age reaches 24 hours. No `now`, file-mtime, or request-time fallback. Active and failed entries remain visible even with a marker.
- `GET shorts-queue.php` adds `currentJob` for the owned draft job independently of list filtering. The wizard uses it to keep progress/completed-video state after list hiding. List entries add `canManage`; legacy unowned jobs remain inspectable for full admins but have no mutation controls.
- `POST action=dismiss&id=<32 lowercase hex>` requires login, CSRF and strict role/account ownership, and only accepts a completed job (409 otherwise; invalid/missing/unowned ID 404). Returns `{ok:true}`; repeated dismissal is safe. It writes only `dismissed.json` containing `id`, `dismissedAt`, `reason:"manual"`. Request, status, source, generated media and review records are untouched. This legacy API remains compatible, but there is no longer a bottom-queue dismissal control.
- `POST action=retry&id=<32 lowercase hex>` has the same auth/CSRF/ownership requirements and accepts only `failed`. It validates the stored source and design through the existing analysis submission path. Final selection design overrides analysis-time styling; original source/URL cannot be overridden by selection design. Upload retries copy the original failed-job source, not the unrelated current draft source. Missing/invalid source/design/obsolete selection options return 422; unavailable AI configuration 503. Another nonterminal current draft job blocks replacement with 409.
- Retry creates a **new immutable ID**, phase `analyze`, step 3, with automatic YouTube upload off. It does not copy candidate files, final media, or `selection.json`, does not schedule finalization, and does not apply old candidate IDs to new analysis candidates. Valid old selection options are retained as `retrySelection` reference in the new request/draft; the user must select a new candidate, render its preview, and confirm final production. The UI warns about renewed AI costs and replacing the current draft before submission.
- Completed/partial-paid-output replay is rejected with 409 if status has results, a completion timestamp, or a final-preview reference, or the job has `selected.results.json`, `preview.completion.json`, or `final-preview.mp4`. This deliberately conservative guard can require manual investigation for stale receipts; retry never deletes receipts to force another paid run.
- The existing account-scoped filesystem lock serializes retries. A durable `queue/<failed-id>/retry.json` reserves one target ID before publication. Repeated requests return 200 `{id,reused:true}` once that job exists, including retries after a lost HTTP response; otherwise the same reservation is used to finish publication after interruption. A new publication returns 202 `{id,status:"queued"}`. No worker contract change is required. A failed retry can itself be retried via its own new ID, but the original failed job cannot produce multiple retry jobs. The in-memory PHP fixture tests verify sequential replay, not OS-level simultaneous lock contention.
- Caveat: a process crash after publishing the new job but before saving its draft can leave the existing retry job visible in the queue without moving the wizard draft. Replays still return the same job and never republish/rebill. Existing request/status media are immutable throughout. Browser appearance and real worker/media processing are parent integration checks; DOM-double tests are not browser proof.

## Intro text and caption-review presentation

The shared title/intro content input accepts Enter. Browser and PHP normalize CRLF/CR to LF and preserve internal newlines through draft save/reload, card/modal canvas previews, and `selection.json.design.title`. Existing 100-character bounds and non-newline control-character rejection remain. A blank draft title remains permitted; starting new analysis still requires a nonblank title.

STEP02 navigation is `← 이전` / `다음 →`. Its existing analysis-start control lives directly below the existing instruction in a bordered tools panel, retaining the same ID, explicit-click trigger, and duplicate-request protection. The two redundant stage/candidate explanatory paragraphs are removed, not the actual progress/candidate controls.

Candidate caption review opens a native dialog: existing actual preview video and speed control on the left, original timestamp/text editor on the right, stacked on narrow screens. Save uses the unchanged `saveCandidateCaptions` API and optimistic `captionsRevision`; 401/403/409 retain edits, pending saves block dismissal, cancel/Escape restore original captions without a write, and candidates remain isolated. The same media element is moved back after closing, preserving currentTime and playback rate.

Playback captions use presentation-only sentence-priority pages, measured to at most three lines. Long sentences wrap at whitespace and then Unicode code-point boundaries without dropping source characters. Pages receive deterministic character-weighted subdivisions of their own original cue interval. Overlapping pages time-share each common boundary interval so no frame combines more than three lines. This may repeat a page across overlap boundaries; it never moves it outside its source cue. Original editor text/timestamps and persisted payloads are not automatically rewritten or split. Pagination follows source currentTime, so changing playback speed requires no timestamp transformation. Browser screenshot/playback checks remain integration checks; Node DOM doubles and pure paginator checks are not visual proof.

## HTTP API

All routes retain existing full/shorts authentication and secure session behavior. All mutations require `X-CSRF-Token`. Legacy site AJAX remains full-role-only. Clean `/admin` login/logout routing is unchanged.

`GET /DKEngine/shorts-queue.php`:

```json
{
  "items": [{"id":"<32 hex>","title":"…","status":"awaiting_selection","stage":"ready","progress":null,"candidates":[]}],
  "draft": {"title":"…","endingTexts":["…"],"backgroundId":"sky","introEnabled":true,"step":3,"sourceType":"upload","youtubeUrl":"","sourceUploaded":true,"sourceName":"sermon.mp4","id":"<32 hex>","selection":{"candidateIds":["1","2","3"],"speed":1.1,"backgroundId":"forest","musicId":"none"}},
  "aiConfigured": true,
  "music": [{"id":"none","label":"음악 없음"}],
  "musicUnavailableReason": "…"
}
```

`id`, `selection`, `sourceName` are optional. A missing draft starts blank. `sourceUploaded` is recomputed from a nonempty, non-symlink server source; it does not claim that a browser input still has a file. All new jobs and drafts are scoped to the authenticated role/account identity. Full admins may additionally inspect unowned legacy queue jobs; shorts-only users cannot inspect unowned legacy queue jobs. Completed review retains its existing shared authenticated visibility.

POST actions use multipart or form encoding:

- `action=saveDraft`: title, sourceType (`upload` or `youtube`), youtubeUrl, endingTexts JSON array, backgroundId, introEnabled (`true` or `false` form strings, stored as a JSON boolean; omitted legacy values default false, other values rejected), step 1–4; optional source multipart upload. Optional candidateIds (JSON array form string)/speed/musicId and **selectionBackgroundId** preserve final selection independently of the step-2 background. Uploaded file MIME must be MP4/MOV/MKV/WebM, nonempty, <= 2GiB. Successful response `{draft:…}`. Uploading a new original or changing analysis inputs drops the old draft job association (already-queued immutable jobs are not edited).
- `action=analyze`: snapshots current saved source/URL and metadata to a new private job; returns 202 `{id,status:"queued"}`. Existing nonfailed draft job is returned idempotently; a failed current job returns 409 directing the caller to the explicit `retry` action. Missing title/source returns 422; missing AI capability returns 503 without creating an analysis job.
- `action=finalize`: id, candidateIds (JSON array form string), speed, backgroundId, musicId. Requires owned current draft job, state `awaiting_selection`, valid three candidates and all three actual files. Writes atomic selection; identical retries are accepted, different choices after finalization return 409. Returns 202.
- `action=resetDraft`: clears only the account draft/source, not queued originals or jobs.
- No action: legacy upload request with startSeconds 0–86400 and durationSeconds 31–51 remains supported; worker request omits phase. Legacy queued requests remain readable by full admins.

`GET|HEAD /DKEngine/shorts-queue.php?action=preview&id=<32hex>&candidateId=1|2|3` authenticates and checks ownership, job descriptors and fixed regular file path. It serves video/mp4 with single/suffix/open-ended byte ranges, HEAD, 206/416 and no-store. Session unlocks before streaming. Clients cannot supply filenames, paths or arbitrary URLs. All three candidate files must be available before any is exposed.

## Private disk layout

Existing root: `/home/xn--9d0b27ilqohhkr7l/shorts-queue`, provisioned outside docroot. Root must exist and must not be a symlink. PHP creates private draft subdirectories; umask 0077, directories 0700, files 0600.

```
shorts-queue/
  capabilities.json
  .drafts/<sha256(role + NUL + uid)>/
    .lock
    source                 # persisted uploaded source, not browser state
    draft.json
  <32 lowercase hex id>/
    source                 # fixed copy for upload jobs; YouTube worker creates it
    request.json
    status.json            # worker writes atomically
    preview-1.mp4
    preview-2.mp4
    preview-3.mp4
    selection.json         # PHP writes atomically, worker consumes
```

Account locking serializes saves/finalization across independent sessions. Session regeneration/refresh does not lose the account draft. Different accounts/roles receive different owner hashes. A shared shorts passphrase represents one shared shorts account; people using that same identity intentionally share its draft. New queue jobs contain `owner` hash; the worker may ignore that extra nonsecret field, but must preserve it in request.json.

### Font and per-ending background fields

`saveDraft` and immutable analyze requests carry optional `fontId` (default `nanum-gothic`) from the exact enum `nanum-gothic`, `nanum-myeongjo`, `nanum-square-round`. Explicit null, unknown values and paths are invalid. Optional `endingBackgroundIds` is an array (JSON-encoded for form submissions) exactly parallel to **raw** `endingTexts`, including blank entries. Each entry is null (inherit the current global background, including final selection overrides) or a valid existing background ID. Absence means all null; explicit null, non-list, wrong length and invalid IDs are rejected. Draft restore preserves these fields, and changing either invalidates the draft job reference without modifying an existing immutable request.

The canvas maps intro title **90px at 1080px width** to 30px at 360px preview width; endings use **54px at 1080** / 18px at 360. Text wraps within 78% width and shrinks to fit height, without truncation. Browser FontFace loads the selected installed font through authenticated `GET|HEAD /DKEngine/shorts-font.php?id=<fontId>`; font load failures explicitly identify fallback preview typography. No client path is accepted. The endpoint only maps to `/usr/share/fonts/truetype/nanum/{NanumGothic.ttf,NanumMyeongjo.ttf,NanumSquareRoundR.ttf}`, requires normal admin authentication, rejects symlinks/noncanonical paths, and serves private/no-store font/ttf. PHP's runtime needs read access to those regular installed files. The existing builder copies all web PHP files, including this endpoint; no new builder option or remote write is needed. Browser appearance and authenticated font-file delivery on the integrated server remain parent verification steps.

Published analyze request:

```json
{"id":"<32 hex>","owner":"<64 hex>","phase":"analyze","title":"…","endingTexts":["first","","second"],"endingBackgroundIds":[null,null,"forest"],"fontId":"nanum-gothic","backgroundId":"sky","introEnabled":true,"sourceType":"upload","youtubeUrl":""}
```

For YouTube, `sourceType:"youtube"`, canonical `youtubeUrl:"https://www.youtube.com/watch?v=<11 char id>"`, no uploaded source required. PHP accepts only http(s) youtube.com/www.youtube.com/m.youtube.com `/watch?v=`, `/shorts/<id>` or youtu.be `/<id>`, canonicalizes to HTTPS watch, rejects credentials, ports, playlists, other hosts and invalid video IDs. The worker independently validates and enforces bounded ingestion. No private cookies, arbitrary-host downloader, playlist importer or optional SRT input was added. Failed acquisition must offer local upload fallback; the UI does.

Worker status:

```json
{"id":"<32 hex>","status":"awaiting_selection","stage":"ready","progress":null,"candidates":[
 {"id":"1","startSeconds":10,"durationSeconds":40,"previewFile":"preview-1.mp4","musicId":"none","speed":1,"backgroundId":"sky"},
 {"id":"2","startSeconds":90,"durationSeconds":40,"previewFile":"preview-2.mp4","musicId":"none","speed":1,"backgroundId":"sky"},
 {"id":"3","startSeconds":170,"durationSeconds":40,"previewFile":"preview-3.mp4","musicId":"none","speed":1,"backgroundId":"sky"}
]}
```

Statuses: queued, analyzing, awaiting_selection, rendering, completed, failed. Optional error string. Progress is null or finite 0–100. Candidate IDs are distinct strings, starts must differ, duration >0 and <=180, filenames exactly match IDs. PHP exposes no arbitrary candidate filename supplied by the client. Candidate reason may exist in worker data but is not required by UI.

Atomic `selection.json` contains **only**:

```json
{"candidateIds":["1","2","3"],"speed":1.1,"backgroundId":"forest","musicId":"none"}
```

`candidateIds` contains 1–3 unique strings from `"1"`, `"2"`, `"3"`, sorted by PHP before persistence. Settings are shared, not per-candidate. Invalid/missing IDs, duplicates, numeric IDs, unknown IDs and empty final selections return 422. `saveDraft` accepts `candidateIds=[]` to clear a draft selection. Legacy `candidateId` is accepted when `candidateIds` is absent; legacy saved selections are normalized on restore/retry without rewriting already-finalized snapshots. Preview URLs still use singular `candidateId`.

The worker renders selections sequentially as separate ordinary completed review records with deterministic child IDs. The parent stays rendering until every selected output is complete; only parent `status:"completed"` triggers the UI completed-tab transition. Partial child results never trigger that transition. Legacy on-disk `candidateId` jobs remain supported by the worker.

## AI and music capabilities

Worker atomically publishes private nonsecret capabilities.json, maximum 1MiB. No API key is ever read or returned by PHP. `aiConfigured` must be boolean true; absent/malformed file defaults false. Credential provisioning belongs to operator/worker environment (agreed `/etc/sermon-shorts/ai.env`), not the UI.

Music always includes none. Actual cached, verified tracks may be advertised as `{id:"inc-usuan1100626",label,attribution,licenseUrl:"https://creativecommons.org/licenses/by/4.0/"}`. PHP sanitizes entries (up to500), validates lowercase ISRC IDs and canonical HTTPS CC-BY-4.0 link; final selection must be in the current server allowlist. Noncached/autosong placeholders are not added. Empty catalog explicitly says music unavailable.

The UI describes these as **출처 표기 조건 무료 음악**, shows the selected credit and safe license link, and tells publishers to include credit. Completed `review.json` may contain a `musicAttribution` UTF-8 string (<=5000 bytes), displayed verbatim as text beside a copy-credit button. No untrusted HTML is rendered. A blocked Clipboard API falls back to visible manually copyable credit.

## Completed retention migration

`review.json` keeps id/title/completedAt; expiresAt may be null or omitted. Valid old expiresAt strings are ignored for retention, not used as a seven-day gate. Malformed optional timestamps still reject corrupt records. PHP lists at most20 newest completions. Video endpoints no longer interrupt an old-but-retained video based on elapsed days. Only the worker deletes old completed bundles; originals are not deleted by PHP. Downloaded copies cannot be revoked.

## Verification and limits

Commands run without deployment:

```
python3 tests/verify_admin.py --ssh
node --check web/shorts-admin.js
node tests/background_ui.cjs
```

Native PHP suite executes actual queue/review endpoints with memory-only sessions and memory-only filesystem fixtures through SSH stdin. No remote test files, session files, DB calls or production mutations are created. Checks cover role isolation, auth/CSRF, invalid inputs, YouTube host validation, fixed preview paths, actual range bytes/HEAD/errors, ordered texts, atomic metadata/selection persistence, catalog allowlisting, review attribution and latest20 schema. Build checks retain source-hash guards, all legacy admin tabs and DOM escaping. JS checks cover all96 backgrounds, stale/error behavior, server-source restoration with empty file input, slide ordering, real endpoint URLs for three previews, selection refresh, speed/background/music, no fake progress and missing AI.

Not established by these checks: actual browser layout/accessibility on devices, a real HTTP multipart upload, Nginx/PHP body/time/disk limits, media decoding/seeking, long source copies, concurrent real filesystem ownership, live AI transcript/selection, YouTube acquisition or worker render end-to-end. Those require parent integration against the real application and configured worker. No claim of real AI previews can be made until that worker actually supplies them.

## URL-only intake and latest channel video (2026-12-03)

- The source UI now exposes only a YouTube URL and title; no upload input or source switch. Existing upload API requests and saved uploaded drafts remain supported. A saved upload draft retains its source until a URL is entered. Intro/background/roles/routes/tabs are unchanged.
- Authenticated `GET /DKEngine/shorts-latest.php`, with **no query parameters**, returns HTTP 200 `{ "youtubeUrl": "https://www.youtube.com/watch?v=<11-character-id>", "title": "…", "publishedAt": "<Atom timestamp>" }`. Both full and shorts roles can call it. 401 means login expired, 400 rejects any parameters (including URL/channel overrides), 405 rejects non-GET, 503 means unavailable/malformed/empty feed or missing PHP cURL/SimpleXML. Responses are JSON and `Cache-Control: no-store`. GET is read-only and requires no CSRF token.
- The handle `https://www.youtube.com/@LIGHTHOUSE-tHEchurch/videos` and its actual feed were inspected read-only. Canonical fixed channel ID: `UC7vxmV_X0FSKCuqj_N-soww`; feed: `https://www.youtube.com/feeds/videos.xml?channel_id=UC7vxmV_X0FSKCuqj_N-soww`. The server accepts no user-controlled remote destination. TLS verified, HTTPS-only, no redirects, 3-second connect/8-second overall timeout, 512 KiB response ceiling, no external XML entities/DTDs/network entity loading. Session lock released before network I/O.
- Select newest valid publication among the bounded feed entries, rejecting wrong-channel IDs, malformed records and future publication timestamps. **No Sunday filter.** Atom does not supply reliable live/upcoming flags: future publications are excluded, but currently-live or scheduled entries with already-published feed timestamps cannot be reliably excluded. This is not a claim of videos-tab-only/live filtering.
- Page open loads the latest feed after server draft restoration. Only a completely empty draft and unchanged empty title/URL receive autofill. Existing title, URL, job or uploaded source blocks autofill. Edits during draft restore are preserved; revision and generation guards discard delayed responses after editing/reset. New-draft reset starts a new lookup. Failure/status is visible and manual title/link entry always remains available. Normal autosave persists a successful autofill.
- Runtime prerequisites added: PHP cURL and SimpleXML/libxml, outbound HTTPS to the fixed YouTube feed. No API key or worker setting is changed.
- Checks: `python3 tests/verify_admin.py --ssh` passed **361 PHP assertions**, including actual endpoint auth/method/parameter/status checks for both roles with memory sessions and injected feed fixtures; no remote files or production data written. `node tests/background_ui.cjs` covers normal autofill, saved/user-edit protection, delayed restoration/reset, invalid/missing/failure fallback, and existing wizard behavior. These are DOM doubles, not browser appearance proof. Parent owns browser/deployment integration.

### Artifact handoff

`dist-admin/` was **not regenerated** in this scoped change; do not deploy its stale UI. The builder requires trusted external sibling assets outside this agent's church-admin-only filesystem scope. A release operator/parent with that scope must run:

```sh
python3 build_admin_patch.py --admin inspection/admin.php --ajax inspection/ajax.php --output dist-admin-youtube-latest
```

The output directory must not already exist. This copies all new endpoint/library files and compiles the updated UI into the full-admin artifact; it validates the 96 trusted sibling background photos without copying them. Do not use test fixtures as release assets. Tests built isolated fixture artifacts only. No deployment performed.

## Multi-selection handoff

Changed release sources: `web/shorts-admin.js`, `web/shorts-panel.html`, `web/shorts-queue.php`, `web/shorts-queue-lib.php`. The builder compiles the panel into `admin.php` and copies the standalone panel/JS and PHP API files into `DKEngine/`; preserve the rest of the generated authenticated admin bundle. Existing dist directories were not regenerated: trusted external photo inputs are outside this agent's scope. Parent/release builder command (new output directory):

```sh
python3 build_admin_patch.py --admin inspection/admin.php --ajax inspection/ajax.php --output dist-admin-multi-selection
```

No deployment. PHP endpoint/native and DOM-double verification covers 1/2/3 selections, malformed/empty IDs, legacy input/restoration, shared settings, select-all/deselect-all, refresh, immutable persistence and partial-parent completion gating. Actual browser visual verification remains pending.

## Source publication date and intro footer

`sourcePublishedDate` is an editable source-step date, persisted in drafts, analysis requests, and the immutable final `selection.design` (the final design overrides the earlier request). Its value must be a string: either an actual Gregorian calendar date in exact `YYYY-MM-DD` format (years 0001–9999) or `""`. Missing legacy values normalize to `""`; null, nonstrings, malformed dates and impossible dates are rejected. This is design metadata and changing it does not invalidate analyzed candidates.

Latest-video autofill and the latest-ten picker convert `publishedAt` to `Asia/Seoul` before setting the field. Missing/unparseable timestamps yield an empty date. Date edits participate in the existing revision guard and draft restore protection; automatic latest loading does not overwrite an existing date-only draft. Explicit latest/picker selection intentionally replaces the selected video's metadata.

Intro canvas and card-modal previews retain the existing title, adding a white footer scaled from 1080×1920: thin horizontal rules x=80..1000 at y=1740 and y=1820; 30px text with baseline y=1792, left-aligned `순천 더교회` at x=96, right-aligned date at x=984. With an empty date only the church label remains. Ending previews have no footer. Renderer integration and real browser appearance verification are owned by the parent.

## Single-body rendered preview contract (2026-07-03)

- New finalization accepts exactly one candidate. Historical multi-candidate records remain parseable/readable; existing worker jobs are not rewritten.
- Authenticated, CSRF-protected `POST action=bodyPreview` requires the owned active draft/job, an awaiting-selection state, one candidate, and valid speed/background/music plus boolean `removeSilence` (form strings `true`/`false` accepted). At most 20 immutable revisions are created per job.
- PHP publishes `body-previews/<32-lowercase-hex>/request.json` atomically: `{revision,candidateId,speed,removeSilence,backgroundId,musicId}`. Worker owns fixed `status.json` and `preview.mp4` within that directory. Status contains matching `revision` and `queued|rendering|completed|failed`, with optional `error`.
- Authenticated `GET action=bodyPreviewStatus&id=...&revision=...` returns request/status. `GET|HEAD action=bodyPreview` streams only that completed revision's fixed video, with range support. Ownership/path/symlink checks apply; incomplete/missing files cannot be served.
- New finalization writes singular `candidateId`, `bodyPreviewRevision`, and `removeSilence`; PHP and worker require completed revision settings to match candidate, speed, silence, background, and music exactly. Intro/date/storyboard design remains frozen from the current draft at finalization.
- Body modal defaults new silence removal on, exposes speed and a conservative long-silence toggle, and requests asynchronous worker rendering. Original candidate video playback stays at 1x; it is not evidence of applied edits. Changed settings invalidate the old video and revision; pending/errors are visible. Autosave preserves the revision/settings, and refresh revalidates status.
- Summary title now omits “배경 /”; background functionality is unchanged.
- Verification: Node DOM-double suite covers singular selection, pending/failed/completed preview, invalidation, and matching final request. Local PHP unavailable (`FileNotFoundError: php`); native PHP suite and real browser/worker integration remain required before production deployment.

### Source download and analysis status (current UI)

- Source action explicitly reads **영상 다운로드 및 AI 분석 시작**. Existing save/analyze/idempotence flow is retained; a known failed current job directs to the explicit existing retry flow instead of silently submitting another analyze request.
- Analysis shows worker-reported `starting_analysis`, `downloading_source`, `inspecting_source`, `reading_captions`, `transcribing`, `selecting_excerpts`, `rendering_candidate_1/2/3`, and `candidates_ready` with Korean labels. Unknown/missing stages fall back to status, not a guessed stage. The explanatory sequence is static documentation, not fabricated completed-stage history.
- The analysis progress element is active only for queued/analyzing jobs. Numeric progress requires a finite numeric 0–100 worker value; otherwise indeterminate. Failed/ready/completed states hide the activity indicator and clear aria-busy. Failure text uses textContent with a readable missing-error fallback; the backend is responsible for safe error messages rather than raw downloader logs.
- Failed analysis exposes the same confirmation, duplicate guard and `POST action=retry` flow as the queue, including when only owned `currentJob` is returned. Refresh continues polling currentJob independently of queue visibility. No automatic paid retry.
- Runtime sources changed: `web/shorts-admin.js`, `web/shorts-panel.html`. Existing PHP API remains unchanged. DOM-double coverage added in `tests/background_ui.cjs` for exact stage labels, unknown/missing fields, real/invalid progress, currentJob-only restoration, terminal indicator shutdown, retry and duplicate submission prevention. Node syntax and suite pass. `python3 tests/verify_admin.py` passes fixture build/structural checks but native execution is blocked by missing local `php`; SSH mode references a key outside this child's allowed filesystem scope and was not run.
- No deployment or dist regeneration. Parent builds with trusted sibling media access into a new directory: `python3 build_admin_patch.py --admin inspection/admin.php --ajax inspection/ajax.php --output dist-admin-analysis-status`. Deploy the generated authenticated bundle, including compiled `admin.php` and `DKEngine/shorts-admin.js`/`shorts-panel.html`, not stale existing dist files. Parent owns browser appearance, real authenticated worker and native PHP verification.

### RapidAPI source preparation progress (UI integration)

- Both `preparing_source` and `downloading_source` belong to the initial download phase, before the unchanged caption/inspection/transcription/selection/rendering stages. The analysis status distinguishes **영상 파일 준비 중** (provider preparation) from **서버에 원본 저장 중** (server byte transfer); neither is labeled AI analysis while downloading.
- `preparing_source.progress` is the provider's measured numeric percentage, not an elapsed-time estimate. `downloading_source.progress` is the actual transferred-byte percentage only when the backend knows the total. Each is stage-local, not overall workflow completion. The existing UI accepts finite numeric 0–100, including zero and decimals; absent/null/invalid values remove the progress value and any old percentage. A preparation value of 100 does not mark the workflow completed.
- Failed stages retain their readable label in analysis status and existing queue/retry error details. Failure hides/clears the analysis indicator; the existing confirmed retry endpoint resumes indeterminate queued progress. No new buttons, automatic retries, authorization changes, or alternative download flow.
- Regression coverage in `tests/background_ui.cjs`: both stage labels/download grouping; 0/decimal/100 and null/missing/string/out-of-range progress; currentJob-only restore and refresh; duplicate-start prevention; missing error fallback; failed-stage details; indicator shutdown and existing retry without stale progress. Node syntax and DOM-double suite pass. `python3 tests/verify_admin.py` completes fixture build and structural assertions, then stops at native execution with `FileNotFoundError: php`; parent owns native PHP via SSH.
- Runtime sources: `web/shorts-admin.js` and `web/shorts-panel.html`. Parent must build a fresh authenticated bundle and deploy generated `DKEngine/shorts-admin.js`, `DKEngine/shorts-panel.html`, and `admin.php` (the panel is embedded by the builder), together with independently integrated worker/provider files. No dist files were regenerated or deployed by this UI task. Real authenticated browser appearance/behavior and production worker verification remain parent-owned; DOM doubles are not browser proof.

### STEP 04 composed preview and private-upload preference

- `autoUploadYoutube` is a strict boolean persisted in draft fields (default false) and copied from the draft into immutable final selection. Editing this choice after finalization cannot rewrite an existing selection.
- STEP 03 now leads to STEP 04 settings before submitting final production. STEP 04 has the upload switch and final submit; completion stays on STEP 04 rather than redirecting away.
- Worker atomically publishes queue job `final-preview.mp4`; authenticated owned `GET|HEAD action=finalPreview&id=...` serves it only after job status is completed, with ranges and symlink checks.
- Capability `youtubeUploadConfigured` defaults false. UI explicitly shows connection required when absent; the switch is a saved preference, not proof of an upload. Current backend intentionally has no configured uploader and reports `youtubeUpload.status=not_configured` when requested, otherwise `disabled`. Never claims public posting or actual success.
- Status contract: `youtubeUpload:{status:pending|uploading|uploaded|failed|not_configured|disabled,error?,videoId?}`; PHP exposes bounded/sanitized fields and UI restores them from polling. Any future uploader must enforce PRIVATE visibility and configure real OAuth separately.
