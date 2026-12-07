# Automatic Telegram music replacement and ending defaults

## Integrated behavior

- Main video buttons: 승인하고 제작 / 배경음악 변경 / 이 배경음악 제거하고 변경.
- Music change ranks verified, suitable tracks rather than opening a chooser.
- Removal requires confirmation and adds the current ID to the future-selection
  exclusion ledger; existing files, snapshots and historical playback are retained.
- Every replacement needs a new approval. No QA callback impersonates the user.
- Ending defaults are five seconds regardless of transition; explicit old timings
  remain untouched unless the user requests an update.

## Integration finding

The production catalog initially produced zero eligible tracks: `singing-bowl`
was classified as vocal singing and `calming` did not match `calm`. PHP/Python
classification now recognizes these exact instrument/mood terms, while actual
singing/vocals and unsuitable moods remain excluded. Regression checks cover both.
Live verified eligible IDs: cc0-jb-precious-cargo, cc0-jb-on-a-breeze.
This is source-description-based selection, not a claim of listening-based curation.

## Checks

- Native PHP: 2,594 assertions; artifact syntax/source guards passed.
- Python provisioned-media integration: 824 tests passed, 10 skipped before the
  narrow instrument-classification fix. Afterwards nine affected/native tests
  passed, including all-transition five-second FFmpeg encoding.
- Existing background UI regression suite passed.
- Live snapshot music-list bridge returned snapshot-ready and verified local IDs.
- Actual browser: single usage labels, saved Precious Cargo, centered ending
  title/body, and persisted five-second ending default inspected.
- Current project updated via normal browser controls; original source, captions,
  scene, alignment and explicit human final-approval boundary retained.

## Delivered review

Native review completed at 59.479 seconds with cc0-jb-precious-cargo.
Full decoding passed, explicit ending5/center snapshot checks passed, and the
ending frame was inspected. Telegram receipt: message19, awaiting-approval,
three requested button labels; selection.json remained absent. No final
production or upload was started by QA. Live approval/exclusion clicks remain
for the authorized user; replay and exclusion behavior were tested with fixtures.
