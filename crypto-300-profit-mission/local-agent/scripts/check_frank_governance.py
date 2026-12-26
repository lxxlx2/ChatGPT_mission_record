"""Automated engineering, ratchet, and test-completeness guardrails for Frank."""
import json
from pathlib import Path
import re
import sys

ROOT = Path(__file__).resolve().parents[1]
REPO_ROOT = ROOT.parents[1]

# Monolith ceilings: shrink-only ratchets until files are modularized below 800 lines.
MONOLITH_LINE_CEILINGS = {
    "mission_agent/mission_control/static/app.js": 4707,
    "mission_agent/meme/cluster.py": 3345,
    "mission_agent/mission_control/server.py": 2225,
    "mission_agent/mission_control/static/styles.css": 1442,
    "tests/test_frank_ca_report_render.mjs": 2980,
}

# Remaining files with inline O_NONBLOCK / object_pairs_hook pending migration to signals/runtime_io.py.
ALLOWED_INLINE_BOUNDARY_IO = frozenset({
    "mission_agent/hashing.py",
    "mission_agent/signals/runtime_io.py",
    "mission_agent/mission_control/archived_wallet_facts.py",
    "mission_agent/mission_control/frank_buys.py",
    "mission_agent/mission_control/frank_category_history.py",
    "mission_agent/mission_control/frank_public_labels.py",
    "mission_agent/mission_control/frank_public_markets.py",
    "mission_agent/mission_control/frank_quote.py",
    "mission_agent/mission_control/frank_usd_source.py",
    "mission_agent/mission_control/server.py",
    "mission_agent/mission_control/wallet_refresh.py",
    "mission_agent/mission_control/watch_metadata.py",
    "mission_agent/signals/historical_usd_tick.py",
})

# Over-defensive client patterns in app.js (ratcheted: counts may decrease to 0, never increase).
APP_JS_OVERDEFENSE_LIMITS = {
    "exact_key_length_lock": (re.compile(r"Object\.keys\([^)]+\)\.length==="), 0),
    "upstream_pump_blob_sha": (re.compile(r"d907b16a91f035aeb3c3182bfa0972a91bf23a86"), 0),
    "upstream_meteora_blob_sha": (re.compile(r"2a9ab1d5f48a485c946d786a5ea9d324d94752eb"), 0),
    "hardcoded_bridge_asset_list": (re.compile(r"const assets=\['BTC','ETH','SOL'|const assets = \['BTC','ETH','SOL'"), 0),
}

ALLOWED_EXACT_LEN_TEST_ASSERTIONS = frozenset({
})

VALID_BACKLOG_STATUSES = frozenset({"OPEN", "IN_PROGRESS", "DONE", "DEFERRED"})
VALID_BACKLOG_PRIORITIES = frozenset({"P0", "P1", "P2"})


def _load_accept_module():
    scripts_dir = ROOT / "scripts"
    if str(scripts_dir) not in sys.path:
        sys.path.insert(0, str(scripts_dir))
    import accept_frank_rebuild
    return accept_frank_rebuild


def check_governance():
    """Return a list of governance violation messages; empty list means clean."""
    errors = []
    accept = _load_accept_module()

    # 1. Zero skipped test_*.py or test_*.*js files outside explicit exemptions.
    all_py = {p.relative_to(ROOT).as_posix() for p in (ROOT / "tests").rglob("test_*.py")}
    covered_py = set(accept.PYTHON_TESTS)
    exempt_py = set(accept.EXEMPT_NON_FRANK_PYTHON_TESTS)
    untracked_py = sorted(all_py - covered_py - exempt_py)
    missing_py = sorted(covered_py - all_py)
    if missing_py:
        errors.append(f"MISSING_PYTHON_TESTS:{missing_py}")
    if untracked_py:
        errors.append(f"UNTRACKED_PYTHON_TESTS:{untracked_py}")
    overlap_py = sorted(covered_py & exempt_py)
    if overlap_py:
        errors.append(f"OVERLAPPING_EXEMPT_PYTHON_TESTS:{overlap_py}")

    all_js = {p.relative_to(ROOT).as_posix() for p in (ROOT / "tests").rglob("test_*.*js")}
    covered_js = set(accept.NODE_TESTS) | set(accept.CHROME_TESTS) | set(accept.BUNDLED_IN_REBUILD_CHROME_TESTS)
    untracked_js = sorted(all_js - covered_js)
    missing_js = sorted(covered_js - all_js)
    if missing_js:
        errors.append(f"MISSING_JS_TESTS:{missing_js}")
    if untracked_js:
        errors.append(f"UNTRACKED_JS_TESTS:{untracked_js}")

    # 2. Monolith line-count ratchets.
    for rel_path, ceiling in MONOLITH_LINE_CEILINGS.items():
        path = ROOT / rel_path
        if not path.is_file():
            errors.append(f"MISSING_RATCHET_TARGET:{rel_path}")
            continue
        lines = sum(1 for _ in path.open("r", encoding="utf-8"))
        if lines > ceiling:
            errors.append(f"MONOLITH_GREW:{rel_path}:{lines}>{ceiling}")

    # 3. Boundary I/O consolidation ratchet.
    inline_io_files = set()
    for py_file in (ROOT / "mission_agent").rglob("*.py"):
        text = py_file.read_text(encoding="utf-8")
        if "O_NONBLOCK" in text or "object_pairs_hook" in text:
            inline_io_files.add(py_file.relative_to(ROOT).as_posix())
    new_inline = sorted(inline_io_files - ALLOWED_INLINE_BOUNDARY_IO)
    if new_inline:
        errors.append(f"NEW_INLINE_BOUNDARY_IO_FORBIDDEN:{new_inline}")

    # 4. Over-defensive pattern ratchet in app.js.
    app_js = (ROOT / "mission_agent/mission_control/static/app.js").read_text(encoding="utf-8")
    for label, (pattern, max_count) in APP_JS_OVERDEFENSE_LIMITS.items():
        count = len(pattern.findall(app_js))
        if count > max_count:
            errors.append(f"OVERDEFENSIVE_APP_JS_GREW:{label}:{count}>{max_count}")

    # 5. Brittle dict-key-count assertions in tests (e.g., assert len(d.keys()) == N or the known 15-key narrative lock).
    for py_test in (ROOT / "tests").rglob("test_*.py"):
        rel = py_test.relative_to(ROOT).as_posix()
        if rel in ALLOWED_EXACT_LEN_TEST_ASSERTIONS:
            continue
        text = py_test.read_text(encoding="utf-8")
        if re.search(r"\bassert\s+len\(\s*[^)]+\.keys\(\)\s*\)\s*==", text) or re.search(
            r"\bassert\s+len\(\s*result\s*\)\s*==\s*15\b", text
        ):
            errors.append(f"BRITTLE_DICT_KEY_LEN_ASSERTION:{rel}")

    # 6. Required handoff & schema artifacts exist and backlog is valid JSON.
    required_docs = (
        REPO_ROOT / "docs/FRANK_ENGINEERING_RULES.md",
        REPO_ROOT / "docs/FRANK_UI_DESIGN_GUIDE.md",
        REPO_ROOT / "crypto-300-profit-mission/meme/HANDOFF_START_HERE.md",
        REPO_ROOT / "docs/frank-functional/FRANK_FIX_BACKLOG.json",
    )
    for doc in required_docs:
        if not doc.is_file():
            errors.append(f"MISSING_GOVERNANCE_DOC:{doc.relative_to(REPO_ROOT).as_posix()}")

    backlog_path = REPO_ROOT / "docs/frank-functional/FRANK_FIX_BACKLOG.json"
    if backlog_path.is_file():
        try:
            doc = json.loads(backlog_path.read_text(encoding="utf-8"))
            if doc.get("canonical_branch") != "frank/mainline" or not isinstance(doc.get("items"), list) or not doc["items"]:
                errors.append("INVALID_BACKLOG_HEADER")
            seen_ids = set()
            for item in doc.get("items", []):
                bid = item.get("id")
                if (
                    not isinstance(bid, str) or not bid or bid in seen_ids
                    or item.get("priority") not in VALID_BACKLOG_PRIORITIES
                    or item.get("status") not in VALID_BACKLOG_STATUSES
                    or not isinstance(item.get("files"), list) or not item["files"]
                    or not isinstance(item.get("acceptance"), str) or not item["acceptance"].strip()
                ):
                    errors.append(f"INVALID_BACKLOG_ITEM:{bid}")
                seen_ids.add(bid)
        except (OSError, json.JSONDecodeError) as exc:
            errors.append(f"CORRUPT_BACKLOG_JSON:{exc}")

    return errors


def main():
    violations = check_governance()
    payload = {"status": "PASS" if not violations else "FAIL", "violations": violations}
    print(json.dumps(payload, ensure_ascii=False, sort_keys=True))
    return 0 if not violations else 1


if __name__ == "__main__":
    raise SystemExit(main())
