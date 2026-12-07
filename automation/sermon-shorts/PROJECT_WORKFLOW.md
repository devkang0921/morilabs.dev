# Private project deletion and completed-review re-editing

This is the Python worker contract shared with the PHP project-list/editor implementation. No new packages, secrets, services, or paid APIs are required. Changes remain local; installation and browser integration belong to the parent/operator.

## Fixed paths and ownership

- Queue: `/home/xn--9d0b27ilqohhkr7l/shorts-queue/<jobId>/` (site-owned).
- Private worker cache: `/home/ubuntu/sermon-shorts-private/jobs/<jobId>/` (renderer-owned).
- Completed review: `/home/xn--9d0b27ilqohhkr7l/shorts-review/<reviewId>/`.
- New requests retain `owner` (64 lowercase hexadecimal characters) and `projectId` (32 lowercase hexadecimal characters) in the materialized manifest. Legacy requests without project metadata remain valid for their existing flow, but cloning/deletion require verifiable ownership.
- PHP owns `.drafts/<owner>/projects/<projectId>/draft.json` and draft/editor settings. The Python worker does not walk or remove `.drafts`.

All worker reads/copies/deletions use fixed directory descriptors and no-follow file opens. Originals and copies must be ordinary, singly-linked files. No source path supplied by the browser is used for cloning. No cleanup follows symlinks, enters mounted directories, or deletes shared backgrounds/music or another project's directory.

## Delete unfinished project

PHP atomically creates one immutable file:

```json
{"id":"the-source-job-id","requestedAt":"2026-06-01T12:34:56.000000Z"}
```

File: `queue/<jobId>/delete-request.json`. The only keys are `id` and `requestedAt`; ID must match its directory and timestamp must be UTC, parseable, and not in the future. PHP never unlinks worker-generated directories and must never remove/rewrite this marker to retry a project.

The worker prioritizes deletion requests before starting new work. A marker, even malformed, blocks new execution and review handoff. Status contracts:

- `status: deleting, stage: stopping, progress: null`: active work is being allowed to stop safely; **not yet deleted**. The PHP UI may derive this pending state directly from the marker before the active callback or next worker tick updates status.
- `status: deleting, stage: delete_failed, error: <bounded text>`: cleanup failed safely or protected data cannot be removed. Keep the marker and display the error. Do not represent this as deleted.
- `status: deleted, stage: deleted, progress: 100, deletedAt: <UTC>`: worker cleanup completed.

The queue directory lock serializes intake/cleanup. The actual unprivileged pipeline executor also holds an exclusive lock on its job directory for the entire phase; the legacy render launcher does likewise. An orphaned but still-running executor therefore prevents cleanup. Existing bounded systemd units are **not killed**: the active pipeline callback checks the exact queue marker and reports stopping, then the bridge refuses the next phase when the subprocess returns. The existing systemd runtime bounds still apply (analysis up to 10,800 seconds). Lock contention defers cleanup to a later tick. Never claim immediate cancellation/deletion while a bounded phase is still running.

Cleanup preflights the exact queue job, private job, and reserved `.queue-<jobId>` / `.clone-<jobId>` scratch directories before removing originals, transcripts, captions, previews, settings, and nested render scratch files. It also handles only the three exact deterministic selected-child IDs from `pipeline_queue.selected_job_id`, after validating their `parentId`, candidate ID, and source path. An active child lock defers cleanup; a child completed before the deletion request protects the entire project; a late output produced after the marker is not handed off and is cleaned safely. It retains only queue `delete-request.json` + `status.json`, and private `.project-deleted.json` tombstones. It is idempotent; no deleted project can be rematerialized or republished from a late/scratch video.

Completed jobs and selected-review dependencies are protected. Before any removal the worker performs a **read-only** manifest reference check, protects `parentId` and fixed source references, and refuses ambiguous/unsafe legacy references. A completed queue state, completed-before-request receipt, selected output receipt, or another dependent job prevents destructive cleanup. An invalid/missing ownership record, malformed marker, symlink/hardlink, mounted directory, excessive nesting/file count, or unexpected filesystem node fails closed. Existing completed review videos are never deleted by this operation.

## Archived completed projects and full analysis histories

A legacy project deletion now marks a retained completed source `deleted` with
`protectedCompleted: true`: the editor project disappears, but completed-review
media and source dependencies are not destroyed. An explicit cache-only re-edit
may read that archived source under the existing locks and ownership checks.
It never clears its deletion marker or resumes the old job. `deleteOutputs: true`,
local deletion tombstones, missing caches and invalid ownership still reject cloning.
Ambiguous shared-reference protection remains a failure, not a successful deletion.

PHP creates one independent clone per retained analysis batch (`awaiting_selection`
or `completed`), without `requestPhase`. Batches actually deleted are not recreated;
the new draft exposes `unavailableAnalyses` so the UI explains the omission.
Imported correction revisions remain unchanged. Review metadata supplies a repaired
completed title instead of resurrecting an obsolete parent title.

## Re-edit completed review: independent new job

PHP creates a NEW queue ID and NEW project ID, and writes a normal analyze request with:

```json
{
  "id": "new-independent-job-id",
  "phase": "analyze",
  "owner": "<64 lowercase hex; same as the completed source owner>",
  "projectId": "<new 32 lowercase hex>",
  "cloneFromJobId": "original-source-queue-job-id",
  "title": "설교",
  "backgroundId": "sky",
  "endingTexts": [],
  "autoUploadYoutube": false
}
```

Other existing normal analyze fields remain supported. `cloneFromJobId` is a source **queue job ID**, not a selected child review ID. The source must be completed, same-owner, and not tombstoned. Missing original source/cache or invalid ownership fails explicitly; there is **no download, paid transcription, paid candidate selection, paid ending generation, automatic final render, or upload fallback**.

The worker independently copies source media, available transcript caches (including validated fingerprinted `transcript-correction-<sha256>.json` caches), chosen/candidate metadata, the optional existing ending-suggestion cache, and candidate caption corrections. Optional ASR corrections are reused cache-only and never trigger a provider request during cloning/regeneration; see `CAPTION_CORRECTION.md`. It copies candidate previews when valid body-preview metadata exists; retention-removed or legacy previews are regenerated locally in `regenerate` mode using cached media/transcript. That mode cannot call a provider. Caption corrections are published to `queue/<newId>/candidate-captions/<1|2|3>.json`, preserving `{candidateId,captions,captionsRevision}`; final snapshot corrections take precedence over subsequent draft modifications. Retry publication does not overwrite newer edits.

No hardlinks/symlinks are created. Source paths in the new manifest point only to the new job's independently copied source. Candidate subtitle paths into the old job are removed. Completion receipts, final video, selected-result receipts, final selection snapshots, body-preview revisions, pipeline-completed state, and upload state are **not** copied. A frozen `selection.json` in an initially submitted new clone is rejected.

The worker publishes candidates and previews with `status: awaiting_selection, stage: candidates_ready`; it does not finalize. PHP seeds the original `selection.design` and editing settings into the new **draft**, removes `bodyPreviewRevision`, forces `autoUploadYoutube: false`, and leaves `queue/<newId>/selection.json` absent until the user explicitly completes editing and selects final creation. Original completed video/design/cache remains untouched. Deleting the new unfinished clone cannot affect its completed source.

## Review ID → source job mapping

New `preview.completion.json` / review `review.json` records include `sourceJobId`. Selected-result entries in queue status also include it. The handoff worker backfills `sourceJobId` for legacy multi-result records from private `jobs/<reviewId>/manifest.json.parentId`, updating only metadata: video inode/content and completion clock remain unchanged, and retries are idempotent.

Before a legacy handoff tick, PHP may resolve an owned source request by scanning its queue statuses for `status.results[].id == reviewId`. Private worker manifests are not exposed to PHP. Do not derive parent IDs by stripping an arbitrary suffix or trust an unowned browser-supplied ID.

## Runtime installation (parent/operator only)

Use the existing trusted deployment transport to stage these files from this folder. During a coordinated runtime update, do not replace modules underneath active executors. Install the full matching set:

```sh
sudo install -o root -g root -m 0644 \
  project_lifecycle.py queue_worker.py pipeline_queue.py candidate_pipeline.py \
  review_handoff.py render.py ending_suggestions.py \
  /usr/local/lib/sermon-shorts-review/
sudo install -o root -g root -m 0644 \
  deploy/render_entry.py deploy/pipeline_entry.py \
  /usr/local/lib/sermon-shorts-review/
```

Existing dependencies remain required, including `candidate_captions.py`, `body_preview.py`, `ai_provider.py`, `regenerate_candidates.py`, `ending_suggestions.py`, `composition.py`, `body_edit.py`, and all installed renderer modules. No unit-file/configuration change is needed. Existing `deploy/queue_entry.py` and `deploy/worker.py` continue to call the updated queue/handoff modules. PHP deployment separately includes its new `web/shorts-projects-lib.php` and editor assets; this document is not a production deployment action.

## Native verification

```sh
python3 -m unittest test_project_lifecycle test_queue_worker test_candidate_pipeline \
  test_review_handoff test_ending_suggestions test_ai_provider test_body_edit \
  test_render_execution test_step02 -q
```

Focused lifecycle fixtures cover idle/missing/invalid deletion, active callback and executor-lock deferral, retry tombstones, unsafe symlink/hardlink/directory paths, completed/reference protection, source ownership, independent clone copies, absent cached source, retention/legacy cache-only restoration, preserved correction revisions, no frozen selections/receipts, no provider/download calls, and legacy review metadata mapping without video modification. Existing native render graph tests cover the surrounding rendering contract; cache-regeneration tests use an encoder stand-in rather than running FFmpeg or systemd on this development machine.
