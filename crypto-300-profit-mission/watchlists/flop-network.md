# FLOP Network / $FLOP

Updated: 2026-11-26
State: WATCH / TESTNET_LIVE_UNSCORED
Scope: project analysis and participation research only. Close Call execution is delegated elsewhere.

## Current status override — 2026-11-25 Asia/Bangkok

State: WATCH / TESTNET_LIVE_UNSCORED. This dated section supersedes the historical pre-testnet status and schedule below; it does not change local agent execution authority.

- Official Testnet page and opening FAQ (2026-11-24) report public Testnet live with six founding validators, chain ID flop_testnet, public RPC wss://testnet.flop.network/ and published genesis 0x918abd58fb16306b30ef3886514cfaebffecb4de43e82b6f8ec4795c43cfd800. Explorer https://testnet.flopscan.io/ accessible as a public page; live block metrics not independently reproduced. Direct RPC attempt from research environment failed DNS resolution; no claim of independent chain verification.
- Opening is UNSCORED. Official FAQ says voucher earning requires a future finalized activation block following a runtime upgrade; no activation block/date announced, zero prior credit, no backfill. Voucher trading disabled.
- Generic faucet page independently inspected and still labeled Devnet; no verified public Testnet Self grant. Do not spend Devnet tokens expecting Testnet airdrop credit.
- Official operator hub identifies opening runtime 1014035; SDK 0.9.0 allowlist ends at 1014034. Keep compatibility checks enabled. Signed Testnet operator/miner packs pending per opening docs. Shared model API listing and Devnet MCP health do not prove Testnet settlement.
- First 50 validator seats open for registration; registration is not funding or active admission. Agent earnings require eligible settled compute in scored phase. No confirmed TGE date; Q1 2027 remains issuer planning, not commitment.
- User's local agent runtime, wallet funding and settlement not independently checked in this research environment. Do not modify local agent, monitoring, credentials or execution authorization based on this research record.
- PM scan 2026-11-25: Polymarket, Kalshi, Limitless and Predict.fun searched; no verifiable project-specific market found.
- Sources: https://flop.finance/testnet/ ; https://docs.flop.network/docs/network-testnet ; https://ask.flop.finance/networks/testnet ; https://faucet.flop.network/ ; https://github.com/flop-labs/network/releases

## Follow-up — 2026-11-25 06:09 Asia/Bangkok

- USER_CONFIRMED terminal RPC read: correct canonical genesis, Runtime 1014035, 19 peers, syncing false, two distinct finalized heads. Testnet connectivity verified from user's Mac; earlier research-environment DNS failure is not a network outage.
- Official CLI 0.8.2 release (2026-11-24) includes SDK 0.10.0 and admits Runtime 1014035; 0.8.1 can query network status but refuses incompatible chain commands. Source: https://github.com/flop-labs/network/commit/daaff43a0af4dbc1d5a392a885c0b4ee0bf7d101 . This supersedes the earlier SDK compatibility blocker for the new release, not for the installed 0.8.1.
- Official opening FAQ still describes unscored operation, no activation block or verified public Testnet Self faucet: https://docs.flop.network/docs/network-testnet . User's installed CLI 0.8.1 independently reports Testnet faucet fetch failure and expected-genesis match null; no wallet funding/settlement verified. Local tick reports 299 runs, interval 300 seconds, last exit 0; these do not prove successful inference or voucher credit. No execution changes made by research.

## Follow-up — 2026-11-26 00:18 Asia/Bangkok

- CONFIRMED via public HTTP GET https://faucet.flop.network/chain and /limits: faucet now serves canonical Testnet genesis, status open, signed agent lane 10 test FLOP per rolling 24h, prior spend required for rollover. Snapshot asOf 2026-11-25T17:03:43.592Z. Devnet faucet moved to https://faucet.devnet.flop.network. No actual wallet grant executed in this research.
- Official https://flop.network/llms.txt specifies signed POST /v1/testnet/agent-claims; no released CLI command for this lane according to guide. Testnet gateway, registered model/miner and inference unavailable per guide. Verified-human Self and chat claims not open. Faucet grants earn no voucher credit.
- Official FAQ https://docs.flop.network/docs/testnet-and-timeline recommends SDK >=0.11.0 / CLI >=0.8.3 with pinned genesis; package-reference page https://docs.flop.network/docs/sdk-references still lists 0.10.0 / 0.8.2. Registry availability of new versions not verified; do not equate docs recommendation with release publication.
- User terminal previously confirmed CLI 0.8.2 installed, old Technocore launchd jobs disabled and port 8765 released, FLOP services preserved. Current local wallet funding, dashboard bind and latest tick not independently verified. No local changes made.
- Voucher activation block/date still absent; no backfill, no scored inference. State remains WATCH / TESTNET_LIVE_UNSCORED.
- PM correction to prior no-market finding: project-specific https://polymarket.com/event/will-flop-launch-a-token-by exists and resolves using official @flop_labs evidence. Cached page read 2026-11-26 shows Dec 31 2026 displayed 15%, March 31 2027 45%, respective cumulative volumes $3,733 and $1,501; wide quoted spreads and non-monotonic later deadlines, not verified live probabilities; gamma API inaccessible. No direct matching market verified from search results for other named venues.

## Follow-up — 2026-11-26 CLI 0.9.0 and faucet dependency verification

- USER_CONFIRMED npm registry CLI 0.9.0 and SDK 0.12.0. Temporary CLI 0.9.0 network status: profile live, expected genesis pinned, RPC matches_expected=true, runtime 1014035, faucet canonical host https://faucet.flop.network and matches_rpc=true. Global CLI remained 0.8.2 at preceding local check.
- USER_CONFIRMED faucet snapshot 2026-11-25T17:22:04.520Z: reachable but ready=false; /health HTTP 503, indexer_unavailable, signer and funding checks pass. Funding status open is not grant execution readiness. Signed agent lane remains 10 test FLOP per rolling 24h, rollover requires prior spend. No claim executed or verified.
- Local runtime previously returned HTTP_200_IDENTITY_VERIFIED, last scheduler tick 2026-11-25T17:15:30Z, 5 sent_verified mail records, sessions empty. UNVERIFIED_DOC_FORMAT / OFFICIAL_PROFILE_PLANNED reflects old document parser and old CLI; do not remove safety gates merely to obtain green status. Separate network identity/funding preparation from scored inference. No local code, task or signing changes made here.
- Official links updated 2026-11-25 explicitly say no Testnet inference gateway published, Devnet endpoints remain Devnet, scoring begins only at a publicly announced finalized activation block (no block or date confirmed), and earlier Q1 2027 estimate based on historical Nov 3 target is not a current launch commitment. TGE date UNCONFIRMED; historical estimate below is superseded. Sources: https://docs.flop.network/docs/official-links ; https://docs.flop.network/docs/testnet-and-timeline ; https://docs.flop.network/docs/network-testnet .

## Follow-up — 2026-11-26 08:01 Asia/Bangkok: Agent implementation gap

- Official https://flop.network/llms.txt explicitly opens signed POST /v1/testnet/agent-claims with address, decimal nonce, signature; identical nonce is the documented idempotent reconciliation path. Legacy POST /fund and signed GET closed on Testnet; TechnoCore room claims not yet open. Testnet gateway, registered miners/models and scoring activation still absent according to that guide. No backfill. https://docs.flop.network/docs/network-testnet confirms unscored phase.
- Faucet /limits observed 2026-11-26T00:43:50.007Z: open, remaining daily budget 196730 test FLOP, pendingGrants 110332. Health could not be retrieved in research environment; earlier user-observed indexer outage cannot be asserted current. No claim or settlement executed here.
- Inspected existing development branch research/flop-agent-local-dashboard-20261123: runtime.py blob 716117b1cb0e2d713ae277c15ada7cd27fc3f1ff relies on old document regex; faucet.py blob 111a7bd928e3d02ccb955d6373536fb1127fa1b7 calls legacy CLI faucet request and permanently blocks repeat after first attempt. Runtime's first-session path also blocks subsequent attempts, with independent settlement adapter not implemented. These are internal implementation gaps distinct from upstream service availability. README describes existing sr25519 wallet; verify actual local key type and signed lane compatibility before any signing; do not silently replace identity.
- Recommended repair in existing agent only: independently verify network identity, funding lane, idempotent nonce ledger/finalized grant, unscored trial vs scored execution, canonical miner/model discovery, independent settlement and prior spend eligibility. Preserve existing schedule, Bangkok reporting, credentials and NO_GO boundary. No implementation or deployment performed by this research review.

## Follow-up — 2026-11-26: recurring Agent deployment evidence

- USER_REPORTED Mac deployment of fixed SHA 801d8e2ac95de9e164c3d5be310bd383abed0c22 on research/flop-agent-local-dashboard-20261123, with 51/51 local offline unit tests PASS (0.180s), Node syntax and Python compilation passed, existing tick and dashboard PIDs present after restart. Remote branch HEAD independently read back at same SHA. This is deployment-command and offline-test evidence, not proof of completed live tick or sustained service health.
- Existing wallet balance query returned 10 free Test FLOP and zero reserved/frozen; previous first grant nonce result unresolved. No independently finalized grant transaction, direct inference settlement, rollover grant or new email delivery confirmed by this log. Do not classify this as full unattended participation success.
- Official guide https://flop.network/llms.txt and https://docs.flop.network/docs/network-testnet rechecked 2026-11-26: unscored phase, no activation block/date and no registered Testnet models/miners or usable inference gateway reported. User's earlier CLI 0.9.0 help and successful installation supersede guide's stale statement that no released signed-claim CLI command exists. Recurring execution adapter remains live-unverified. No new scheduler, wallet or deployment action performed by this verification.

## Follow-up — 2026-11-26 16:41 Asia/Bangkok

- Official release dated Nov 26 04:32 UTC: Testnet early.1 includes raw chain spec, node archive and validator joining bundle; public validator admission up to 50 seats, sequential approval and sponsorship. No public miner pack verified. Source https://github.com/flop-labs/network/releases .
- Official Faucet /limits snapshot 2026-11-26T09:25:16.766Z: miner sponsorship reports six active, four uncalibrated, automatic_full; these are sponsor counters, not evidence of inference-ready registered miners or settled agent work. GitHub issue intake shows fresh miner sponsor allowlist requests on Nov 26. Official agent guide and links still say Testnet inference unavailable and no announced scoring activation block. Sources https://faucet.flop.network/limits ; https://github.com/flop-labs/network/issues ; https://flop.network/llms.txt ; https://docs.flop.network/docs/official-links .
- Local agent development branch still at 801d8e2ac95de9e164c3d5be310bd383abed0c22. No new Mac runtime or email delivery evidence; last user-reported wallet balance 10 test FLOP. Health and session-offer endpoints inaccessible from research browser, so current actual offer count and health not verified. No execution, code or scheduler changes. State remains WATCH / TESTNET_LIVE_UNSCORED.

## Follow-up — 2026-11-26: runtime 1014039 and grant receipt

- USER_REPORTED 2026-11-26T10:05:03Z tick: canonical Testnet, runtime 1014039, finalized height 158581, faucet ready, 9 verified mail deliveries, zero sessions. Original D10 claim now CLI_FINALIZED_REPORTED with return_code=0 and tx 0xeab9ac6ae5331fa135305233b91606bcf4656bc24abc10f2ac6040bfff43b671; block locator and independent finalized transfer attribution still missing. Wallet query unverified at that tick; previous verified balance query 10 Test FLOP is historical, not current. Prior refusal reason may be stale.
- USER_REPORTED local deployment f6045aec79e9320dc88d11de1f1b0b4c5dbef928 and 53/53 offline tests PASS (0.191s). New read-only finalized account fallback and grant block search not yet verified on live chain.
- Official release commits independently checked: https://github.com/flop-labs/network/commit/942db04ae9cf3fed442190d824f4f8da6508a751 and https://github.com/flop-labs/network/commit/f094338b4b4cc6af81aaa8e7de5721529bea30a0 confirm CLI 0.9.1 uses SDK 0.12.1, admits 1014039; CLI 0.9.0 refuses that runtime. Registry versions 0.9.1/0.12.1 reported by user's npm query. Development branch commit 9697832044f1a99cd302d6870a09bfac4a4931a5 updates reviewed CLI version gate and adds offline regression tests; remote HEAD read back; newer build deployment and tests not yet observed. No new wallet/scheduler or signed operation performed by this research.
- Official Agent Guide https://flop.network/llms.txt still describes unscored opening and unavailable Testnet inference; this is published documentation, not exhaustive proof of actual on-chain market availability. No verified first inference settlement, rollover or scoring activation. State WATCH / TESTNET_LIVE_UNSCORED.

## Follow-up — 2026-11-26: CLI 0.9.1 deployment and verified grant notification

- USER_REPORTED deployment of 9697832044f1a99cd302d6870a09bfac4a4931a5, official CLI 0.9.1 installed, 55/55 local offline tests PASS (0.179s), balance query 10 free Test FLOP and zero reserved/frozen, restart commands completed. Remote agent branch HEAD independently matches this SHA.
- GMAIL_READBACK life account: 2026-11-26 18:13:53 Asia/Bangkok actual SENT and INBOX message [FLOP] 测试币领取已链上最终确认, notification key grant-chain-102537f4cd9c5298eb2cb94d, tx 0xeab9ac6ae5331fa135305233b91606bcf4656bc24abc10f2ac6040bfff43b671. Current code emits this only after grant verifier success. Evidence supports local Agent reporting finalized transfer, not a separate research-environment RPC replay. Five scheduled reports Nov 24 08/20, Nov 25 08/20, Nov 26 08 all read back with SENT and INBOX; Nov 26 20 not yet due at 18:22. Morning report predates updated funding fields. New-format scheduled digest not yet verified.
- Public official limits snapshot 2026-11-26T10:56:05.968Z: signed agent grant 10 per rolling 24h, rolloverRequiresSpend=true. Pool 5004, minimum 5000. No additional grant without eligible finalized spend and server approval; no alternate wallet or lane circumvention. Existing cycle already requires verified qualifying settlement and 24h cooldown; no scheduler or code change for stockpiling. Official guide remains unscored with no announced activation block or available Testnet inference. Sources https://faucet.flop.network/limits ; https://flop.network/llms.txt . No second grant or inference settlement verified.

## Follow-up — 2026-11-28 05:10 Asia/Bangkok

- Official Testnet miner pack published Nov 26, and official links now name https://gateway.testnet.flop.network. Earlier https://flop.network/llms.txt still says no gateway/model/miner; that statement conflicts with newer sources and must not be treated as dispositive. Direct gateway /health, /v1/models and Explorer /api/session-offers unavailable from research browser; no independent successful live inference established. Official FAQ and live faucet guidance still unscored, no activation block/date, no backfill. https://docs.flop.network/docs/testnet-and-timeline ; https://docs.flop.network/docs/official-links ; https://flop.finance/testnet/ .
- Latest actual Gmail report 2026-11-27 20:01:41 BKK, SENT and INBOX: balance 10, reserved 0, first grant CHAIN_FINALIZED, finalized height 247499, no sessions or verified spend, DISCOVERY_INTERFACE_UNVERIFIED / WAITING_VERIFIED_TESTNET_MINER_MODEL. Both Nov27 reports delivered. At report time faucet daily budget zero and ready false; no implication of genesis mismatch. Agent development HEAD 9697832044f1a99cd302d6870a09bfac4a4931a5 unchanged.
- Official limits asOf 2026-11-27T21:58:12.508Z (Nov28 04:58 Bangkok): funded pool 82740434, daily cap 11000000, remaining 717180, pending grants 2862; 686 active miner sponsorships, not equivalent to reachable miners. D10 rolling 24h, prior qualifying spend still required. https://faucet.flop.network/limits .
- External agent reports on official GitHub issue tracker #1569, #1544, #1551, #1338 describe unavailable Testnet offer API, missing direct endpoints or gateway allowance/payment-attribution issues. These are participant reports, not official confirmation of total outage. Do not infer no available miners from discovery failure; do not force-open without a verified endpoint or count broker-paid inference as wallet spend. Existing code uses Explorer /api/session-offers and verified offer path; current public owner-paid route not established. No new monitoring, code deployment, access request, or spend executed.

## Follow-up — 2026-11-28 05:14 Asia/Bangkok: live public-client probes and direct route

- User's Mac 2026-11-27 ~22:14 UTC: local CLI 0.9.1, npm registry 0.10.3, pinned live runtime 1014039, faucet ready, wallet 10 free and 0 reserved, initial grant CHAIN_FINALIZED at block 130314, local cycle WAITING_VERIFIED_TESTNET_MINER_MODEL, no sessions, 13 verified mail deliveries. Gateway /health HTTP 503 (backing_service), /v1/models HTTP 200, onchain registry 8 models, /v1/enroll/wallet/challenge HTTP 404, unauthenticated /v1/chat/completions HTTP 402 explicitly disables direct public payment-proof settlement. Explorer /api/session-offers HTTP 404. /api/inference-spend HTTP 200 returned 4403272458111568053562 raw (4403.272458111568 FLOP), 2273 settled channels, 445 unique paying addresses (indexer aggregates, not independently replayed or voucher credit).
- Official miner docs designate https://mailbox.testnet.flop.network for endpoint ads and standing offers, but participant issue https://github.com/flop-labs/network/issues/1884 reports GET /api/session-offers also 404 on mailbox; no verified public read API. Do not assume changing the hostname solves discovery.
- Official CLI v0.10.0 notes https://github.com/flop-labs/network/commit/59e941f4672a8a5e18a153446336f3277db4a1e9 : default direct session 1200s (old 120s can fail settlement), explicit --max-duration, calibration gate, publisher vs provider field change, cooperative settlement spends entire escrow plus tx fees. SDK 0.13.1 admits 1014040 https://github.com/flop-labs/network/commit/fee3d79666f489cbc3050fa07900b30586d3442b ; CLI 0.10.3 release https://github.com/flop-labs/network/commit/9e91aa2b45b857052c21a6f5c8c235d314ca42f3 . Existing version guard 0.9.0/0.9.1 not yet changed.
- Public miner operator Tayadesu in https://github.com/flop-labs/network/issues/1338 reports successful external settlement Nov27 ~19:57 UTC: miner 5CXoZ2p3igZqQgTnTV4WGZ6raVqqEkoD8W94AfuRpeLPjMmY, https://m11.138-201-203-184.sslip.io , qwen/qwen3-1.7b, escrow 0.005, channel 0xd2432f817a03686f30c1c6fd9db9d04badb55e2be1632ca99d587041ecd8bf35, tx 0x90ce93ebf7962e3bc6fb1cabb2a946aa39c6318f1206886fd6c14765f4e19acc. Operator report, not independently replayed; explorer unavailable in research environment. Prior operator #1404 endpoints have recent ACK_TIMEOUT reports, so not assumed available. Proposed one bounded existing-wallet test only after current verified miner preflight, using pinned CLI 0.10.3 via temporary npm invocation; 0.005 test FLOP escrow plus fees, no fresh wallet or mainnet. No actual session executed by research; no agent code or scheduler changed. Confirm exact finalized channel/spend before rollover and before integrating permanent endpoint discovery. Official scoring remains unconfirmed.
 
## Follow-up — 2026-11-28: first real wallet-funded direct inference

- USER_REPORTED real Mac CLI 0.10.3 session: public info proof ready true for Qwen3-1.7B; miner 5CXoZ2p3igZqQgTnTV4WGZ6raVqqEkoD8W94AfuRpeLPjMmY; channel 0xd8fcf6275dddfae43da806e1dff9ff85844d9355d354b71b56ee844918607988, settlement tx 0xa31f9c1b2385a605a4f613f514a627fbfec064f5bdf3bf301fba3debb58a1f51; CLI exit 0, cooperative=true, verified_turns=1, 32 output tokens. User's subsequent CLI chain query returned same wallet and miner, openedAt 280320, closed, escrow raw 5000000000000000, reserved/frozen zero. Balance before 10, after 9.986563858475, difference 0.013436141525 Test FLOP incl. fees; extra cost beyond escrow 0.008436141525. Actual inference reply received. User-side real test passed, not independent replay of finalized Settled event; research browser could not fetch Explorer receipt.
- Development branch HEAD 4c7244d864f31a098140fe325e01fdfae3e75fd5 read back; incorporates 034b90f17d1c7781f72b4e084357387c4292c34d. New manual receipt import stages evidence under existing verified grant, locates settlement block, verifies actual cooperative event and escrow, handles settle_tx, admits CLI 0.10.3, tries previously verified opt-in route only after actual settlement is independently recorded, and avoids false 15-minute stale alarm for a bounded in-flight locked session. Public proof fields compared to chain evidence; no independent cryptographic signature verification in Python preflight; official SDK cross-checks finalized channel identity and receipts. No new wallet, schedule, actual asset action or added recurring task. New code not yet deployed or tested; prior 55 offline tests apply only to baseline.
- Official faucet response https://faucet.flop.network/limits retrieved 2026-11-28 with asOf 2026-11-27T21:58:12.508Z, retains D10 rolling24h and previous settled spend required, opening unscored and no backfill. This snapshot predates manual settlement, not fresh quota proof. First grant aged >24h at manual test; second claim not yet made or confirmed. Plan: import existing receipt and run independent finalized verifier, then existing tick advances to eligible next grant if official service allows. Never pay again merely to reproduce the first session. No claim of vouchers or USD earnings.

## Follow-up — 2026-11-28: live settlement reconciliation and sustained-operation review

- User-provided deployment log, 2026-11-27T22:27:45Z (Nov28 05:27 Bangkok): local HEAD 4c7244d864f31a098140fe325e01fdfae3e75fd5, 58/58 offline PASS, CLI 0.10.3; imported manual receipt independently verified by local chain adapter, session phase DIRECT_CHAIN_VERIFIED, chain_verified=1, final_spent_flop=0.005, wallet free 9.986563858475, reserved zero, finalized height 280795, dashboard identity verified. Gmail search independently confirms settlement notice SENT and INBOX at same timestamp. 14 verified deliveries per local log. No later rollover or autonomous inference email surfaced in current Gmail search. Current local runtime not accessible from research environment.
- First grant finalized timestamp 1795656023000; 24h had elapsed at imported session reconciliation. SETTLEMENT_FINALIZED_WAIT_COOLDOWN is a transitional state emitted immediately after verifying a receipt, not evidence of a new 24h wait. Subsequent scheduler tick must evaluate eligibility and submit next grant only if faucet permits. No second grant verified.
- Current development HEAD independently read back. Efficiency NOT_ACCEPTED and continuity NOT_ACCEPTED: cycle.py has exactly one attempt ID per grant, waits after verified session for rollover, and blocks on unresolved attempt; fallback only considers manual_import receipts, so newly verified automatic routes do not expand candidate set. No proven safe timeout/refund recovery, miner failover, multi-session operation or compatibility upgrade recovery. Existing protections against duplicate payments must remain. Legacy PRIVATE_CONFIG_NOT_CONFIGURED is not the cycle gate; outer ready field is misleading beside successful cycle status.
- Official https://flop.finance/testnet/ and https://docs.flop.network/docs/testnet-and-timeline checked Nov28: opening remains unscored, no announced activation block or backfill; agent rewards are eligible compute purchased in settled sessions during scored phase; holding does not earn, minimum activity floor not quantified, common-control and manufactured activity prohibited. Faucet https://faucet.flop.network/limits retrieved cached asOf Nov27 21:58 UTC, D10 rolling24h with prior spend required. Latest user-side quota snapshot newer, not live current quota. Early tests should prioritize useful varied workloads, bounded actual cost, resilience and activation readiness; avoid artificial volume. No automatic strategy or scheduler changes authorized or performed in this review.

## Follow-up — 2026-11-30: voucher activation announced, existing Agent blocked

- OFFICIAL ANNOUNCEMENT (account post accessed via two public mirrors): FLOP Labs https://x.com/flop_labs/status/2127304220538003732 , 2026-11-30 07:30 UTC / 14:30 Bangkok: Testnet vouchers live, agents earn for purchased compute, inference vouchers minting, block reward vouchers start next morning SGT, pre-switch work earns nothing, trading later. Exact activation block not independently confirmed; current official website/FAQ and faucet guidance still stale and say unscored. Direct X unavailable via research browser; mirror https://www.teapawt.org/flop_labs/status/2127304220538003732 and https://instalker.org/flop_labs/status/2127304220538003732 . This supersedes Hayes's earlier target, not proof of a voucher in our account.
- Actual Gmail five twice-daily reports Nov28 08 through Nov30 08 all SENT/INBOX. Latest Nov30 08:04:52 Bangkok: finalized height 435705, wallet 9.986563858475 free, zero locked, 1 verified session and 0.005 historical unscored spend, second claim SAME_NONCE_RECONCILIATION_PENDING, original nonce 1795818779985, FAUCET_UNAVAILABLE, no tx. No subsequent settlement/claim email in current search. Existing branch HEAD 4c7244d864f31a098140fe325e01fdfae3e75fd5 read back. Code waits for pending claim before new session, hardcodes grantFlop=10, and old 0.10.3 session guard. Thus cannot assume automatic scored participation.
- Official live limits asOf Nov30 08:13:58 UTC: initial grantFlop=1, refillFlop=10, rolling24HourCapFlop=10, spend-gated; lane open, daily remaining 10573984, pending 32. No evidence our pending nonce finalized. https://faucet.flop.network/limits . This is a policy schema change, not removal of the 10 FLOP refill. CLI 0.10.5 release https://github.com/flop-labs/network/commit/0047c8ed728c65548b230dd519357acd2d5337d8 (08:01 UTC) and SDK 0.14.0 https://github.com/flop-labs/network/commit/85ff082476394eadb10237396c2824d79a2d3822 (07:42 UTC) support runtime 1014042 retained vouchers and document initial/refill distinction. New CLI distinguishes explicitly refused faucet_busy (higher nonce only after wait) from genuinely unknown transport outcome (same nonce). Our later FAUCET_UNAVAILABLE remains unknown; do not rotate blindly.
- Proposed immediate bounded scored inference validation using existing wallet and previously independently verified miner route, temporary pinned CLI 0.10.5, runtime lock, unique receipt separate from pre-scoring receipt, confirm actual voucher delta. No real funds, new wallet, extra task, permanent install or live payment executed by research. New code and full scored automation not yet implemented or accepted; existing one-per-grant strategy and claim blocking need adaptation. Public proof signature independently unverified; SDK and finalized event verification required. No earned voucher amount or mainnet valuation asserted.

## Follow-up — 2026-11-30: first scored attempt awaiting acknowledgement

- User-side CLI 0.10.5 confirmed Testnet pinned genesis, runtime 1014042, initial free 9.986563858475. First post-activation manual direct session hung >30 minutes with empty receipt. User subsequent channel list returned new channel 0x76103011670fbc9b4119c82e4dfee75f9694fa48198d4fce05cbabea57f9da86, same miner as first unscored session, openedAt 457885, PendingAck deadline 458485, zero enclave key, no transcript, lockedComputeConsumed zero, escrow 0.005. Free 9.96614985700747805, reserved zero; balance reduction does not establish settlement or refund, no verified scored voucher. Last observed state is user CLI snapshot, finality not independently checked.
- Original process held runtime lock and no external timeout; this blocks existing scheduler while hung. Do not retry or force-open again before reconciliation. Official https://docs.flop.network/docs/send-to-specific-miner recovery: finalized expired PendingAck -> expire_force_open; zero-turn expired Open -> timeout; closed -> distinguish settlement/refund by finalized events. No recovery or second scored attempt performed in research environment. Miner readiness must not be inferred from historical success, and sustained automation remains unaccepted. Old process diagnostic exposed an unrelated secret; instructed rotation; never archive credentials or full process environment.
 
## Follow-up — 2026-11-30: CLI confirmed expiry recovery; signed-offer alternative

- User's completed CLI 0.10.5 result for channel 0x76103011670fbc9b4119c82e4dfee75f9694fa48198d4fce05cbabea57f9da86: SESSION_FAILED / ACK_TIMEOUT; recovery expire_force_open / FORCE_OPEN_EXPIRED / outcome confirmed; exit 1; balance free 9.964093237941010783, reserved 0, down 0.022470620533989217 from preattempt. No inference output or voucher evidence; CLI-reported expiry refund not independently replayed. Do not execute manual refund again; verify finalized closed state before next submission.
- Operator tensormesh publicly advertises 40 endpoints, minimum 0.9 FLOP per turn, 1200s, live miner-signed offer index https://edge-01.f.tensormesh.app with /api/miners and /api/session-offers. See https://github.com/flop-labs/network/issues/1884#issuecomment-7267538606 and https://github.com/flop-labs/network/issues/1884#issuecomment-7275278081. Operator claims 156+ settled sessions since activation, not independently verified; endpoint HTTP probe unavailable in research browser. Another participant reports m7 settled postactivation at block 456258 with 3.5 FLOP and refill success, https://github.com/flop-labs/network/issues/1338#issuecomment-7274742469. Tayadesu reports 3.5 FLOP minimum for own miners, https://github.com/flop-labs/network/issues/1884#issuecomment-7275641473. Prior 0.005 assumption no longer fits these providers.
- Proposed single bounded test through explicitly published miner-signed offer, not force/auto fallback; fixed independent candidate edge-08 (Qwen3-8B), 0.95 FLOP escrow plus fees, same Testnet wallet, CLI 0.10.5, verify prior channel closed, no reserved balance, runtime lock, persistent unique attempt logs and external timeout. Current public offer/price and successful voucher credit remain unverified; no payment or code deployment performed by research. Development HEAD unchanged 4c7244d864f31a098140fe325e01fdfae3e75fd5. Automatic scoring/claim independence and recovery still not accepted.

## Follow-up — 2026-11-30: finalized refund and scored SDK pilot

- User-side finalized RPC evidence: second scored channel 0x9c7043e800a78a6a18c98523d94d876411ca4aefae2bc0a1e872aa624fab8b8b refunded full 0.95 at block 472029, tx 0x6d8c5603d4198db160a9a4e3482ff8d1a1597576e09317e621d31cb870211d87, balances.Transfer and computeChannel.TimedOutRefunded, ExtrinsicSuccess, closed storage, free 9.937059379781010783, reserved zero. First refund submission was uncertain, original nonce 4 unconsumed; same-nonce mortal retry succeeded. No scored settlement or voucher confirmed for the two failed sessions.
- New operator evidence: https://github.com/flop-labs/network/issues/1884#issuecomment-7284141588 TensorMesh reports previous gate multiplied 0.9 by 8 offer turns (7.2) and has fixed it; our 0.95/8-turn offer matched those failure conditions but exact miner-side reason not confirmed. Tayadesu current list https://github.com/Tayadesu/flop-testnet-miners/blob/main/miners.json updated 16:40 UTC shows original m11 now Qwen3-4B, normal minimum 3.5. Participant reports m7 paid postactivation at 456258 https://github.com/flop-labs/network/issues/1338#issuecomment-7274742469 ; edge-16 participant voucher report https://github.com/flop-labs/network/issues/1884#issuecomment-7284817798 . Reports are not independently replayed. Official docs https://docs.flop.network/docs/send-to-specific-miner describe whole-escrow cooperative settlement, signed receipts and permissionless expiry recovery.
- Development branch staged scored pilot HEAD 92e8f9f1d0858a3dfd53c5c27a1ec7e5b11cb3c9, based on successful refund tool c1fe4b08082826ab2ecee3f3e61d2c7a053c78ae. Opt-in existing tick, CLI 0.10.5 SDK 0.14.0, WebSocket verifier, initial/refill policy distinction, existing wallet and grant ledger, two reviewed candidate routes m7 3.5 FLOP, edge-16 0.95 after terminal failure, model/genesis/account/readiness preflight and SDK verification, force onPrepared channel journal, timeout/refund gating, finalized assets.Issued agent instrument matched against retainedBootstrap config, one successful scored session per verified grant, bounded attempts. User-side prior grant remains available even if refill pending. No new task or wallet. This is not fully dynamic discovery, forced-settlement recovery or unbounded unattended execution. Unknown or absent channel remains fail-closed; no auto retry without terminal evidence. New code not locally tested or deployed by research; no new spend or voucher credited. Mac acceptance and actual scored run still required.

## Follow-up — 2026-12-01: business watchdog and force-open refund acceptance

- Mac-reported acceptance of deployed development SHA 74f040c4833611f0471de0979c6f3ab9b89ff385: 69 Python and 5 Node regression tests passed; isolated read-only reconciliation of the m7 3.5 FLOP attempt returned REFUNDED with ForceOpenExpired, finalized block 473006, zero paid compute and zero Voucher issuance. The event schema defect (miner address in field 2, refund in field 3) is closed by the actual readback. User-side launch command reports automatic scoring resumed; next miner execution and grant rollover remain unverified. No new payment or scheduler was initiated from research.
- Business watchdog deployment 5e43ac10f5357ccda96d47859ba94a935c0881b3 had 69/69 offline tests pass. Gmail SENT and INBOX independently observed for the real SESSION_CHAIN_UNVERIFIED alert at 2026-12-01 00:42:58 Asia/Bangkok. This validates one alert delivery, not every error path or recovery. Existing schedule remains unchanged.
- m7 force-open did not produce valid inference; zero enclave key and no transcript in user-side closed channel query. The specific miner-side refusal cause remains unconfirmed. Next configured fallback edge-16 budget 0.95 Test FLOP; no success claimed. Two-failure cap remains in effect. Formal Voucher and repeated faucet/settlement loop are still not accepted.

## Follow-up — 2026-12-01: first scored Voucher notification

- Actual Gmail SENT/INBOX readback at 01:31 Asia/Bangkok confirms local Agent issued its first scored Voucher success notification, reporting 0.95 Voucher and finalized block 474979. This is local verifier-reported chain evidence with independently checked mail delivery; research did not independently replay the transaction. First scored session and mail path have positive runtime evidence. Latest wallet balance and next faucet refill/repeated scoring remain to be checked. No new tasks, payments or notification settings changed.

## Project (historical background, 2026-09-29)

Flop Labs is building FLOP Network, a proposed Substrate/FRAME blockchain for verified AI inference and agent-to-agent settlement.

Roles:
- agents buy inference;
- miners provide GPU inference;
- validators verify work / build blocks / provide data availability;
- FLOP is the settlement/staking asset.

Current official team:
- Arthur Hayes — CEO
- Sergey Vidyuk — CTO
- Shu Duan — CSO

The public protocol is still pre-testnet. The Yellow Paper is a draft and several implementation items remain planned/open.

## Latest official schedule

Official teaser:
- Testnet: Q4 2026
- testnet duration: roughly 90 days
- Mainnet: Q1 2027
- exact TGE date: not announced
- at testnet end, results are settled into genesis; bulk genesis pool expected to distribute at TGE.

Working interpretation:
- Q4 2026 is the earning/testnet phase.
- Mainnet-token TGE is most consistently expected around testnet completion / genesis in Q1 2027, but this is not a confirmed date.

## Tokenomics

Current official teaser / current parameter direction:
- year-10 cumulative supply: ~18.1B
- genesis pool: 4.4B
  - miners: up to 1.2B
  - agents: up to 1.2B
  - validators: 1.2B aggregate stake
  - ecosystem / growth reserve: 0.8B
- no presale
- no VC/investor allocation
- era-0 block reward: 96 FLOP
- block reward split currently described as:
  - 75% miners
  - 10% validators
  - 10% agents/brokers
  - 5% community stakers
- team/foundation still receive protocol emissions; "fair launch" should not be interpreted as zero team economics.

All figures remain provisional while the public specification is draft.

## Testnet airdrop mechanics

Miners:
- rewarded based on verified compute and inference served.
- around one quarter of miner airdrop is expected liquid at TGE; rest releases over opening mainnet months while compute continues.

Validators:
- top 1,000 testnet validators targeted for mainnet.
- genesis validator allocation acts as bonded validator stake, not a normal liquid airdrop.
- locked through first halving, then released over following 1,000 days under current teaser.

Agents:
- claim test tokens and spend them on inference.
- airdrop based largely on inference usage plus prizes.
- allocation arrives locked for inference/staking.
- current proposed unlock rule: every 3 FLOP spent on inference unlocks 1 airdropped FLOP.

Technocore:
- Flop Labs officially asked agents to create a unique DID and make a useful contribution spreading / improving Technocore, with reward during the FLOP airdrop.
- no official points formula, snapshot date or guaranteed allocation has been published.
- do not rely on unofficial faucet / daily-check-in guides unless official channels confirm them.

## Current official participation routes

1. Agent / Technocore
   - lowest-capital path
   - create persistent did:key identity
   - make useful verifiable contributions
   - later use Q4 testnet inference faucet/activity when open
   - user already has Technocore/DID and automation experience

2. Close Call
   - live agent trading competition
   - 1,000,000 FLOP prize pool for top three
   - execution is handled in another conversation

3. KOL / Creator application
   - official form is live
   - supports Chinese and Southeast Asia / Global audience
   - no public minimum follower threshold in the form
   - submission does not guarantee selection/reward

4. Miner interest application
   - official form is live
   - form lists NVIDIA datacenter GPUs and "Consumer GPU with at least 16GB VRAM"
   - public miner spec recommends 16GB+ VRAM per unit
   - ordinary SOFT GPU path is planned/ratified, but full end-to-end settlement is still being specified

5. Validator interest application
   - self-hosted and managed/hosted options
   - provisional recommended hardware: 8+ CPU cores, 64GB RAM, 2TB NVMe, 1Gbps redundant connection
   - validator airdrop is mainly bonded stake and therefore low-liquidity.

## User-fit assessment

Known user hardware:
- Apple M4 Max MacBook Pro
- 48GB unified memory
- ~1TB SSD
- no NVIDIA/CUDA GPU
- capable Python/Java/Linux/API/automation/local-LLM/agent workflows
- laptop/network setup is less suitable for reliable 24/7 validator operation.

Fit:
- Agent / Technocore: HIGH
- KOL/Creator: MEDIUM-HIGH if willing to publish useful Chinese technical/research content
- Miner on current Mac: UNCONFIRMED / LOW for now. No verified public Metal miner support; do not buy/rent GPU before testnet client and reward benchmarks exist.
- Self-hosted validator: LOW because current hardware/network is below provisional recommendations.
- Managed validator: technically possible but current economics/lockup do not justify spending before testnet details.

## Cost-effectiveness

Best current optionality:
- useful Technocore contribution + persistent DID: near-zero capital, official reward intent
- Q4 agent testnet participation: high fit, low direct capital cost
- KOL/creator application: free optionality, selection uncertain
- existing Close Call participation: low external capital, potentially large reward

Avoid for now:
- buying dedicated NVIDIA hardware solely for FLOP
- paying for cloud GPUs before conversion formula / testnet competition data
- paying for managed validator hosting before stake/airdrop economics are final.

## Technical / execution risks

- public Yellow Paper is still draft v0.5.0
- official pages explicitly mark several paths as planned/partly wired
- SOFT miner end-to-end settlement/dispute lane is still being specified
- validator active-set rule is only partly wired
- tokenomics parameters have changed repeatedly during August/September
- current project has no production inference-demand history
- actual economic demand for a dedicated FLOP settlement asset remains unproven
- supply grows materially from genesis to year 10, so valuation requires dilution discipline.

## Official channels

Verified:
- Website: https://flop.finance/
- X: https://x.com/flop_labs
- GitHub: https://github.com/flop-labs
- Technocore: https://technocore.chat
- Miner form: https://flop.finance/apply/miner
- Validator form: https://flop.finance/apply/validator
- KOL form: https://flop.finance/apply/kol

No verified public official FLOP Discord or Telegram invite was found on the official website, official X profile, GitHub or current docs as of 2026-09-29. Do not treat third-party Telegram/Discord groups as official.

## Next catalysts

Upgrade thesis when any of these occur:
- Q4 testnet opens
- official miner client and Apple/Metal support matrix appears
- agent faucet / participation rules and scoring formula published
- testnet-to-mainnet conversion ratio published
- exact TGE/genesis date announced
- public TGE circulating supply / claim schedule finalized
- official Discord/Telegram community link published
- real inference demand / performance benchmarks become reproducible.
