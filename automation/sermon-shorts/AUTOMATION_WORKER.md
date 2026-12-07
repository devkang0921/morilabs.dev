# Automatic sermon production

## Runtime

Install root-owned modules `automation_worker.py`, `automation_pipeline.py`,
`automation_rank.py`, `automation_discovery.py`, and changed `review_handoff.py` in
`/usr/local/lib/sermon-shorts-review/`. Install launchers from `deploy/`, along with
`sermon-shorts-automation.service` and `.timer`. Existing pipeline modules remain required.

Operator secrets: `/etc/sermon-shorts/automation.env`, root:root 0600, using the
keys from `deploy/automation.env.example`. Keep config disabled until dependencies
are actually connected. Never print bot tokens, OAuth tokens or credentials.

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
