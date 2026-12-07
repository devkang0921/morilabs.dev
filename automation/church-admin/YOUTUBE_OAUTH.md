# YouTube OAuth and explicit final rendering

Source-only implementation; nothing deployed and no credentials created. Browser appearance and real Google authorization/private upload must be checked in the integration environment by the coordinator.

## Administrator provisioning (not performed by this change)

Use a Google OAuth **Web application** client, enable YouTube Data API v3, configure the consent screen/test users or production verification as appropriate. Google testing-mode refresh tokens may expire after seven days. Request these exact scopes:

- `https://www.googleapis.com/auth/youtube.upload`
- `https://www.googleapis.com/auth/youtube.readonly` (needed for `channels.list(mine=true)` identity verification)

The sole OAuth storage directory is `/home/xn--9d0b27ilqohhkr7l/youtube-oauth`, outside htdocs/Git. It must exist, not be a symlink, and be private/writable by the PHP service identity and authorized worker identity. Config, tokens, state and stable `.lock` use mode 0600; directory mode 0700. Coordinate identities/ACLs deliberately: do not make credentials world/group readable just to get the worker running.

Provision `config.json` privately with string fields:

```json
{
  "client_id": "GOOGLE_WEB_CLIENT_ID",
  "client_secret": "GOOGLE_WEB_CLIENT_SECRET",
  "redirect_uri": "https://YOUR_CHURCH_HOST/DKEngine/shorts-youtube.php?action=callback",
  "expected_channel_id": "UC_REPLACE_WITH_EXACT_CHANNEL_ID"
}
```

The redirect URI must use HTTPS, the exact `/DKEngine/shorts-youtube.php` path and `action=callback` query. Register that **exact** URI in Google Cloud. No environment-variable override is supported or required for OAuth paths or Google endpoints. `expected_channel_id` is mandatory and must be the actual `UC` plus 22-character channel identifier; there is no connect-first/choose-channel-later fallback. Configure the web server to omit/redact callback query strings from access/error tracing; OAuth authorization codes and state should not enter logs.

Do not manually fabricate `tokens.json`. Successful verified OAuth writes:

```text
refresh_token: string
access_token: string
expires_at: integer absolute Unix epoch seconds (not a duration)
channel_id: exact configured channel ID
channel_title: string
```

PHP uses fixed Google authorization/token/YouTube API endpoints and does not follow redirects. PHP needs cURL with CA verification and outbound HTTPS. The worker service sandbox must separately permit its required networking and write access to the fixed OAuth directory; no service deployment is performed here.

## Endpoints and security

`/DKEngine/shorts-youtube.php`:

- `GET action=status`: authenticated **full admin only**. Returns connection/configuration booleans and verified channel ID/title, never credentials.
- `POST action=connect`: **full admin + existing CSRF**. Returns only a Google authorization URL. Requests offline access, explicit consent, both scopes, PKCE S256 and unpredictable state.
- `GET action=callback`: special one-time capability callback; does not require or weaken the global Strict session cookie. A full-admin POST creates a server-side grant and separate `__Host-church_youtube_oauth` Secure/HttpOnly/SameSite=Lax callback-binding cookie, both expiring in ten minutes. Callback requires matching state + binding, consumes the grant before exchanging, verifies unchanged config and exact channel, and redirects to `/admin?youtubeOAuth=connected`. No returned Google error payloads or secrets are echoed/logged by PHP.
- `POST action=disconnect`: **full admin + CSRF**. Removes tokens and all pending grants under `.lock`. This removes local authorization; it does not revoke the Google account grant or remove already uploaded videos. Users can revoke the app in their Google account separately.

All token mutations use `flock(LOCK_EX)` on the stable shared `.lock`; token writes use a private temporary file, flush/fsync and atomic rename. Worker refreshes/disconnect must use the same lock/inode. Never delete/replace `.lock`. Short-lived state files contain PKCE verifier material and remain outside the web root; expired grants are cleaned on connect/disconnect. Full/shorts queue views receive only the connection boolean; shorts users may toggle a connected upload option but cannot manage OAuth. Full-admin connect/disconnect controls are alongside the STEP04 private-upload switch.

## Final-render contract

- STEP04 entry performs **no** `bodyPreview` request and creates no immutable selection. Browser playback follows active saved storyboard order; intro/endings are each approximately three seconds. The selected existing candidate video uses saved speed and current corrected caption cues.
- Play/pause/restart and navigation cleanup are local only. UI explicitly disclaims final effects/transitions, silence removal, music, final caption styling and actual configured card durations.
- Explicit final button posts `action=finalizeDirect` with CSRF, current `projectId`, `projectRevision`, job/candidate and caption revision. No fabricated `bodyPreviewRevision`.
- Server verifies owned current awaiting-selection job, project lock/revision, saved candidate identity and authoritative caption revision. It takes speed/music/background/silence settings from the **persisted draft**, not posted replacements, then snapshots current captions (including revision zero), design/settings and explicit boolean `autoUploadYoutube` into immutable selection.
- `finalizeDirect` may omit `bodyPreviewRevision`; if supplied it must match a valid completed body preview. Existing `finalize` still requires the completed matching preview, preserving compatibility. No worker-only flag was added.
- Worker renders the final body from authoritative immutable snapshot when no preview revision is present, and handles actual private upload (separate worker implementation).

## Files and verification

Sources: `web/shorts-youtube-lib.php`, `web/shorts-youtube.php`, `web/shorts-queue.php`, `web/shorts-admin.js`, `web/shorts-panel.html`. Existing patch builder includes `web/` sources automatically. Do not copy any OAuth storage/config/tokens into build artifacts.

Tests: `tests/youtube_native.php`, `tests/admin_native.php`, `tests/wizard_native.php`, `tests/verify_admin.py`, `tests/background_ui.cjs`.

Commands: `python3 tests/verify_admin.py --ssh`, `node --check web/shorts-admin.js`, `node tests/background_ui.cjs`. Native tests execute supplied source in memory on PHP and do not install endpoints or credentials. OAuth callback tests mock only Google transport and fixture-stream fsync; real Google consent/token exchange/upload is intentionally not claimed by these tests. JS checks use DOM doubles, not visual/browser proof.

Caption-review follow-up: footer now spans the dialog, add stays left and save/cancel align right; rows fill the remaining grid height with independent vertical scrolling. Desktop retains left video/right rows; narrow screens stack within the bounded dialog. Parent must verify desktop/mobile screenshots and actual scrolling/focus behavior.
