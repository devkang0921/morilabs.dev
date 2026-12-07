# Existing church admin: local patch artifacts (NOT DEPLOYED)

## Scope / files

`build_admin_patch.py` builds a **separate** deployment tree from the inspected live `admin.php` and `DKEngine/ajax.php`. Inputs must match the recorded SHA-256 digests exactly. A changed upstream file or existing output directory causes failure before writing output; re-inspect/rebase rather than bypassing the guards.

- `inspection/admin.php`, `inspection/ajax.php`: secret-free source snapshots for reproducibility; **legacy vulnerable code, do not serve these files**.
- `web/`: new authentication, login template, review/settings endpoints, browser script and tab fragment.
- `dist-admin/`: generated overlay: `admin.php` and `DKEngine/*`; deploy only this tree, never the whole working directory. Existing `DK.php`, `DKDatabase.php`, images, public pages and other site files stay unchanged. Database credentials/config are not bundled.
- `tests/verify_admin.py`, `tests/admin_native.php`, `tests/memory_fs.php`: offline/native checks.

Build locally:

```sh
python3 build_admin_patch.py --admin inspection/admin.php --ajax inspection/ajax.php --output a-fresh-output-directory
```

There is no deploy command or automatic production modification in this patcher.

The final builder requires all 96 pre-provisioned trusted sibling photos in `../sermon-shorts/assets/backgrounds/` (IDs in `BACKGROUND_IDS`) and copies their exact bytes to `DKEngine/shorts-backgrounds/{id}.jpg`. Missing, empty or symlink photo files fail explicitly before output is created. There is no download/search/API fallback. Source/license records are maintained in the sibling `assets/backgrounds/metadata.json`; preserve that attribution record with release records. Tests use clearly labeled isolated copy fixtures, never as release photos.

## Current wizard / intake integration (not deployed)

**The current API, private disk schema, music attribution, four-step wizard and verification limits are documented in [WIZARD_CONTRACT.md](WIZARD_CONTRACT.md). That document supersedes the prior single-step/manual-excerpt and seven-day retention contract.**

- Full and shorts-only roles, CSRF and `/admin` login/logout remain unchanged. Legacy global settings and uploaded start/duration queue requests remain supported.
- Source UI is YouTube URL-only with fixed-channel latest-video autofill; backend uploads and saved uploaded drafts remain compatible. See the latest endpoint contract, bounds, live-filter limitation and stale-artifact rebuild instructions in WIZARD_CONTRACT.md. Account-private drafts retain title, slides, source, stage and selection.
- AI analysis must supply three actual distinct videos before selection. No placeholder previews or fabricated progress. Missing worker AI configuration is explicitly reported.
- Server-advertised cached music uses an allowlist and requires publisher credit when CC-BY licensed. No music is advertised as copyright-free. Final credits are displayed and copyable.
- Completed list is latest20, not seven days; worker owns physical pruning. Metadata expiresAt is nullable/omittable and legacy timestamp expiry is not enforced.
- Native PHP and JS checks do not prove real browser appearance, multipart upload, configured AI, media decoding or worker render success. Parent owns integration; no deployment performed here.

## Behavior and security

- Existing passwords are verified **only on the server** against `data.sub_title`, using exact constant-time comparison, never SQL string interpolation. Empty credentials are invalid. Session stores row UID, not password. For compatibility, this does not migrate the existing database to password hashes or remove currently valid rows; an explicitly approved credential migration is a separate operational step.
- Anonymous `/admin.php` requests render only the login page. Successful login regenerates the session ID. Secure, HttpOnly, SameSite=Strict, host-only cookie; HTTPS is required. Idle timeout is at most 30 minutes, absolute timeout 8 hours. Logout is POST+CSRF, destroys the session, and expires the cookie.
- Existing `insert`, `matchedData`, `get_visitor_stats` all require a session; all AJAX POSTs also require CSRF. Unknown actions and non-POST methods are rejected. `matchedData` uses the session UID and returns only `content`, `notice`, `notice_content`—never `sub_title`. Existing popup/news/prayer/mercy/statistics tabs remain intact.
- Login requires CSRF. A private, locked per-IP record allows at most 10 attempts per 15-minute window, independent of cookies. IP comes from `REMOTE_ADDR`; proxy deployments must configure trusted real-IP handling in the web server, not trust arbitrary forwarded headers in PHP.
- Existing image uploads now validate actual raster MIME/image data and use safe server-chosen extensions (JPEG, PNG, GIF, WebP, AVIF); SVG/executable uploads are rejected. Existing visitor-URL and image-URL HTML interpolations are escaped. Existing uploaded content was not modified or audited.
- Passwords were previously delivered to every browser. **Treat old passwords as compromised and rotate them as part of an approved rollout.** This patch does not change live credentials, database rows or remote files.

## Private directories and prerequisites (operator rollout, not run here)

The web PHP account needs:

1. `/home/xn--9d0b27ilqohhkr7l/admin-auth`, owned by that web account, mode **0700**. The application deliberately fails login with HTTP 503 if this directory is absent. Rate-limit records and `shorts-settings.json` are mode **0600**. Do not place this directory under the document root, expose it with a web alias, or make it world-readable.
2. `/home/xn--9d0b27ilqohhkr7l/shorts-review`, private and outside the document root, with access compatible with the companion root-owned bridge/timer. No public `/assets` copy, symlink or alias of completed videos is permitted.
3. PHP with sessions, JSON, PDO, fileinfo and standard image inspection support. Native verification used PHP 8.4.27; syntax requires PHP 8+. Existing database and HTTPS configuration remain in place. Session storage must be private and writable.

Review list uses `/DKEngine/shorts-review.php`; playback/download uses `?action=video&id=<id>` and optionally `&download=1`. All requests require a live session and return `Cache-Control: private, no-store`. Playback supports GET/HEAD, bounded streaming, single byte ranges (206), suffix/open-ended ranges and 416 for malformed/unsatisfiable ranges. Sessions unlock before video transfer. The list is limited to the latest20; worker cleanup is authoritative. No elapsed-time expiry interrupts playback. Already downloaded copies cannot be remotely revoked.

Each atomically published job directory must contain **both** `preview.mp4` (nonempty) and `review.json`:

```json
{"id":"job_123","title":"주일 말씀","completedAt":"2026-12-01T01:00:00Z","expiresAt":null}
```

ID is 1–128 ASCII alphanumeric/underscore/hyphen characters, starting alphanumeric. Hidden staging directories, symlinks, malformed/mismatched metadata, future completion times, missing/empty video, oversized metadata, are not served. UTC timestamps only; expiresAt is optional/null and legacy valid timestamps are ignored for retention. Reader never deletes originals. Physical cleanup/publishing is owned by the companion handoff service, not PHP.

## Optional ending text

Authenticated `/DKEngine/shorts-settings.php` GET loads the setting; POST+CSRF saves `endingText` for future jobs only. It does **not** enqueue or render a video, and remains available for legacy clients; the wizard snapshots explicit endingTexts instead. Setting path is canonical:

`/home/xn--9d0b27ilqohhkr7l/admin-auth/shorts-settings.json`

```json
{"endingText":"이번 주도 말씀 안에서 평안하세요."}
```

Valid UTF-8 string, maximum 300 Unicode characters, CRLF/CR normalized to LF, surrounding Unicode whitespace trimmed; C0/C1 controls except LF rejected (including tabs). Empty/whitespace-only text means no ending slide. Missing file means empty setting; unreadable/malformed/oversized file returns an explicit error. Writes are mode-0600 temporary file plus same-directory atomic rename. The root-owned fixed-path bridge snapshots this setting for new jobs within approximately one minute; no broad ubuntu sudo helper permission is needed. Changes do not affect already-snapshotted or completed jobs.

The renderer separately limits wrapped text to 16 lines (width 30 units: wide/fullwidth=2, combining=0, other=1). The UI explains that overflow fails at rendering and recommends shorter text; PHP does not duplicate Unicode width tables. Nonblank endings use a cached free stock photo with dark overlay; asset sourcing, attribution and renderer failure behavior belong to the renderer artifacts. The request form cycles 96 pre-provisioned photos; no per-request remote image download, API or search is added. The separate legacy ending-text setting remains text-only and does not persist this per-request photo choice.

## Verification and rollout gaps

Run with local PHP if available:

```sh
python3 tests/verify_admin.py
node --check web/shorts-admin.js
node tests/background_ui.cjs
```

In this workspace PHP was absent locally. The explicit read-only SSH mode pipes test code to remote `php` via stdin; it creates **no remote test files, sessions or database changes**:

```sh
python3 tests/verify_admin.py --ssh
```

Tests build a fresh local output, check exact-source/no-overwrite guards, existing tabs and secret-free projections, lint all PHP, exercise authentication/CSRF/idle+absolute expiry, passwords including injection-shaped strings, latest20/no-expiry metadata, incomplete/malformed/symlink fixtures, range parsing, and ending-text normal/missing/invalid values. Actual review endpoint bodies are exercised in native PHP with read-only in-memory fixture files and memory-only sessions: anonymous list/video/download denial, retained old-video access, traversal, full stream, range/suffix bytes, HEAD, invalid/multipart range and bad methods. Actual AJAX guards are exercised before any database include (unauthorized, bad CSRF, unknown action and invalid uploads/popup payloads).

**Not yet verified:** browser appearance/interaction of the changed app, real HTTP header/cookie delivery via the production reverse proxy, live login against the real DB, database save round trip, file-backed rate limiting/settings persistence under production ownership, real browser MP4 seeking/download, and renderer-to-private-storage end-to-end delivery. The CLI tests intentionally do not pretend to prove those. No production deployment or temporary remote app/server was performed.

After deployment is explicitly authorized: back up the actual live files, recheck their hashes, provision private ownership/modes, and roll out the generated overlay as one controlled maintenance change (avoid mixed old/new admin+AJAX). Validate the above gaps on the real app over HTTPS. Specifically confirm old direct AJAX calls fail, passwords are absent from HTML/JSON, saved existing image/popup data survives, the new menu works on desktop/mobile, seeking/download requires login, deleted/private candidate URLs fail, empty endings omit the slide, nonblank endings render once, and originals survive the latest20 completed-video cleanup. Rollback must be considered carefully: restoring the legacy code also restores its known security vulnerabilities.
