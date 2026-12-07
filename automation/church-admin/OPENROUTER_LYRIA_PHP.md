# OpenRouter Lyria: music-library PHP/UI handoff

Implementation only: no deployment, provider calls, production music generation, deletion, collection, credentials access or terms acceptance is performed by these changes. Native PHP verification uses the existing stdin-only SSH fixture runner; it does not load the production database or write production files. Parent owns browser verification, private provider/Google terms confirmation, deployment, and any explicitly authorized single bounded live generation.

## UI and request boundary

The existing music dialog adds **AI 음악 생성 (1곡)**. Its help and confirmation identify bright/warm/modern instrumental sermon background music, no vocals, one song per request, and **estimated US$0.08/song at the provider's displayed OpenRouter price, not a billing guarantee**. AI output is labeled **AI 생성 · CC0 아님** with provider terms, never CC0/public-domain/copyright-clearance proof.

- Enabled only when `capabilities.musicGenerationConfigured === true`; this is independent of collector readiness. Backend publishes readiness only after actual key/runtime/policy requirements pass.
- `POST /DKEngine/shorts-music-library.php` accepts only `{csrf, action:"generate", revision:<32 lowercase hex>}` for generation. Any client prompt, model, URL, limit, music ID or extra field is rejected. Existing authentication/role/CSRF guards remain.
- PHP publishes exactly `{revision, action:"generate", limit:1}` under the existing `music-maintenance/<revision>/request.json` path. The fixed prompt/model/provider are backend-owned.
- Existing revision idempotency, exclusive queue lock and active-operation reservation cover collect/delete/generate together. Active requests cannot be duplicated by another click/revision.
- API adds `generationConfigured:boolean` beside existing `configured`, `deletionConfigured`, `operation`, and `items`. Older responses lacking it leave generation disabled. Missing/invalid capability never enables paid work.
- Existing polling/manual refresh shows queued, processing, completed or safe failure status and refreshes the library. Completion does not autoplay, replace project music, apply/save a selection, or modify user volume/start edits. Choosing/listening/applying remains explicit.
- Collection and capability-gated deletion retain their existing contracts and safety checks.

## Frozen generated metadata

Only IDs `ai-lyria-<revision32hex>` are accepted for new generated entries; existing `cc0-*` behavior remains. Generated records require:

```text
id: ai-lyria-<revision32hex>
file: <id>.wav
license: LicenseRef-Google-Lyria
licenseUrl: https://ai.google.dev/gemini-api/terms
attributionRequired: false
licenseEvidence: <id>.license.html
licenseEvidenceSha256: <64 lowercase hex>
provenance: exactly {
  type: ai-generated,
  provider: openrouter,
  model: google/lyria-3-pro-preview,
  revision: <same revision32hex>,
  promptSha256: <64 lowercase hex>,
  termsUrls: [https://openrouter.ai/terms, https://ai.google.dev/gemini-api/terms]
}
```

The capability music projection must include those license/evidence/provenance fields, plus normal label and optional description/category/genre/mood/duration/loudness fields. UI projection copies only the validated generated provenance and evidence fields; it does not accept arbitrary provider metadata.

Streaming retains the authenticated endpoint, library lock, no-symlink/path guards, SHA-bound native decode report, ranges and saved-track playback. Generated files additionally require canonical WAV filename, a nonempty <=1 MiB evidence receipt with matching SHA-256, actual audio SHA-256 match, and measured positive decode duration <=300 seconds. The backend's receipt is escaped HTML recording generation/usage and terms URLs, **not** proof that copyright/license clearance has been granted. Backend maintains root-owned private terms approval/readiness policy. PHP does not infer or grant rights from `attributionRequired:false`.

Generated IDs also work in selections, saved candidates, future-only exclusion ledgers and the Telegram bridge. Excluding an entry does not delete audio or invalidate historical saved selections/immutable approvals. Existing CC0 records, attribution labels and old streams retain their checks and behavior.

## Exact PHP/UI install delta (parent only)

Build via the existing `build_admin_patch.py` workflow; do not deploy source `shorts-panel.html` alone because `admin.php` embeds it. Install these newly built artifacts as one compatible set:

```text
<document-root>/admin.php
<document-root>/DKEngine/shorts-panel.html
<document-root>/DKEngine/shorts-admin.js
<document-root>/DKEngine/shorts-music-library.php
<document-root>/DKEngine/shorts-music-maintenance-lib.php
<document-root>/DKEngine/shorts-queue-lib.php
<document-root>/DKEngine/shorts-telegram-lib.php
/usr/local/lib/sermon-shorts-review/shorts-queue-lib.php
/usr/local/lib/sermon-shorts-review/shorts-telegram-lib.php
```

The last two are the same updated `web/` library sources in the existing root-owned private CLI bundle (`root:root`, 0644, parent directory 0755). Keep the existing bridge entry and other dependencies. No new PHP/JS package dependencies, public music assets, client API key, or user-controlled executable/URL is introduced. Backend worker files, readiness policy marker and provider setup are a separate coordinated backend install, not part of this PHP delta. See backend `MUSIC_GENERATION.md` for its exact inventory; generation requires the new root-owned `/etc/sermon-shorts/music-generation.enabled` policy marker as well as existing maintenance readiness, the reused OpenRouter key, FFmpeg and the existing HTTPS-enabled worker. Keep generation disabled until that install and private terms confirmation are complete.

Source files changed: the six `web/` files listed above (including `web/shorts-panel.html`). Tests: `tests/background_ui.cjs` fixture, `tests/preparation_ui.cjs`, `tests/music_maintenance_native.php`, `tests/music_native.php`, `tests/telegram_native.php`. This document is not a deployment command or authorization.

## Verification

```sh
NODE_OPTIONS= node --check web/shorts-admin.js
NODE_OPTIONS= node tests/preparation_ui.cjs
NODE_OPTIONS= node tests/background_ui.cjs
python3 tests/verify_admin.py --ssh
```

Node coverage: strict/missing/invalid readiness, confirmation cancellation, exact generated request/CSRF, shared pending lock, queued/processing/failure/completion, result refresh, AI-not-CC0 labeling, no autoplay/project replacement, retained manual volume and selection. These are DOM/audio doubles, not browser appearance proof.

Native fixture coverage: exact action/revision/limit1 contract, auth/CSRF and arbitrary-field rejection, readiness isolation, retry/concurrent reservation, generated metadata/model/provider/terms/hash guards, actual receipt/audio checksum validation, authenticated ranges/native decode guards, unchanged CC0 compatibility, generated selection/candidate restoration and future-only Telegram exclusion with immutable historical approval. No live AI calls occur.
