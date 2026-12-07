# Persistent projects and PHP/worker boundary

The existing **제작하기** tab is the project landing page. No new navigation tab is added. **새 쇼츠 제작** creates an independent, empty persisted draft; **이어서 편집** restores its existing four-step editor. **목록으로** awaits draft and pending caption saves before returning. The authenticated PHP session remembers whether the selected project editor or the list was open.

## Storage and compatibility

- Existing `shorts_owner()` remains authoritative. Full-admin and shorts-admin roles continue sharing the same account owner.
- Drafts live at `.drafts/<owner>/projects/<32-lowercase-hex-projectId>/draft.json`, with an optional draft-only uploaded `source` alongside.
- One account `.lock` serializes migration and mutations; reads release the account lock before streaming video.
- The previous `.drafts/<owner>/draft.json` and uploaded source migrate once to deterministic project ID `sha256('legacy-project:' + owner)[0:32]`. Complete new source/draft persistence precedes removal of legacy copies. Repeating an interrupted migration does not create duplicates.
- Every draft carries `projectId`, increasing `projectRevision`, `createdAt`, `updatedAt`, and explicit `jobIds`. `id` remains the currently selected queue job for legacy wizard compatibility.
- `shorts-queue.php` GET retains all old response fields and adds `projects` and `editorOpen`. An explicit `projectId` scopes the editor response. Unknown, malformed, foreign, or deleted project IDs never fall back to another draft.
- Legacy requests without project parameters keep working. New UI mutations send explicit project ID; draft-changing actions also send the expected project revision. Stale saves return HTTP 409, not last-writer-wins overwrite.

## New authenticated CSRF-protected POST actions

- `newProject`: create an empty project and select/open it; no analysis or source download.
- `openProject {projectId}`: return the selected draft and remember editor state.
- `closeProject {projectId}`: remember list state. The UI saves first and refuses navigation on failed/unfinished saves.
- `deleteProject {projectId,projectRevision}`: confirmed deletion. PHP removes only the exact draft-owned uploaded source and drops draft design/content. Linked generated jobs are exclusively worker-cleaned.
- `reedit {reviewId}`: validate retained review and source queue ownership/completion, then copy prior original settings, final selection design, and candidate selection into a **new** project and **new** queue job. Disable automatic upload and clear any previous body-preview revision. Preserve the original completed queue/review. No `selection.json`, final render request, source upload, or AI analysis is automatically submitted.

## Fixed worker contracts

Generated job deletion publishes an immutable intent:

```
queue/<jobId>/delete-request.json
{"id":"<jobId>","requestedAt":"<UTC ISO timestamp>"}
```

PHP never recursively deletes generated job caches, originals, transcripts, previews, or review dependencies. The worker reports `deleting` / `deleted` and errors in its status while safely stopping/cleaning only the target and protecting retained review dependencies. The project stays visibly **삭제 요청됨 · 서버에서 원본·전사·미리보기 정리 중** until worker completion; incomplete local cleanup also stays visible and can be requested again. Repeated requests preserve the marker rather than overwrite it.

Completed-review copying publishes a new normal analyze-shaped request, without an uploaded source:

```
queue/<newJobId>/request.json
{
  "id":"<newJobId>", "owner":"<existing shared owner>",
  "projectId":"<newProjectId>", "phase":"analyze",
  "cloneFromJobId":"<original source queue jobId>",
  "autoUploadYoutube":false,
  "...":"validated original/title/design request fields"
}
```

`cloneFromJobId` always names the original source queue parent, not a completed review child. New review metadata's `sourceJobId` is preferred; legacy owned queue `status.results[].id` provides the fallback. The worker must validate the new ID/owner and source ownership, independently copy cached source/transcript/candidates/caption overrides, and publish `awaiting_selection`. It must not invoke AI, download a source, copy final receipts/selection, finalize, or upload automatically.

## STEP 03 dialogs

- **⚙ 공통 설정** sits immediately to the left of **AI 엔딩 예시 적용**. Its font/size/timing/transition controls are staged in a dialog; cancel/Escape do not modify slides. **전체에 적용** uses the existing editing/autosave path.
- AI ending examples open a dialog containing explanatory guidance and immediately editable textareas. Cancel/Escape preserve the existing endings. **엔딩에 적용** validates edited text, confirms replacement, and then uses the existing ending/save path.
- The two requested redundant explanatory sentences were removed. Modal guidance requests a short title and 2–4 short, line-broken, restrained Korean devotional paragraphs faithful to the sermon, without exaggerated/blessing clichés.

## Focused verification

- `python3 tests/verify_admin.py --ssh`: native PHP executes actual terminating endpoints using only memory-backed sessions/filesystems over SSH stdin; no remote test files or production mutations. Includes migration/idempotency, before-analysis projects, shared-role ownership, selected-editor refresh, invalid/missing/foreign IDs, CSRF, optimistic concurrency, delayed saves after selection changes, draft-only deletion, symlink refusal, persistent async delete markers, retained worker artifacts, reedit copying/ownership/no auto-final/upload, and legacy endpoint checks.
- `node tests/background_ui.cjs`: project landing/new/save/back/resume/reload/isolation, explicit associations, delayed-save navigation gating, confirmed async deletion, reedit, modal edit/cancel/apply, and existing wizard regression checks. These are DOM doubles, **not browser appearance proof**.
- Builder copies the new `web/shorts-projects-lib.php` automatically. Deployment/browser verification belongs to the coordinator; no deployment or commits were performed by this implementation task.
