# Existing-wallet local backup (2026-12-09)

Use the installed official CLI's Polkadot dependencies to export existing dedicated sr25519 Testnet wallets. No wallet generation or faucet calls, no scheduler changes. The export is private local plaintext and includes the original encrypted JSON for recovery; do not upload, paste, or sync this file. The 64-byte sr25519 expanded secret is not an EVM private key or necessarily a recoverable mnemonic. Retain the original password separately. The command is:

    umask 077
    node wallet_backup.cjs "$(command -v flop)"

Optional arguments after the CLI path are directories of existing dedicated wallets, only if already owned by the operator. Local public identity and key are checked, a local sign/verify challenge verifies the recovered pair, and duplicate public keys are rejected. No private key is printed to stdout. Unit test uses fake crypto/keys; real installed dependency resolution and actual recovery require Mac execution.

Multi-instance audit: agent.py and mail.py already support FLOP_AGENT_DATA_DIR; scored_session.cjs and recover_channel.cjs resolve HOME/.local/share/flop-agent directly, and daily_status.py also hardcodes the default directory. scored.py child filters its environment. This is not a working multi-instance executor. Existing runtime, dashboard, jobs and wallet are unchanged. Official testnet rules https://flop.finance/testnet/ §06 aggregate common-control wallets; official FAQ https://docs.flop.network/docs/verification-and-security allows genuine multi-agent ownership. No mass wallet/faucet farming or account-limit evasion deployed; no claims about additional reward eligibility.
