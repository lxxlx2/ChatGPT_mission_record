#!/usr/bin/env python3
"""Measure the existing model with the current official modelpack implementation."""
import argparse
import ast
import hashlib
import json
import sys
import tempfile
from pathlib import Path, PurePosixPath

from apple_miner_prepare import MODEL_HASH, POLICY_HASH, read_pack, select_policy

IMAGE = "ghcr.io/flop-labs/flop-core/miner-vllm-toploc:v0.1.716@sha256:89c3bd6cecf517584b30bb2e202ca7064dfddfff6f216f6ad0ee8fc58c14f707"
PACK_PY = "debeafa4022812bf3bad9b391e1a296ccdd1c74129f80a79f2510352efc3ebef"

def reconstruct(work, dest):
    manifest = json.loads((work/"results/upstream-extended-20261215.json").read_text())
    if manifest["image"] != IMAGE:
        raise ValueError("UNEXPECTED_BACKEND_IMAGE")
    folder = work/"upstream/backend-source-20261215"
    sources = {}
    for entry in manifest["found"]:
        path = PurePosixPath(entry["path"])
        if path.parts[:2] != ("opt","flop-toploc") or ".." in path.parts or path.suffix != ".py":
            continue
        rel = Path(*path.parts[2:])
        tag = hashlib.sha256(entry["path"].encode()).hexdigest()[:12]
        data = (folder/(tag+"-"+path.name)).read_bytes()
        digest = hashlib.sha256(data).hexdigest()
        if digest != entry["sha256"]:
            raise ValueError("SOURCE_HASH_MISMATCH:"+str(rel))
        if str(rel) == "flop_model_artifact/pack.py" and digest != PACK_PY:
            raise ValueError("PACK_IMPLEMENTATION_MISMATCH")
        target = dest/rel
        target.parent.mkdir(parents=True, exist_ok=True)
        target.write_bytes(data)
        sources[str(rel)] = digest
    if sources.get("flop_model_artifact/pack.py") != PACK_PY:
        raise ValueError("PACK_IMPLEMENTATION_MISSING")
    return sources

def normalized(value):
    return str(value).lower().removeprefix("0x")

def measure(work, sources):
    from flop_model_artifact import pack
    model_dir = work/"models/qwen3-1.7b"
    if not model_dir.is_dir():
        raise FileNotFoundError(str(model_dir))
    measured = pack(str(model_dir))
    content = str(measured.content_root)
    verity = str(measured.verity_root)
    matches = [name for name,value in (("content-v1",content),("verity-v1",verity))
               if normalized(value)==normalized(MODEL_HASH)]
    # The backend itself calls scheme_of on the claimed model hash.
    scheme = measured.scheme_of(MODEL_HASH)
    if scheme is None:
        scheme = measured.scheme_of(normalized(MODEL_HASH))
    return {"status":"LOCAL_MODEL_ROOT_MATCH" if matches and scheme in matches else "LOCAL_MODEL_ROOT_MISMATCH",
            "model_dir":str(model_dir),"expected_model_hash":MODEL_HASH,
            "content_root":content,"verity_root":verity,"matching_schemes":matches,
            "official_scheme":scheme,"modelpack_root_verified":bool(matches and scheme in matches),
            "official_pack_source_sha256":sources["flop_model_artifact/pack.py"]}

def policy(work, measured):
    from decode_policy import decode_policy_hash
    from serving_profile import verify_serving_policy, require_served_parser
    from transformers import AutoTokenizer
    p = select_policy(read_pack(work/"upstream/miner-pack.tar.gz"))
    digest = decode_policy_hash(p)
    if normalized(digest) != normalized(POLICY_HASH):
        raise ValueError("OFFICIAL_POLICY_HASH_MISMATCH")
    # Policy class binding alone does not establish the measured identity.
    folder = Path(measured["model_dir"])
    profile = verify_serving_policy(p, MODEL_HASH, folder)
    tokenizer = AutoTokenizer.from_pretrained(str(folder), local_files_only=True)
    require_served_parser(tokenizer, profile)
    return {"status":"LOCAL_POLICY_PROFILE_MATCH","policy_hash":digest,
            "profile":profile,"historical_policy_preimage":True,
            "modelpack_root_verified":measured["modelpack_root_verified"]}

def review(dest):
    print("=== EXACT UPSTREAM CAPTURE AND REPLAY SOURCE ===")
    selected = {"service.py":{"_WorkerCapture"},
                "replay_chat_activations.py":{"require_capture","require_match","replay_verdict","main"},
                "validate_capture.py":{"turn_body"},
                "capture_hook.py":{"post_activations_bound"},
                "capture_bind.py":{"CaptureProvenance","binding_key"},
                "engine_capture.py":{"FinalNormCapture"}}
    for name, targets in selected.items():
        p = dest/name
        if not p.exists():
            continue
        text = p.read_text()
        t = ast.parse(text)
        print("\n=== "+name+" ===")
        for n in t.body:
            if isinstance(n,(ast.Import,ast.ImportFrom)) or (
                isinstance(n,(ast.FunctionDef,ast.AsyncFunctionDef,ast.ClassDef)) and n.name in targets
            ):
                print(ast.get_source_segment(text,n))
    print("CAPTURE_SOURCE_REVIEW_COMPLETE")

def main():
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("--work",type=Path,required=True)
    p.add_argument("--output",type=Path,required=True)
    a=p.parse_args()
    report={"scope":"LOCAL_MODEL_IDENTITY_ONLY","provider_ready":False,
            "official_toploc_verified":False,"DA_verified":False}
    with tempfile.TemporaryDirectory(prefix="flop-modelpack-",dir=a.work) as tmp:
        dest=Path(tmp)
        sources=reconstruct(a.work,dest)
        sys.path.insert(0,str(dest))
        report["source_count"]=len(sources)
        try:
            report["modelpack"]=measure(a.work,sources)
        except Exception as e:
            report["modelpack"]={"status":"FAILED","error":type(e).__name__,"detail":str(e),"modelpack_root_verified":False}
        if "model_dir" in report["modelpack"]:
            try:
                report["policy"]=policy(a.work,report["modelpack"])
            except Exception as e:
                report["policy"]={"status":"FAILED","error":type(e).__name__,"detail":str(e)}
        else:
            report["policy"]={"status":"NOT_RUN_MODEL_MEASUREMENT_FAILED"}
        a.output.parent.mkdir(parents=True,exist_ok=True)
        a.output.write_text(json.dumps(report,indent=2)+"\n")
        print(json.dumps(report,indent=2))
        review(dest)
    if not report["modelpack"]["modelpack_root_verified"] or report["policy"]["status"]!="LOCAL_POLICY_PROFILE_MATCH":
        raise SystemExit(1)

if __name__=="__main__":
    main()
