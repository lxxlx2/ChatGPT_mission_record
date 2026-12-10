# Crypto Monitoring Tasks

Updated: 2026-12-10

This page is the human-readable index for the three currently enabled monitoring systems. The separate $300 Mission reference below is retained for navigation only; its state and rules are not modified here. Actual task readback on Dec10 is authoritative for these schedules.


## Replication and handoff

[Three-monitor handoff and replication manual (Chinese)](THREE_MONITORS_HANDOFF.md) — source-file inventory, portable task templates, historical regressions, privacy boundaries and actual production acceptance status. Read before setting up an independent copy; do not inherit original account data or assume automatic execution is healthy.

## Crypto Daily

Task: `Crypto 每日情报`

Schedule:
- 00/03/06/08/09/10/11/12/16/20:20 Asia/Bangkok;
- 08:20 prebuild, 09:20 formal daily delivery;
- 10:20 / 11:20 original recovery windows when needed.

Operational root:
- `crypto-daily/`

Runtime authority:
- `crypto-daily/AUTOMATION_RUNTIME.md`

Primary outputs:
- `crypto-daily/research/`
- `crypto-daily/reports/`
- `crypto-daily/runs/`

## US Stock Daily

Task: `美股每日晨报`

Schedule: 05:40/06:40 prebuild, 07:40 publish, 08:40 recovery Asia/Bangkok.

Runtime: `us-stock-daily/AUTOMATION_RUNTIME.md`; reports, pending and runs remain at their existing paths.

## Airdrop / TGE

Task: `全项目空投与TGE监控`

Schedule:
- hourly at HH:00 Asia/Bangkok, original hour modulo four; 28 active registered entries (8/6/7/7), no fixed urgent member.

Operational root:
- `airdrop-tge-monitor/`

Runtime authority:
- `airdrop-tge-monitor/AUTOMATION_RUNTIME.md`

Primary outputs:
- urgent + registry shard checks;
- event reports only when action is verified;
- `airdrop-tge-monitor/runs/` append-only audit.

## $300 Crypto Mission

Task: `$300 Crypto资产状态监控`

Schedule:
- hourly at :29 Asia/Bangkok;
- 19:29 same task also produces the Monster factual daily summary.

Operational root:
- `crypto-300-profit-mission/`

Runtime authority:
- `crypto-300-profit-mission/AUTOMATION_RUNTIME.md`

Primary current-state files:
- `portfolio/current.md`
- `performance/current.md`
- `state/latest.md`
- `health/current.md`
- `positions/`
- `watchlists/`
- `runs/`

## Reliability rule

A scheduler timestamp alone is not success.

Current audit convention:
- mandatory: `HHMMSS-final.md`
- historical/best-effort: `HHMMSS-start.md`

The automatic path no longer requires a start marker because that write was an unnecessary failure point.

A terminal final with verified business evidence is required. A partial/in-progress final or scheduler completed flag alone is not proof of success. Official daily delivery also requires real Gmail Sent readback, exact canonical body equality after removing only the leading YAML metadata, and all original acceptance gates.

No repository cleanup may silently move these authority/runtime paths.


## Notification policy

Canonical notification/silence rules:
- `docs/MONITORING/NOTIFICATION_POLICY.md`

For Crypto Daily, US Stock Daily and Airdrop/TGE, all task outcomes must be silent in ChatGPT; infrastructure failure and health audits are Git-only. Only the authorized daily/monthly reports and qualifying new material investment-rights events go to Gmail. See canonical NOTIFICATION_POLICY.md. Platform result routing is separate and not exposed by the current task management interface. Separate $300 Mission policy is unchanged.
