# Separate ending heading and body

## Wire contract

`endingTitles` is optional and must be an array of strings exactly parallel to
**raw** `endingTexts` (before removing blank slides). When present, every
`endingTexts` entry is body-only, including strings containing blank lines.
An explicit empty title means no heading. Headings permit at most 100 Unicode
code points; bodies retain the existing 300-character/control/line validation.
Arrays, element types and lengths are checked even for disabled/blank slides.

When `endingTitles` is missing, rendering splits only the first blank-line
separator when its prefix is one nonempty line. Otherwise the whole legacy text
is body. Existing combined AI strings remain accepted; no paid regeneration or
migration is required. Legacy raw text and absent field remain unchanged in
immutable snapshots. The explicit 100-character heading cap does not invalidate
historical combined texts accepted by the existing 300-character body contract.

Only a slide with **both** fields empty is skipped. Title-only slides render.
Raw storyboard IDs, order, durations, transitions, fonts and backgrounds remain
parallel across blank slots. Selection design, queue intake, manifests, render
results and clone intake use the shared snapshot contract. Body-only previews
remove title arrays alongside other ending-only arrays. A legacy replacement
design does not inherit unrelated explicit titles from the source manifest.

## Ending duration defaults

Missing/null `endingDurationSeconds` is **5 seconds** for every transition.
Missing/null per-slide durations inherit that value (or an explicit saved global
value); transition overrides never synthesize 4/4.8-second endings. Explicit
saved global or per-slide durations, including legacy 4/4.8 values, remain
unchanged. Intro timing and transition-overlap math are unchanged. The runtime
module for this additive default update is `slide_timing.py`.

## Renderer/editor geometry

For the 1080×1920 frame, the shared contract is a **980px text width**, **50px
side margins**, and 1300px maximum text-block height, centered at (540,960).
Heading size starts at `floor(body_size * 1.25 + .5)`, bold, and independently
shrinks in 2px steps to a safe minimum of **24px** to prefer a single line.
Only when it still exceeds 980px at 24px does it wrap. Body size remains the
saved size; only the existing overall 1300px vertical overflow safety rule can
reduce body size in 2px steps to 24px, then recompute heading fitting. There is a
48px gap only when both blocks are present. Each line uses 1.3× its own size.
Heading text is NFC-normalized before fitting. Wrapping
uses .55em per halfwidth unit / 1.1em per fullwidth unit, conservatively treating
ASCII capitals and `mw@%&` as fullwidth to prevent native bold-glyph clipping.
Wrapping preserves words unless a word exceeds the full line; the browser additionally
checks actual font measurement. Heading whitespace is collapsed for display
only; body paragraph breaks remain. ASS metacharacters are escaped. Each line
has an explicit position, so paragraph breaks do not silently collapse the gap.
Explicit empty-heading/body-only pairs use the same new line geometry. Only
missing-field, body-only legacy records retain their original ASS structure,
with the same widened 980px ending wrap area. Intro and timed-body caption
wrapping retain their previous widths.

`endingTextAlign` accepts `left|center`; missing legacy alignment remains center.
Automatic slides store body size 76 after repaging (short heading 95).
Explicit new/AI drafts use left alignment (ASS an4 at x50), default body76, and
`nanum-barun-gothic`. Explicit saved sizes/fonts/backgrounds stay authoritative;
PHP's guarded `resetEndingStyle` is the only reset path. New AI cards share one
background. Endings use black overlay **0.45**; intro remains **0.58**. New AI body
sentences have one blank line between them, preserved in ASS geometry; existing
manual text and timed captions are not reformatted. Missing church-name fallback
is exactly `라이트하우스 순천 더교회`; an explicitly saved previous name is unchanged.

Final speech audio has one 0.08s fade-in and 0.15s fade-out AFTER kept-range
concatenation/atempo on the output body-duration clock, BEFORE intro delay/padding.
It never restarts at internal silence cuts or affects BGM. Very short speech
proportionally shrinks both ramps to avoid overlap; durations, AV clock and
caption timing remain unchanged.

## Runtime installation inventory (not performed)

Install these **five changed runtime modules together** at the existing
`/usr/local/lib/sermon-shorts-review/` location, root-owned/non-site-writable,
with the corresponding admin PHP/JS release:

- `ending_slide.py`
- `render.py`
- `candidate_pipeline.py`
- `body_preview.py`
- `automation_pipeline.py`

Existing `queue_worker.py`, `project_lifecycle.py`, `slide_timing.py` and other
runtime dependencies remain installed but need no changes for this feature.
There are no new Python packages, assets, environment keys, entrypoints, service
units, paid API calls or model changes. Tests/docs are not privileged runtime
files. No installation/deployment is part of the implementation.

## Verification

Focused offline contract/render-command tests:

```sh
python3 -m unittest test_ending_titles test_render_execution -q
python3 -m unittest discover -q
```

The renderer tests mock the encoder; they prove propagation, ASS generation,
style/timing/order and title-only graph construction, **not actual font pixels**.
The local development environment has no `ffmpeg`/`ffprobe`. Native visual
verification must therefore run on an existing ffmpeg/libass + Nanum-font host
using a private temporary copy of this checkout, not by replacing installed
production runtime files:

1. Run the same unittest suite with the native Python interpreter. Run the admin
   native suite separately using its existing test runner.
2. Use `ending_slide.write_ending_ass` to write samples for legacy combined text,
   explicit heading+body, explicit empty heading with a blank-line body,
   title-only, long Korean/Latin headings and max-length bodies, all six fonts
   at minimum/default/maximum configured font sizes.
3. Render each ASS onto a 1080×1920 solid test background with native libass:
   `ffmpeg -f lavfi -i color=c=0x222222:s=1080x1920 -vf ass=sample.ass -frames:v 1 sample.png`.
   Inspect the actual PNGs: distinct bold heading, regular body, visible gap,
   no clipping/overlap, text inside x50..1030/y310..1610. Include wide Latin
   glyphs (`W`, `M`, `@`) because the browser performs actual width measurement
   whereas the Python wrapping uses approximate Unicode width units.
4. Render one short local fixture through `render.render` with raw entries
   `[title-only, blank, heading+body]`, per-slot fonts/backgrounds/durations,
   reordered tokens and both enabled/disabled endings. Use ffprobe to confirm
   expected duration/audio/video streams; compare actual ending frames to the
   editor screenshot and reload/save restoration. Do not use paid source/model
   generation to construct this fixture.

No ASR, caption timing, silence removal or AV clock algorithms were changed.
