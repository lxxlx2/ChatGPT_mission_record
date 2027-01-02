# TGE / Airdrop Known User State

Updated: 2026-11-21 Asia/Bangkok, 28-project cross-asset lifecycle authority, user-known Galxe closure and original account stage separation.

Purpose: durable dedupe/state input for events already known, delivered, completed, refunded, explicitly closed, user-suppressed, or explicitly scheduled by the user within the existing rights monitor. This file is an input to ACTION_GATE.md.

Hard scope rule: do not create a new monitor/task/file for a user-specific future action. If the user explicitly gives a date/time for an action already within this existing rights-monitor scope, record it here as an unresolved known event so the existing monitor can act on it. No new monitoring scope may be added without explicit user authorization.

## LATEST 2026-11-21: event-driven progress + realization scope (supersedes older rights-only and token-only notes)

- user_scope: **KEEP all 28 preexisting project/issuer identities as approved**, including private investment and equity IPO/exit, crypto token TGE, investor allocations/settlement, tokenized RepublicX security payouts and relevant refunds. Distinct cash-out mechanisms need distinct original source routes, not separate autonomous monitors.
- original_automated_monitor: one existing hourly task, one rotating shard; fixed Urgent 0; four active shard counts **8/6/7/7 = 28**, current canonical project list in REGISTRY.md.
- user_01_points: 0; user_N1_points: 0. The user's **USD 1,000 original 01 Exchange investment through Echo** remains an exposure. Keep issuer identity **01 Exchange / N1**, with **Echo** merely its deal/hosting channel; do not list investment host as a separate project. Track both issuer milestone and mapped Echo investor-relevant distribution/refund/term changes, distinguishing original contract from independent points.
- equity_policy: Figure AI, Crusoe, Apptronik, Thalassa Robotics, 1X, Aalo Atomics and Republic's rTTOK are valid existing monitor entries. Their actual IPO/direct listing, M&A, major financing/valuation that affects asset realization, investor distribution, security-note liquidation or first trade may be a material NEW event. No unsupported inference that each company actually intends to IPO or that user holds identical shares.
- stage_dimensions: `issuer_stage`, `investment_type`, `tge_or_ipo_stage`, `liquidity_and_unlock`, `user_interest_source`, `eligibility`, `notice_sent`, `user_acknowledged`, `claim_attempted`, `claim_confirmed`, `investment_settled`, `excluded`, `last_verified_source_time`, `next_expected_milestone`.
- event_scope: original issuer or mapped actual investor platform, official filings/exchange notices and onchain evidence. Alert on verified investment-material progression, including firm launch/listing/IPO event, allocation/distribution, meaningful financing that alters valuation/liquidity outlook, deal cancellation/refund, new irreversible deadline, asset/security crisis or delisting, with prior-event dedupe. Generic PR, mere names or recycled old source do not qualify.
- proactive_rule: user discovering the news first is a monitoring **miss**, not a reason to start another watch. A user-provided screenshot/notification or attempted claim is `USER_AWARE_ASSUMED_HANDLED` for that event, not automatically `ONCHAIN_CLAIMED`; rectify prior missed one-time email only if it is genuinely needed and has no verified previous SENT. Do NOT add new project, urgent lane or platform-monitor scope without explicit consent.
- galxe_decision: issuer Nov9 platform closure was raised by the user Nov20 who already attempted to claim; treat user as having handled the alert. One corrected warning was previously emailed, Gmail Sent id `1a1f9a770fcb1c29`; `GALXE_USER_KNOWN / SUPPRESSED_CLOSED`. **Remove Galxe/Gravity completely from dynamic urgent, cross-shard special discovery, future notices and follow-on reward scans.** Never presume onchain payout from an attempted claim. Historical event and original Sent record remain.
- user_exclusions: Concrete, MetaMask, Claynosaurz, HEEBOO, Space (@intodotspace), StandX, Cambria, Forecast, Neutrl, Abstract, Grass, Backpack, Loopscale, humans& and completed UNICRED remain excluded per prior user direction. No dynamic reentry without explicit request.
- audit_standard: a single verified `issuer_stage` change requires dated first-party or mapped investor-host proof, comparison to last verified state, which user decision changes, and Sent+archive readback if emailed. An indexed homepage alone is `ATTEMPTED/SOURCE_GAP`, not `checked_no_update`; if no verified stage change then silent. Avoid false 0/28 completion claims.
- source_checkpoint_2026-11-21: OpenSea official FAQ confirms SEA postponed, not cancelled (https://support.opensea.io/en/articles/14324219-optional-fee-refund-faq); CoinList Reya sale terms TGE 50% / remaining 6 months but listing TBA (https://coinlist.co/reya); Crusoe Series F Sept17 valuation reported by issuer (https://www.crusoe.ai/resources/newsroom/crusoe-announces-series-f-funding); RepublicX rTTOK is contingent note tied to ByteDance qualifying liquidity event, no unconditional principal return (https://republic.com/rttok); Apptronik Nov17 GXO partnership issuer source https://apptronik.com/company/press-releases (general PR not independently an investor action); Base exploration remains noncommittal (https://www.base.org/blog/the-state-of-base-at-basecamp-2025); Polymarket Jun24 FAQ still says no token announced (https://help.polymarket.com/en/articles/13364250-does-polymarket-have-a-token). Remaining project original stage verification is PARTIAL/SOURCE_GAP until separately inspected; no new Gmail triggered by this reconciliation alone.
- authority: this top section and latest REGISTRY project lists supersede older paragraphs below that say `TGE_ONLY`, `Echo deal-rights only`, fixed urgent5 or Galxe dynamic urgent. Historical old notes remain archival evidence, not a current list.

## 2026-11-21 readback from original investment-platform emails (do not re-alert old correspondence)

### 01 Exchange / N1 investor equity and warrant
- last_direct_echo_support: 2026-10-29 UTC, original connected work Gmail message `1a18a194d58ed2fa`
- status: `INVESTMENT_OPEN_DOCUMENTATION_UNRESOLVED` according to last support reply, which merely promised to consult another team member
- original_issuer: `01XYZ CC Ltd` (legacy 01 Exchange; acquisition by N1 documented separately)
- user_original_subscription_amount: USD 1,000 (USER_CONFIRMED)
- initial_instruments: SAFE plus Token Warrant, user provided original terms in July correspondence; definitive issuer-conversion docs and liquidity not evidenced as completed
- user_01_points: 0; user_N1_points: 0
- old_support_on_2026-07-14: draft SAFE-holder documents not yet sent; transaction subject to final legal documentation at that date
- triggered_new_mail: NO; correspondence user already knows, no newer confirmed distribution, conversion, refund or listing
- next_delta: first official definitive SAFE/warrant conversion terms, verified equity/token deliverables, investor consent required, firm unlock/IPO/distribution, refund or liquidity

### Reya CoinList investor allocation
- verified_original_platform_reply: CoinList, 2026-11-06 UTC, connected life Gmail message `1a1b328b4a25111a`
- reported_successful_commitment: **5000 USDC**, successful participation and allocation preserved, per CoinList team
- reported_platform_migration: historical sale order/allocation not yet migrated into new self-service UI, so blank UI does not prove user allocation gone
- TGE_at_reply: NOT_OCCURRED
- distribution_date_at_reply: UNKNOWN; issuer confirmation still awaited
- original_sale_terms: https://coinlist.co/reya; price 0.01875 USDC/REYA, 50% released at TGE and 50% linear 6 months post TGE; reported user's EXACT unit amount NOT provided in support reply
- refund_if_never_delivered: UNCONFIRMED; platform support did not answer contractual remedies in the specific reply
- triggered_new_mail: NO; user previously received the original response and already discussed it, not a newly discovered event
- next_delta: issuer's definitive TGE date, first actual distribution, custody/wallet routing, complete contract terms, cancellation or legal recovery notice

### Pond reward-points legal qualification
- verified_issuer_terms: https://docs.joinpond.ai/docs/terms-of-use, effective 2026-08-27
- issuer_claim: bounty/task points are symbolic, have no monetary value, are nontransferable and do not confer future claim/redemption rights **unless issuer expressly declares otherwise in writing**
- monitored_status: existing Pond project remains in original 28 per user scope; points value or TGE entitlement NOT GUARANTEED
- next_delta: first dated issuer written token/value conversion terms or actual capital/exit milestone
- action: background legal qualification, not a fresh user-rights notice

## Latest user-directed exclusion: Neutrl (2026-11-21)

- project_id: neutrl
- canonical_official_handle: @neutrl_labs / @Neutrl; canonical current domain neutrl.finance (historical neutrl.fi was sunset after DNS incident)
- user_scope: **USER_SUPPRESSED_NO_TGE_ACTION / REMOVE_FROM_SHARD_1_AND_URGENT**
- issuer_fact: 2026-08-13 project paused minting and redemption due to reserve issues; 2026-08-28 explicitly said **not a contract exploit/hack/code vulnerability**, reported approximately USD 27M liquid reserves with additional illiquid positions, outcome unknown. Original issuer source https://x.com/Neutrl/status/2093390526582010348 ; official https://t.me/s/NeutrlOfficial
- issuer_fact: 2026-09-17 NUSD/sNUSD orderly redemptions opened at a **fixed reserve-dependent rate**, not full USD par; source https://x.com/Neutrl/status/2100614848241414280 , https://redeem.neutrl.finance
- loss_corrob: Nexus Mutual first-party insurance claim history https://docs.nexusmutual.io/overview/claims-history/neutrl-2026/ says redemption at roughly **51% of reference value, 49% shortfall**. No proof all holders were fully paid.
- current_claim_deadline: official account message dated 2026-11-16 extends redemption submission to **2026-12-13 23:59 UTC**; original X post exact status link UNVERIFIED in this pass, original-account text accessible through https://teapaw.org/Neutrl and cited public account reposts. Does NOT warrant notification to this user after explicit suppression.
- user_personal_NUSD_or_sNUSD_holdings: UNKNOWN; the user specifically asked to REMOVE this project from their TGE monitor. Do not invent a claimed refund or infer token allocations.
- status: **USER_DECISION_NO_TGE / PROJECT_COLLAPSED / TGE_CLOSED / NO_LAUNCH_WATCH / USER_SUPPRESSED**; issuer-level historical status remains RESERVE_IMPAIRMENT / CORE_OPERATIONS_PAUSED / PARTIAL_RECOVERY_REDEMPTION
- user_prior_decision: Already in Aug 2026, user explicitly judged Neutrl's reserve shortfall, aborted redemption, suspected liquidity withdrawal and impaired operational/funding capacity as effectively fatal to any credible TGE. This decision is final for TGE watch and supersedes assistant's previous 'unknown TGE' status.
- tge_monitor_disposition: **NO TGE; CLOSED FOR INVESTMENT MONITORING; DO NOT PUT BACK IN PENDING/UNKNOWN TGE.** This is USER-CONFIRMED ANALYTICAL CLASSIFICATION, separate from a formal first-party token cancellation statement, which was not independently evidenced.
- forensic_evidence_guard: Official issuer denied code/contract hack; user raised earlier liquidity-withdrawal / potential soft-rug concerns. Keep these as evidence/assessment with attribution, without certifying a proven onchain hack, legal wrongdoing or full investor reimbursement.
- monitor_action: **NO_PROJECT_SCAN / NO_DYNAMIC_URGENT / NO_EMAIL**; exclude before source-discovery and from project count. Other investors' redemption options are historical/research context only unless user explicitly reactivates
- configuration: former 8/7/7/7 active shard counts become **8/6/7/7 = 28 active entries**, permanent urgent zero
- provenance: user direction + independent issuer/social originals and Nexus Mutual claim evidence; existing historical notices remain immutable

## LATEST CANONICAL USER RIGHTS OVERRIDE, 2026-11-21 (takes precedence over all older entries below)

**User supplied the following personal entitlement facts directly.** These are `USER_CONFIRMED`, not independently proven by chain signatures. Legacy issuer TGE/claim announcements, old emails and older `SOURCE_GAP` investigations are archived history, and do NOT re-enable scanning of these projects.

### 01 / N1 points false-positive corrected; separate Echo investment OPEN
- entity: 01 Exchange / N1 acquisition; historical official issuer source https://www.nullstudios.com/blog/n1-01
- user_01_points: **0, USER_CONFIRMED**
- user_N1_points: **0, USER_CONFIRMED**
- points_monitoring: **SUPPRESSED**, no user eligibility/points balance, N1 token claim or points-to-token conversion may be inferred
- user_actual_investment_channel: **Echo**
- user_original_deal: **USD 1,000 invested in the original 01 Exchange deal, USER_CONFIRMED**
- paid_back_or_settlement_status: **UNKNOWN / NOT VERIFIED IN THIS TURN**; do not mark returned, distributed, converted into N1 or fulfilled without original deal evidence
- monitor_scope: `ECHO_01_DEAL_INVESTMENT_RIGHTS_ONLY`, single Shard-2 entry with Echo user-facing terms and issuer updates where directly connected to the user's deal
- material_events: Echo contract/issuer substitution, actual refund/partial refund, cancellation, redemption, token/warrant/equity deliverable, distribution deadline, investor action, allocation or fee change
- status: `OPEN_OUTCOME_UNVERIFIED`, not auto-urgent in absence of verified immediate deadline
- identity_guard: the N1 2026-07-08 app acquisition recognizes points for other legacy users; user has **none**. USD 1,000 Echo deal is independent unless contractual evidence proves otherwise.

### Explicit exclusion of all five former fixed Urgent projects
- project_ids: `concrete`, `metamask`, `claynosaurz` (including Clay Shares), `heeboo`, `space` (issuer @intodotspace, not Spacecoin)
- status_each: `USER_SUPPRESSED_NO_REMAINING_ACTION`
- confirmed_by: USER explicitly says **all five have no utility and must be removed**; prior user rights already handled or not eligible
- individual_claim_vs_ineligible_breakdown: UNKNOWN; do not assert each was claimed or paid onchain
- monitor_action: **REMOVE_FROM_FIXED_URGENT / REMOVE_FROM_ACTIVE_SHARDS / NO_DYNAMIC_REENTRY / NO_GMAIL** until user explicitly requests new monitoring
- note: past claims, rewards, send receipts and project history remain archived and cannot be treated as present unclaimed rights

### Additional old project rights closed by user
- project_ids: `standx`, `cambria`
- status_each: `USER_SUPPRESSED_NO_REMAINING_ACTION`
- original_project_lifecycle: StandX platform token TGE cancelled; Cambria RSGP TGE completed. Previous DUSD, RSGP, NeoSoul and old stake claim announcements are historical only, not user-owned unresolved claims.
- monitor_action: REMOVE_FROM_ACTIVE_SHARDS / REMOVE_FROM_DYNAMIC_URGENT / NO_GMAIL; preserve existing old alerts for audit
- claim_or_ineligibility_breakdown: UNKNOWN, only user's no-current-action assertion is confirmed

### Dynamic urgent eligibility rule after cleanup
- permanent_urgent_count: **0**
- active_shards: Shard0=8, Shard1=6 (Neutrl user-excluded), Shard2=7 (includes Echo 01 investment, excludes N1/01 points), Shard3=7; total=28
- dynamic_urgent: may be **0**; promote only a real existing eligible user right, confirmed current action and material urgency; never auto-reactivate suppressed/closed items because of project-wide news
- close_transition: notify only on genuinely NEW material actions; after user says CLAIMED / NO_ALLOCATION / INELIGIBLE / REFUNDED / CLOSED, reconcile the registry entry and known-events in the same authorized work turn, and suppress future checks. A SENT email is just `NOTIFIED`, **not** `CLAIMED`.
- evidence_protection: never rewrite historic mailed content, never call a user statement a chain receipt, never fabricate refund or closed balance proof

## 2026-11-21 historical issuer lifecycle reconciliation (superseded for above user rights) (canonical for future monitor runs)

**This section supersedes historical old-stage descriptions below where states conflict. Historical email IDs and earlier observations remain true for their original dates.** No email is authorized simply because this classification was repaired.

### N1 acquisition of 01 Exchange (independent 01 TGE monitoring closed)
- event_key: n1:acquisition_01_exchange:2026-07-08
- issuer_first_party: https://www.nullstudios.com/blog/n1-01 (published 2026-07-08; checked 2026-11-21)
- status: ACQUIRED_01 / LEGACY_APP_SUNSET / HISTORICAL_POINTS_RECOGNIZED_BY_N1
- previous_01_account: app.01.xyz retired as independent destination; official destination https://app.n1.xyz
- historical_01_points: N1 issuer explicitly says all previously earned 01 points recognized under N1; this is NOT a verified N1 token allocation, claim date or amount
- user_specific_points_balance_or_token_rights: UNKNOWN
- treatment: independent 01 Exchange entry removed from Shard 2; continue under existing N1 Shard-2 project identity, preserving separate Echo/SPV rights if present and separately evidenced
- notification: SUPPRESS acquisition as stale July news; send only new original rights/claim/compensation event passing source and dedupe gates

### Concrete CT token launched; original TGE is finished
- event_key: concrete:ct_tge_completed:2026-09-30
- official_exchange_listing: https://blog.kraken.com/product/asset-listings/ct-is-available-for-trading (dated 2026-10-02, states trading since 2026-09-30)
- status: TGE_COMPLETED / RIGHTS_CLAIM_ONLY
- tge_time: 2026-09-30 (calendar date confirmed)
- original_claim_open: already DELIVERED via event `concrete:ct_claim_open:2026-09-30`, Gmail `1a0fb623103c8948`; do not send duplicates
- individual_CT_claim_eligibility_or_balance: UNKNOWN
- claim_end_time: NOT_VERIFIED; must consult authentic issuer interface / first-party source; impersonating foundation domains exist and should not be linked without issuer verification
- unrelated_extra_USDC_claim: remains SOURCE_GAP, not silently dropped, verify separately
- treatment: Concrete remains fixed urgent-five and Shard-1 only for bounded unresolved CT/right claims or changed deadline, no another first TGE alert

### StandX platform token cancelled; wind-down DUSD/withdrawal rights remain
- event_key: standx:platform_tge_cancelled:2026-10-15
- official_issuer: https://x.com/StandX_Official/status/2110613283967230232 ; https://standx.com/
- status: PLATFORM_TGE_CANCELLED / WIND_DOWN / RIGHTS_ONLY
- issuer_milestones: DUSD claim window stated Nov2 UTC through 2026-12-31 08:00 UTC in official account posts reflected publicly; issuer's live claim UI and user eligibility remain to be separately verified before any personal action
- withdrawal_cutoff: 2027-01-31 (issuer announced; exact time not independently confirmed)
- final_positions_cutoff: 2027-01-15 (issuer announced)
- old_warning: standx:winddown_dusd_airdrop:2026-10-15 already emailed, Gmail `1a13e6930e07d0ae`
- personal_DUSD_allocation, remaining_positions, refund_amount: UNKNOWN
- treatment: retain existing Shard-0 as RIGHTS_ONLY and dynamic urgent if current user-entitlement deadline warrants; stop discovery of native StandX TGE; no repeat old warnings; distinct verified partner benefit and material claim delta may notify

### Cambria RSGP TGE complete; independent cross-chain rights remain
- event_key: cambria:rsgp_tge_completed:2026-10-29
- official_game_token: https://lobby.cambria.gg/genesis/ , Base RSGP contract `0x44B63aF715D5ef02CC3646a6CE96875e11d69E85`
- independent_first_party_listing: https://www.mexc.com/announcements/article/first-in-market-17827791539281 (trading 2026-10-29 15:00 UTC)
- status: RSGP_TGE_COMPLETED / RIGHTS_CLAIM_ONLY
- prior_notice: RSGP first launch Oct28 already emailed Gmail `1a1812a1f6802ecb`; never repeat unchanged TGE
- personal_RSGP_claim_wallet_eligibility_and_amount: UNKNOWN
- distinct_legacy_right: Blast/Abstract historical Duel Arena stake reclaim may still require issuer ticket; maintain separate existing event and no duplicates
- treatment: retain original Shard-3 only for issuer-verified new claim, allocation, claim deadline, escrow repayment or wallet migration change

### OnRe and Reflect are distinct; neither merger nor extra governance TGE proven
- event_key: onre_reflect:identity_separation:2026-11-21
- first_party_onre: https://www.onre.finance/resources/announcements , ONyc independently circulating and active
- first_party_reflect: https://reflect.money/insights , https://claims.reflect.money/ ; Reflect is independently operated and its USDC+ recovery portal is a separate rights family after Drift April 2026 exploit
- alleged_merger: **NOT_CONFIRMED**; Reflect's 'reUSD' Re Protocol underlying must not be mislabeled as OnRe reinsurance
- onre_new_governance_tge: NOT_CONFIRMED; existing ONyc is a yield-bearing product token, not proof of prospective governance TGE
- reflect_new_governance_tge: NOT_CONFIRMED
- previously_delivered_reflect_recovery: `reflect:recovery_claim_open:2026-09-12`, Gmail `1a09250f1088fcc6`; suppress unchanged claim notices
- user_USDC_plus_or_recovery_eligibility: UNKNOWN
- treatment: keep separate existing Shard-1 entries, rights-discovery only where verified and material, no manufactured merger or generic TGE claim

## Merger-resolved TGE scope — historical / no active independent TGE

### Loopscale / Orca / Formation
- event_key: formation:orca_loopscale_merger:2026-10-08
- project_ids: loopscale, orca, formation
- evidence: issuer-level merger announcement; combined entity is Formation; ORCA/xORCA remain the stated token network
- confirmed_first_party: https://www.prnewswire.com/news-releases/orca-and-loopscale-merge-to-build-capital-markets-for-ai-and-the-frontier-economy-302901726.html
- independent_loopscale_tge: NOT_CONFIRMED
- new_formation_token: NOT_ANNOUNCED
- orca_or_xorca_tge: ALREADY_EXISTING_TOKEN; NOT_NEW_TGE
- delivery_status: NO_TGE_ACTION; NO_GMAIL
- user_rights: no verified new entitlement/claim/airdrop from this merger; personal holdings/entitlements not established
- monitor_action: SUPPRESS_INDEPENDENT_TGE_DISCOVERY; remove Loopscale from Shard 1, do not add Orca or Formation. Maintain history for audit; do not create new automation. A separately proven new user right or fresh token launch requires new first-party evidence and explicit user direction.
- daily_lane: Crypto Daily Section 6 (merger + ORCA tokenholder governance), not TGE Section 7
- current_governance: proposal not proven passed; vote ends 2026-10-10 19:42 UTC, cooldown ends 2026-10-12 19:42 UTC; do not assert enactment

## Closed TGE scope after full principal refund (2026-11-21)

### Forecast / ForecastFDN
- project_id: forecast / forecastfdn
- event_key: forecast:founding_principal_full_refund:2026-11-21
- state: CLOSED_PRINCIPAL_REFUNDED / USER_SUPPRESSED_TGE
- original_deposit: 100.000000 USDC, Base, 2026-05-29 10:18:17 UTC
- actual_refund: 100.000000 USDC, Base, 2026-11-20 22:51:59 UTC (2026-11-21 05:51:59 Asia/Bangkok)
- payer: original Forecast Founding Safe (4-of-5), 0xf605…2378
- recipient: original depositor, masked 0x3df4…ea7c
- confirmed_tx: 0xff0dee7e…0ad6a (Base, native USDC, 100 USDC, success)
- source_type: user_report_confirmed + Alchemy Base RPC transfers and transaction receipt
- principal_unpaid: 0 USDC
- other_claim_or_reward_entitlement: NOT_EVALUATED; suppression is by user request, not a claim there can never be a token
- monitor_action: REMOVED_FROM_SHARD_1 / SUPPRESS_FORECAST_TGE_AIRDROP_REFUND_DISCOVERY / NO_DYNAMIC_URGENT / NO_FUTURE_ACTION until the user explicitly reactivates Forecast
- audit_evidence: research/projects/forecast/founding-deposit-custody-20261121.md (separate research branch, commit fac596425a55f11d3aba604624afa2460c128951)
- delivery_status: NO_GMAIL; no new task or change to schedule, fixed urgent5 or other projects. Retain all historical reports.

## CLOSED / no remaining rights

### humans&
- project_id: humansand
- state: CLOSED_FULLY_REFUNDED
- effective_date: 2026-09-24
- source_type: user_confirmed + stored deal history
- remaining_entitlement: none known
- monitor_action: suppress unless user explicitly re-enters a new exposure

## User-suppressed / excluded from active monitoring

### Abstract / ABS
- project_id: abstract
- state: USER_SUPPRESSED
- effective_date: 2026-10-07
- source_type: user_confirmed
- remaining_entitlement: not evaluated; user explicitly requested removal from TGE monitoring
- monitor_action: suppress Abstract / @AbstractChain / ABS from active discovery and notifications; reactivate only on explicit user request

## Completed / suppress

### UNICRED #230 unstake/unlock
- event_key: unicred:unstake_unlock:230:2026-10-01
- state: COMPLETED_NO_REMAINING_ACTION
- effective_date: 2026-10-01
- source_type: user_confirmed
- remaining_entitlement: no unresolved unstake/unlock action known
- monitor_action: suppress; do not send T-24h/T-2h/overdue or backfill reminders

## Delivered / known event keys

### Concrete CT claim-open
- event_key: concrete:ct_claim_open:2026-09-30
- delivery_status: delivered_once_late_discovery
- gmail_message_id: 1a0fb623103c8948
- user_policy: one notification is acceptable even if first discovery is late, provided Tier A/B confirms the action is still current/open and plausibly relevant
- repeat_policy: suppress unchanged CT claim-open reminders after this delivery; only a genuinely new Tier A/B material delta may re-alert

### HEEBOO claim open
- event_key: heeboo:claim_open:2026-09-10
- delivery_status: delivered
- gmail_message_id: 1a087e5f1a908034
- repeat_policy: suppress unchanged claim-open reminders

### Reflect USDC+ recovery claim
- event_key: reflect:recovery_claim_open:2026-09-12
- delivery_status: delivered
- gmail_message_id: 1a09250f1088fcc6
- repeat_policy: suppress unchanged recovery-portal reminders

### Surf Season 1 referral rewards claim
- event_key: surf:season1_referral_claim_open:2026-09-12
- delivery_status: delivered
- gmail_message_id: 1a09260ad0c0ca4
- repeat_policy: suppress unchanged claim reminders

### MetaMask Money Sweepstakes registration
- event_key: metamask:money_sweepstakes_registration:2026-09-17
- delivery_status: delivered
- gmail_message_id: 1a0b836c33c1039f
- note: two GitHub archives exist for the same Gmail message; this is one logical delivered event
- repeat_policy: suppress unchanged reminders; only deadline/eligibility/rules material delta may re-alert

### Cambria RSGP Genesis opt-in
- event_key: cambria:rsgp_genesis_opt_in:2026-09-30
- delivery_status: delivered_recovery
- gmail_message_id: 1a0e149fa6d9718a
- repeat_policy: suppress unchanged reminder; new official extension/reopen may alert once

### Space SPC public-sale claim dApp sunset — October 15
- event_key: space:spc_public_claim_dapp_sunset:2026-10-15
- project: Space @intodotspace, NOT Spacecoin @spacecoin
- source: https://t.me/intodotspace/919 (official channel, direct original checked in existing 2026-10-11 13:00 run)
- evidence_tier: A for public-sale claim dApp deadline; personal eligibility and precise closing hour unverified
- delivery_status: delivered_2026-10-11_manual_recovery
- gmail_message_id: 1a129b8b2ddd1607
- event_archive: airdrop-tge-monitor/reports/events/2026/2026-10/2026-10-11/040407-space-spc-claim-dapp-sunset.md
- repeat_policy: permanently suppress this unchanged Oct 15 reminder; only new first-party deadline extension, eligibility/action/rights change may justify a fresh event

## Historical-only / no current ACTION baseline

### Crusoe Series F valuation
- event_key: crusoe:series_f_valuation:2026-09-17
- delivery_status: delivered_historical
- rights_effect_confirmed: false
- current_policy_reclassification: background_only_unless_mapped_spv_terms_change
- repeat_policy: suppress generic valuation/funding repeats

## 2026-10-15 late-discovery repairs: Surf and StandX

### SurfBoard member NFT claim opened (separate from prior referral Season 1)
- event_key: surf:surfboard_member_claim_open:2026-10-15
- project_id: surf
- verified_official_source: https://asksurf.ai/blog/en/surfboard-nft-launch
- official_open: 2026-10-15 03:00 UTC / 10:00 Asia/Bangkok
- official_claim_deadline: 2026-11-13, precise hour recheck issuer
- eligibility: annual Surf Pro/Max purchased before 2026-09-16, including lapsed; individual Surf subscription NFT number and claim status NOT independently confirmed
- delivery_status: DELIVERED_MANUAL_LATE_2026-10-15
- gmail_message_id: 1a13e676f3e4e04d
- event_archive: airdrop-tge-monitor/reports/events/2026/2026-10/2026-10-15/1409-surf-surfboard-member-claim.md
- repeat_policy: suppress unchanged claim-open; only official reopened/deadline/eligibility change is fresh ACTION. Never conflate with previously delivered surf:season1_referral_claim_open:2026-09-12.

### StandX staged shutdown / one-time DUSD airdrop / user redemption
- event_key: standx:winddown_dusd_airdrop:2026-10-15
- project_id: standx (existing Registry Shard 0)
- official_account_posts: https://x.com/StandX_Official/status/2110613283967230232 ; https://x.com/StandX_Official/status/2110613379270185114
- official_full_text_direct_readback: SOURCE_GAP; third-party English translation exists, milestone times are PENDING_DIRECT_FIRST_PARTY_TEXT_VERIFY
- candidate_milestones_utc: 2026-10-15 new yield/deposits closure; 2026-10-20 perps reduce-only; 2026-10-26 00:00 eligibility check; 2026-11-01 00:00 through 2026-12-31 08:00 DUSD claim; 2027-01-15 position/vault settlement; 2027-01-31 redemption/withdrawal cutoff; recheck primary official announcements for exact timezone and content
- user_personal_rights: holdings/points/claimable DUSD, allocations and open positions NOT CONFIRMED
- delivery_status: DELIVERED_URGENT_RISK_2026-10-15
- gmail_message_id: 1a13e6930e07d0ae
- event_archive: airdrop-tge-monitor/reports/events/2026/2026-10/2026-10-15/1410-standx-winddown-dusd-airdrop.md
- handling: keep StandX eligible for CURRENT existing dynamic urgent deadline/redemption checks until materially resolved, not as an additional project/watch task; suppress unchanged event recap emails; allow new verified material official deadline, open eligibility checker or claim window transition under a NEW stable material-delta event key only. Never suggest depositing to farm points.

## 2026-10-16 newly discovered missed cross-project StandX community benefit

### NeoSoul DNA proposed StandX contributor allocation
- event_key: neosoul:dna_standx_community_allocation:2026-10-15
- beneficiary_registry_project: standx / @StandX_Official (existing Shard 0)
- external_issuer: NeoSoul / DNA, not legacy NEO blockchain
- first_reported_at: 2026-10-15 (Binance News)
- secondary_attributed_source: https://www.binance.com/en/square/post/10-15-2026-neosoul-plans-dedicated-dna-airdrop-for-standx-community-377570746498100
- issuer_original_post_link: https://x.com/NeoSoulAI/status/2110722973703512113 (original handle/status ID discovered via cited independent source; direct X returned HTTP 403, content NOT independently readable)
- issuer_original_social_text_readback: SOURCE_GAP; cannot upgrade secondary quoted text to Tier A without direct original or equivalent canonical first-party readback
- reported_issuer_statement: NeoSoul / NS3.AI proposes dedicated DNA for long-term StandX contributors and eligibility/claim details after TGE.
- personal_snapshot_eligibility_allocation_claim: UNVERIFIED
- source_tier_for_STANDX_rights_ACTION: NOT_YET_A_OR_MAPPED_B
- state: HIGH_MATERIALITY_VERIFYING_PARTNER_RIGHTS, NO_GMAIL_PENDING_AUTHORITATIVE_RIGHTS_PROOF
- relationship_scope: existing StandX beneficiary check, no new independently monitored NeoSoul project
- prior_delivery_dedupe: distinct from standx:winddown_dusd_airdrop:2026-10-15; the original StandX shutdown alert cannot suppress this new potential rights event
- next_check: issuer first-party announcement/claim eligibility release after actual DNA TGE, with canonical account and exact evidence timestamp.

### NeoSoul DNA Binance Wallet Alpha release (separate event)
- event_key: neosoul:dna_binance_alpha_release:2026-10-16
- verified_platform_source: https://www.binance.com/en-IA/square/profile/binancewallet
- reported_platform_announcement: Binance Wallet official 2026-10-16 08:00 UTC DNA Alpha; initial threshold >=245 Alpha Points, first-come 400 DNA, cost 15 Alpha Points; threshold drops 5 points every five minutes IF rewards remain; users must confirm within 24 hours in Alpha Events (check actual user campaign countdown and pool).
- platform_official_detailed_source: https://www.binance.com/en/square/post/377812880382013
- first_party_checkpoint: 2026-10-17 ~08:00 UTC / 15:00 Asia/Bangkok is 24h from launch, not a guarantee of open stock at that time
- user_notification_accounting: DNA Alpha campaign described once in 2026-10-17 full Crypto Daily Gmail 1a14886106251842; no standalone NeoSoul project added to TGE Registry
- StandX_user_compensation_is_identical: FALSE, no relationship inferred between account Alpha Points and StandX-specific allocation
- user_eligibility/actual_Alpha_points: UNVERIFIED
- action_decision: do not deliver StandX-specific entitlement notice on generic Alpha announcement alone; retain a new material Crypto Daily news candidate and verify Alpha activity details before any action.

## 2026-10-18 targeted pending existing-scope rights verification (not delivered)

### Cambria Blast/Abstract gameplay transition (HIGH source-verification priority)
- event_key: cambria:blast_abstract_gameplay_migration:2026-10-19
- project_id: cambria (EXISTING Registry Shard 3; existing Genesis opt-in alert delivered Oct15; no new project/automation)
- multiple_english_secondary_sources: https://airdrops.io/cambria/ (updated Oct17 2026); https://blockchaingames.fun/latest-news/ (Oct16 announcement brief); https://t.me/s/airdrops_io?before=7954 (repeat of same secondary ecosystem)
- alleged_effective_at: 2026-10-19 11:00 US Eastern / 15:00 UTC / 22:00 Asia/Bangkok (October EDT), REQUIRES FIRST-PARTY CONFIRMATION
- reported_consequence: Cambria game disables Blast/Abstract support, game treasury/unclaimed Duel Arena stakes may move to Base/Ethereum; secondary guide says manual withdrawals before transition and Discord ticket route afterward, NOT authoritative advice for user action.
- issuer_original_source_text: SOURCE_GAP; no matching canonical Cambria official blog/docs/X announcement independently read at 2026-10-18 08:10 BKK
- personal_exposure: UNKNOWN; no evidence user's Cambria Duel Arena stakes on Blast/Abstract
- status: HIGH_MATERIALITY_VERIFYING_FIRST_PARTY; DO NOT SEND ACTION GMAIL until original issuer or mapped user-rights Tier A/B independently verifies actual current actionable user rights, appropriate route and deadline
- next_check: bounded time-sensitive official Cambria X/docs/blog and account-firstparty announcements before alleged 2026-10-19 22:00 BKK deadline, prioritizing this EXISTING shard event even when shard 3 is not scheduled; not a second full deep shard
- dedupe: NOT the same event as previously delivered Cambria Genesis Opt-in; a later independent material verified transition may have a new email exactly once.

### NeoSoul DNA generic issuer eligibility checker (separate from StandX-specific promise)
- generic_checker_official: https://airdrop.neosoul.ai/ (first-party issuer domain, checked Oct18)
- generic_checker_displayed_window: 2026-10-15 00:00 to 2026-10-23 00:00 UTC+8 (deadline 2026-10-22 16:00 UTC / 23:00 Asia/Bangkok)
- official_visible_action: wallet eligibility check and confirmation for Sybil-screened wallets; user's wallet inclusion NOT VERIFIED
- standx_contributor_specific_entitlement: UNVERIFIED; generic checker does not explicitly confirm a StandX beneficiary set. Cannot promote existing \`neosoul:dna_standx_community_allocation:2026-10-15\` into Tier A user-rights action based on this alone.
- relationship_scope: informational evidence for already-monitored StandX beneficiary check, not new full-watch NeoSoul project or independent urgent notification.

## 2026-10-23 verified StandX beneficiary action, delivered

### NeoSoul DNA Batch 1 StandX BNB wallet registration
- event_key: neosoul:dna_standx_batch1_wallet_registration:2026-10-20
- beneficiary_registry_project: standx / @StandX_Official (existing Shard 0 and dynamic urgent)
- external_issuer: NeoSoul / DNA / @NeoSoulAI (Gate 1B external issuer only; NOT new independent Registry member)
- issuer_first_party_rules: https://medium.com/@NeoSoul_AI/standx-community-dna-airdrop-batch-1-rules-and-how-to-register-2bc691665575 (issuer-authored Medium post, retrieved 2026-10-23)
- issuer_original_x: https://x.com/NeoSoulAI/status/2112503827702366328 (X direct 403; source URL and account match English mirrored post)
- identity_crosscheck: official @NeoSoulAI public X text links to the same @NeoSoul_AI Medium author profile; NeoSoul-curated Galxe credential https://app.galxe.com/quest/credential/668693055632572416 links to same Discord invite as issuer Medium article
- discord_link_from_issuer: https://discord.gg/neosoul (verified redirects to https://discord.com/invite/neosoul; actual private announcement/form JS-only)
- evidence_tier: A_ISSUER_MEDIUM_WITH_CANONICAL_IDENTITY_CROSSCHECK; external-issuer beneficiary rule ACTION_GATE Gate1B
- issuer_claim: registration OPEN for StandX community BNB Chain wallets, Oct14 23:59 UTC snapshot, closes 2026-11-03 15:59 UTC / 2026-11-03 22:59 Asia/Bangkok; unified distribution afterward
- user_eligibility: UNKNOWN; individual allocation, wallet inclusion and Discord form submission NOT VERIFIED
- rights_relevance: eligible existing StandX community users need to submit prior BNB Chain wallet; no key, seed or signature requested by issuer article
- prior_dedupe: prior StandX winddown and generic NeoSoul checker are distinct; Gmail Sent searched for NeoSoul StandX formal alert on 2026-10-23 and found NONE
- delivery_status: DELIVERED_2026-10-23_GMAIL_SENT_READBACK_ARCHIVED
- gmail_attempted: true (initial attempt FORBIDDEN; subsequent 20:04 BKK attempt SENT)
- initial_gmail_error: FORBIDDEN GmailApiError Failed to send email (historical first attempt only)
- gmail_sent_readback: VERIFIED; Gmail id 1a168dd4a732eab4, SENT label, recipient and complete body readback at 2026-10-23 20:04 BKK
- event_archive: airdrop-tge-monitor/reports/events/2026/2026-10/2026-10-23/200501-standx-neosoul-dna-batch1-wallet-registration.md
- next_action: SUPPRESS_UNCHANGED_EVENT_PERMANENTLY; re-alert only on new material first-party change. Personal eligibility remains UNKNOWN; do not send repeated registration reminders.
- last_checked_at: 2026-10-23 18:58 Asia/Bangkok
- delivery_verified_at: 2026-10-23T20:04:00+07:00


## 2026-10-24 verified Cambria post-migration Duel Arena reclaim and login access

### Cambria Blast/Abstract Duel Arena old-stake claim and AGW login protection
- event_key: cambria:duel_arena_blast_abstract_post_sweep_claim_and_login:2026-10-19
- project_id: cambria (existing Registry Shard 3; bounded cross-shard material rights discovery)
- issuer_first_party_claim: https://docs.cambria.gg/archive/duel-arena/duel-arena-blast-and-abstract-wind-down
- issuer_first_party_login: https://docs.cambria.gg/dungeons/patch-notes/patch-v0.6.4
- verified_issuer_claim: on 2026-10-19 Cambria withdrew remaining unclaimed Blast/Abstract Duel Arena escrow stakes, recorded a wallet snapshot; affected users may still submit a Discord ticket, verify by original wallet message signature, and request ETH payout on Ethereum mainnet (issuer says within 30 business days after verification).
- related_login_access: issuer advises accounts relying only on Abstract Global Wallet + Privy to add an alternate wallet/social login before Abstract 2026-12-15 shutdown risk.
- actual_user_old_duel_stake_or_AGW_only_login: UNKNOWN; no personal allocation or eligibility was claimed in alert; check only if applicable.
- evidence_tier: A official Cambria docs, read 2026-10-24 Asia/Bangkok; docs explicitly describe an ongoing post-Oct19 ticket process, but exact document publication timestamp unverified.
- delivery_status: DELIVERED_2026-10-24_GMAIL_SENT_READBACK_ARCHIVED
- gmail_message_id: 1a16a27a9e5b557c
- event_archive: airdrop-tge-monitor/reports/events/2026/2026-10/2026-10-24/020558-cambria-duel-arena-blast-abstract-reclaim.md
- stable_key_policy: suppress unchanged old-stake reclaim/login reminder; re-alert only for newly verified material deadline, route, eligibility or rights change.
- prior_cambria_rsgp_opt_in: separate event, already delivered; no duplicate.

## 2026-10-28 Cambria Base $RSGP TGE and My Cambria Journey — DELIVERED
- event_key: cambria:rsgp-base-tge-and-journey:2026-10-29
- project_id: cambria (EXISTING Shard 3; not a new Abstract/ABS watch entry)
- distinct_from: cambria:rsgp_genesis_opt_in:2026-09-30 AND old Blast/Abstract Duel Arena escrow reclaim/login events
- event_family: cambria:rsgp:base_tge_and_player_allocation_review
- evidence_tier: A project original https://docs.cambria.gg/genesis/usdrsgp and https://lobby.cambria.gg/token/
- expected_tge_utc: 2026-10-29T15:00:00Z
- expected_tge_bangkok: 2026-10-29T22:00:00+07:00
- launch_chain: Base
- issuer_token_ca: 0x44B63aF715D5ef02CC3646a6CE96875e11d69E85
- prior_user_participation: historical Cambria game, exact linked wallet and allocation UNVERIFIED
- allocation_amount: UNVERIFIED
- claim_open_transaction: UNVERIFIED
- delivery_status: DELIVERED_EMAIL_CONFIRMED
- gmail_message_id: 1a1812a1f6802ecb
- canonical_event_archive: airdrop-tge-monitor/reports/events/2026/2026-10/2026-10-28/now-cambria-rsgp-base-tge.md
- repeated_alert_policy: unchanged Oct29 date, Base chain and My Cambria Journey visibility are ALREADY NOTIFIED. A new email only for a freshly issuer-verified actual claim opening, changed deadline, actual wallet-specific rights, contract migration/change, material postponement or other urgent user action, with distinct version and Gmail Sent dedupe.
- critical_negative_guard: user-suppressed independent Abstract/ABS token watch does not exclude Cambria-as-registered-project rights that were earned on Abstract but settle on Base.

## 2026-11-04 candidate — StandX $DUSD claim-window transition, original-post readback unresolved
- source_project: StandX (existing urgent Registry member, not new)
- event_family_key: `standx:dusd_claim_window_open:2026-11` (distinct from `standx:winddown_dusd_airdrop:2026-10-15` and distinct from NeoSoul's StandX community rights)
- historic_issuer_announcement: Oct15 original projected Nov1 claim start; Oct31 public-account report postponed because Binance withdrawals were closed.
- public_account_post_candidate: `https://x.com/StandX_Official/status/2117039675559026937` dated Nov1 2026 23:42 UTC, quoted by two independent X post mirrors `https://teapaw.org/StandX_Official/status/2117039675559026937` and `https://twiscan.com/en/x/StandX_Official/2117039675559026937`.
- mirror_text_claim: claim opens 2026-11-02 00:00 UTC, closes 2026-12-31 08:00 UTC, issuer-listed entry `https://standx.com/airdrop`. This is THIRD_PARTY_COPIED_ACCOUNT_TEXT, not directly readable original, as X direct returned HTTP403 and issuer's JS claim application was not readable on 2026-11-04 in this check.
- prior_sent_dedupe: Gmail search from Oct15 through Nov4 yielded Oct15 winddown alert ID `1a13e6930e07d0ae` and Oct23 NeoSoul alert ID `1a168dd4a732eab4` but NO separately sent DUSD Nov2 claim-open notice; old winddown notice DOES NOT suppress this material status transition once authoritative proof is obtained.
- user_claimable_allocation: UNVERIFIED; user-facing online claim interaction: UNVERIFIED; source tier for ACTION: `PENDING_DIRECT_FIRST_PARTY_OR_MAPPED_B`.
- action_status: `HIGH_PRIORITY_FIRST_PARTY_CLAIM_WINDOW_VERIFY`, `NO_GMAIL_YET`. Next existing urgent slot should read the original named account or canonical issuer endpoint and status, validate exact claim period and new user action, apply ACTION_GATE (including no duplicates), then send exactly one authorized Gmail with source and eligibility caveat iff proof passes; otherwise record source gap and remain silent.
- no extra task, no local cron, no assumption that current interactive X Home tab can be navigated by unattended schedule.

## 2026-11-08 historical reconciliation: revoked Space claim and duplicate HEEBOO timing
### Space / Spacecoin misattribution, original Sep14 alert (RETRACTED)
- false_alert_gmail_id: 1a09cc0fb4edb6f0
- correction_gmail_id: 1a0e149f1f9d03be (Gmail Sent, 2026-09-27)
- false_event_key: space:misattributed_spacecoin_final_claim:2026-09-14
- status: RETRACTED_DO_NOT_USE_AS_FACT_OR_ACTION
- canonical_archive: airdrop-tge-monitor/reports/events/2026/2026-09/2026-09-14/045127-space-final-claim-deadline.md (status: retracted, corrected mail recorded)
- original_claim_deadline_2026-09-14_09:00_bkk: FALSE_FOR_MONITORED_SPACE
- original_claim_link_chain: CROSS_PROJECT_EVIDENCE_CONFLATION
- scope: Space @intodotspace remains separate from Spacecoin @spacecoin and later independently verified SPC public-sale claim dApp sunset Oct15. The Oct15 reminder is a separate valid event family and has Gmail id 1a129b8b2ddd1607; neither historical date may replace the other.
- operational_rule: excluded from actionable opportunity/expiry metrics, 7-day novelty baselines, future private user TGE reminder and monthly rights summaries, except as incident/QA warning. Do not resend Sep14 error or Sep27 already-sent correction.

### HEEBOO Metaplex Aug24 explicit 9am ET notice: redundant emails
- family: heeboo:metaplex:tomorrow_9am_et:2026-08-24
- near_duplicate_sends: 1a03567f802748e5 and 1a0356976e78a590
- evidence: both Gmail Sent texts cite same exact Metaplex "Tomorrow. 9am ET. $HEEBOO." news, same Bangkok Aug25 20:00 and same unconfirmed stage. The later email adds explanation but no independent new event version or changed user action.
- classification: HISTORICAL_DUPLICATE_CONTENT_QUALITY_EXCEPTION
- separate_fact_families: earlier Aug24 tokenomics/allocation announcement 1a034f0f1a9a3f8a; launch pool mechanics/preflight 1a0344cdbb8d9b89, may overlap in timing but are distinct stage details, do not automatically label them identical.
- no_new_email: historical reminder already expired; no fresh actionable state. Future email gate must include event family and material version comparison before any new dispatch, never allow repetition solely because another official account repeats a schedule.
- past_sent_bodies: immutable Gmail evidence; don't delete/alter old messages or pretend duplicates were never sent.

### Galxe / Gravity legacy Quest shutdown and campaign reward claim cutoff — 2026-11-09
- project_id: galxe (legacy user-facing quest platform, specifically authorized to dynamic urgent lifecycle 2026-11-20; fixed urgent5 and four shards unchanged)
- event_key: galxe:legacy-quest-sunset:2026-11-09
- family_key: galxe:legacy-quest-sunset
- material_version: galxe-official-2026-11-09-deadlines-dec05-dec15
- canonical_issuer: Galxe / @Galxe / galxe.com; Gravity/G continues
- official_first_party: https://help.galxe.com/en/articles/18361711-galxe-is-integrating-into-gravity-what-you-need-to-know
- official_original_x: https://x.com/Galxe/status/2119681030609105175
- original_announced: 2026-11-09
- last_campaign_participation: 2026-12-05 (issuer-confirmed calendar day; precise hour not stated)
- last_earned_campaign_reward_claim: 2026-12-15 (issuer-confirmed calendar day; precise hour not stated)
- separate_asset_redemption: official Help Center says forthcoming for Smart Balance, unwithdrawn staked G and Gravity Alpha G; public https://app.galxe.com/claim-center displays distinct G-holder/staking/Latch panels, wallet-specific eligibility unverified; no general Dec15 assumption for asset redemption
- user_account_eligibility: UNKNOWN
- user_G_allocation_amount: UNKNOWN; third-party screenshot 85.0099298 G is NOT user's entitlement
- detection: MISSED original Nov9 announcement by existing Crypto Daily and TGE; first verified manual catch-up 2026-11-20
- alert_delivery: DELIVERED_MANUAL_CATCHUP (one conditional rights-preservation email, no duplicated future alert without material delta)
- gmail_sent_id: 1a1f9a770fcb1c29
- gmail_recipient: lxx.run688@gmail.com
- mail_sent_verified: SENT + full body readback + recipient verified 2026-11-20
- git_canonical: airdrop-tge-monitor/reports/events/2026/2026-11/2026-11-20/galxe-platform-sunset-legacy-rewards.md
- canonical_blob_sha: 87c842a94e1e6761f6abf2422eb10316a4807d81
- future_alert: only issuer-confirmed NEW separate asset claim route or deadline, material public rights change or verified account-specific entitlement; do not re-send unchanged Dec5/Dec15
- do_not_confuse: Gravity L1/G token remain running; platform Quest/ID/Passport services wind down; no private key needed

## 2026-12-13 Hylo security incident — existing active Shard 1, unresolved verification
- event_key: hylo:earn_pool_security_incident:2026-12-11
- family_key: hylo:earn_pool_security_incident
- material_version: preliminary-incident-2026-12-12-VERIFYING (not an admitted issuer-bound ACTION version)
- status: VERIFYING / SOURCE_GAP; decision_materiality: HIGH, potential capital safety. Existing active project, no scope or fixed urgent membership change.
- original monitoring evidence: runs/2026-12-13/005704-final.md recorded official protocol pause banner at 00:57 ICT, but publication date and incident detail unresolved. No full scan or no-update claim.
- issuer route: https://hylo.so/protocol-stats and https://x.com/hylo_so . Fresh issuer search index shows paused for incident investigation; direct manual web read returned stale cached body, exact current dated issuer post not read. Do not promote search index to Tier A original-read receipt.
- independent leads: https://bitquery.io/investigations/hylo-exploit-solana-stablecoin and https://www.coindesk.com/business/2026/12/12/defi-protocol-collected-usd2-68-million-in-fees-as-a-hack-wiped-out-usd9-9-million-in-its-deposits report approximate 9.86m hyUSD Earn Pool loss on Dec11 UTC; exact onchain loss, reserves, recovery and compensation not independently verified in this audit. No user balance/claim/amount inferred.
- actual existing Crypto Daily Dec13 manually delivered this conditional safety information, Sent 1a26d6315bb289f2, canonical crypto-daily/reports/daily/2026/2026-12/2026-12-13.md. This is public-risk reporting, not TGE ACTION/claim delivery or proof of user's acknowledgement. No duplicate generic alert; if first-party or chain evidence establishes distinct material funds-at-risk, recovery, withdrawal or compensation terms relevant to user, apply original ACTION_GATE and Sent/version dedupe; never mark claimed or closed based on this report.
- next existing Shard 1 / authorized risk-lead verification: exact dated issuer update or independently verifiable chain receipt; distinguish eHYUSD vs other products, actual pause/withdrawal, any official compensation/eligibility, personal exposure UNKNOWN. Preserve original scope, fixed Urgent 0, no new task, no app output. Do not claim dynamic urgent eligibility until original current risk/rights proof satisfies policy.

## 2026-12-14 Hylo recovery and Reflect cross-protocol risk follow-up — VERIFYING
- Existing Hylo incident family hylo:earn_pool_security_incident, previous known entry Dec13. New lead: planned staged reopening of xBTC/xHYPE/xZEC/xONYC, xSOL remains paused for engineering/security checks, eHYUSD remains paused pending affected-holder resolution. Exact issuer X URL found via Telegram announcement index https://x.com/hylo_so/status/2132185322440315248 ; original X open failed, Telegram direct read stale, mirror and English report https://www.sotwe.com/Hylo_SO and https://cointime.cloud/en/news/70334.html corroborate only as leads. Do not call planned reopening executed or collateral independently verified.
- Reflect is already active Shard1. Distinct related risk family reflect:ehyusd_tranche_recovery:2026-12-13, status VERIFYING/SOURCE_GAP, HIGH decision-materiality. Original product documents https://reflect.money/assets/amplified-ehyusd and https://reflect.money/assets/protected-ehyusd establish product dependence on Hylo Earn Pool, not current loss or pause. English reporting https://www.kucoin.com/news/flash/reflect-pauses-ehyusd-deposits-and-withdrawals-after-hylo-attack-net-value-drops-78 and https://www.tokenpost.com/news/technology/74142 describe reported eHYUSD tranche pause/recovery and provisional NAV decline from about $1.52 to $0.335; exact Reflect original announcement, current chain state, tranche loss waterfall and individual exposure not independently verified. No actual user loss or recovery entitlement inferred. Do not confuse with old September Reflect recovery portal. Today's automatic 01/05:00 reviews read only old portal, did not identify this distinct risk.
- Dec14 Crypto daily Sent 1a2726260ceed3da includes Hylo planned recovery lead and OnRe Pendle points program; Reflect lead found after send. This is not an independently admitted TGE ACTION. No standalone mail for an unverified rights claim. Existing next authorized shard/risk verification should prioritize exact dated original Hylo/Reflect source and actual current affected products, recovery terms and rights under ACTION_GATE; no scope, cadence or urgent membership change. No complete coverage advancement. Do not reuse old portal as proof current market healthy or as current recovery claim link.

### 2026-12-15 delivery reconciliation and follow-up
The Dec15 actual Crypto Daily manual recovery (Sent 1a27792b4d180ac6; crypto-daily/reports/daily/2026/2026-12/2026-12-15.md) includes the Reflect related eHYUSD risk omitted from Dec14 email, and distinguishes old recovery portal from current incident. This is a public-risk report, not a separate admitted personal ACTION or proof of user acknowledgement/claim. Manual Shard1 review found no independently verified new resolution/withdrawal/compensation or user exposure; status stays VERIFYING/SOURCE_GAP for both incidents. Original current issuer/chain evidence still missing. Original shard runtime prioritizes unresolved HIGH capital-safety cases before routine discovery; no fixed urgent member or scope change. No duplicate generic mail.

## 2026-12-17 Hylo issuer-indicated partial reopening — existing Shard 1

- hylo:earn_pool_security_incident:partial_reopen_dec15_16; same incident family, issuer operational status only. [Official announcement channel](https://t.me/s/hylo_announcements) shows issuer extracts for [xZEC](https://t.me/hylo_announcements/175), then [xBTC/xHYPE](https://t.me/hylo_announcements/176): minting and redemptions resumed with limits, announced Dec 15/16 UTC. Exact original X links/full bodies and on-chain execution unavailable; scope is not blanket protocol recovery.
- Earn Pool/eHYUSD compensation, xSOL/xONYC reopening, Reflect December tranche withdrawals and user relevance remain unverified. No new rights or cutoff; no notice. Keep the ongoing high-priority follow-up. Candidate for the next ordinary Crypto Daily as a material correction to planned-only stage. [Run receipt](../runs/2026-12-17/170000-final.md).

## 2026-12-19 Hylo treasury funding verified, xSOL conditional; Reflect eHYUSD terms not final
- Existing Hylo incident event family `hylo:earn_pool_security_incident`, candidate material version `treasury_transfers_and_conditional_xsol_epoch1118_2026-12-19`. Dated issuer-linked posts [Dec18 treasury](https://t.me/hylo_announcements/177) and [Dec19 xSOL plan](https://www.teapaw.org/hylo_so/status/2134098008002216418). Direct original X unavailable. Finalized Solana owner token changes independently match 31,216.529936001 hyloSOL, 789,895.269248 hyUSD, 431.496110988 JitoSOL into the disclosed wallet on Dec18, and the Dec19 finalized outflow of its full hyloSOL. Conversion to hyUSD after epoch 1118 is not yet verified; xSOL protocol reopening is conditional. No eHYUSD payout, specific user entitlement, compensation rate, claim window, or concrete new xONYC state verified. Classify confirmed treasury movement / unresolved holder outcome; ordinary next Crypto Daily candidate only.
- Exact Dec12 [Reflect issuer-attributed post](https://www.teapaw.org/reflectmoney/status/2131879327574679858) confirms historical eHYUSD tranche recovery/pause policy as represented by account mirror and preliminary NAV, not a new date, final loss, reopened withdrawals or personalized claim. The April Drift USDC+ portal is separate. [Exact 09:00 terminal with Solana receipts](../runs/2026-12-19/090000-final.md). No email, no scope or full coverage advancement.


## 2026-12-22 14:00 ICT — Reya correction, keep investor exposure unresolved
- User in separate recent conversation explicitly questions claim of refund; do not assert user-known refund or remove $5,000 sale exposure.
- Original CoinList support email 2026-11-06 23:19:10 UTC (life Gmail 1a1b328b4a25111a) re-read: confirmed successful participation, 5,000 USDC commitment, $0.01875/token, allocation remains recorded despite UI migration; no TGE at reply. User's original message confirmed full allocation. Exact token count and original receiver remain unverified; no new refund email or transaction receipt found. Current CoinList sale page listing TBA, 50% TGE then six-month release.
- `ACTIVE_PENDING_DISTRIBUTION / REFUND_UNVERIFIED`; prior claims 'refund handled/already received' are unsupported, superseded, not an issuer event. Do not turn generic refund terms for unsuccessful allocations into proof of return of successful subscription; no personal claim/new entitlement confirmed, no automatic closure.


## 2026-12-22 Reya token readiness: user-requested investigation, not a fresh notification
- 12-18 official livestream [replay](https://www.teapaw.org/i/broadcasts/2mdYWmLaZLQXJV); two community participants report 4.5m maximum S2 RCP, 2.2m distributed, up to 2.3m remaining, ~200k/week variable. [Dec18 post with video](https://teapaw.org/Crypto_Pranjal/status/2134019948418879984); original speech not independently transcribed, so treat as COMMUNITY_ATTRIBUTED, not confirmed official cap or fixed TGE. Conditional early March finish and March/April TGE opinion, not actual deadline. [Official Sept22 roadmap](https://teapaw.org/reya_xyz/article/2102390943521423368) says finite short S2 3% minimum token allocation, no dates; orderbook/liquidity/traction/token sequence.
- [Official deploy repository](https://github.com/Reya-Labs/reya-deployments-public/blob/main/CANNON.md), public main 8373327297ca566bc3bebc0ffbe979f7f8d14f88 (synthetic commit date; pushed Dec21). Dec15 1.1.21 REYA withdrawal max native fee 0.005 ETH; Dec16 1.1.22 zero margin cap/oracle, REYARUSD market 12 tick .000001 step1 min100, Ethereum withdrawal fee 250 REYA. Independently checked direct Reya RPC chain 1729 receipt status 0x1 block 257286755 tx 0xd06292a0d5d66acc82efc2fa1b17cacf75fafb55ccac5e6e23c6d66530f559f7. Dec21 1.1.24 other OFT lanes/risk/caps, not TGE.
- Actual official API Dec22 11:30Z [assetDefinitions](https://api.reya.xyz/v2/assetDefinitions) REYA WITHDRAWAL_ONLY; [summary](https://api.reya.xyz/v2/spotMarket/REYARUSD/summary) volume24h 0; [depth](https://api.reya.xyz/v2/market/REYARUSD/depth) empty bids/asks; [spotExecutions](https://api.reya.xyz/v2/market/REYARUSD/spotExecutions) 3 March27 small trades only. Public spotMarketDefinitions does not expose REYA. API specs Dec16 uiVisible, SDK Dec21 docs, not new public launch. No current claim checker found.
- Official token proxy 0xCC8e02d7112dDaa66A63B89d73E4eDa65722B111 same on Ethereum and Reya. Direct ETH finalized block26685576 has name Reya symbol REYA totalSupply 7,999,999,399; [Reya explorer API](https://explorer.reya.network/api/v2/tokens/0xCC8e02d7112dDaa66A63B89d73E4eDa65722B111) 601 supply/2 holders 500 and101, latest transfer Mar30. Combined 8bn as observed, not circulating supply. Alchemy ETH transfer history latest Mar17 500 burned; zero transfers after block0x1788a05. Jan9 transfers 50,094,754.581403 and 50,372,797.366305, Jan21 16m, recipient contract code present and balances still held at finalized block; identities unknown, not CEX attribution. [Foundation March20 roadmap](https://blog.reya.network/reya-design-distribution-and-differentiation/) says MM agreements signed, token deployments and venue arrangements done then; final listings and checker in progress. No named CEX official listing found; Dec9 28 exchanges data feed is NOT listing.
- PM direct Gamma Dec22 11:23:31Z end2026 0.004/0.073 bid/ask midpoint3.85%, end2027 .69/.72 midpoint70.5%; Mar/Jun/Sep2027 inactive no actual trades. Investor prior $5k allocation recorded, unverified refund; listing still TBA. No new issuer rights/ACTION_GATE. User asked directly and received research, not automated email. Continue original Shard2 next slots: watch updated official clip/transcript if available, exact claim checker, actual public REYA/rUSD trades, ETH REYA transfer/significant CEX deposit, named venue and user distribution. No monitor expansion or new alert on mere development.

## 2026-12-24 Hylo fund tracing and law enforcement — VERIFYING, not an admitted ACTION
- Existing HIGH family hylo:earn_pool_security_incident:2026-12-11; candidate version fund_tracing_ic3_2026-12-24. New issuer Telegram https://t.me/hylo_announcements/180 links X https://x.com/hylo_so/status/2136027385732517958 (snowflake 09:13:08.885 UTC; official Telegram 09:38 UTC). Preview confirms retained zeroShadow. Attributed full mirror https://teapaw.org/hylo_so/status/2136027385732517958 directly fetched; issuer says filed FBI IC3 complaint and sharing info, plans Singapore police report, requests return of Solana teams' exploit fees and is still finalizing recovery plan. Direct original full X unavailable; mirror is not independent corroboration. Treasury latest finalized signature unchanged, eHYUSD and Reflect tranche supplies unchanged. No recovered dollar amount, executed recovery terms, reopened Earn, matched user entitlement or claim. No TGE EMAIL; carry as qualified material process update for next ordinary Crypto Daily, and verify new plan and actual recovery at next existing Shard 1. [Exact run receipt](../runs/2026-12-24/170000-final.md).

## 2026-12-29 1X first limited NEO deliveries — issuer production stage, no distinct user ACTION
- event_key 1x:neo_first_limited_deliveries:2026-12-29; material_version friends_family_delivery_san_carlos_production_2026-12-29. Direct dated original [CEO year-end update](https://www.1x.tech/discover/1x-2026-update) and [delivery update](https://www.1x.tech/discover/1x-delivery-update), checked 2026-12-30 03:00 ICT. First limited preorder units shipped to team friends/family in SF Bay Area, developer phase starts 2027 subject to approved application and preorder, public/general timeline unannounced. San Carlos production began, company states 10x capacity; no disclosed actual unit count/revenue, mass deliveries, financing/IPO or personal investment payout. Prior issuer stage July9 product/Dec28 generic teaser. User product preorder and individual contractual rights unverified; no new user action. Under ACTION_GATE major product milestones without actual user action are candidates for ordinary daily coverage, not standalone TGE email. Next developer/general shipment and investor realization; [exact run](../runs/2026-12-30/030000-final.md), no notice/no complete advancement.


## 2026-12-29 OpenSea Mobile Ink reward — VERIFYING, no admitted ACTION
- event_key: opensea:ink_mobile_weekly_reward:2026-12-29; material_version: attributed_mobile_rewards_notice_2026-12-29T17:51Z. Full attributed mirror https://teapaw.org/opensea/status/2137969724898378030 states recent Ink traders on OpenSea Mobile may inspect Rewards. Direct original https://x.com/opensea/status/2137969724898378030 unreachable; official https://opensea.io/rewards sign-in only; no definitive reward size, cutoff or personal eligibility. User comments do not establish rights. Targeted life mail lookup zero, not proof of nonparticipation. Distinct from previous top25 reward and SEA TGE. No standalone email; ordinary next Shard 0 only, no new task or urgent membership. Exact receipt [04:00](../runs/2026-12-30/040000-final.md).


## 2026-12-31 08:00 ICT — existing Perena capital-safety source gap (Shard 0 only)
- Event family `perena-usdstar-redemption-liquidity-20261228`, HIGH / VERIFYING / NO_ACTION, not added urgent membership. Secondary Dec28 reports [Binance/Foresight](https://www.binance.com/en/square/post/12-28-2026-perena-adds-500-000-to-usd-treasury-as-redemption-demand-rises-403646694367851) and [TokenPost](https://www.tokenpost.com/news/business/82858) attribute to Perena unmet immediate redemptions, $500k received Dec23 and approximately $1m expected first week January. Original dated issuer disclosure, onchain reserve receipt and user's exposure not established. Official product description at https://perena.org/ and issuer blog https://perena.org/blog/what-is-a-yield-bearing-dollar-on-solana distinguish underlying NAV and instant liquidity. Supply changes alone do not prove reserve/personal payout. In the original next Shard0 check, prioritize bounded original issuer/treasury receipt, actual withdrawal availability and material investor relevance; retain source gap if unavailable. Do not add schedule, assume insolvency, send duplicate or unverified email, or interact with funds. See runs/2026-12-31/080000-final.md commit98af4e9e02a61af71454cd895c1727fc00b1ec7a.


## 2026-12-31 13:00 ICT — Perena Dec27 original issuer source obtained (bounded cross-shard lead)
- Existing `perena-usdstar-redemption-liquidity-20261228`, HIGH, issuer source now direct dated original https://www.linkedin.com/pulse/usd-liquidity-update-perenafi-srgce (Perena company, Dec27). Issuer confirms immediate USDC redemptions failed amid liquidity shortage; $500k recalled and moved to vault Dec23, ~$1m expected first week Jan, NAV/token +~0.8% past30d per issuer, failed withdrawals leave USD* in wallets; issuer will publish when withdrawals normal. Current onchain reserve and personal balance/redemption remain UNVERIFIED, no guarantee of restored liquidity or insolvency conclusion. No personal action admitted; surface as verified issuer statement in next ordinary Crypto Daily, not duplicate premature rights alert. Next normal Shard0 verify actual receipt/withdrawal state. [Exact 13:00 receipt](../runs/2026-12-31/130000-final.md) commit5fa4a97b8f06c3f0ffa087c485651d81d3d17dcf. Scope and original cadence unchanged.


## 2026-12-31 16:00 ICT — Perena confirmed bounded redemption, not full restoration
- Same HIGH family `perena-usdstar-redemption-liquidity-20261228`. Dec27 original issuer statement remains controlling. Independent finalized Solana transaction https://solscan.io/tx/Bc7q5qwCYRerTWggQ7NffLA9sZBptQsNsze83mQ9Npnuo4isQkk2ePW228X6KBRu5GwBNKu3oguB6ptbyETGxF7 (slot488132271, Dec31 08:46:54Z) verifies actual ExecuteWithdraw burning889.052821 USD* and returning999.986018 USDC, err null, matched same redeemer pre/post token balances. Public program source USDC account subsequently has464797.165420 USDC at finalized488135883. Limited demonstrated liquidity and an actual completed public redemption, NOT entire reserves, not blanket availability, not proof of $1m return, not user's own payout. No verified personal exposure/action and no separate TGE email. Preserve for next ordinary Crypto brief; next Shard0 check original issuer restoration/January receipt. [16:00 receipt](../runs/2026-12-31/160000-final.md) commit8ef517c71eded7a55f9d7f6f938f594d11ca5d1c.

## 2026-12-31 21:00 ICT — Perena second distinct public redemption confirmed
- Existing HIGH family `perena-usdstar-redemption-liquidity-20261228`: Dec27 issuer statement remains controlling; actual second finalized public transaction https://solscan.io/tx/2rX6gCEmDmvKcaJvXpAff3LFcc3YrbGTdQfwYoNmeJph6wCyt5MidrzpjuRo9xZRaFLvNJj3g7oo6qGSYRCASqsV slot488215390 Dec31 13:46:18Z, ExecuteWithdraw err:null, burn955.751870 USD* and return1075.081428 USDC, matching redeemer pre/post and source461599.303494→460524.222066 USDC. Distinct from 08:46:54Z 999.986018 USDC receipt; two bounded actual redemptions are evidence some withdrawals work, not full restoration or whole reserves, not $1m arrival or personal payout. Source460524.222066 finalized488218323. No new personal action/email; preserve as incremental evidence for next ordinary Crypto Daily and existing Shard0. [21:00 exact receipt](../runs/2026-12-31/210000-final.md) commit317648d6dee167205809024c6a044ef35bc6384d.


### 2027-01-01 00:00 ICT — Perena liquidity: large new deposit, not verified credit recovery (same HIGH family)
- On-chain finalized Dec31 15:32:23Z slot488244769, program save8RQVPMWNTzU18t3GBvBkN9hT7jsGjiCQ28FpD9H, ExecuteDeposit, err:null: [transaction](https://solscan.io/tx/4Tm5fnjJQxoHXfPqvsZRRet9dwVKdZYzc2CpGKEAz9cv76Y8K2Csy6SwJcmPZdZXF8HCphUohizeLRLBWg2sxtUi) transferred 1,499,854.814255 USDC into existing source account and minted 1,332,714.846130 USD* to depositor. Source 455,647.551693 → 1,955,502.365948 (independent immediately preceding finalized CrankNav and postTokenBalances). This is a mint/deposit, NOT evidence issuer recalled promised ~$1m private-credit position. Later finalized slot488269409 source1,948,108.758609 USDC, USD*8,367,873.747244. Fresh actual public direct redemption [receipt](https://solscan.io/tx/4cjFx1h6jWoRsu6Yb8HPQNM6CrV4Jg1Hf8t5FcgYo5nKHurzKrwwm6BcNkYfHMjuGbar1WgvUxd9oe8Ka2RjXVPB) slot488269359, burn92.206055 USD* →103.720497 USDC, source1,948,212.479106→1,948,108.758609. Two additional direct burns slots488258135/488258647 (266.613818/3.823908 USD* for299.903347/4.301363 USDC respectively), and bounded routed burn576.636220→648.968811 slot488266963. Issuer original Dec27 https://www.linkedin.com/pulse/usd-liquidity-update-perenafi-srgce remains latest read; not full normalization, not individual redemption/eligibility, no independently verified future credit recall or actionable personal rights. Archive-only, include precise distinction in Crypto Daily Jan1, no duplicate standalone mail.


### 2027-01-01 05:00 ICT — further public Perena direct and tranche redemption (same HIGH family)
- Actual finalized distinct receipts Dec31 21:41:47Z [tranche](https://solscan.io/tx/qkAEdwJcp34zAkmk22oMJE4o8HdE83553LG8Cov5ctWXRhmh65Z8b38MKmrSrK5cNcnvD4XtxbeiEiW6xKmScqQ) slot488347119 ExecuteTrancheWithdraw burn911.663645 tranche mint CPFZ7wUFpg5obsGB2GKXQ8rPY5ALuxs87dEjQjsrVxWw→963.918985 USDC and Dec31 21:42:01Z [USD*](https://solscan.io/tx/2MQx6ttoCz9rknL1FpaDPhVd8vJSmS4FfQMYjEXycNyomw1odrsCZ4NpVj7sjMqYij43N3hktY79R8hUr69KooLw) slot488347182 ExecuteWithdraw burn784.482014 USD*→882.455068 USDC; source1,946,099.139277→1,945,135.220292→1,944,252.765224; single same recipient USDC1430.662146→2394.581131→3277.036199; both err:null, distinct asset burns and amounts, one recipient. Combined1846.374053 USDC, latest source1,944,256.765224 finalized488351494. This is limited public liquidity evidence, not $1m credit recall, full normalization or personal payout. Prior 1.499854m deposit minted new USD*, not recalled credit. Dec27 issuer disclosure unchanged. Archive-only, report verified material distinction in Jan1 Crypto Daily, no standalone email. [05:00 terminal](../runs/2027-01-01/050000-final.md) commit af18b17b97f78d082da400171aa9769123bb27e3.


### 2027-01-01 17:00 ICT — Perena major manager movement; Relay new official outage, user already aware
- Existing Perena HIGH family `perena-usdstar-redemption-liquidity-20261228`: source USDC decreased from2,012,827.347906 to200,776.365995 in finalized slot488551603. Exact 1.8m manager withdrawal 09:12:33Z https://solscan.io/tx/4ZM9WTzWH1VDacoHs1C39jPJ2WZ6w4XjpNFfpMezUW3EjagTbG2JyZNdD7yhbMV1cMoc51Z3RLqU7zVHEpAzj9XQ to a manager-controlled account previously used for manager redeposit; destination finalized balance1,800,126.507225 at slot488551660. Total net −1,812,050.981911 USDC/−10,711.638915 USD* fully reconciled. No evidence of theft, source account not all reserves, purpose unknown, no new issuer recall reported or authenticated personal payout. Continue source/destination/issuer checks within normal slots; highlight material movement in next Crypto Daily if still novel. 
- Relay `relay-security-outage-20270101` HIGH / ISSUER_OUTAGE_CONFIRMED / LOSS_UNVERIFIED / USER_AWARE_NO_DUPLICATE / NO_ACTION: issuer https://status.relay.link/incidents/01MB841C0G61KF82DE936YAMB6 full outage at all supported chains, reports user funds not at risk, no ETA. User raised at16:47 and was informed; 17:00 official front page still unchanged. ZachXBT ~$10.9m potential loss, independent 16:47 latest Ethereum balance of reported two addresses combined6593.783123 ETH is not net theft or confirmed fund ownership. Next Shard2 18:00 review actual official impact/restoration, investor and user-rights relevance, old Vaults separate. No expanded urgent membership, no new email of known event. [17:00 exact terminal](../runs/2027-01-01/170000-final.md) commitea384639684ec90dc8d6158c4594a2912889d5cf.


### 2027-01-01 17:09 ICT — user-requested cross-project TGE readiness review (not scheduled coverage)
- **Tydro / Ink Foundation** `tydro-ink-2027q1-tge-preview`: direct dated issuer page https://inkonchain.com/2027preview (last updated Dec2026; Dec16 announcement corroborated by public community mirrors) explicitly targets Q1 2027, fixed 1bn ERC20 on Ink, ecosystem50% (Tydro, Nado, Kraken Pro, xStocks, Tether, community), network37%, team10%, public sale3%. This is INK not separate TYDRO token; no individual conversion, snapshot, date or sale access confirmed. Existing Tydro scope only, no expansion. User informed directly on Jan1 17:08, don't repeat initial alert; track issuer launch date, mechanics, allocation/checker and personal entitlement in normal Shard1. Tydro forum renewal https://forum.tydro.com/t/tydroinkpoints-incentives-renewals/21?page=2 and Merkl still show campaign rewards, individual market end not global snapshot. PM https://polymarket.com/event/will-ink-launch-a-token-by displayed Sep30 84%, Dec31 93.7%, asks86/94.6 vs NO18/7.2 cents, total320,019; no Q1 contract visible. 
- **Makina:** official https://makina.finance/incentives links issuer MiCAR Whitepaper, https://pudyjo4profep1fb.public.blob.vercel-storage.com/MAK_Token_MiCAR_White_Paper_20251222-mNRCL29PpqCJrghpxStddGJAKZKMRT.pdf (v1.1 Dec2025, publication shown Jan23 2026): target Q1 2026, projected admission March16 2026, named Kraken and other venues sought, not confirmed listing. Official https://makinafi.substack.com/p/season-2-the-machines-multiply points convert at TGE, oversubscribed Legion ICO; S3 live .05% MAK/week. https://www.coingecko.com/en/coins/makina currently unavailable to trade on tracked exchanges; actual fresh date/claim unknown. Git https://github.com/MakinaHQ latest Dec29 agent/tools and Dec3 core/periphery work not listing proof. 
- **N1:** official https://www.nullstudios.com/blog/n1x Season1 75m points/week for26 weeks, no continuation planned beyond Q2 2027, earlier end possible; legacy 01 points converted when program ends. This is not token or Echo investor settlement confirmation; user holds zero 01/N1 points. 
- **Rho:** official https://rho.trading/blog/pre-season-points-campaign Jun10 2025 10% incentives pool and future points redeemable subject to eligibility, no date. Community mirrors Dec2026 products/epoch distribution, no fresh official issuance. 
- **PM snapshots:** direct event chart (not quote asks or personal allocation) 2027 dates: Reya Dec81% (Yes87/No25, contract34,178); SEA Mar15/Jun21/Dec32%; Base Jun9.9/Dec35%; Surf Jun41%; Theo Mar11/Jun49/Dec55% (Dec contract volume0, low confidence); N1 Mar5/Jun19/Dec25%; Titan Dec38%; Hylo Dec49%; OnRe Mar23/Jun37/Sep43%; Rho Jun52/Dec63%; Perena Mar31/Jun50/Dec51% (individual 2027 markets only $263–645 trading volume); Relay Jun23%; Crusoe IPO Jun17/Dec26%; ByteDance IPO before2028 17%/$873. Market displayed chart and executable quote often diverge wildly; event family total may be dominated by expired contracts. No firm issuer dates inferred. 
- This cross-project manual review read four Jan1 terminal records (14,15,16,17), public Git orgs/contract readme, project official and bounded indexed community signals; direct X/Discord and authenticated personal rights incomplete. No schedule change, no mail or trade. Normal next project sources now include Ink preview for Tydro, no repeated alerts on this user-known plan until concrete new stage.


### 2027-01-01 19:00 ICT — Relay investigation advances to Identified, no restoration
- Existing HIGH family `relay-security-outage-20270101`: issuer https://status.relay.link/ now Identified (ongoing3h), source found and fix in progress. All supported chains remain paused, no restoration time; issuer explicitly states no user funds at risk and no action including revocation needed. This is incident diagnosis progress, not confirmed restoration, quantified net loss or change to personal rights. Original outage USER_AWARE_NO_DUPLICATE; no separate mail. Next existing scheduled checks for actual fix, resumed services, official loss/impact or real user action. [19:00 exact terminal](../runs/2027-01-01/190000-final.md) commit665b4641928ef4c8723a773e98652a328fc330f7. Perena manager unchanged1,800,126.507225 USDC at finalized488584988, source200,754.847114, no verified credit recall or personal payout.


### 2027-01-01 21:00 ICT — Relay provisional phased recovery guidance; still paused
- Existing HIGH family `relay-security-outage-20270101`: original https://status.relay.link/ now says expected initial service restoration in next 1–2h, subject to change and some chains first; all chains still paused, no new swaps or bridges, no confirmed restoration. Issuer recommends waiting before using saved deposit addresses and contacting support with pending TX hash; says no user funds risk or approval revocation needed. Verified Binance Wallet Jan1 post https://www.binance.com/en-ZA/square/profile/binancewallet confirms route suspension and blacklisting, reported funds lost from Relay custodial contracts, no identified Binance Wallet user loss, recommends affected prior approval review/revocation as precaution. Distinguish venue advice from issuer advice; not verified amount, personal risk, or firm resolution. Original outage user-known; no duplicate mail, no qualifying action. Next normal 22:00 Shard2 check actual restored chains and issuer incident facts. [21:00 terminal](../runs/2027-01-01/210000-final.md) commite919456aa05db11f77113797d92f1722ef8a6dde. Perena source195,659.911700, manager1,800,126.507225 unchanged at finalized488620060, no proven recall/personal payout.


### 2027-01-01 22:00 ICT — Relay still paused; public suspected-address movements reconciled
- Existing HIGH family relay-security-outage-20270101: issuer https://status.relay.link/ remains Identified and all chains paused, same conditional phased restoration guidance; no actual recovery. Finalized ETH26758065 two previously observed public suspicious addresses forwarded balances to two separate recipients, whose balances are 5803.583276890718238768 and 858.805862029515302042 ETH; transaction receipts in [22:00 exact terminal](../runs/2027-01-01/220000-final.md), commit92000ca0d657995df99536d6c0b2852fc4ced7e8. Not verified net loss, ownership or recovery; Binance Wallet reported custody loss as previous, no user exposure or action. Retired vault shared max liquidity ETH137.181126815 / Arb20.902570560 WETH separate. Perena source194997.924825, manager1800126.507225 unchanged; 18 finalized transactions reconcile net−661.986875 USDC/−588.111932 USD*, no verified credit return or personal payout. No new qualifying mail; next ordinary slots check actual restoration.


### 2027-01-01 23:00 ICT — Relay phased restoration underway; old saved deposit address invalidation guidance
- Existing HIGH event relay-security-outage-20270101: official https://status.relay.link/incidents/01MB841C0G61KF82DE936YAMB6 now reports phased restoration underway, incident Identified / Full outage, 67 affected components, no specific chain actually resumed verified. **Do not use existing saved Relay deposit addresses again; obtain a new address once available.** Changed from earlier wait-until-restored guidance. Issuer still says no revoke needed, contact support with TX hash if pending; Binance Wallet separate precautionary review. No verified personal saved-address or in-flight exposure, exact net loss or complete restoration. Original outage user-aware, no standalone TGE mail; include new address guidance in next Crypto Daily. [23:00 terminal](../runs/2027-01-01/230000-final.md) commitb743f6755fdad6d9b1d6bd8dd23aa7c99714e20d. Perena source198972.644767, manager1800126.507225 unchanged, four deposit legs and one burn reconcile +3974.719942/+3531.030255; no credit return. Hylo finalized xONYC burn2972→2597.756655473 and10.432757653 ONyc, treasury unchanged; no direct USDC or personal payout. Continue ordinary slots.

### 2027-01-02 00:00 ICT — Relay individual restoration verified, global outage remains
- Existing HIGH event relay-security-outage-20270101: issuer front page https://status.relay.link/ shows 19 separate degraded chains, global incident Identified/full outage and phased restoration; four independently checked individual incidents explicitly resolved: [MegaETH](https://status.relay.link/incidents/01MB83HGKSB069BJ9JZQSAH9VW), [Avalanche](https://status.relay.link/incidents/01MB83HGK9W9E3QQZFYRVQ8YHD), [Mantle](https://status.relay.link/incidents/01MB83HGK75R974284CXCSPAZA), [X Layer](https://status.relay.link/incidents/01MB83HGJMKMP9AY37G8F6T7JG). Not proof all routes work; mainstream ETH/SOL/Base/Arb/BNB remain degraded; old saved payout/deposit address warning still applies. No personal action verified, no duplicate TGE email; next Crypto Daily note change. Perena source199072.847712 manager1800126.507225 unchanged, source+100.202945 supply+0.180287 exact (including tranche deposit100, not credit recall). Hylo xONYC burn1000 and collateral ONyc movements on chain, no personal payout. [00:00 terminal](../runs/2027-01-02/000000-final.md) commite5e5470b2bc620a88c4a9d5075a8e6cfb6fe86f5. TurboFlow Jan4 07 ICT mirror claim remains unverified original/personal rights; official event page and Telegram unavailable; recheck before known cutoff within ordinary schedule.


## 2027-01-02 01:00 ICT — Relay partial restoration stage (issuer original)
- https://status.relay.link/incidents/01MB841C0G61KF82DE936YAMB6 now Monitoring, still Full outage label, latest issuer update Jan1 displayed12:46PM confirms some chains restored; https://status.relay.link/ lists 8 separately degraded chains vs19 at00:00. Existing saved Relay deposit addresses remain invalid for future deposits; new address required. Issuer repeats no approvals revocation necessary. No personal transfer, loss, total recovery or payout verified. Same user-known incident; no new individual action or email. Exact terminal runs/2027-01-02/010000-final.md commit e352f1346f12999c06c0cf4e5b9a18aefe9c372d. Continue existing cadence only.


## 2027-01-02 02:00 ICT — Relay most chains restored
- Original https://status.relay.link/incidents/01MB841C0G61KF82DE936YAMB6 now states most chains restored, still Monitoring/full outage label; eight separate degraded listed on https://status.relay.link/. Existing deposit addresses must not be reused; obtain new. No individual loss, entitlement or actual recovery amount verified. Prior same incident, no repeat email; exact runs/2027-01-02/020000-final.md commit72b5ff4df08773562ceb8a56e8770236032c2fc4. Perena manager received .75 USDC external SPL transfer, not demonstrated credit recall; no personal redemption.


## 2027-01-02 Theo capital-safety material delta — HIGH unresolved
- event_key: theo:thusd_reserve_verification_shortfall:2027-01-02; material_version: 20270102T0100Z-80.33pct-burn610398. DefiLlama original full-reserve verifier https://defillama.com/verified/theo-thusd updated 2027-01-02T01:00Z reserves100958523.13 USD/125680128.39 outstanding, coverage80.33%, gap24721605.26 vs Dec17 103.29%. Actual primary onchain burn 610398 thSLVR Jan1 20:37:11Z https://etherscan.io/tx/0xa6e5f9d2e195df3b4b74ab01385dc04932fc1cdaa2d95da316b713ccf2d5e0cb exact eth_call preceding block 610398/after0/finalized0 and thUSD finalized totalSupply125680128.393255. Offchain reconciliation, issuer explanation, actual redemption and personally held amount UNKNOWN; not confirmed realized loss or insolvency. Active registered Theo conditional capital-safety warning delivered Gmail 1a2d428c750a2e1f; exact event archive reports/events/2027/2027-01/2027-01-02/now-theo-thusd-reserves.md blob13c8f6c4366b6e6edd3da5d3216c9275afa1b6c9. Suppress same version; continue existing shard1 and dynamic urgent only as allowed, next issuer reconciliation, return flows and actual payout/new restrictions, not ordinary repeated reserve snapshots. No wallet/trade.
