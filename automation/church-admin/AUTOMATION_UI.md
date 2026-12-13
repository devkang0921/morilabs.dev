# 자동화 관리자 UI / API contract v1

Implementation only; no deployment, production writes, OAuth requests, Telegram sends or paid calls were performed. Build through the existing `build_admin_patch.py` pipeline. It copies the new PHP/JS files automatically. Do not deploy an old `dist-admin-*` directory expecting this feature.

## Authentication and isolation

- New session role: `automation`. The user-provided password is stored only as a bcrypt hash in `web/admin-auth.php`; never put its plaintext in source, fixtures, docs, environment examples, browser JS or logs.
- Existing `full` and `shorts` passwords and permissions remain unchanged. `automation` passes all existing full-role checks; only `automation` passes `admin_require_automation()`.
- Login resolves the **existing full-admin DB row** by checking each legacy `sub_title` against the existing full-admin bcrypt verifier. Missing/ambiguous rows fail closed. The new role does not create an invented UID or alter the DB.
- Manual shorts ownership for all three roles stays `SHA256('church-shorts-shared-v1')`. This hash, **not the raw DB UID**, is the worker queue owner.
- The new 자동화 subtab appears immediately right of 완성된 쇼츠보기, only for the new role. Role-specific markup is rendered server-side. The original two-tab behavior and keyboard navigation remain intact.
- Automation API: unauthenticated/expired = 401; existing roles = 403. Mutations require the existing CSRF token and POST. This is enforced before storage access.

## Fixed storage and writers

Root: `/home/xn--9d0b27ilqohhkr7l/shorts-automation`, **outside htdocs and Git**.

| File | Writer | Notes |
|---|---|---|
| `config.json` | PHP UI | Strict v1 options only; atomic rename while holding stable `.lock` |
| `.lock` | Shared coordination | Permanent flock inode; never rename/delete it |
| `state.json` | Worker only | Atomic public state/readiness, no credentials |
| `history.json` | Worker only | JSON list, oldest-first, max 50 **completed** records |
| `ledger.json` | Worker only | Durable dedup/attempt ledger; never trimmed with history |
| `queue/` | Worker only | Separate automation queue; never added to manual project list |

Provision root/private files for the existing PHP + worker account, directory mode 0700 and config/private files 0600 (or an explicitly managed equivalent group permission model). PHP deliberately does not create/provision a missing root. Settings save uses a unique exclusive temp file, chmod 0600, flush, rename, cleanup; GET never writes. PHP never writes state/history/ledger or changes queue jobs.

Private service environment, OAuth credentials/tokens and Telegram bot token/chat ID are provisioned outside htdocs/Git. Never place them in `config.json`, `state.json`, `history.json`, PHP HTML or API output. Worker operational provisioning is documented separately in `sermon-shorts/AUTOMATION_WORKER.md`.

## Exact config schema

```json
{
  "version": 1,
  "enabled": false,
  "pollIntervalMinutes": 10,
  "daysOfWeek": [0, 1, 2, 3, 4, 5, 6],
  "settings": {
    "speed": 1,
    "musicId": "none",
    "musicStartSeconds": 0,
    "musicVolume": 0.25,
    "backgroundId": "sky",
    "introEnabled": true,
    "endingEnabled": true,
    "removeSilence": false
  }
}
```

Unknown/missing config/settings keys and incorrect JSON types are rejected, not silently coerced.

- `version`: exact integer 1; enabled/options booleans: actual JSON booleans.
- Poll: integer 1–60 minutes; default 10.
- Days: nonempty unique integer list 0–6; 0=Sunday, Asia/Seoul. UI supports all days / Sunday-only; existing custom values are preserved until changed.
- Speed: numeric 1–1.8, step 0.1.
- Music start: numeric 0–3600 seconds, strictly below a selected track's duration when known. This intentionally uses the narrower agreed automation limit rather than manual's 86400 cap.
- Volume: numeric 0–1, default 0.25.
- Music ID: trusted current licensed CC0 catalog from existing `shorts-queue/capabilities.json`, plus `none`. UI receives IDs/labels only.
- Background: existing `SHORTS_BACKGROUNDS` allowlist, default `sky`. AI design is automatic per video; this is the base setting.
- Source is **fixed** church channel `UC7vxmV_X0FSKCuqj_N-soww`, matching `shorts-latest-lib.php`; it is provisioned by the worker, never UI-editable.
- Candidate count is fixed 3, one best candidate chosen automatically; caption correction, AI design and render are automatic. In worker-selected `delivery: "telegram"` mode, new uploads are detected automatically, progress is reported in Telegram and the finished video is sent directly there without approval or YouTube upload. Legacy delivery uploads privately. Delivery is not a config option.

## Worker state contract and readiness

Worker writes:

```json
{
  "version": 1,
  "updatedAt": "2026-01-01T00:00:00Z",
  "status": "disabled",
  "readiness": {
    "oauth": false,
    "telegram": false,
    "pipeline": false,
    "discovery": false,
    "storage": false,
    "ready": false
  },
  "activeSourceVideoId": null,
  "activeTitle": null,
  "stage": null,
  "error": null,
  "lastPollAt": null,
  "lastCompletedAt": null
}
```

Statuses: `disabled`, `not_ready`, `idle`, `running`, `failed`, `completed`. Dates: UTC ISO timestamps (`Z` or `+00:00`, optional fractional seconds).

Enable requires v1 state updated no more than 900 seconds ago, not in the future, `telegram`, `pipeline`, `discovery`, `storage` and `readiness.ready` strictly true. `oauth` must also be true unless top-level `state.delivery` is exactly `"telegram"`. PHP re-reads state under `.lock` before save; missing/invalid/stale state rejects enabling with 409. Worker independently revalidates dependencies. Disable/valid option saves do not require readiness. A missing root or busy lock returns 503, never silently enables.

API output explicitly projects booleans/enums/IDs/validated dates and adds `fresh`. It omits worker diagnostic `error` and `activeTitle` rather than accidentally returning secrets in diagnostic strings. Allowed stage labels are `discovery`, `download`, `captions`, `selection`, `design`, `render`, `upload`, `notification`; unknown stages become null. No raw worker dictionaries or exception text are returned.

## API

`GET /DKEngine/shorts-automation.php` returns:

- `config`: validated config or disabled defaults; `configValid`: whether stored config is valid/missing. `storedEnabled`: persisted boolean, false when no file, null when unreadable/invalid; the UI never mistakes fallback disabled defaults for the actual stored switch.
- `state`: safe projection described above.
- `history`: safe completed records, newest-first, max 50.
- `music`: allowed `{id,label}` records; `backgrounds`: allowed IDs.

`POST /DKEngine/shorts-automation.php`: form-encoded `config=<JSON>` plus header `X-CSRF-Token` (existing `csrf` form token also supported). Returns the same envelope. 422 invalid schema/options; 409 not ready; 503 missing storage/busy lock/save failure. Unsupported methods: 405. No delete/run-now/credential/channel endpoints.

The client refreshes status on demand and every 60 seconds while the tab is visible. Refresh does not overwrite unsaved settings. Failed authorization is displayed explicitly. It performs no external API calls.

## History / review / retention

Worker history records have exact fields:

`id`, `sourceVideoId`, `title`, `status` (`completed`), `startedAt`, `completedAt`, `youtubeVideoId`, `reviewUrl`, `youtubeUrl`.

Telegram records additionally carry `delivery: "telegram"`; `youtubeVideoId` and `youtubeUrl` are null. Delivery is evaluated per record, so legacy uploads retain their links even after switching modes.

Worker list is oldest-first; UI projects/sorts newest-first and caps at 50 again. Failed attempts stay in worker state/durable ledger and Telegram failure notifications, not the completed list. Historical cleanup deletes **only old list records**: no YouTube delete, no source delete, no automatic media delete. Dedup survives list pruning. The UI displays this policy.

API reconstructs YouTube watch/source URLs from 11-character validated IDs. It only accepts the exact local review route/query with a reserved output ID, canonicalizing to this origin:

`/DKEngine/shorts-review.php?action=video&id=auto-<24 lowercase hex>-analysis`

It does not trust arbitrary worker URL hosts/schemes. JS independently validates that route and constructs the YouTube Studio link from the ID. Links open with `noopener noreferrer`; titles are text, never HTML.

Reserved `auto-<24hex>-(source|analysis)` output IDs:

- excluded from manual completed list **before** bundle processing/latest20 limit;
- rejected by the manual review POST delete endpoint;
- permitted on authenticated GET/HEAD video route **only for automation role**;
- backend must also exclude these IDs from existing manual review publication/cleanup (implemented by backend peer).

Private YouTube links require the uploading account; the server review link uses the admin session. Turning automation off stops subsequent automatic work, not an already running job. Initial discovery baselines existing uploads rather than backfilling old sermons.

## Verification

- `python3 tests/verify_admin.py --ssh`: existing builder/native PHP harness, remote PHP **stdin only**, memory filesystem fixtures; never loads production DB, creates remote files, performs OAuth or sends Telegram.
- `node tests/background_ui.cjs`: existing manual workflow UI suite.
- `node tests/automation_ui.cjs`: new role visibility/tab keyboard, readiness, options payload/CSRF, refresh preservation, errors, safe links, history cap.
- Native automation fixture tests cover role 401/403, CSRF, methods, bounds/types, missing/stale readiness, atomic config-only save, DB UID mapping, shared owner, record cap, secret projection, manual/automation review isolation.
- DOM doubles are not browser appearance proof. Coordinator owns integrated browser check and deployment; this implementation does not claim production readiness while OAuth/Telegram/worker provisioning remain incomplete.
