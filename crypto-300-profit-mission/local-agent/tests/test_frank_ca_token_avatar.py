"""Avatar recovery uses only the exact saved report and its approved metadata read."""
from concurrent.futures import ThreadPoolExecutor
import hashlib
import json
from threading import Event
from types import SimpleNamespace

import pytest

from mission_agent.mission_control import server


MINT = "So11111111111111111111111111111111111111112"
OTHER = "1" * 32
JOB = "a" * 32
CID = "b" * 58
METADATA = f"https://{CID}.ipfs.4everland.io/"
IMAGE = "https://cdn.dexscreener.com/token-images/fixture.png"
SHA = "e" * 64


@pytest.fixture()
def manager(tmp_path):
    manager = server.ClusterJobManager(tmp_path)
    try:
        yield manager
    finally:
        manager.shutdown()


def report_fixture():
    return {
        "schema_version": 2, "source": "SOLANA_FINALIZED_JSON_RPC", "observed_at": 1,
        "ca_job_id": JOB, "mint": MINT, "coverage": {}, "holders": [], "metrics": {},
        "assessment": {}, "limitations": [],
        "token_profile": {"status": "OK", "is_initialized": True},
        "launch_identity": {"metadata": {
            "status": "VERIFIED_CHAIN_STATE", "mint": MINT, "uri": f"ipfs://{CID}",
        }},
        "narrative": {"origin": {
            "creator_metadata": {"uri": METADATA, "response_sha256": SHA},
            "reads": [{"kind": "CREATOR_METADATA_JSON", "url": METADATA,
                       "status": "OK", "requested": True, "response_sha256": SHA}],
        }},
    }


def save(manager, report):
    folder = manager.report_root / "_jobs"
    folder.mkdir(exist_ok=True)
    raw = json.dumps(report).encode()
    (folder / f"{JOB}.json").write_bytes(raw)
    (folder / f"{JOB}.done.json").write_text(json.dumps({
        "version": 1, "status": "DONE", "ca_job_id": JOB, "mint": MINT,
        "report_sha256": hashlib.sha256(raw).hexdigest(),
    }))


def test_concurrent_saved_avatar_reads_share_one_attempt(manager, monkeypatch):
    report = report_fixture()
    save(manager, report)
    started, release = Event(), Event()
    attempts = []

    def read(url):
        attempts.append(url)
        started.set()
        assert release.wait(timeout=5)
        return {"status": "OK", "json": {"image": IMAGE}, "response_sha256": SHA}

    monkeypatch.setattr(server, "read_public_json", read)
    with ThreadPoolExecutor(max_workers=2) as executor:
        first = executor.submit(manager.token_avatar, MINT, JOB)
        assert started.wait(timeout=5)
        second = executor.submit(manager.token_avatar, MINT, JOB)
        release.set()
        expected = {"mint": MINT, "job_id": JOB,
                    "token_avatar": {"mint": MINT, "source": "CHAIN_METADATA_URI", "url": IMAGE}}
        assert first.result(timeout=5) == second.result(timeout=5) == expected
    assert manager.token_avatar(MINT, JOB) == expected
    assert manager.token_avatar(OTHER, JOB) is None
    assert attempts == [METADATA]
    assert manager._saved_job_report(JOB) == report


@pytest.mark.parametrize("digest,image", [("f" * 64, IMAGE), (SHA, "https://example.org/not-allowed.png")])
def test_missing_avatar_is_cached_without_using_unverified_image(manager, monkeypatch, digest, image):
    save(manager, report_fixture())
    attempts = []

    def read(url):
        attempts.append(url)
        return {"status": "OK", "json": {"image": image}, "response_sha256": digest}

    monkeypatch.setattr(server, "read_public_json", read)
    for _ in range(2):
        assert manager.token_avatar(MINT, JOB) == {"mint": MINT, "job_id": JOB, "token_avatar": None}
    assert attempts == [METADATA]


def test_only_matching_archived_metadata_and_existing_image_can_be_used(manager, monkeypatch):
    report = report_fixture()
    monkeypatch.setattr(server, "read_public_json", lambda *_: pytest.fail("unexpected source read"))
    report["launch_identity"]["metadata"]["mint"] = OTHER
    save(manager, report)
    assert manager.token_avatar(MINT, JOB)["token_avatar"] is None

    report = report_fixture()
    origin = report["narrative"]["origin"]
    alt = f"https://gateway.pinata.cloud/ipfs/{'c' * 58}"
    origin["creator_metadata"]["uri"] = origin["reads"][0]["url"] = alt
    save(manager, report)
    assert manager.token_avatar(MINT, JOB)["token_avatar"] is None

    report["token_avatar"] = {"mint": MINT, "source": "DEXSCREENER_API", "url": IMAGE}
    save(manager, report)
    assert manager.token_avatar(MINT, JOB)["token_avatar"] == report["token_avatar"]
    (manager.report_root / "_jobs" / f"{JOB}.done.json").unlink()
    assert manager.token_avatar(MINT, JOB) is None


def test_avatar_route_requires_same_origin_and_exact_parameters():
    readback = {"mint": MINT, "job_id": JOB, "token_avatar": None}
    handler = object.__new__(server.Handler)
    handler._allowed_host = lambda: True
    handler._json = lambda payload, status=200: (status, payload)
    handler.state = SimpleNamespace(cluster_jobs=SimpleNamespace(
        token_avatar=lambda mint, job_id: readback if (mint, job_id) == (MINT, JOB) else None))
    handler.path = f"/api/cluster-token-avatar?mint={MINT}&job_id={JOB}"
    handler._research_origin = lambda: False
    assert handler.do_GET() == (403, {"error": "SAME_ORIGIN_READ_REQUIRED"})
    handler._research_origin = lambda: True
    assert handler.do_GET() == (200, readback)
    handler.path += "&mint=" + OTHER
    assert handler.do_GET() == (400, {"error": "INVALID_TOKEN_AVATAR_QUERY"})
    handler.path = f"/api/cluster-token-avatar?mint={OTHER}&job_id={JOB}"
    assert handler.do_GET() == (404, {"error": "CA_REPORT_NOT_FOUND"})
