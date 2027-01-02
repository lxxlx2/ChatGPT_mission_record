#!/usr/bin/env python3
"""Prepare the real pinned model package and verify the public release policy locally."""
import argparse
import hashlib
import json
from pathlib import Path
import shutil
import struct
import tarfile
import tempfile
from apple_mlx_replay import MODEL, REVISION, WEIGHTS, file_sha

PACK_SHA="c9e65333869be734290b843a5acf59392472e367da64516fbec5db9ae4120a68"
ROOT="flop-miner-pack-testnet-20261128"
MODEL_HASH="0x263622e42364eb7f21c7442027822c67cb37bb424232eff0803a0e9394e7d087"
POLICY_HASH="0x863c99fbfccf08487842655a10f1994e3c5f1f6f70f0fc9370285d7f912d8d9f"
FIELDS=("temperature_milli","top_p_ppm","top_k","repetition_penalty_ppm","beam_width","seed")

def h256(x):
    if not isinstance(x,str) or not x.startswith("0x") or len(x)!=66:
        raise ValueError("INVALID_HASH")
    return bytes.fromhex(x[2:])

def policy_hash(p):
    # Exact public V1 SCALE layout from the pack's decode-policy.mjs.
    if p["version"]!=1 or p["class"]!="TextGeneration" or p["output_transform"]!="Identity":
        raise ValueError("UNSUPPORTED_POLICY")
    nums=[p["sampling"][k] for k in FIELDS]
    if any(type(v) is not int or v<0 for v in nums):
        raise ValueError("INVALID_SAMPLING")
    raw=(struct.pack("<HB",1,0)+h256(p["tokenizer_hash"])+struct.pack("<IIIIHQ",*nums)
         +h256(p["stop_conditions_hash"])+b"\x00"+h256(p["class_policy_hash"]))
    return "0x"+hashlib.sha256(b"FLOP_DECODE_POLICY_HASH_V1"+raw).hexdigest()

def select_policy(manifest):
    entry=manifest["models"][MODEL_HASH]
    p=entry["decode_policies"][POLICY_HASH]
    if entry["name"]!=MODEL or policy_hash(p)!=POLICY_HASH:
        raise ValueError("MODEL_OR_POLICY_MISMATCH")
    if p["sampling"]!=dict(zip(FIELDS,(700,950000,40,1000000,1,1))):
        raise ValueError("UNEXPECTED_SAMPLING")
    if p.get("serving")!={"version":"flop.text-serving.v1","chat_profile":"flop.hf-chat-template.v1",
                          "max_model_len":40960,"max_output_tokens":40960,"tool_parser":"hermes"}:
        raise ValueError("UNEXPECTED_SERVING_PROFILE")
    return p

def read_pack(path):
    if file_sha(path)!=PACK_SHA:
        raise ValueError("PACK_SHA_MISMATCH")
    with tarfile.open(path,"r:gz") as t:
        member=t.getmember(ROOT+"/releases.json")
        if not member.isfile() or member.size>8*1024*1024:
            raise ValueError("BAD_MANIFEST")
        with t.extractfile(member) as f:
            return json.load(f)

def inventory(path):
    items={}
    for f in sorted(path.rglob("*")):
        if f.is_symlink():
            raise ValueError("PACKAGE_SYMLINK:"+str(f.relative_to(path)))
        if f.is_file():
            items[str(f.relative_to(path))]={"size":f.stat().st_size,"sha256":file_sha(f)}
        elif not f.is_dir():
            raise ValueError("PACKAGE_SPECIAL_FILE")
    for name,expected in WEIGHTS.items():
        if items.get(name,{}).get("sha256")!=expected:
            raise ValueError("WEIGHT_HASH_MISMATCH:"+name)
    for name in ("config.json","tokenizer.json","tokenizer_config.json",".gitattributes","LICENSE","README.md"):
        if name not in items:
            raise ValueError("FULL_SNAPSHOT_FILE_MISSING:"+name)
    return items

def stage(destination):
    from huggingface_hub import snapshot_download
    # Full snapshot: previously cached weights should be reused; fetch missing repo files.
    source=Path(snapshot_download(MODEL,revision=REVISION))
    if source.name!=REVISION:
        raise ValueError("SNAPSHOT_REVISION_MISMATCH")
    if destination.exists():
        actual=inventory(destination)
        expected={}
        for f in sorted(source.rglob("*")):
            if f.is_file():
                expected[str(f.relative_to(source))]={"size":f.stat().st_size,"sha256":file_sha(f)}
        if actual!=expected:
            raise ValueError("EXISTING_PACKAGE_DIFFERS")
        return actual
    destination.parent.mkdir(parents=True,exist_ok=True)
    with tempfile.TemporaryDirectory(prefix="model-stage-",dir=destination.parent) as tmp:
        staged=Path(tmp)/"checkpoint"
        shutil.copytree(source,staged,symlinks=False)
        items=inventory(staged)
        staged.rename(destination)
    return items

def main():
    a=argparse.ArgumentParser(description=__doc__)
    a.add_argument("--pack",required=True,type=Path)
    a.add_argument("--model-dir",required=True,type=Path)
    a.add_argument("--output",required=True,type=Path)
    args=a.parse_args()
    manifest=read_pack(args.pack)
    p=select_policy(manifest)
    files=stage(args.model_dir)
    result={"status":"LOCAL_PACKAGE_AND_POLICY_PREPARED","model":MODEL,"revision":REVISION,
            "manifest_model_hash":MODEL_HASH,"policy_hash":policy_hash(p),"policy":p,
            "worker_image_reference":manifest["miner-worker"]["image"],
            "backend_image_reference":manifest["miner-vllm-toploc"]["image"],
            "file_count":len(files),"package_bytes":sum(x["size"] for x in files.values()),
            "files":files,"modelpack_verity_root_verified":False,"chain_allowlist_verified":False,
            "provider_ready":False}
    args.output.parent.mkdir(parents=True,exist_ok=True)
    args.output.write_text(json.dumps(result,indent=2)+"\n")
    print(json.dumps(result,indent=2))

if __name__=="__main__":
    main()
