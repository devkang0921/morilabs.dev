# Inline Telegram video review integration QA

## Flow and authorization

- STEP04 `sendTelegramReview` explicitly enrolls the current saved selection in
  review without a new paid AI/design request. It validates owner/project/revision,
  candidates, design/music, CSRF and absence of final/deletion/cancellation markers.
- The private request marker matches project/job/preparation identity. Older ready
  drafts remain excluded unless explicitly requested; no historical bulk sending.
- Rendered review is a separate private 720x1280 MP4. Only a validated Telegram
  callback can publish the exact frozen final selection. No QA approval is sent on
  behalf of the user.
- Library/account locking, stale edits/captions/music/deletions, duplicate and
  interrupted approvals are covered by native PHP and Python fixtures.
- Current server preflight found no webhook, no active n8n Telegram trigger, and
  a private-chat target. The dedicated finite consumer runs from its own timer.

## Bugs reproduced and fixed during integration

1. Native sandbox made `/home/ubuntu/.sermon-shorts-render.lock` read-only.
   Allow that one existing file in addition to the exact job directory; retain
   network isolation and read-only home/system. Native unit retested.
2. At tempo/delay boundaries FFmpeg emitted undefined initial audio timestamps.
   The mixer discarded the intro music. Reset emitted sample timestamps after
   tempo processing and again after delay, before mixing. Native synthetic audio
   regression checks measurable music throughout the intro and exact duration.
3. Collector adapter initially used the wrong fetch/evidence interface. Added
   integration tests through the actual collector and licensed catalog loader,
   origin/size-bounded creator fetch and the existing `.license.html` contract.
4. Music dialog narrow screens now stack list and controls at 700px instead of
   squeezing each title beside playback/delete buttons.

## Music QA

- Fixed eight-track creator-described piano/ambient shortlist instead of another
  unbounded keyword crawl. Composer metadata must declare each exact track CC0.
- Six tracks actually imported with audio decode, SHA-bound evidence and LUFS.
- One newly imported unused track was deleted through the authenticated API and
  worker; physical MP3 absence verified. Existing user tracks were not deleted.
- Selected `On A Breeze` returned HTTP409 on deletion and remained present.
- Five additions remain: On A Breeze, Winter Rain, Autumn Wind, Poetic Love Letter,
  Precious Cargo. Total catalog after QA: 55.
- Browser: track selection, authenticated playback with advancing currentTime,
  apply/restore, full-width mobile list and async download/count status verified.
- These are creator-description-based choices, not a claim of human auditory or
  theological review. User can audition and keep/remove unused tracks.

## Checks and boundaries

- Native PHP runner: 2,445 assertions passed.
- All existing/new Node UI suites pass (DOM doubles alone are not visual proof).
- Native Python full suite: 777 tests passed using provisioned media, including
  the intro-music timestamp regression. Affected audio/render suite: 66 passed.
- Actual MP4 full decode, intro/body/ending frames and music waveform checked.
- Final inline review: 720x1280, 56.479s, 2,255,139 bytes, On A Breeze.
  Intro music mean level improved from approximately -91dB to -15dB in the
  measured 0.8..2.0s window after the timestamp fix.
- Telegram sendVideo returned a validated video receipt, message 13, state
  `awaiting-approval`. The final `selection.json` was still absent. Consumer timer
  restored active for the user's own approval; no live approval was forged.
- The user must click the real approval button; no final production/upload was
  initiated merely for QA. Audible quality and editorial correctness still need
  the user's review. Source-cue timing that lacks word alignment remains explicitly
  approximate rather than being advertised as exact.
