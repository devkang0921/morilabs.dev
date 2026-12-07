# Telegram music selection integration

## Implemented contract

The private site-UID CLI bridge supports `telegram-music-list` and
`telegram-music-change` with the frozen contract in the renderer's
`TELEGRAM_REVIEW.md`. Lists contain only verified local music assets. The
`none` option is supplied separately by the Telegram chooser.

Mutations acquire the music library lock before the account lock. They validate
current saved context, captions, deletion markers, approval, expiry, catalogue
and local assets. A private write-ahead intent stores the exact request hash,
original draft hash, replacement draft and safe receipt. Recovery handles a
crash before or after draft publication. Completed identical retries return the
same receipt; different payloads and stale recovery fail closed. The old review
cannot be approved while an intent exists. No AI call or final selection is made.

The replacement preserves captions, scene, ending text/styles and manual volume;
only music selection/start offset (zero) and preparation bookkeeping change.
The user must approve the newly rendered review.

## Ending geometry

Canvas and native renderer use canonical width 980 / margins 50 at 1080px.
Headings shrink independently down to 24px to prefer one line. Body sizing,
48px title gap, vertical centering and saved alignment remain unchanged.

## QA

- Native PHP: 2,478 assertions passed including replay, interrupted writes,
  expiry, invalid asset/input, old approval invalidation and no AI/finalization.
- All Node UI suites passed, including expanded heading-fit checks.
- Native provisioned-media Python: 815 tests passed.
- Live private bridge returned 55 verified tracks and the saved selection.
- Production ending editor screenshot inspected: centered single-line heading,
  wider body area and existing saved size 65 preserved.
- Real Telegram callbacks require the actual authorized user's click; tests do
  not impersonate a user's approval.

## Deployment

Web: `shorts-admin.js`, `shorts-telegram-lib.php`.
Fixed CLI bundle: `review-bridge.php`, `shorts-telegram-lib.php`.
Python: `telegram_review.py`, `review_preparation.py`, `ending_slide.py`,
`deploy/telegram_review_entry.py` (installed at bundle root).
Back up installed files before replacement. No secrets belong in this document.
