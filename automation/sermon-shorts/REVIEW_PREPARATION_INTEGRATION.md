# Preparation integration follow-up

Deploy with REVIEW_PREPARATION.md / REVIEW_PREPARATION_PHP.md. Native integration
caught an undefined PHP revision helper; the endpoint now checks the revision
explicitly, preserving an idempotent active-request replay. Ready replays return
HTTP200, rather than treating a completed response as HTTP202.

## Evidence schema

New requests use `sermon_design_grounded_v3`. Every input row carries an explicit
zero-based segmentIndex/captionIndex. The model writes each title/body once in
private grounding.cards; public endingTexts and common backgrounds are derived
server-side. Existing v2 cached responses are still validated, never rewritten.

Exact evidence allows NFC/whitespace-equivalent quotes across up to three adjacent
ASR rows, but a quote must start inside its cited row. It cannot search an unrelated
passage. Concrete names such as 하나님 remain useful grounding terms; per-sentence
and full-card checks have different thresholds. Connection checks use the full
corrected selected clip, not only a short quote. These are conservative structural
and lexical checks, not a guarantee of theological/semantic accuracy; human review
remains mandatory.

Provider responses are recorded only in private immutable response.private.json.
A private maintenance caller can validate a cached response without another paid
request; normal UI/worker calls never accept an arbitrary cached-response field.
Human-reviewed repairs must record provenance, preserve the original provider
response and pass the same evidence/asset checks. Never log raw provider payloads
or keys in public status or the journal.

## Service identity

The bridge remains root-owned and runs PHP as the fixed site UID. The live systemd
sandbox required the system manager's default root identity (`User=` / `Group=`
reset in a drop-in), with explicit bounded SETUID/SETGID/CHOWN/DAC_OVERRIDE/FOWNER
capabilities. Explicit User=root produced EPERM at setreuid on this host. Keep
NoNewPrivileges, filesystem protection and fixed executable/argv. Verify under
the real service, not only with an unrestricted shell. Queue and automation timers
remain enabled; readiness does not enable automatic render/upload.

Intermediate path traversal in review_handoff.open_dir uses Linux O_PATH where
available, retaining O_DIRECTORY/O_NOFOLLOW. This supports an execute-only /home
without broadening directory permissions. Final artifact directories still use
readable directory descriptors.

Native full-suite checks should use the **resolved** provisioned media root,
not its compatibility symlink: path-expectation tests compare resolved files.
`test_speech_fade_native.py` measures the actual final-render speech filter:
0.08s in, 0.15s out, continuous duration and unchanged middle samples.

Music maintenance is separately documented in MUSIC_MAINTENANCE.md.
