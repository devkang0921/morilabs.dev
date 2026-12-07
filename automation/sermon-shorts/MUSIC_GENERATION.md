# OpenRouter / Lyria music generation

## What is wired

The authenticated music-maintenance request is exactly
`{"action":"generate","revision":"<32 lowercase hex characters>","limit":1}`.
No browser-supplied prompt, model, URL, duration, credential or output path is
accepted. Existing CC0 collection (`collect`, limit 3) and reference-safe deletion
remain separate operations. Generation uses the same automation worker and the
same library, queue, draft and automation locks as collection/deletion.

`music_generation.py` sends one HTTPS POST to
`https://openrouter.ai/api/v1/chat/completions` with:

- model `google/lyria-3-pro-preview`;
- `stream: true`, `modalities: ["text", "audio"]`, `audio: {"format":"wav"}`;
- Google AI Studio only, `allow_fallbacks: false`;
- the fixed server-owned `PROMPT`: original bright, warm, hopeful, modern piano /
  ambient instrumental sermon BGM; no vocals, humming, choir or melancholy;
- the existing worker `OPENROUTER_API_KEY`, validated through
  `ai_provider.credentials('openrouter')`. This does not change the worker's
  transcription/design `AI_PROVIDER` setting and never exposes the key.

The prompt requests **90–120 seconds**. The model endpoint documents no structured
length parameter, so this is a musical instruction, **not a guaranteed duration**.
Publication records the actual native-decoded duration; output outside 5–300
seconds is rejected. Do not advertise a hard 120-second result. No clipping or
fake local composition substitutes for a failed API generation.

## API and terms sources checked

- [OpenRouter audio API](https://openrouter.ai/docs/guides/overview/multimodal/audio):
  audio generation requires streaming; concatenate base64
  `choices[0].delta.audio.data` chunks and decode the result.
- [Live Lyria endpoint description](https://openrouter.ai/api/v1/models/google/lyria-3-pro-preview/endpoints):
  text/image input, text/audio output, Google AI Studio endpoint, full-length songs
  advertised at **$0.08/song** when inspected. Prices/model availability can change;
  the application does not promise a final charge or make an extra discovery call
  for each generation. The alternative clip model was not enabled.
- [OpenRouter terms](https://openrouter.ai/terms): provider-specific terms also apply;
  OpenRouter disclaims rights/clearance guarantees for model responses.
- [Google Gemini API terms](https://ai.google.dev/gemini-api/terms): Google states it
  does not claim ownership of generated content; output can be non-unique, and the
  user remains responsible for lawful use and any applicable citation/attribution.
  The inspected terms did not impose a general noncommercial-only restriction on
  paid generated music. This is **not** a CC0 dedication or guaranteed copyright
  clearance. Terms, service regions, age requirements and use policies still apply.
- [Google music API documentation](https://ai.google.dev/gemini-api/docs/music-generation)
  currently describes a newer Lyria family; it must not be used to silently change
  the explicitly selected OpenRouter model or invent unsupported parameters.

Generated records use `license: "LicenseRef-Google-Lyria"`, the Google terms URL,
`attributionRequired: false`, and strict provenance:

```json
{
  "type": "ai-generated",
  "provider": "openrouter",
  "model": "google/lyria-3-pro-preview",
  "revision": "<32 lowercase hex>",
  "promptSha256": "<64 lowercase hex>",
  "termsUrls": ["https://openrouter.ai/terms", "https://ai.google.dev/gemini-api/terms"]
}
```

The ID is `ai-lyria-<revision>` and file is `<id>.wav`. `<id>.license.html` is a
checksum-bound escaped **generation receipt**, containing the fixed prompt,
provenance, returned provider request ID (when present), audio hash and terms links.
It explicitly says it is not CC0 or a clearance guarantee. It is not a forged
third-party license certificate or a snapshot of all provider terms. Responses
with citation/annotation requirements are rejected for manual rights review.
Human preview remains necessary: prompt adherence (especially no vocals), musical
taste, output originality and fitness cannot be established by decode/LUFS checks.

## Paid-attempt and publication safety

Before the sole request, an exclusive, fsynced `generation.json` receipt is written
under the operation directory with `state: attempted` and `attempts: 1`. Failure to
write that receipt prevents the request. Transport failure, timeout, invalid output
or a crash after dispatch leaves that marker: **the same revision never makes a
second paid request**, even if the first response or billing outcome is unknown.
No redirect, provider fallback or HTTP retry is allowed. A new explicit revision
is a new potentially billable operation; this is not an automatic retry facility.

Responses are bounded to 96 MiB wire/event data and 64 MiB decoded WAV, with a
300-second stream deadline and 90-second socket timeout (a blocking read can finish
up to one socket timeout after the deadline). Only inline base64 WAV is accepted;
no returned media URL is fetched. Terminal `[DONE]` and nonempty valid audio are
required. Provider errors and keys are never copied into public statuses.

`received` receipts can resume native verification from saved response bytes;
`verified` receipts can resume interrupted file moves and metadata publication.
Neither path issues another paid request. The worker's terminal failed status is
not automatically requeued. Native checks use FFmpeg with errors fatal, file/pipe
protocols only, bounded decode duration, full PCM SHA256 duplicate detection and
finite integrated LUFS. Metadata and decode-report hashes must agree before a
track enters the generated catalog. Publication retains existing metadata and
CC0 assets. Exclusion hides a track from new choices without breaking historical
playback; deletion retains the existing fail-closed reference and alias checks.

## Exact runtime installation inventory

Use the **existing** root-owned `/usr/local/lib/sermon-shorts-review/` installation
and root-provisioned automation service; do not start a second worker or put media
inside the web root. Install these new/changed Python runtime files together:

- **New:** `music_generation.py`, `music_license.py`.
- **Changed:** `ai_provider.py`, `music_maintenance.py`, `music_catalog.py`,
  `pipeline_queue.py`, `review_preparation.py`.
- **Existing dependencies that must remain installed:** `audio_loudness.py`,
  `media_root.py`, `automation_worker.py`, plus the existing queue/review worker
  dependency set. Collection continues to require `collect_music.py`,
  `curated_music.py`, `verify_music.py`; none is a generation substitute.

Deploy corresponding PHP/JS request validation, capability reading, generated
license reader and music UI atomically with the worker. The UI implementation's
own inventory/tests remain authoritative for frontend filenames.

Required server prerequisites (do not enable until all are verified):

1. Python 3.9+ standard library, existing Linux flock/ownership runtime, and FFmpeg
   on the worker PATH with WAV decode, PCM encoding and `ebur128` support. No new
   Python packages, SDK, FFprobe, synthesizer or media download is required.
2. The existing root-only worker environment includes a valid `OPENROUTER_API_KEY`
   with permission/credits for the selected Lyria model. Do not copy it into PHP,
   capabilities, receipts, source files or shell output.
3. Root provisions `/etc/sermon-shorts/music-maintenance.enabled` and the separate
   opt-in `/etc/sermon-shorts/music-generation.enabled`, nonsymlink regular files
   in the protected root-managed configuration directory.
4. Existing automation service has DNS/HTTPS access and write access to the
   resolved private music directory and existing operation/queue paths. Preserve
   readable-by-application asset/evidence modes and private operation state. The
   offline/manual queue sandbox is not a suitable place for paid generation.
5. Refresh capabilities from the credential-bearing worker environment. The new
   `musicGenerationConfigured` boolean is true only with the generation marker,
   FFmpeg executable and a validly formatted OpenRouter key (and the maintenance
   marker in initial queue configuration). It does **not** claim the account's
   balance/model access was probed; no chargeable preflight request is made.

No deployment, key read, paid API call, media download or root marker creation is
performed by tests. Parent/live integration must verify one explicitly authorized,
bounded track before reporting production generation as working.

## Focused checks

`python3 -m unittest test_music_generation test_ai_provider test_music_maintenance test_music_reliability test_music_processing.CatalogDurationTests -v`

Tests cover strict normal/missing/invalid requests; real prerequisite gating;
fixed transport and no redirects/retry; malformed/truncated/oversized/timed-out
streams; durable-attempt ordering and ambiguous failure; restart recovery;
duplicate/invalid-duration/nonfinite-LUFS guards; forged licensing; generated
catalog/exclusion/historical playback; and referenced versus unused deletion.
The real native FFmpeg test uses only a locally synthesized disposable test
signal and is explicitly skipped if FFmpeg is unavailable. Other unit tests mock
the paid transport; passing them does not demonstrate live model behavior.
