# Final body caption timing

## Runtime contract

The renderer reads the reviewed `clip.subtitles` without modifying it. Before
silence removal it resolves display pages on the original clip clock, then trims
those pages against the same `keepRanges` used for audio/video. It applies speed
once; composition adds the intro/body offset afterward. Do not pre-apply speed,
silence removal, or the intro offset to the input SRT or timing sidecar.

An optional `clip.captionTiming` names a JSON sidecar:

```json
{
  "clock": "clip",
  "words": [
    {"start": 0.34, "end": 0.69, "word": "Example"},
    {"start": 0.72, "end": 1.12, "word": "words"}
  ]
}
```

These are schema examples, not alignment for any production audio. `segments`
with `{start,end,text}` or nested `words` are also accepted. `clock: "source"`
means absolute timestamps in the source file; `clock: "clip"` means timestamps
relative to `clip.startSeconds` before processing. Bounds must be finite,
nonnegative, increasing, and nonoverlapping. Missing clocks are rejected rather
than guessed.

Without an explicit sidecar the renderer checks
`source.parent / "transcript.source.json"`, the existing absolute-source segment
cache. Only matching text with sufficiently fine observed segment boundaries is
usable. The renderer does not call a provider or install an aligner.

Normalization permits NFC, whitespace and punctuation differences; displayed
text always comes from the reviewed SRT. Lexical differences are not silently
replaced with ASR text or assigned guessed timestamps. Long individual segments
are not split into fake word timings. Existing short cues keep their timestamps.

For legacy compatibility, unmatched long cues retain proportional pagination,
but emit a warning and return `metrics.captionTiming.mode: "approximate"` plus
`approximateCues`. Set `clip.requireCaptionTiming: true` to reject that fallback.
`timestamp-backed` means boundaries came from supplied timing or original short
SRT cues, not that audio has been independently verified by the renderer.

## Production repair still requiring alignment inspection

For the reported `repairtext-20261203165727` render, inspect cached transcripts
and original provider responses for the source interval 175.11..219.83 seconds.
The two reviewed SRT cues alone (0..21.42 and 21.54..44.72) are insufficient to
know where smaller caption pages are spoken. Keep the original manifest, SRT,
source, and prior final render; use a separate sidecar and output for verification.

If existing caches contain sufficiently fine segment/word timestamps matching
the reviewed text, supply them with their actual clock. Enable strict timing and
confirm `approximateCues == 0`. If cached text differs lexically, use an already
approved forced aligner with the reviewed text, or review actual word-boundary
audio manually; do not relabel proportional offsets as alignment.

The existing `ai_provider.transcribe` requests only segment granularity. If a new
provider request is explicitly authorized, one possible approach is extracting
only the ORIGINAL 44.72-second audio excerpt at 175.11 seconds (no speed/trim),
then an OpenAI `whisper-1` transcription request using `response_format=verbose_json`
and `timestamp_granularities[]=word` (optionally also `segment`). Store its response
in a NEW file, label its word timestamps `clock: "clip"`, and check text against
the reviewed SRT. ASR is not forced alignment: mismatches still need alignment or
human review; never overwrite manual captions with its output. No provider call
or dependency installation was made for this change.

## Shared 1080x1920 geometry

- Upper black band: y=0..652. Body title center (540,326), safe width920,
  fitting height480. Start at180px; decrease by2px until wrapped text fits
  (24px floor). Conservative width units: CJK2, Latin1, combining marks0;
  width budget `floor(920 / (fontSize * .55))`, height `lines * fontSize * 1.3`.
- Lower black band: y=1268..1920. Captions centered (540,1594), 78px,
  horizontal margins54, canonical22 width units, maximum3 lines per page.
- The browser should wrap on this canonical geometry, not its viewport width.
  Proportional fallback must remain labeled approximate.

Actual visual/audio verification needs native FFmpeg/libass and the production
fonts. Unit/graph checks do not establish appearance or audible synchronization.
