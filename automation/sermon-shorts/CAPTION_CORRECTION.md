# Internal, conservative ASR caption correction

The three-candidate analysis flow now performs optional internal source-level
proofreading **before candidate selection/rendering**. There is no extra browser
button or user action. This applies to both legacy `candidate_pipeline` analysis
and the source/analysis-round workflow in `source_analysis`.

## Preservation and validation

- `transcript.source.json` and ASR chunk caches remain original. Corrections feed
  candidate selection and candidate captions, not the original transcript file.
- Segment order/count, exact numeric timestamps, segment IDs, speaker/other
  metadata are copied locally. The provider may return only sparse
  `{index, original, corrected}` text edits, never timestamps or new segments.
- A strict structured schema and independent Python validation reject unexpected
  fields, duplicate/invalid indexes, mismatched source text, control characters,
  oversized output, paraphrases, additions, removed negations or uncertain terms.
- Provider edits remain restricted to reviewed biblical aliases such as
  `인마 누에` / `인마늘` → `임마누엘`, with nearby sermon context.
- A separate deterministic, zero-provider contextual pass repairs reviewed
  non-biblical recognition errors, currently `알치아 해무` / `알치아해무` →
  `알츠하이머`. The canonical term must independently occur in the saved title
  or at least two original transcript cues. Word boundaries and suffixes are
  preserved; an arbitrary similar-sounding word is never replaced.
- This contextual pass also runs after existing no-op/failed provider caches and
  in cache-only reuse. It does not invalidate those caches, repeat paid requests,
  overwrite raw ASR text, change timestamps, or touch manual caption files.
  The repaired text is stored through the usual new candidate output path.
- Whitespace changes are allowed. Theology, grammar/style, punctuation and
  inferred missing speech are not rewritten. New phonetic aliases still require
  reviewed code/tests; this is not unrestricted AI paraphrasing.
- Input transcript content is explicitly untrusted data in a separate JSON input;
  model instructions prohibit following embedded commands/role claims and demand
  omission of uncertain edits. No tools, secret values or executable outputs are
  provided. Structural and lexical validation remains authoritative even if a
  provider ignores the prompt.
- Existing `candidate-captions` manual edits, captions revisions, and completed
  analysis histories are never overwritten by this stage. Final rendering still
  validates/snapshots authoritative manual corrections through the existing path.

## Calls, cache, failure behavior

`caption_correction.py` makes at most **one bounded structured AI request** per
versioned source-transcript fingerprint, using existing configured
`ai_provider.model('selection')` and provider credentials. It is an additional
potentially billable request during first analysis, not during STEP04. No call was
made against a live/paid provider during implementation.

Limits: 600,000 input-transcript UTF-8 bytes, 50,000 segments, 6,000 characters per
segment, 100 sparse edits, 8,000 output tokens, 512 KiB provider response, 120-second
timeout and **one transport attempt**. Missing configuration/input, oversized or
invalid input, malformed/uncertain responses and connection failures retain the
original captions rather than inventing confidence or blocking candidate work.

`transcript-correction-<sha256>.json` contains version/fingerprint, the complete
original transcript, outcome, and—when validated—the sparse result and corrected
transcript. Files are private mode0600. Fingerprints include all original timing,
IDs and metadata plus the correction-contract version, so changed source text or
IDs produce a new cache without replacing earlier history. Provider/model
changes do not silently force another charge for the same existing fingerprint.

A `submitted` cache is atomically written before calling the provider. A timeout,
crash or uncertain result never causes automatic paid retries. A validated result
is reused; `retained_original`, ambiguous `submitted` and corrupt caches all fail
safe to the original without another provider call. When no credentials exist,
no submission cache is created, so a later explicitly requested analysis with
configured credentials can perform the first correction. There is no automatic
"retry harder"/confidence invention or user-facing correction retry action.

Modern analysis stores the correction cache in the **shared verified source job**
under its existing exclusive lock, then independently copies the matching cache
into the analysis job. Later analysis rounds reuse it without another correction
request and without modifying earlier candidates/manual history. Cache-only
`regenerate` and clone/re-edit use existing validated corrections when available,
copy relevant fingerprint caches, and **never** call a provider to recover missing
corrections. Existing candidate captions take precedence over transcript-derived
fallbacks. Other explicit analysis/design AI work retains its existing policy.

## Deployment and verification

Ship these matching modules to the existing trusted runtime installation:
`caption_correction.py`, `candidate_pipeline.py`, `source_analysis.py`, and
`project_lifecycle.py`. Existing `ai_provider.py`, `candidate_captions.py` and
renderer dependencies remain required. No new packages, environment fields,
entry points or correction-specific service permissions are needed. For the
separate uploader changes, also ship the files listed in `YOUTUBE_UPLOAD.md`.
No installation, credential read/provisioning, deployment or live AI call was
performed by this change.

Native offline tests:

```
python3 -m unittest test_caption_correction test_source_analysis \
  test_candidate_pipeline test_project_lifecycle -q
```

Tests cover context-valid biblical corrections, whitespace/empty results,
missing/invalid input, injected and uncertain responses, exact timing/ID metadata
preservation, manual-caption preservation, ambiguous/failed response caching,
source-fingerprint changes/history, reuse across analysis rounds, and zero-call
cache-only regenerate/clone. Live model correction quality remains unverified;
the validator intentionally leaves unfamiliar/uncertain terms unchanged.
