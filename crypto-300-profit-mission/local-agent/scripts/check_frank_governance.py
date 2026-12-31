"""Automated engineering, ratchet, and test-completeness guardrails for Frank."""
import ast
import json
from pathlib import Path
import re
import sys

ROOT = Path(__file__).resolve().parents[1]
REPO_ROOT = ROOT.parents[1]

# Monolith ceilings: shrink-only ratchets until files are modularized below 800 lines.
MONOLITH_LINE_CEILINGS = {
    "mission_agent/mission_control/static/app.js": 3050,
    "mission_agent/meme/cluster.py": 3000,
    "mission_agent/mission_control/server.py": 1980,
    "mission_agent/mission_control/static/styles.css": 935,
    "tests/test_frank_ca_report_render.mjs": 2400,
}

# Production Python and JS, including scripts. Tests have separate completeness gates.
SOURCE_BUDGET = {"python": (348, 65809), "javascript": (12, 6651)}
EXISTING_HISTORY = {
    "mission_agent/meme/history_classification.py",
    *("mission_agent/mission_control/" + name + ".py" for name in (
        "archived_account_funding", "archived_balance_points", "archived_close_refunds",
        "archived_pump_native", "archived_route_legs", "archived_token_receipts",
        "archived_wallet_facts", "history_recovery", "history_witness", "history_worker")),
}
# Only these existing, domain-specific definitions may remain. No second copy per path.
HELPER_OWNERS = {
    "_signature": {"mission_agent/mission_control/archived_wallet_facts.py"},
    "_balances": set(),
    "_instructions": {"mission_agent/meme/history_classification.py", "mission_agent/meme/cluster.py"},
    "_units": {"mission_agent/mission_control/wallet_refresh.py", "mission_agent/signals/buy_admission.py"},
    "_uint": {"mission_agent/meme/holder_binary.py", "mission_agent/meme/history_classification.py",
              "mission_agent/meme/pool_discovery.py", "mission_agent/mission_control/ca_projection.py",
              "scripts/audit_frank_signature_pages.py"},
}


def source_guardrails(root):
    errors = []
    counts = {lang: [0, 0] for lang in SOURCE_BUDGET}
    for folder in ("mission_agent", "scripts"):
        for path in sorted((root / folder).rglob("*")):
            if path.suffix not in (".py", ".js", ".cjs", ".mjs") or not path.is_file():
                continue
            rel = path.relative_to(root).as_posix()
            text = path.read_text(encoding="utf-8")
            lang = "python" if path.suffix == ".py" else "javascript"
            counts[lang][0] += 1
            counts[lang][1] += len(text.splitlines())
            if path.name.startswith(("archived_", "history_")) and rel not in EXISTING_HISTORY:
                errors.append("NEW_HISTORY_MODULE:" + rel)
            if lang != "python":
                continue
            seen = set()
            history = "history" in path.stem or "recovery" in path.stem or path.stem == "frank_local_signal_service"
            for node in ast.walk(ast.parse(text, filename=rel)):
                if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef)) and node.name in HELPER_OWNERS:
                    if rel not in HELPER_OWNERS[node.name] or node.name in seen:
                        errors.append(f"DUPLICATE_HELPER:{rel}:{node.lineno}:{node.name}")
                    seen.add(node.name)
                if rel != "mission_agent/signals/runtime_io.py" and (
                    isinstance(node, ast.keyword) and node.arg == "object_pairs_hook"
                    or isinstance(node, ast.Attribute) and node.attr == "O_NONBLOCK"
                    or isinstance(node, ast.alias) and node.name == "O_NONBLOCK"
                ):
                    errors.append(f"NEW_INLINE_BOUNDARY_IO_FORBIDDEN:{rel}:{node.lineno}")
                if history and isinstance(node, ast.ExceptHandler):
                    broad = node.type is None or any(
                        getattr(n, "id", getattr(n, "attr", "")) == "Exception"
                        for n in ast.walk(node.type))
                    body = ast.unparse(node)
                    if (broad and (not node.name or all(isinstance(stmt, ast.Pass) for stmt in node.body))
                            and not any(isinstance(n, ast.Raise) for n in ast.walk(node))
                            or "RETRY_PENDING" in body and "last_error" not in body):
                        errors.append(f"SILENT_RECOVERY_ERROR:{rel}:{node.lineno}")
    for lang, (files, lines) in counts.items():
        max_files, max_lines = SOURCE_BUDGET[lang]
        if files > max_files or lines > max_lines:
            errors.append(f"SOURCE_BUDGET_EXCEEDED:{lang}:{files}/{max_files}:{lines}/{max_lines}")
    return errors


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

    # 3. Check physical source, including helpers nested in classes or functions.
    errors.extend(source_guardrails(ROOT))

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
