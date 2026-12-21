# Frank buy USD evidence (local, read-only)

The Dashboard can read a trusted operator's `frank-buy-usd-evidence.json` from its existing control directory. The file is optional. Do not commit it, raw responses, or wallet data. Keep the existing version 1 `records` for exact trade-bound evidence unchanged.

The buy page automatically requests missing conversion evidence for displayed, admitted buys with proven payment. The Dashboard starts the local worker only for an opted-in same-origin buy-list read. A read without the USD refresh header uses the local evidence and cache. The worker sends only the payment asset and exact UTC second to the existing Kraken public endpoint. It stores the verified request URL, digest, and raw response in the private control directory. Pending and durable observations are reused across buys for the same asset and second. At most 30 distinct observations may be outstanding across concurrent page reads, including the active request. Unqueued observations can be admitted on a later opted-in read, in the order the buys appear on that page; no quote is synthesized if the queue stays full. A response with no same-second trade, conflicting prices, or a saturated window leaves the estimate empty. Temporary failures can be retried on a later opted-in read, with source cooldown for rate limits. This work runs in the Dashboard process and does not access Solana RPC or change the signal ledger or delivery rules. Supplied evidence takes priority over automatic observations.

Version 2 keeps the same `records` and adds `captures`. Each capture contains:

- `asset`: `SOL`, `USDC`, or `USDT`. WSOL is only treated as SOL when the signed trade's quote proof already normalizes it to SOL.
- `block_time`: integer Unix seconds, used to select the exact UTC second of the admitted buy.
- `source_url`: the actual Kraken Spot PostTrade request URL, matching the exact asset/USD and one-second interval returned by `mission_agent.signals.historical_usd_tick.capture_url(asset, block_time)`.
- `raw_base64` and `source_sha256`: standard Base64 and lowercase SHA-256 of the same locally retained unmodified response bytes.

Record only genuine complete responses. The hash checks consistency, not exchange authenticity; the operator remains responsible for provenance. Do not pass private wallet/transaction identifiers to an exchange. One observation can serve signed buys in the same asset and second, but is used only for an admitted buy with attributable payment. Empty, saturated, mismatched, duplicate or disagreeing captures are not priced. Neither nearby ticks nor a stablecoin peg is a fallback. The entire file remains capped at 4 MiB. Use a private file and publish a replacement atomically if updating live staging.

The exact USD fields remain null for market conversions. The [display standard](../../../docs/frank-functional/FRANK_DISPLAY_STANDARD_20261221.md) requires a plain USD amount with the same-second conversion and original payment available in the details. The deployed version at the time of the audit still prefixes converted amounts with an approximation sign. No captures are supplied by default. This path does not demonstrate real source availability or coverage for any historical window.

To package saved receipts offline from the local-agent directory, use
`python -m scripts.frank_build_usd_evidence --output <new-private-json> --receipt SOL <unix-second> '<actual-request-url>' <local-raw-response>`.
Repeat `--receipt` for distinct asset/second pairs, and optionally pass `--legacy`
to carry forward an existing version 1 file. This checks inputs and creates a new
owner-only file, without calling Kraken, opening the ledger, activating the
Dashboard, or replacing a deployed sidecar. Exact legacy JSON decimals are
preserved as decimal strings.
