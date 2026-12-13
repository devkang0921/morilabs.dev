# Automatic sermon production

## Runtime

Install root-owned modules `automation_worker.py`, `automation_pipeline.py`,
`automation_rank.py`, `automation_discovery.py`, and changed `review_handoff.py` in
`/usr/local/lib/sermon-shorts-review/`. Install launchers from `deploy/`, along with
`sermon-shorts-automation.service` and `.timer`. Existing pipeline modules remain required.

Operator secrets: `/etc/sermon-shorts/automation.env`, root:root 0600, using the
keys from `deploy/automation.env.example`. Keep config disabled until dependencies
are actually connected. Never print bot tokens, OAuth tokens or credentials.

### Telegram-only delivery (operator opt-in)

For an already provisioned installation, replace exactly `automation_worker.py`,
`automation_discovery.py`, `automation_pipeline.py`, `queue_worker.py`,
`render.py`, `review_handoff.py` together in `/usr/local/lib/sermon-shorts-review/`
(root-owned). No new dependencies or unit changes. Keep existing launchers, AI,
RapidAPI (`YOUTUBE_DOWNLOAD_PROVIDER=rapidapi`, `RAPIDAPI_KEY` in `ai.env`),
licensed music and font/background assets. Set `SERMON_AUTOMATION_DELIVERY=telegram`
in root-only `automation.env`, alongside the approved bot token/chat, fixed channel,
HTTPS review origin and existing operator enable gate `SERMON_AUTOMATION_APPROVED=1`.
Sunday production does not require approval. For weekday buttons, enable the
existing Telegram review consumer (one poller only; see TELEGRAM_REVIEW.md). Configure `daysOfWeek: [0]` (Sunday, Asia/Seoul publication),
positive music volume and `enabled: true` in the existing validated config.

With Sunday-only scheduling, eligible Monday–Saturday publications receive a
Telegram offer instead of starting production. Only an authorized click on the
original bot message creates a single-use weekday intent. The next enabled worker
tick admits it to the normal serial production path. Earlier skipped records are
not backfilled. The YouTube delivery mode does not send offers.

The first successful Telegram Atom poll baselines even on a legacy ledger. Only
newer entries may proceed. Public watch-page player JSON is bounded, never executed,
and requires verified identity, public availability, channel, duration and landscape
video. Unavailable metadata defers new work; there is no OAuth fallback. A single
exception may be requested by adding this line to the root-only `automation.env`:

```
SERMON_AUTOMATION_CATCHUP_VIDEO_ID=HifXNUm67y8
```

Operator invocation: `sudo systemctl start sermon-shorts-automation.service`.
Verify the ledger row has `catchup: true` and is admitted, remove the catch-up
line, then let the existing minute timer advance remaining stages. If the timer
won the lock, check the ledger first. No other ID is permitted. The same eligibility
and Sunday checks apply, including when absent from Atom (a timezone-qualified
public publish timestamp is then required). Never reset the ledger for retries.

The final native 1080x1920 captioned MP4 uses selected music or a licensed design
fallback, constrained bitrate and a strict <49,000,000-byte check. Delivery uses
`sendVideo` directly without callbacks, approval, or YouTube upload. Only explicit
429/retry_after responses are retried (three attempts total); lost receipts need
manual reconciliation. Confirm `state.delivery=telegram`, `readiness.ready=true`
with `oauth=false`, five progress notices, one video receipt, null YouTube fields
and authenticated local playback from history. Verify another tick does not resend.

### Legacy private-upload mode (delivery unset)

Discovery uses fixed-channel RSS, then owner-authorized YouTube Data API
`videos.list` with snippet, contentDetails, status and fileDetails. This reuses
YouTube OAuth readonly access, not yt-dlp or cookies. Real owner-only video-stream
dimensions are required; missing metadata defers processing. The first enabled
poll establishes a baseline, so existing uploads are not processed retroactively.
Publication weekdays use Asia/Seoul; defaults allow every day. New sources must
be public, non-live, landscape, longer than 180 seconds and at most four hours.
Generated outputs are excluded to prevent loops.

## Storage and safety

Root: `/home/xn--9d0b27ilqohhkr7l/shorts-automation`.
Directory root:site 01770, config.json site:site 0600, stable .lock root:site 0660.
Worker state.json/history.json root:site 0640; ledger.json/.worker.lock root:root
0600; queue/ root:root 0700. PHP only replaces config under the stable lock.
Worker history retains the latest 50 completed records; ledger retains dedup and
notification receipts. History pruning does not delete original, rendered or
YouTube files. Failures remain in state/ledger.

Reserved job IDs: `auto-<24 lowercase hex>-source|analysis`. Project IDs remain
32 hex. Shared owner is SHA256('church-shorts-shared-v1'). Automatic outputs are
excluded from manual latest-20 retention, listings and deletion; local media
access is automation-role-only. All jobs share the manual queue lock and bounded
renderer resources. Do not kill the shared renderer unit.

## Pipeline

Download -> cached captions/ASR correction -> three candidates -> AI best candidate
-> AI ending design -> configured background/music/speed -> final render -> private
resumable YouTube upload -> completion notification with local/private links.
User settings are immutable per source. Discovery sends a `start` notice, then
confirmed AI analysis sends an independent `analysis` notice. Completion and
failure notices remain unchanged. The durable `analysisCompletedAt` checkpoint
and separate receipts preserve restart/upgrade deduplication; failed analysis
cannot emit an analysis-completed notice. Ambiguous sends are not blindly repeated.

`automation_worker.manual_observers()` now runs BEFORE and independently of the
automatic production tick/config/OAuth gates. It isolates failures of opt-in review
preparation and the legacy analysis notifier under separate observer locks.
`REVIEW_PREPARATION.md` defines the fixed PHP bridge, explicit-only rollout,
paid/notification receipts, runtime files and site-UID service prerequisites.
The existing production workflow still alone performs automatic final rendering
and private upload; manual review preparation does neither.

The existing n8n new-video notification is left intact. Manual STEP02 analyses
also notify after three candidates are ready, using `analysis_notifications.py`
from the minute timer even while automated production/OAuth is disabled. Its
first scan baselines existing completions; clones/downloads/deleted jobs are
excluded. Root-owned `manual-analysis-notifications.json` holds durable receipts.
This observer never downloads, analyzes, renders or uploads anything. Upload remains private,
and completed state requires a confirmed private video ID.

## Verification

Run `python3 -m unittest test_automation_worker test_automation_pipeline -q`, full
Python discovery, church-admin PHP native and DOM tests. Mocked integration checks
are not live OAuth, video download, Telegram delivery or upload proof. Deployment
must report disabled/not-ready dependencies honestly. See church-admin
`AUTOMATION_UI.md` for the exact shared state/config contracts.

### Telegram editor metadata and offline maintenance

Install `automation_edits.py`, `automation_operator.py`, and
`deploy/automation_operator_entry.py` alongside the updated queue, automation,
source-analysis and provider modules in `/usr/local/lib/sermon-shorts-review/`.
After Telegram completion the root worker publishes only allowlisted request,
status and selection metadata (each at most 64 KiB) under
`/home/xn--9d0b27ilqohhkr7l/shorts-queue/.automation-edits/<job-id>/` by a
single directory rename. Root owns the 0750 directories and 0640 files with
the site group. No change to `shorts-automation/queue` permissions. An export
failure does not retry Telegram delivery. The manual worker checks the private
ledger and completed source independently; the export is not authorization.

Explicit root maintenance, one reserved analysis ID at a time:

```
OP=/usr/local/lib/sermon-shorts-review/automation_operator_entry.py
sudo /usr/bin/python3 -I "$OP" export "$COMPLETED_JOB_ID"
sudo /usr/bin/python3 -I "$OP" diagnose "$FAILED_JOB_ID"
```

`export` is metadata-only, idempotent for identical records, and refuses
conflicts. `diagnose` checks the failed first selection, paired ready source,
owner, receipts and cached transcript; it never submits or requeues. No result
after submission does **not** imply the provider did not bill it. Reconcile
first. Only after explicit approval for a possible second charge, with workers
idle, `resume-selection-once JOB_ID --accept-possible-second-charge` on the
same entry point authorizes the next worker to retry selection once. It keeps
both receipts, reuses source, transcript and cached corrections, and allows
normal downstream automation after successful selection. Do not delete
receipts. Explicit `OPENROUTER_SELECTION_MODEL` overrides the `openai/gpt-4.1`
default for excerpt selection and automation ranking. Design separately uses
`OPENROUTER_DESIGN_MODEL` (also `openai/gpt-4.1` by default).
