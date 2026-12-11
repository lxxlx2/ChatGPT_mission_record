# X Research Gateway P0/P1 kickoff evidence, no-key route

Date: 2026-12-12 ICT. Status: P0_PARTIAL / P1_OFFLINE_PROTOTYPE_ONLY / LIVE_UNVERIFIED / PRODUCTION_NO_GO.
Base: 30977c6255fb2fcdd2dcaba1ad6d89c05a752bb6; pinned muse-xkit source unchanged.
Owner authorized beginning without API registrations. No API keys, paid services, installation, production or scheduling changes.

Provider documentation verified:
- https://docs.fxembed.com/api/introduction/ describes public APIs and limits; https://github.com/FxEmbed/FxEmbed/wiki/Status-Fetch-API describes v1 status API. Candidate: public post reads; mirror only. Terms/usage review remains open for broader automated use.
- https://exa.ai/mcp explicitly offers anonymous hosted search with rate limits. Candidate search, not proof of X coverage. Not actually invoked.
- https://www.tavily.com/pricing documents free key-based credits. No key registration; defer. No use of undocumented authentication modes, proxy rotation or anti-bot bypass. Remaining providers unreviewed and disabled.
- Source reference: third_party/muse-xkit/upstream/scripts/xkit.py; no upstream code executed.

Actual bounded live attempt: one GET https://api.fxtwitter.com/jack/status/20 in isolated container via Python urllib.request, timeout=8 seconds. Observed URLError [Errno -3] Temporary failure in name resolution (0.02s). Separate web retrieval returned URL inaccessible. No HTTP status or post payload obtained; LIVE_BLOCKED_ENVIRONMENT, not provider downtime. No other providers tested. No attempts to circumvent access restriction.

Actual offline test: Python 3.13.5, python3 fxembed_fixture.py; 8/8 unittest cases passed (0.001s). Git blob hash of locally executed script 0d7b885079167dce642882b3f147a0c8683b0d5d. Tests: valid fixture, identity mismatch, invalid URL, rate/access errors, missing payload, size limit, untrusted text preservation, invalid timestamp. Script only parses provided fixture; no network, no storage, no execution of received text. OK means fixture parsed, not independent identity/full-text verification. Not a complete gateway: no live client, cache, pagination, timeline, comments, search or MCP yet; no independent security audit, no Mac execution/CI. Input parsing is not a full security boundary. P0/P1 acceptance remains pending.

Next authorized development proposal: independent Codex/Claude source and provider-terms review; then implement strictly bounded public API client, one-shot Mac sample read under no-key route, actual reply/timeline/search coverage benchmarking. If provider cannot be used compliantly, record SOURCE_GAP and stop that lane. No automatic fallback service, no production changes; retain original Frank and monitor rules. Full gate order and thresholds are in docs/MONITORING/2026-12-12-x-research-gateway-integration-plan.md.
