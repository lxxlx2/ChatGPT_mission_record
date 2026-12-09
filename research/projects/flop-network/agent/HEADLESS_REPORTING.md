# Headless reporting deployment

This branch is isolated from the original working FLOP agent. It adds one macOS LaunchAgent for consolidated reports of already-existing local Agent data directories, without a dashboard. Reports are historical cached observations, not independent live RPC verification. The original runtime and normal official faucet/inference functions are unmodified. No wallet creation, batch claiming, fleet execution, or transfer of wallet keys is implemented.

Requirements: existing Python 3, repository source at a stable path, existing authorized Gmail OAuth file, and existing local Agent record directories. Each directory needs agent-identity.json and monitor.sqlite3. Keep wallet secrets and OAuth credentials outside Git. A separate server only sees records actually available there, not another Mac's live SQLite automatically.

Run tests:
    python3 -m unittest -v test_fleet_report test_fleet_notify
Preview:
    python3 fleet_report.py --detail /path/to/existing/agent-data
Install reporting job:
    python3 fleet_notify.py install --oauth /path/to/existing/oauth.json /path/to/existing/agent-data

One digest per Bangkok 08/20 slot (latest slot on startup), one grouped notification when a new incident class appears, no message for changing counts alone, normal states silent between digests. Uses existing mail outbox and Sent readback. Does not suppress emails emitted by other existing Agent processes; do not deploy overlapping report services without coordinating existing senders. No automatic multi-host record replication. Installation and actual delivery must be checked on target Mac. No real deployment performed by assistant.
