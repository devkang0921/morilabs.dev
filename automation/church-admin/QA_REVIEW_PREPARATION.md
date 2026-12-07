# Review-ready flow QA

## Release gate

Run native PHP/Python checks and browser review before production deployment.
Do not infer appearance, audio quality, or caption accuracy from passing unit tests
or successful decoding. Report unverified outcomes separately.

## Verified scope

- Native PHP runner: **2,277 assertions**, including context/ownership, CSRF,
  quotas, duplicate requests, and completed-preparation step navigation.
- Six Node UI suites passed (DOM/audio doubles, not listening verification).
- Provisioned-server Python suite: **734 tests, OK** with native media available.
- Browser: authenticated Telegram project deep link opens the saved project;
  two-line title and timed caption overlay display on the selected body video;
  preview plays at saved 1.2x and seeks into ending cards.
- Preview and stage navigation do not publish `selection.json` or start rendering.
- Saved ready receipt and existing Telegram sent receipt remain intact;
  QA does not make additional AI calls or send a duplicate readiness notice.

## Bug found and fixed

`shorts_project_save()` previously marked an applied preparation stale whenever
its project revision advanced, including navigation to STEP04. Native tests
reproduced this and initially failed. Completed preparations now refresh their
revision/context only when the saved preparation matches and all content except
the viewing step is unchanged. Missing/invalid context, real content edits, and
pending work retain the strict stale guards.

The misleading legacy instruction to render a body preview was also replaced
with the instruction to review the browser preview and explicitly start final
production. Web and fixed CLI-bridge project libraries were deployed together
with backups and hash checks. Analysis notification text was synchronized with
the canonical source (analysis complete is not design/review ready).

## Boundaries

Telegram currently sends an authenticated project link, not an inline final
preview video or chat approval button. Final render remains explicit in the
management page. No final production or YouTube upload was requested during QA;
OAuth readiness remains a separate prerequisite. Human listening/content review
is still required; browser playback proves neither theological accuracy nor
perfect audio synchronization.
