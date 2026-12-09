# Crypto Monitoring Notification Policy

Updated: 2026-12-09 Asia/Bangkok
Status: canonical notification policy for the three existing Crypto automations

Destination:
- Gmail: lxx.run688@gmail.com
- ChatGPT: no user-visible output for Crypto Daily, US Stock Daily or Airdrop/TGE, including verified actionable events, failures and completion summaries. Existing separate $300 Mission rules are unchanged.

## Global rule

Default is **silent**.

Monitoring infrastructure problems are operational noise and are logged to GitHub only. They do **not** generate Gmail or ChatGPT alerts.

Do not email or notify for:
- missing final/final-retry audit;
- scheduler/persistence/runtime failure;
- source/tool/provider failure;
- required lane unavailable;
- cache/current-pointer write failure;
- recovered_warning;
- partial_success / partial_failure caused only by monitor infrastructure;
- normal no_update;
- unchanged known news;
- ordinary price snapshots;
- unchanged WATCH state.

The user receives notifications for **substantive crypto information**, not for the monitor's internal plumbing.

## Crypto Daily

Ordinary collector at the existing 00/03/06/12/16/20:20 Bangkok slots:
- write GitHub research/audit;
- no Gmail;
- no user-visible ChatGPT reply.

08:20 prebuild; 09:20 formal daily; 10:20/11:20 original recovery only if date-correct Sent is absent:
- send the official Crypto Daily Gmail according to REPORT_SPEC / DELIVERY_RUNBOOK.
- Independently preserve the existing monthly delivery obligation.

Do not send hourly emails for repeated known stories or for monitor-health problems.

A genuinely new major market/security development discovered by Crypto Daily is stored in research and may be surfaced by the $300 Mission only when it is relevant to an active position, stored rule or actionable opportunity state.

## US Stock Daily

Original schedule: 05:40/06:40 prebuild, 07:40 formal daily, 08:40 recovery. Only the original formal daily/monthly or authorized recovery email is delivered through Gmail. Prebuild, source gaps, failures and successful delivery summaries are Git-only; no ChatGPT output.

## Airdrop / TGE

Silent:
- NO_ACTION;
- checked_no_update;
- source_unavailable / monitoring failure;
- identity_fail without a verified user action.

Notify with **Gmail only** for a new verified material ACTION that can affect the user's entitlement, eligibility, timing or ability to participate, including:
- claim opens/closes;
- KYC / registration / wallet-linking / signature/form deadline;
- snapshot / eligibility checker / allocation;
- TGE / token distribution;
- exchange listing or launch timing when materially actionable under the stored monitor scope;
- material tokenomics / eligibility change that requires review.

Do not notify merely because a source failed.

## $300 Mission

Silent:
- unchanged position state;
- ordinary volatility;
- monitoring/runtime/provider errors;
- cache/audit failures;
- optional enrichment unavailable.

Notify with **Gmail + ChatGPT** only for a new material portfolio/opportunity event already within stored rules:
- stored stop/TP/event threshold crossed;
- ETH stored setup becomes qualified;
- new/materially changed WATCH that could merit user review;
- Monster IGNITION / relevant EXHAUSTION state transition;
- material wallet balance anomaly involving real assets;
- material security/solvency/deadline event affecting an active holding or reserved participation;
- a verified launch/NFT/TGE opportunity state that materially changes participation timing;
- 19:29 Monster factual daily summary.

## Deduplication

For substantive alerts, use a stable event key:
`<task>-<project/asset>-<event-type>-<event-version/date>`

Before sending, check prior event/audit state and Gmail Sent when practical.

Do not repeatedly send the same substantive fact unless:
- the event materially changes;
- a threshold transitions to a new state;
- a new deadline/action appears.

## User-visible task response

For the three existing Crypto Daily, US Stock Daily and Airdrop/TGE tasks, final user-visible output must be empty on every outcome, including after a successful Gmail send, source gaps, QA failures and partial runs. Do not call a parent-chat notification action. The separate $300 Mission retains its own existing rules. Platform-level notification routing is independent of prompt compliance; a nonempty run result or unread chat recap is a regression, and a scheduler `completed` status does not prove business delivery.

GitHub remains the audit trail for monitoring health, failures, retries and recoveries. The three tasks' CURRENT EXECUTION CONTRACT in their existing AUTOMATION_RUNTIME.md files governs bounded work, durable checkpoints and exact Sent/archive proof. No scheduled commentary/progress or parent-chat status. Separately, platform task push/email preferences are controlled in ChatGPT Settings > Notifications; current task management interface does not expose those preferences or unread-result suppression. A null latest_result is not proof of no platform notification. Keep delivery and notification acceptance independent; never claim the user's notification preference was changed without actual evidence.


## Delivery proof

For any monitor that requires Gmail delivery, an alert/report counts as delivered only when:
- Gmail Sent contains the expected message;
- a real Gmail message id is captured;
- readback confirms recipient and subject;
- the corresponding GitHub event/report stores that message id.

Internal text such as `sent`, `already notified`, `known event`, a ChatGPT-only mention, or an attempted send is not delivery proof.

If a still-actionable event/report lacks delivery proof:
- dedupe against Gmail Sent;
- perform one recovery delivery;
- read it back;
- archive the proof;
- then return to normal silent dedupe behavior.

For a retracted prior alert with a material factual error, a correction email must also have delivery proof. Retraction in GitHub alone is insufficient when the incorrect Gmail was actually sent.


## TGE evidence/freshness hard gate — 2026-09-29

For Airdrop/TGE notifications, `airdrop-tge-monitor/ACTION_GATE.md` is mandatory.

In particular:
- media/KOL/search-result evidence alone never authorizes an ACTION;
- unchanged old official announcements are silent;
- expired actions are silent unless officially reopened/extended;
- already user-known/completed/refunded/delivered events are silent absent material delta;
- fully refunded/closed deals are excluded;
- generic financing/valuation news with no material investment-decision relevance is silent; a genuinely new first-party material investment stage may qualify under the latest Nov21 ACTION_GATE even before a claim/exit opens.

This gate overrides looser fallback wording in older monitoring documents.

## 2026-12-07 20:08 ICT — confirmed in-conversation output regression and connector discovery failure
User screenshots show TGE failure recaps at 15:02, 18:04, 20:00 and stock failure recaps at 05:44, 06:35. TGE scheduled run 2a887bf1-becc-832c-b986-58067d54b2de started 20:00:44, ended 20:00:52, completed with a nonempty unread recap stating GitHub file interface discovery returned no match. Interactive fetch_file and contents fetch worked; scheduler tool discovery remains unverified, not proof GitHub itself is unavailable. Crypto 16:20 run 3e53a624-2720-832e-9e05-c0ccf8d27d98 ended in ~19s, null result, no new final. Stock 08:40 run still lacks completed draft/automatic send. Both Dec7 manually recovered Gmail messages 1a24eb9335568858 and 1a24eb951c5c14a5 were reread tonight and match Git canonical bodies exactly. No resend. TGE current pointer remains Dec3, last verified complete Oct10; only manual Shard3 final exists today. No automatic restoration demonstrated.

All three existing tasks must use exact available connected capability names/schema for discovery, not broad natural-language searches. In Code Mode check exact mcp__GitHub__fetch_file, mcp__GitHub__fetch, mcp__GitHub__create_file, mcp__GitHub__update_file and mcp__Gmail__search_emails/read_email/send_email as applicable; query only those necessary, then invoke the actual advertised schema. If exact match unavailable, inspect available GitHub namespace for supported equivalent once; use actual authorized equivalent only. A no-match result is TOOL_DISCOVERY_GAP, not proof of API/permission failure or no market change. Record actual evidence when persistence is possible. Do not route around access controls. No user-visible progress, failure recaps, or completion summaries, including when GitHub unavailable. Do not conflate task result suppression with phone push preferences. All three tasks are existing_chat; update interface cannot alter result routing, thread mode, model, execution budget or notification preferences. Remain explicit that full silence and autonomous business delivery need independent real subsequent run evidence. Retain every original cadence, source/quality/action gate, mailbox and project scope. No new or paused tasks, no heartbeat. Do not resend existing reports or advance TGE automatic pointer from manual evidence.

## 2026-12-08 — production verification failed after Dec7 connector-discovery change
Individual task readback: Crypto 12:20 run 4261e822-35cc-8330-a556-fc8288c1c01f (~7.6s), Stock 08:40 f0d4b2a9-0ea4-8323-afca-6056a2f2ba59 (~14.5s), TGE 12:00 7fdd00df-b810-8328-9b92-05bce3578c6e (~13s); all completed/null latest_result, delivery unknown. All three original tasks remain enabled. At audit no Crypto research or final directory, no stock pending (only 06:40 partial checkpoint), and one TGE 11:00 provisional partial checkpoint with five issuer paths, two outstanding, no private-rights confirmation. TGE verified current pointer still Dec3, last complete Oct10. No evidence of an actual scheduler error code, timeout limit, or connector authorization failure for these specific runs; root execution failure remains unconfirmed. Interactive GitHub and Gmail worked. Both Dec8 missing reports manually recovered, exact Gmail Sent readback and canonical equality: Crypto 1a254344a1dfa4f7 commit 727320a373a184163298d4eca278fd0145552744; stock 1a2543468a506144 commit 557dafa747b263585497ad9db0e561b80c37cc78. PARTIAL_COVERAGE, CODE_NOT_EXECUTED, CI_NOT_PROVEN; not autonomous recovery. TGE manual continuation runs/2026-12-08/1251-manual-shard3-gap-review-final.md commit c8be8a359f802f685f3c2047259ddd1d33700452; no independently verified new ACTION, no email, no auto coverage advance.
Repeated prompt revisions have not restored execution. Preserve existing original tasks, cadence, current instructions and strict QA gates; do not add further redundant prompt text as a substitute for runtime diagnosis. Escalate the platform execution limitation rather than claim a permanent repair: support needs task ID, scheduled_for, actual duration, connector availability/result, missing artifact and in-chat recap evidence. Exact scheduler tool availability, runtime allocation and in-chat routing cannot be repaired through the exposed update fields. Keep output acceptance separate from business success. No new automation, no cadence change, no paused or deleted tasks, no duplicate mail. Continue the existing date-exact Sent deduplication and next authorized slots; no fabricated completion.

## 2026-12-09 — third consecutive failed acceptance after Dec7 repair; user reports continued chat notifications
Individual readback at 14:52 ICT: Crypto 12:20 run a7740e3c-c914-8322-846e-00c60129893f (~12.6s), stock 08:40 run 21365dce-1a9c-8329-93d8-bd83d7275311 (~15.4s), TGE 14:00 run 2ca0b2c7-65a0-8330-b7a7-4cfc60971f2b (~9.2s); each completed, latest_result null, delivery unknown. Null only applies to each latest run, not all earlier runs or app behavior. User again reports repeated TGE and other chat notifications. No current access to notification routing or complete run logs. Crypto has only 03:22 market IN_PROGRESS artifact, no publisher/pending; stock 06:40/07:40 PARTIAL checkpoints, no pending; TGE no dated automatic final and current pointer still Dec3, complete timestamp Oct10. Both daily Sent missing before manual repair. Actual manual deliveries and exact canonical readback: Crypto 1a259cf4c6fafa11 commit 609f38d6267abb8ff9237fc2ca1a211eb698fdd9; stock 1a259cf6a02e84e2 commit dbe70cb8318c4030a82fdf92e9f8f684d174af27. PARTIAL_COVERAGE / CODE_NOT_EXECUTED / CI_NOT_PROVEN. Manual Shard2 gap review runs/2026-12-09/manual-shard2-gap-review-final.md commit faaefcb15c4df6f4ce66166e6ac586594fd2940c, original issuer and mapped mailbox checks incomplete, no verified new ACTION; no TGE mail and no automatic coverage advance.
Classification: P0 persistent scheduled execution regression, platform diagnostic evidence required; not proved timeout, permission or provider fault. Chat result suppression remains unverified/failed by user report. Existing exact tool-discovery and no-chat instructions are already present; do not claim another prompt-only edit as a root-cause fix. Retain three original enabled tasks, schedules, scope and quality gates. No new task, pause, deletion, or production change. No duplicate Dec9 emails. Preserve separate delivery, coverage, and notification acceptance. No support ticket submitted in this audit.
