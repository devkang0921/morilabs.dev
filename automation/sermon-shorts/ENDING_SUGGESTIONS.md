# Candidate ending suggestions

Optional metadata per candidate:

- `endingSuggestions`: 2–3 distinct, nonblank Korean strings, each at most 300 Unicode code points.
- `endingSuggestionsState`: `ready` or `missing`.
- `endingSuggestionsRetryable`: boolean; true for missing suggestions.

Suggestions never modify selected `endingTexts`, design, or final selection. The UI must explicitly apply a user's chosen suggestion and keep the resulting text editable. Suggestions are advisory and require human review.

Newly generated suggestions use a Korean card-news reflection style: short headings, readable short lines/paragraphs, optional blank lines, and a gentle but restrained declarative voice (`~이다` / `~한다`). The supplied service-themed examples guide rhythm/layout only; the selected excerpt's actual core message determines the topic. The prompt prohibits new theological claims, fabricated scripture, exaggerated sentiment, and generic blessings. The 2–3 suggestions / 300-code-point contract is unchanged. Existing successful caches remain valid: this prompt-only refinement does not invalidate caches, cause automatic paid regeneration, or overwrite user-edited endings.

Normal analyze makes one additional Responses request for **all three** candidates (one HTTP attempt, existing provider credentials and selection model, strict JSON schema, 3,500 output-token limit, 60,000-byte excerpt input limit). Only transcript segments fully inside each selected excerpt are included. Straddling segments are excluded because segment timestamps cannot identify which individual words were spoken inside the excerpt. A candidate without a bounded segment safely remains missing. The prompt treats transcripts as untrusted data and prohibits invented scripture/doctrine.

`ending-suggestions.json` is independent of `chosen.json`; its versioned fingerprint covers candidate IDs, bounds, and their actual transcript. Success is cached; invalid responses, missing configuration/transcript, and provider failures leave usable candidates in `awaiting_selection` with missing/retryable metadata, never fabricated fallback prose. Cache-only `regenerate` can reuse this cache but cannot make a provider request. Explicit enrichment retries missing suggestions and reuses valid success caches.

## Runtime update (operator / parent integration only)

No new packages or credentials are needed. From this directory, update these existing/new runtime files on the runtime host using the existing trusted deployment transport:

```sh
sudo install -o root -g root -m 0644 ai_provider.py candidate_pipeline.py pipeline_queue.py ending_suggestions.py enrich_endings.py /usr/local/lib/sermon-shorts-review/
sudo install -o root -g root -m 0644 deploy/pipeline_entry.py deploy/enrich_endings_entry.py /usr/local/lib/sermon-shorts-review/
```

When installing the concurrent project-workflow update, also install the complete matching runtime set in [PROJECT_WORKFLOW.md](PROJECT_WORKFLOW.md), including `project_lifecycle.py`; `candidate_pipeline.py` now depends on its executor lock. All other existing pipeline dependencies remain required. Do not invoke the unprivileged phase directly for a live queue job: the operator entry acquires both the existing queue directory lock and the owner's shared `.drafts/<owner>/.lock`, checks awaiting-selection state and absence of a final snapshot, and uses the existing fixed systemd runner/environment. It runs no download, transcription, selection, or render and republishes only candidate metadata into queue status; existing preview files and caption revisions are untouched.

For the requested existing job, the parent/operator can explicitly invoke:

```sh
sudo /usr/bin/python3 -I /usr/local/lib/sermon-shorts-review/enrich_endings_entry.py 6e96fb89578478bc2e4e90726b7aaad9
```

Successful output contains only safe counts, e.g. `endingSuggestionsReady: 3, retryable: false`; provider/transcript/credential data is never printed. If the provider is unavailable, the command publishes missing state and returns `endingSuggestionsReady: 0, retryable: true`. Reinvoke explicitly to retry. Lock contention or a job no longer awaiting selection fails without provider work. No deployment or live paid invocation was performed while implementing this feature.

## Verification

```sh
python3 -m unittest test_ending_suggestions test_ai_provider test_step02 test_candidate_pipeline test_body_edit test_render_execution -q
```

The new tests cover normal/missing/invalid schemas, Unicode limits, malformed responses, input/excerpt bounds, independent cache fingerprints and corrupt caches, single-attempt HTTP failure, normal analyze integration, cache-only regeneration, locked maintenance publication, missing owner/transcript, and post-selection rejection. Native renderer graph construction is exercised at all nine speeds 1.0–1.8 with and without silence removal: body duration is `sum(end - begin for kept ranges) / speed`, video uses `setpts=PTS/speed`, and audio uses `atempo=speed`. Renderer code needed no change. The encoder/probe are test stand-ins, not an actual FFmpeg encode.
