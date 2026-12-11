# X Research Gateway P0 static review and release blockers

Date: 2026-12-12 ICT.
Reviewed Mission commit: 99588f63c251448c807ad28b4d7d7aaf9d52a358.
Upstream source blob: 94594957ada6a1f3dc200a8cd541296ff5b17b35 (pinned upstream commit 50907f23caec80071c0a43b69c78ad2e60295297).
Mission fixture blob: 0d7b885079167dce642882b3f147a0c8683b0d5d.
Disposition: UPSTREAM_DIRECT_EXECUTION_NO_GO / ISOLATED_ADAPTER_CONDITIONAL_GO / P0_PARTIAL / PRODUCTION_NO_GO.
This is a GPT static design/source review, not an independent Codex/Claude approval, complete security audit, exploit reproduction, CI or Mac execution. It supplements the existing integration plan and kickoff evidence. No runtime change authorized.

## Evidence and scope

Re-read exact branch head, AGENTS.md, DEVELOPMENT_RULES.md, integration-plan introduction, kickoff report, complete 95-line fixture, and full upstream script into connector context; inspected function inventory and selected relevant implementation ranges. Scope is the candidate integration safety and evidence contract, not a claim of exhaustive review of every upstream path. Findings below are integration blockers/risk classifications, not claims of exploitable upstream CVEs. Existing 8/8 offline result and DNS failure are historical kickoff evidence, not rerun here. No upstream execution, API invocation, installation, account registration, external command, cost or production side effect in this review.

## Findings and required corrective action

Source paths relative to Mission root:
U = third_party/muse-xkit/upstream/scripts/xkit.py
F = crypto-300-profit-mission/tools/x-research-gateway/fxembed_fixture.py
Read source links pinned to reviewed SHA in repository.

| ID | Priority | Evidence | Required disposition |
|---|---|---|---|
| R01 | P1 | U 693–699, 2486–2534, 3004–3014: local Grok detection and optional authenticated search/Weir invocation. | Do not inherit CLI discovery or authenticated fallback. No credential-bearing process, inherited HOME/session, quota consumption, or external tool execution. |
| R02 | P1 | U 1161–1195, 2989–2995: SearXNG resolution may start a local service. | Exclude autostart and local service discovery from no-key MVP. Explicit operator-approved endpoints only in later phases. |
| R03 | P1 | U 285–310, 2930–2959: several network paths depend on proxy/challenge handling; documentation and consent do not establish provider permission. | Exclude restriction-circumvention paths; use only documented permitted access, fixed allowlisted hosts and normal limits. On denied/rate-limited access stop or defer within existing approved scope. Provider terms review remains incomplete. |
| R04 | P1 | U 256–265, 547–634, 2379–2401, 2472–2534: local per-call deadlines, multi-page retries, search wait and later fallbacks do not implement the planned single consumer wall-clock budget. | Enforce one monotonic end-to-end deadline, global result/byte/request/concurrency limits, cancellation, bounded cleanup. No retries or workers extending consumer budget. |
| R05 | P1 | U 393–418, 437–477: returned content accepted without the planned full root/author/post consistency and explicit completeness contract. | Require post ID/author relationship validation; separate mirror content, source identity and corroboration. Unknown stays unknown. No assertion of first-party authorship from a matching handle alone. |
| R06 | P1 | U 437–481, 583–634, 678–688: partial results can be returned after interrupted pages; channel text is not a complete machine-readable coverage receipt. | Return explicit PARTIAL/has_more/coverage/error data and preserve completed items. Zero results or a stopped cursor do not establish no events. |
| R07 | P1 | U 144–148, 678–683 and F 81–85: text sanitization and untrusted labels help presentation; they cannot enforce downstream agent authorization. | Treat content as data end-to-end; never execute text/links; keep retrieval tools read-only and isolated from Gmail, Git writes, wallet, shell and trading. |
| R08 | P2 | U 256–321, 2553–2572: subprocess and local state access must be separated from consumer privileges. | Do not expose these generic operations via MCP; explicit storage scope, bounded sanitized logs, process/environment isolation. Preserve vendored snapshot inert. |
| R09 | P2 | U 2894–3014: status actively probes multiple channels and local CLI; Exa initialization is not successful search, and HTTP success does not prove usable content. | Separate passive status from bounded opt-in provider checks; report transport and content validation independently. |
| R10 | P2 (P1 before consumer integration) | F 22–52, 55–95: prototype lacks observed/retrieved time, validated date window, provider/source URL and structured error/coverage receipt; accepts structurally valid timestamps without freshness semantics. Existing fixture suite is narrow. | Preserve current offline test as historical; add schema and timestamp plausibility/freshness, canonical URL and explicit provenance, malformed inputs, provider failure and consumer isolation tests. OK denotes parser success only, never verified event. |

Positive findings: upstream provides useful per-channel diagnostics, some response size and child timeout checks (U 191–211, 256–265), same-host HTTPS redirect policy (U 151–166), explicit untrusted labeling and timeline deduplication (U 617–634). F has strict host/path checks, post ID/handle matching, explicit mirror/unknown-completeness labels, access/rate errors, text size and basic timestamp typing. These are useful building blocks but not proof of safe execution or coverage.

## Provider decision

FxEmbed documented public read API: candidate for isolated single-post test, pending permitted-use review, network and actual response schema validation. Comments/timeline/search separate gates; do not infer support or completeness from read.
Exa official anonymous MCP: candidate for bounded public index discovery; separate actual search from initialization; no X coverage proven.
Tavily/You/Nitter/DDG/Startpage: not admitted in this review; require explicit documented permission and compliant access path, no access-restriction circumvention.
Grok/Weir, local discovery/autostart, hot/watch/trends: excluded from MVP. No purchases or keys. Existing web and official issuer sources remain.

## Minimal next gate, do not overbuild

1. Keep upstream byte-identical, inert. Do not execute upstream status/search or install SKILL. No modifications to Frank, monitor tasks or policies.
2. Independent Codex/Claude review of fixed source and provider usage permission, then implement only the minimal Mission-owned bounded public read adapter with no automatic fallbacks or authenticated local tools. Add the R04–R10 tests in the same code change. No live network from fixture tests.
3. Run a single approved no-key public post test in an isolated Mac context with only the explicitly approved provider; no wallet/Gmail/Git credentials passed into adapter. Record actual status, content schema, elapsed, source/identity and limits. Do not confuse DNS errors with provider outages. If blocked, stop the lane; do not route around restrictions.
4. Only after actual compliant single-post read succeeds proceed to sample benchmark and independently evaluate comments, timeline, search. Web MCP/Frank integration/three monitors remain blocked until their own gates. No daemon, schedule, mail, trade, production write or merge.
5. Fixes and independent reviewer acceptance must refer to a new exact SHA. Review-only report commit does not change reviewed source. All proposed thresholds remain as specified in integration plan, subject to pre-test approval. Preserve failures, not fabricated success.

Status: no P0 PASS; P1 prototype not accepted; live unverified; no production authorization. This document is an audit artifact, not runtime authority.
