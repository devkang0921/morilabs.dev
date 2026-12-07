# Authorized production rollout

Applied to 순천더교회.org on 2026-12-01 with user authorization.

- Existing admin/ajax hashes matched the patch builder guard before replacement.
- Root-only `/root/shorts-backup-<timestamp>/` holds the prior admin/DKEngine tree and nginx config.
- Installed authenticated admin overlay and eight identical preview/renderer background JPEGs.
- Provisioned private site-owned auth, queue and review roots; ubuntu job root remains private.
- Installed root-owned renderer/queue/review modules and both systemd timers.
- Site nginx upload limit: 2050M; PHP upload limit: 2048M; post limit: 2050M.
- Admin and DKEngine routes bypass Varnish; exempted these routes from `.php` redirects to preserve POST bodies.
- Installed fonts-nanum. Actual Ubuntu ARM FFmpeg 6.1 drawtext truncated Korean; replaced title/ending text rendering with libass. ASS control syntax in supplied text is neutralized using fullwidth punctuation.

## Observed checks

- Python 64 tests, PHP 170 assertions, background UI tests pass.
- Both real passphrase roles log in. Full account reads existing safe admin data; shorts-only legacy AJAX returns 403.
- Multipart HTTP upload returns 202 and reaches real bounded queue renderer.
- Two Korean slides and sea background produce a 39-second 1080x1920 video; corrected result visually inspected in authenticated browser at 33 seconds.
- Entire corrected MP4 decodes without errors.
- Invalid/missing request inputs: 422. Anonymous review: 401. Authenticated byte range: 206/1024 bytes.
- Review and queue timers active. Real completion metadata expires exactly seven days later; actual seven-day wall-clock passage not awaited (expiry boundaries covered by tests).
- Existing public site content/database were not edited. No YouTube publication or n8n changes.

## Pending

Background catalog updated to 96 photos: the original eight plus 88 selected candidates. The other 104 staged candidate JPEGs and obsolete contact sheets were deleted; editorial audit JSON is retained. The 88 selected center-cover crops were inspected. Public preview and private renderer files are byte-identical, all 96 browser images decoded successfully, and the native FFmpeg background crop/overlay check passed. The live next-photo control shows 1/96 and advances from the original eight into the new catalog. Python 64 tests, PHP 170 assertions, and the complete 96-photo UI cycle test pass. Both queue and retention timers remain active.

Current upload cap is 2GiB; a 2GiB transfer was not exercised. Production HTTP checks used a small synthetic source, not a real sermon. Automatic speech recognition, AI excerpt selection, speed/silence editing and music are not enabled.

## Clean admin URL

Login/logout forms and success redirects now use `/admin`. The public nginx server redirects exact `/admin.php` requests to `/admin` with HTTP 308, preserving query parameters and POST methods. Existing extensionless backend routing is unchanged. Production browser followed the old address to `/admin`; full-admin login completed at `/admin` (HTTP 200). Additional rapid login probes hit the existing HTTP 429 rate limiter. Root backup: `/root/admin-clean-url-<timestamp>/`.
