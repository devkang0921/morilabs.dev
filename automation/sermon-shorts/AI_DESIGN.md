# Explicit AI design and saved-source analysis

Backend-only runtime additions in `sermon-shorts`. PHP owns authenticated requests,
project drafts, optimistic application, the authoritative project usage ledger and
history. This worker never writes a project draft. No deployment, real paid model
request, credential read, asset download, or model-environment change is part of
this implementation.

## Runtime installation (install together)

Install these **new modules** root-owned alongside the existing Python runtime at
`/usr/local/lib/sermon-shorts-review/`:

- `ai_design.py` — bounded full-context prompt, licensed metadata catalog, strict
  design schema and runtime result validation.
- `ai_design_queue.py` — fd-based immutable revision intake, one-attempt receipt,
  result recovery and revision-only status publication.
- `grounded_endings.py` — v2 private evidence schema/validation and sentence paragraphs.
- `source_analysis.py` — download-only readiness, explicit analysis batches,
  source/transcript cache reuse and private durable attempt mirror.

Opt-in automatic review preparation additionally requires the runtime bundle and
fixed PHP bridge documented in `REVIEW_PREPARATION.md`; it remains separate from
hands-free automatic production.

Update these **existing runtime modules** in the same installation:

- `ai_provider.py`
- `candidate_pipeline.py`
- `queue_worker.py`
- `pipeline_queue.py`
- `project_lifecycle.py`

**Also install `deploy/pipeline_entry.py` as
`/usr/local/lib/sermon-shorts-review/pipeline_entry.py`.** Its fixed mode allowlist
now includes `ai-design`, `download`, and `analysis`. Installing only the modules
or only the PHP/UI is insufficient: an old launcher rejects these new modes.
Existing `analyze`, `final`, `regenerate`, `preview`, `enrich-endings` remain valid.
The existing queue entry/service/timer and serialized bounded transient unit are
reused; no new daemon or service is introduced.

Keep the existing imported runtime closure installed: `candidate_captions.py`,
`body_edit.py`, `body_preview.py`, `review_handoff.py`, `ending_suggestions.py`,
`ending_slide.py`, `music_catalog.py`, `media_root.py`, `youtube_source.py`,
`rapidapi_youtube.py`, `render.py`, `composition.py`, `slide_timing.py`,
`music_envelope.py` and their existing renderer/assets dependencies. No new Python
package dependency is needed. Ownership stays root-owned code, renderer-owned
private job state, and site-owned public queue JSON at mode 0600.

PHP changes remain in its existing deployment modules, not in this directory.
The PHP public actions are `requestAiDesign`, `aiDesignStatus`, `applyAiDesign`;
download/analysis/history endpoints and authoritative `usage.json` live there.
Install the matching PHP implementation before enabling the controls.

## Model setup

`ai_provider.model('design')` uses the existing provider selection (`AI_PROVIDER`,
or its existing credential-based default):

| Provider | Design default | Optional override |
| --- | --- | --- |
| OpenRouter | `openai/gpt-4.1` | `OPENROUTER_DESIGN_MODEL` |
| Direct OpenAI | `gpt-4.1` | `OPENAI_DESIGN_MODEL` |

Selection remains `openai/gpt-4.1-mini` / `gpt-4.1-mini`; transcription remains
`openai/whisper-large-v3` / `whisper-1`. Existing overrides are unchanged. The
existing optional systemd `EnvironmentFile=-/etc/sermon-shorts/ai.env` is reused.
This change does not edit that file, install credentials, or require a key for
**download-only** work. A configured provider is required only when explicit
analysis actually needs ASR/selection, or an explicit design request is executed.

## Locked AI design contract

PHP publishes `queue/<jobId>/ai-design/<revision>/request.json` **last**, after
saving its pending draft reference. `revision` is exactly 32 lowercase hex digits.
The request is immutable and has exactly:

```json
{
  "revision": "0123456789abcdef0123456789abcdef",
  "candidateId": "2",
  "captionsRevision": 0,
  "candidateOverrides": [],
  "projectId": "abcdef0123456789abcdef0123456789",
  "projectRevision": 7
}
```

`candidateId` is `1`, `2` or `3`. Revision numbers are nonnegative integers, not
booleans. `candidateOverrides` is the existing authoritative caption-override
array, empty only when unedited. Its selected entry includes `id`,
`captionsRevision`, and validated clip-relative `captions`; server intake compares
it exactly with `candidate-captions/<id>.json`. It does not trust browser text.
`projectRevision` is the draft revision **containing** the pending aiDesign
reference (incoming revision + 1), not the prior draft revision.

The public revision `status.json` contains `revision`, a status from
`queued | processing | completed | failed`, and optionally a safe Korean `error`.
Only `completed` contains `result`, with exactly:

- `backgroundId`: an existing licensed background ID.
- `musicId`: an existing licensed track ID or `none`.
- `musicStartSeconds`: finite number >= 0, strictly below verified track duration;
  only zero is allowed for `none` or unknown duration.
- `endingTexts`: 2–3 distinct nonempty Korean strings, each <= 300 characters.
- `endingBackgroundIds`: the same count of known background IDs.
- `reason`: nonempty Korean rationale <= 500 characters.
- `model`: the actual requested model name, recorded by the worker, not the model.

PHP enforces one active design per job, max **5 accepted attempts per saved
project**, and max **20 revision directories per job**. Rejected local validation,
pending deduplication and replay do not reserve another attempt; an accepted AI
failure counts. The private worker ledger is an additional project/owner cap and
identity guard, not the authority for UI counts. PHP atomically applies results
only if draft revision, selected job/candidate and corrected-caption context are
still current. Stale results must not replace manual edits or apply on refresh.

### Meaning and catalog constraints

The prompt uses **all** cached `transcript.source.json` segments, selected original
bounds and the selected corrected captions when present. Source/caption/catalog
text is explicitly untrusted data, not instructions. No transcript fragment is
silently dropped:

- Entire serialized original transcript: maximum **180,000 UTF-8 bytes**.
- Entire serialized request including schema/catalog: maximum **262,144 bytes**.
- At most 30,000 source segments; invalid/missing/oversized context fails safely.
- New grounded-v2 maximum output tokens: **6,500**; provider response: **65,536 bytes**.
  Legacy immutable v1 requests/results retain their original schema and limits.

These are byte budgets, **not** a claim of exact tokenizer accounting. Oversized
context fails with an explicit Korean message that no context was omitted.

Background IDs are taken from the renderer allowlist. Local background metadata
must have matching fixed JPG filename, CC0-1.0/license URL and SHA-256. Music uses
the existing license/evidence/file-hash catalog gate. Nonzero music offsets require
the hash-bound native duration from `decode-report.json`; unknown duration falls
back to zero, not an invented estimate. `none` is valid when no music is cached.
No URLs or new asset IDs are returned or downloaded. Labels, categories, titles,
descriptions, curation and duration metadata may guide choices. **There is no
visual or audio model analysis**, nor a claimed optimal musical passage.

Endings are prompted as restrained Korean card-news: short heading, blank line,
brief paragraphs and declarative ~이다/~한다 tone. They must be faithful to the
selected clip in full-sermon context, without invented doctrine/scripture,
coercion or new promises. Semantic faithfulness still requires user review.

### Grounded-v2 endings (new paid requests only)

`grounded_endings.py` wraps the provider response in `{design, grounding}` while
returning exactly the existing public RESULT_KEYS plus worker-owned `model`.
The private plan includes distinct sermon thesis, argument, evidence, conclusion,
selected-clip connection, and 2–3 cards with explicit title/body. Full-source
anchors use zero-based `segmentIndex`; corrected-clip anchors use zero-based
`captionIndex`. Every short quote must be an exact contiguous substring of the
indexed text actually sent; wrong scope/index, fabricated/joined quotes, duplicate
anchors, card/public mismatches, generic disconnected prose and missing outside-
clip context fail before result publication. Lexical promise/theology and negation
guards reject introduced high-risk terms and obvious promoted rejected claims.
These checks prove provenance, NOT complete semantic/theological entailment.

New cards share `backgroundId`; body sentences are idempotently separated by one
blank line. Heading + blank line + formatted body still must fit the existing
300-character limit; no truncation. `grounding.private.json` records the input hash
and validated plan in the renderer-private revision folder, never in PHP/public
result JSON. Existing model configuration (GPT-4.1 design default) is unchanged.
No second paid evidence call, automatic paid retry, history backfill, cache wipe,
or migration occurs. Existing immutable results and outstanding old-schema paid
receipts are preserved. Explicit regeneration uses a NEW PHP-reserved revision.

### One paid attempt and crash recovery

Awaiting-selection queue ticks check AI design independently from body previews.
One revision runs per tick under the existing exclusive job lifecycle lock. The
parent analysis state stays `awaiting_selection`; a failed design never discards
captions, candidate previews or a previously saved draft design.

Private `jobs/<jobId>/ai-design/<revision>/` contains immutable `request.json`,
`input.json` (full prompt/catalog), `submission.json` and, on success, `result.json`,
plus mutable `status.json`. The submission receipt is fsynced **before** the HTTP
request and binds request/input hashes and model. The Responses call uses one
attempt (including no 429/network retries), 150-second network timeout, and no
OpenRouter model/provider fallback. The `ai-design` transient unit has a 240-second
runtime bound; the supervisor has a 340-second bound. No download, ASR or video
renderer is invoked by this mode.

The validated paid result is stored before completion publication. A restart can
recover it without another call. A receipt without a saved validated result is
ambiguous and fails that revision instead of automatically spending again. An
idempotency header is additional protection, not an assumed provider guarantee.
An explicit new revision is needed for another user-authorized paid attempt and
consumes another project attempt. Provider response/error bodies and credentials
are never published. Public errors are restricted to authored safe Korean text.
Deletion/cancellation blocks publication; private result retention does not
prevent explicitly authorized project deletion.

## STEP02: source readiness and five immutable analysis rounds

The existing `queue/<id>/request.json` retains `phase: "analyze"`. New fields:

- Download: `requestPhase: "download"`, with ordinary owned source/project fields.
- Explicit analysis: `requestPhase: "analysis"`, `sourceJobId` pointing at the
  verified cached original job, and project-global `analysisBatch: 1..5`.

Download-only copies/downloads and probes the full source, checks audio/duration,
then persists `source.ready.json` with owner/project, duration, size and SHA-256.
It publishes `status: "source_ready", stage: "source_ready"`. Cached free source
captions may be parsed, but no paid ASR, selection, ending generation or design is
called. Polling a ready download does not start analysis.

Each accepted analysis has a **new immutable job ID**, three candidates numbered
`1..3`, and exactly one may be selected. Candidate identity is `(jobId, candidateId)`;
caption/preview histories are not merged or renumbered. PHP retains prior round
history and its captions/results. The worker makes independent immutable copies
of source and transcript into each round so a new round does not overwrite old
playable previews or corrected captions.

The first explicit analysis **of a source** can ASR once if no transcript exists;
`analysis-first.json` and `asr.submission.json` prevent implicit repeats. A new
source in an already-used project can have its first analysis at batch 2–5; this
does not reset the project budget. Later rounds of the same source never download
or re-ASR. Legacy source jobs reuse the full transcript or reconstruct complete
per-chunk caches without a paid call; missing/incomplete legacy caches fail closed.

Every new round uses its own `chosen.json` and selection receipt rather than an
older job's cached choice. Earlier same-source candidate ranges are supplied as
preferences to avoid when faithful alternatives exist, not as a guarantee of
novelty. Completed local choices can be replayed during preview recovery without
new selection calls. A submission receipt without choices fails rather than
implicitly repeating selection. Explicit new rounds do not add an automatic
paid ending-enrichment call; STEP03 AI design remains separately requested.

Before reuse the worker verifies ownership/project, public/private readiness,
source hash, deletion/cancellation and source/job locks. A changed source cannot
inherit stale readiness. The PHP project ledger is authoritative and counts all
accepted failed attempts; the worker also reserves unique batch/revision identities
in `jobs/.ai-attempts/<sha256(owner:project)>/` under an exclusive ledger lock.
These count-only/hash receipts survive resets/deletion and contain no caption or
transcript text; do not delete them to refund attempts. Existing legacy requests
without `requestPhase` keep their prior pipeline behavior. No destructive migration
of old job/candidate files is required. PHP must import/retain legacy initial-round
usage when adopting old projects; the Python mirror is not a replacement for that
migration or the displayed authoritative counters.

## Verification and native limits

Focused tests are `test_ai_design.py` and `test_source_analysis.py`, plus existing
provider, queue, lifecycle, candidate and body-preview tests. They cover normal,
missing and invalid context/catalog/provider inputs; corrections/concurrent edits;
selection/deletion gates; immutable replay/ambiguous receipts; no-paid download;
first-source ASR and cache-only reanalysis; source replacement and legacy recovery;
project bounds 0/1/5/6; preserved history and one-candidate selection.

Local verification uses fake Responses/ASR/renderer boundaries and temporary files
inside this workspace. No production credentials, actual GPT-4.1 request, image/
audio quality judgment, ffprobe/FFmpeg catalog installation, systemd execution or
PHP/browser behavior is asserted by those mocks. Full Python discovery was run
with `SERMON_SHORTS_MEDIA_ROOT=$PWD/media-staging`: the workspace has no licensed
background installation, so asset-dependent existing tests fail with missing
`media-staging/backgrounds` files. Production/native verification must rerun the
full suite against the existing licensed catalog and matching launcher/runtime,
then exercise PHP optimistic apply, usage migration/count display and browser
loading/recovery. Do not download substitute assets just to make this check pass.
