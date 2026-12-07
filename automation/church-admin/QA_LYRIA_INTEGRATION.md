# Lyria integration QA — 2026-12-07

## Deployment and offline checks

- Admin release built from the canonical inspected admin/ajax sources.
- Native PHP: 2709 assertions passed; all existing Node UI suites passed.
- Provisioned server full Python suite: 844 tests passed, including native FFmpeg.
- Runtime/UI changes deployed with backup; adjacent private PHP bridge libraries updated.
- Actual authenticated browser showed the generation button, confirmation, pending
  state with duplicate prevention, and failure state. Button is below the fold in
  the scrollable music dialog. Existing switch labels are not duplicated.

## Authorized one-track live attempt

- Revision: aff056851beb84dfac0b10ce3d81842d.
- Existing OpenRouter credentials, fixed Lyria model/provider, one request only.
- Completed audio payload failed RIFF/WAVE validation. No audio was published.
- Original raw failed response was not retained; its actual container/codec is
  unknown. No claim of provider cause, no recovery or successful generation.
- Actual billing is unverified; no additional paid request was made.
- Generation policy marker disabled pending format verification. Existing music,
  selected project music, approved/review snapshots and videos were not changed.

## Failure hardening

Unsupported bounded complete responses now remain private (0600) with request ID,
size and SHA256 so diagnosis does not require another paid request. Such receipts
cannot replay a paid call or publish invalid audio. Native affected tests:
35 passed. This does not recover the first response or fix its unknown format.

## Still outstanding

- Verify actual provider response format and complete a successful authorized live
  generation before re-enabling the policy marker.
- Listen for vocals and suitability; decode/LUFS alone is not listening evidence.
- Current generation uses a fixed instrumental prompt, NOT transcript-conditioned
  music. The user's follow-up about transcript conditioning was a proposal, not
  yet implemented in this integration.
