# Multi-wallet reporting (read-only, 2026-12-09)

Scope: aggregate already-existing Testnet agent directories under one owner; does not create identities, claim funds, submit inference, sign, send emails, install jobs or change the existing dashboard. Reads only public identity and SQLite/journal state. No wallet secrets accessed. Cached balances/vouchers are labelled historical; unknown coverage and duplicate addresses are explicit.

Run from this agent source directory:

    python3 -m unittest -v test_fleet_report.py
    python3 fleet_report.py --detail

Additional existing agent data directories may be passed as positional arguments. The output is a consolidated Chinese mail-body preview. Grouped statuses replace one message per instance. A future authorized delivery integration should reuse one existing mail outbox with Sent readback, Bangkok 08:00/20:00 summaries and a persisted deduplication key for shared incidents; no extra per-wallet mail jobs. This commit does not implement or enable delivery. Dashboard unchanged. 100-record test uses synthetic local databases, not live wallets or workloads.

Existing runtime multi-instance path mismatch remains unresolved; this tool is not a fleet executor. No new wallet/claim fleet is deployed. Official common-control scoring: https://flop.finance/testnet/ ; open clarification: https://github.com/flop-labs/network/issues/3266 .
