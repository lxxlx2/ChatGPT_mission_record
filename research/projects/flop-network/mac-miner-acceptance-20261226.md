# FLOP Testnet Apple Silicon Miner — 2026-12-26
Status: LOCAL_MODEL_QUALIFIED; PUBLIC_TUNNEL_AUTH_PENDING; NOT_REGISTERED; NO_REWARD. This is a sanitized research/acceptance record; wallet identity, endpoint hostname, auth tokens, personal paths and passwords are not recorded in this public repository.

## Official release and actual hardware
- Official pack: https://flop.network/releases/cli/miner-pack-testnet-20261226-v0.1.885/README.md (runtime 1014058, worker 0.1.885). SHA256 confirmed: `1f3b00592c9b9714d5a09c26d28e5345f174c0b9ce44790f3e00613c21c92d23`.
- 128 GB is the default Qwen4 requirement only, not a universal Mac floor. Official smaller registered models now supported.
- Existing M4 Max 48 GiB machine, macOS 27.3.1, prior local MLX calibration 12.8 TFLOPS on Dec15. Current MLX recommended working set 37.44 GiB.
- Reused original BF16 Qwen/Qwen3-1.7B checkpoint (~4.06 GB weights), revision `70d244cc86ccca08cf5af4e1e306ecf908b1ad5e`, root `0x263622e42364eb7f21c7442027822c67cb37bb424232eff0803a0e9394e7d087`, policy `0x863c99fbfccf08487842655a10f1994e3c5f1f6f70f0fc9370285d7f912d8d9f`. Official live route confirmed.
- Isolated pinned Python 3.12, MLX 0.33.0, official MLX-LM revision; reused original model without modifying the Agent. Node 26.15.1 installed for the miner; Agent retains Node 24.18.0.

## Real official acceptance
2026-12-26T15:38:43Z: official `mlx_service.py --check` returned exit 0, event `qualified`, model Qwen3-1.7B, full 40,960-token window in **28.2 seconds** under official 120-second threshold. Entire check 45.82s. No signer, paid session, service or port remained. Agent dashboard independently returned health response. Local-only acceptance is not chain-funded capacity or a settled miner reward.

## Public endpoint and actual blockers
- Official docs https://docs.flop.network/docs/run-miner?network=testnet require stable publicly reachable HTTPS forwarding only to localhost worker port 8645, never backend 8000. Reviewed sponsorship applies to Mac. Existing hardware and model sufficient for the local official check but this exact release has no prior verified small-Mac serving history.
- Free ngrok account authorized and stable dev domain assigned. CLI 3.39.17 installed. Owner configured the local token. The first temporary empty-response public connection attempt at 15:46Z was rejected by ngrok with ERR_NGROK_105 (invalid authtoken format); stopped and released 8645 and 4040. No live miner or public personal service exposure. Recopy genuine token before a new controlled check.
- General sponsor automatic_full at 15:36:26Z; separate Mac review still required. No miner key/account, grant, on-chain registration, cap, actual independent work or reward yet. Next: verify actual HTTPS, create separate local miner account with protected key material, obtain reviewed sponsorship, execute official calibration/worker setup, verify incoming independently paid work and finalized voucher records. Do not start permanent proxy/worker before prerequisites.

## Rewards
Official https://docs.flop.network/docs/testnet-vouchers (Dec17) has three separate instruments: Agent, MinerInferenceFee, MinerBlockReward. Inference tariff caps at verified G_n × 0.00000002; miner receives at most tariff net of inference fees, 85% current spot split. Same-account channels mint no inference vouchers. Free-broker-associated Agent and miner inference vouchers are excluded from distribution. Verified independent paid work and eligible block rewards are separate. Miner block vouchers are not tariff capped and miner allocation has 25% liquidity at claim under current terms, balance earns-to-unlock; conversion depends on final campaign rules. No earnings or market value guarantee.

## 22:47 ICT provisioning checkpoint
- Separate local-only miner account created using official account tool; signer and encrypted keystore permissions 0600, random encryption password in Mac Keychain; no public address or secret recorded here. No registration or spend. This supersedes earlier no-local-account statement only.
- Official checkpoint layout populated with APFS cloned original files (12 matching file entries); official Python 3.12 venv exact pinned packages installed from cache. No runtime process started.
- ngrok authentication issue remains pending owner recopy; no permanent tunnel or miner started. Next: verify HTTPS then request reviewed sponsorship via official route and await admission approval.

## 22:50 ICT — free HTTPS VERIFIED
Owner configured correct official authtoken. Temporary controlled test of assigned fixed free HTTPS domain returned expected HTTP401 from loopback 8645, ngrok stayed online. Stopped probe and tunnel immediately, verified 8645/4040 released. No secrets or hostname in this public record. Public transport setup proved usable; miner still not registered or serving. Next official local GPU probe and sponsor lane.

## 22:53 ICT — GPU measurement and first official sponsorship
- Current official 0.1.885 gpu-probe local result verified_locally, exit0, Apple M4 Max, 346 steps, 55.848 seconds, 13.6 TFLOPS, worst row error0.001692926; success. The test signs no capacity or registration. Prior probe 12.8 TFLOPS.
- Actual single official sponsor-request on independent local miner returned HTTP503 sponsor_rpc_budget / retry_later, retryAfterSeconds300. Provider explicitly says nothing reserved/sent; no registration or stake. Wait at least 300 seconds and retry same account once only (not a loop). No active public tunnel or serving worker.

## 22:58 ICT — one authorized sponsorship retry
404 status explicitly "no sponsorship" before retry, prior receipt confirmed no reserve/send. After more than 300 seconds, repeated official sponsor request once using the same existing account. HTTP429 `auto_miner_cap_full`: 200 uncalibrated limit, new miner would be 201; retryAfterSeconds3600, provider explicitly confirms nothing reserved or sent. No further automated POST; no new key, no chain bond, no worker or permanent endpoint. Mac-specific review/operator grant remains possible; prepare a public access request for owner approval, without posting private details in this repository.

## 22:59 ICT — official review request submitted
Owner explicitly approved publication of the public miner address, stable HTTPS hostname, device and local test/result details to the official issue tracker. Single official [access request #4536](https://github.com/flop-labs/network/issues/4536) opened and verified open. No credentials published. Wait for official review; no further automated sponsor POSTs, no permanent endpoint/worker while grant pending. The linked official issue is the sole location of the approved public identity/host; they are not duplicated here.

## 2026-12-27 11:32 ICT — review follow-up
- Official issue #4536 still open, 0 comments; no operator approval or grant verified. Latest direct `/limits` receipt 04:31:53Z: automatic lane open, 108/200 uncalibrated, 4,182/5,712 daily new sponsorships used. The general lane is not evidence of Mac-specific approval: the checksum-verified 0.1.885 pack still explicitly requires reviewed Mac sponsorship. The release README still reports no verified smaller-model Mac serving installation.
- Address-specific sponsorship status GET could not be verified (HTTP404 without a confirmed status payload). No new sponsor POST, signing, registration, worker, tunnel, or paid service. Continue review watch; no reward or paid independent work confirmed.
