# Dynamic administrator page images (not deployed)

## Storage/public-reader contract

`data.content` remains a JSON object. `content.page_images.version === 1` makes
`content.page_images.pages` authoritative, including an explicitly empty array:

```json
{"page_images":{"version":1,"pages":{
  "news":[{"id":"legacy-news-1","image_url":"/assets/images/upload/example.jpg"}],
  "prayer":[],"mercy":[],
  "popup":[{"id":"legacy-popup-1","image_url":"/assets/images/upload/popup.jpg",
    "use":"Y","start_date":"","end_date":""}]
}}}
```

Array order is display order. IDs survive replacement/reordering. Popup enablement
is still `data.notice`; per-popup `use` and date semantics remain unchanged.
Readers must not fall back to legacy slots when a version-1 page array is empty.
For absent page_images, legacy ranges are img1–10/news, img11–13/prayer,
img14–29/mercy and notice_content.popup_N/popup. Configured image-less popups
are retained. Existing nonempty legacy paths are retained, not rewritten.

The API document additionally includes `revision`, a SHA-256 of all three original
stored fields. This is a concurrency token, **not a persisted property**. Saves
require this token and use an atomic SQL compare-and-swap on the three fields.
Content/notice metadata outside the image projections is preserved. First 10/3/16
page entries mirror into the original img slots; popup entries mirror into existing
popup slots (at least five). Public readers must use arrays to see all additions.
Before rollout, expand legacy `content` and `notice_content` VARCHAR(1000) columns to MEDIUMTEXT with `cli/migrate-page-image-storage.php DKENGINE PRIVATE_BACKUP_DIR`. The CLI backs up existing rows/schema privately and verifies that the migration preserves data. VARCHAR(1000) cannot hold the dynamic document plus compatibility projections: even saving existing images fails with MySQL error 1406. First successful save materializes arrays.

## Save protocol/security

Authenticated full-role POST `/DKEngine/ajax.php`, `X-CSRF-Token` required.
Actions `page_images_load` and `page_images_save`; legacy `insert` is rejected
with 409 after its existing invalid-input checks, preventing a stale editor from
flattening the new document. Load returns `{document,notice,max_uploads}`.
Save accepts multipart `document` JSON:
`{version,revision,notice,pages,deleted}`. Each page is required. Items contain
`{id,upload:boolean}` (popup also use/start_date/end_date). `deleted` has explicit
ID arrays for every page; a missing pre-existing ID without explicit deletion
fails. Files are `image_<id>`; an expected upload missing from PHP's parsed
request fails, including replacement uploads. Client URLs/paths are ignored.

Uploads require genuine HTTP upload provenance, successful PHP upload status,
MIME plus decoded-image verification, <=10 MiB and <=40 million pixels. Server
chooses random basenames/extensions beneath `/assets/images/upload`. SVG is not
accepted. New entries require an upload. Practical guard is 500 items/page, not
the old slot count; pre-existing larger arrays can still be retained. Browser
also honors PHP max_file_uploads per save. POST size overflow fails without writes.
No asset is unlinked: deletion removes only a record. Failed CAS/upload can leave
unreferenced uploaded files, deliberately avoiding deletion of shared assets.

## Reproducible canonical build

`build_admin_patch.py` imports `page_images_patch.py` after the existing snapshot
transformations; it copies the new PHP/JS/CSS runtime files. Source hashes still
protect `inspection/admin.php` and `inspection/ajax.php`; originals are untouched.
Use the established builder arguments and a fresh output directory. The native
runner uses temporary background fixtures and never writes to production:

```
python3 tests/verify_admin.py --ssh
# Fast focused suite (37 native/actual endpoint guard checks):
python3 tests/verify_page_images.py --ssh
```

## Incremental deployment anchors (live copy must be inspected first)

Do **not** upload regenerated full admin.php over the incrementally customized
live admin or replace unrelated shorts assets. `page_images_patch.py` demonstrates
the snapshot transformation; its strict pane/callback anchors may reject a changed
live copy. Apply the following narrow changes to an inspected offline live copy:

1. Upload only `web/admin-page-images.php`, `.js`, `.css` to `DKEngine/`.
2. In admin.php, preserve the four existing tab buttons. Replace fixed slot pane
   interiors under `id="news"`, `id="prayer"`, `id="mercy"`, `id="popup"` with
   `<div class="content-card" data-page-images="PAGE">이미지를 불러오는 중…</div>`.
   The runtime owns the popup global switch too. Keep pane wrappers, adjacent
   panes (especially shorts), statistics and surrounding closing tags intact.
3. In the matchedData callback, remove the block beginning
   `if (data.content && data.content.length > 0)` through the old popup loop;
   retain callback braces, protected-content reveal and `loadStatistics()`.
4. Remove only the `.submit` click registration under
   `// === 3. 데이터 저장 ===`, ending before `function chooseAction()`.
   Do not remove any unrelated event handlers. The new runtime owns `.submit`.
5. Add `/DKEngine/admin-page-images.css` before `</head>` and
   `/DKEngine/admin-page-images.js` before `</body>`. Existing `window.adminCsrf`,
   `admin_page_gate`, and `.admin-header .container` must remain.
6. In authenticated AJAX allowlist, add page_images_load/page_images_save.
   Preserve POST/auth/CSRF gates before DB access. Within the existing pre-insert
   validation block, append `admin_fail(409, '이전 관리자 화면입니다. 새로고침 후 다시 저장해 주세요.');`.
   Replace the entire old switch `case 'insert':` body through its break with
   rejection only; this removes both destructive reconstruction and the old
   `basename($path)` loop that cannot handle nested page_images.
7. Add switch cases for page_images_load/page_images_save, requiring
   `__DIR__ . '/admin-page-images.php'`, calling `page_images_endpoint($db)` and
   breaking. Keep matchedData/statistics handlers and all unrelated endpoints.
8. Public readers must ship with these changes to expose entries beyond legacy
   projections. Popup reader must SELECT content as well as notice/notice_content.

## Checks

`tests/page_images_native.php` exercises migration, unchanged paths, metadata
preservation, invalid/missing data, duplicate IDs, explicit deletion, empty arrays,
stale edits, replacement identity, missing replacement files, invalid popup dates,
ignored client URLs and >10 additions. It is integrated into verify_admin.py and
admin_native.php, whose subprocess tests cover actual AJAX auth/CSRF/role guards.
Browser verification belongs to the integration run; this child did not claim
appearance or exercised browser behavior. No deployment was performed.
