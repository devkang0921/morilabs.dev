# Music library maintenance

`music_maintenance.py` is called by `automation_worker` under the automation
`.worker.lock`, only when root provisions
`/etc/sermon-shorts/music-maintenance.enabled`. Keep the capability off until the
PHP queue/config re-read changes and the worker are installed together.

## Publication and deletion locks

The worker additionally holds, nonblocking, in this order:

1. `shorts-queue/music-maintenance/.lock` (also used by PHP request publication)
2. The actual `shorts-queue/` directory flock used by `queue_worker.process`
3. The shared owner `.drafts/<owner>/.lock`
4. `shorts-automation/.lock`

PHP `shorts-queue.php` reads music capabilities **after** its draft lock.
`shorts-automation.php` revalidates music after its config lock. Thus a save
waiting behind deletion cannot publish a stale deleted music ID. Automatic
pipeline publication is serialized by the outer automation worker lock.

Deletion scans queue/drafts, private jobs, automation and review JSON. Referenced,
malformed, unbounded, symlinked or unreadable state blocks deletion. In-flight
AI design also blocks deletion. It withdraws metadata/capabilities before actual
unlink; a per-request deletion journal allows restart cleanup. Tiny license
proofs remain for audit. Actual media disappears, not merely its UI entry.

## Collection

Authenticated PHP accepts only `collect`, revision, and fixed limit 3. It never
accepts a remote URL. The worker reuses the existing fixed OpenGameArt CC0
collector in private staging, checks source/evidence hashes and native decoding,
then publishes at most three additional tracks. Existing files and choices are
preserved. Exhausted/failed collections report failure, not fake completion.

Each operation now records `phase`, `attempted`, `planned`, `added`, `addedIds`,
`failed` and bounded failure reasons while collecting. Completion includes exact
verified IDs, requested count 3 and an explicit `partial` flag. Zero additions
fail; the standalone collector reports `no-additions` and exits 2 when still below
its target. Temporary source outages are retryable on a later explicit request,
not permanent exclusions. Native decoded SHA/duration **and finite LUFS** plus
CC0 evidence hashes must pass before publication.

A write-ahead operation journal names the exact added IDs. Restart recovery does
not miscount unrelated imports as this operation's success and does not redownload
an already committed partial result. Long-running workers refresh their catalogue
cache when metadata/decode-report files are replaced. Actual deletion additionally
blocks aliased filenames, protects private Telegram input snapshots as references,
and returns the real deletion count rather than reporting a missing ID as deleted.

This establishes licensing/integration, **not musical taste or endorsement**.
Collection still uses the existing CC0 pool and never scrapes YouTube Library.
A separate, explicitly enabled `generate` operation uses the existing OpenRouter
key for paid Google Lyria output with distinct provider-terms provenance (not CC0).
See [MUSIC_GENERATION.md](MUSIC_GENERATION.md) for API/terms evidence, the strict
one-attempt contract, runtime inventory and verification limits.

## Runtime installation

Install `music_maintenance.py`, `collect_music.py`, `music_catalog.py`, `verify_music.py`, updated
`pipeline_queue.py` and `automation_worker.py`. Generation additionally requires
`music_generation.py`, `music_license.py`, updated `ai_provider.py` and
`review_preparation.py`; see the complete generation inventory linked above.
Deploy the PHP maintenance library,
`shorts-queue.php`, `shorts-automation.php` and the existing music UI together.
The service requires write access to the resolved private `sermon-shorts-media`
folder in addition to existing queue/draft/automation paths. Preserve private
modes and keep all assets outside htdocs/Git.

Checks: `test_music_maintenance.py`, `test_music_reliability.py`, `test_music_processing.py`,
`tests/music_maintenance_native.php`, the
existing preparation UI suite. Production verification must not delete a user's
track merely to prove deletion; use disposable native fixtures and a confirmed
referenced-track HTTP409 negative check.
