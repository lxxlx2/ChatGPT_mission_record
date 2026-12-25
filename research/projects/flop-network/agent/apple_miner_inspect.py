#!/usr/bin/env python3
"""Inspect publicly distributed, digest-pinned OCI metadata and small Python code layers.
No container execution or full GPU image pull. No authentication beyond public registry pull token.
"""
import argparse
import hashlib
import json
import re
import tarfile
import tempfile
from pathlib import Path
from urllib.parse import urlencode
from urllib.request import Request,urlopen
from apple_miner_prepare import read_pack, file_sha

CURRENT_PACK_SHA='2e92eabe04819c182c0af92b66de42f3afd5feb724268996a43406e8cdbc34b2'

def inspect_manifest(pack):
    if file_sha(pack)!=CURRENT_PACK_SHA:
        return read_pack(pack)
    # The checksum-verified 20261215-2 archive has pack.json, not releases.json.
    with tarfile.open(pack,'r:gz') as t:
        member=t.getmember('flop-miner-pack/pack.json')
        if not member.isfile() or member.size>8*1024*1024:
            raise ValueError('CURRENT_MANIFEST_UNVERIFIED')
        with t.extractfile(member) as f:
            config=json.load(f)['config']
        return {'miner-vllm-toploc':{'image':config['FLOP_BACKEND_IMAGE']}}

BASE="https://ghcr.io"
REPO="flop-labs/flop-core/miner-vllm-toploc"
MAX_LAYER=32*1024*1024
MAX_TOTAL=64*1024*1024
NAMES={"service.py","chat_codec.py","decode_policy.py","lane_producer.py","calibration.py",
       "flatten.py","serving_profile.py","engine_capture.py","precision.py",
       "capture_bind.py","capture_hook.py","position_capture.py","model_locator.py",
       "replay_chat_activations.py","validate_capture.py"}
ACCEPT="application/vnd.oci.image.index.v1+json, application/vnd.oci.image.manifest.v1+json, application/vnd.docker.distribution.manifest.list.v2+json, application/vnd.docker.distribution.manifest.v2+json"

def fetch(url,token=None,limit=4*1024*1024,accept=None):
    headers={"User-Agent":"flop-local-apple-contract-review"}
    if token:headers["Authorization"]="Bearer "+token
    if accept:headers["Accept"]=accept
    with urlopen(Request(url,headers=headers),timeout=45) as r:
        raw=r.read(limit+1)
    if len(raw)>limit:raise ValueError("DOWNLOAD_BOUND")
    return raw

def verified(raw,digest):
    if digest!="sha256:"+hashlib.sha256(raw).hexdigest():
        raise ValueError("OCI_DIGEST_MISMATCH")
    return raw

def layer_sources(raw,output,seen):
    import io
    found=[]
    with tarfile.open(fileobj=io.BytesIO(raw),mode="r:*") as t:
        for m in t:
            path=Path(m.name)
            artifact_source=("flop_model_artifact" in path.parts and path.suffix==".py")
            if not m.isfile() or (path.name not in NAMES and not artifact_source) or m.size>1024*1024:
                continue
            if any(x in path.parts for x in ("site-packages","dist-packages","node_modules")):
                continue
            if str(path) in seen:continue
            with t.extractfile(m) as f:data=f.read()
            if b"\x00" in data:continue
            text=data.decode("utf-8",errors="replace")
            # Keep public image files locally only. Do not execute or publish them.
            tag=hashlib.sha256(str(path).encode()).hexdigest()[:12]
            (output/(tag+"-"+path.name)).write_bytes(data)
            seen.add(str(path))
            found.append({"path":str(path),"sha256":hashlib.sha256(data).hexdigest(),
                          "definitions":[l.strip()[:250] for l in text.splitlines()
                                         if re.match(r"\s*(async def |def |class |@.*\.(get|post)\()",l)][:50]})
    return found

def inspect(pack,output):
    manifest=inspect_manifest(pack)
    ref=manifest["miner-vllm-toploc"]["image"]
    if not re.fullmatch(r"ghcr\.io/"+re.escape(REPO)+r":[A-Za-z0-9._-]+@sha256:[0-9a-f]{64}",ref):
        raise ValueError("UNEXPECTED_IMAGE_REFERENCE")
    digest=ref.split("@")[-1]
    token=json.loads(fetch(BASE+"/token?"+urlencode({"service":"ghcr.io","scope":"repository:"+REPO+":pull"})))["token"]
    def obj(kind,d,limit=4*1024*1024):
        raw=fetch(BASE+"/v2/"+REPO+"/"+kind+"/"+d,token,limit,ACCEPT if kind=="manifests" else None)
        return verified(raw,d)
    manifest=json.loads(obj("manifests",digest))
    if "manifests" in manifest:
        matches=[m for m in manifest["manifests"] if m.get("platform",{}).get("os")=="linux" and m.get("platform",{}).get("architecture")=="amd64"]
        if len(matches)!=1:raise ValueError("LINUX_AMD64_MANIFEST_AMBIGUOUS")
        manifest=json.loads(obj("manifests",matches[0]["digest"]))
    cfg=json.loads(obj("blobs",manifest["config"]["digest"]))
    layers=manifest["layers"]
    history=[h.get("created_by","") for h in cfg.get("history",[]) if not h.get("empty_layer")]
    output.mkdir(parents=True,exist_ok=True)
    seen=set();found=[];attempts=[];total=0
    # Prefer final application layers; never pull large CUDA/system layers.
    for i in reversed(range(len(layers))):
        l=layers[i];size=l["size"]
        if size>MAX_LAYER or total+size>MAX_TOTAL:continue
        if len(attempts)>=12:break
        total+=size
        item={"index":i,"size":size,"digest":l["digest"],"history":history[i][:300] if len(history)==len(layers) else None}
        try:
            raw=obj("blobs",l["digest"],MAX_LAYER)
            got=layer_sources(raw,output,seen);found.extend(got);item["files"]=[x["path"] for x in got]
        except Exception as e:item["error"]=type(e).__name__
        attempts.append(item)
        if {"service.py","chat_codec.py","lane_producer.py","calibration.py"} <= {Path(x["path"]).name for x in found}:break
    return {"status":"PUBLIC_CODE_FILES_FOUND" if found else "NO_CODE_FILES_WITHIN_DOWNLOAD_BOUND",
            "image":ref,"scope":"CURRENT_PACK_IMAGE_INSPECTION_ONLY" if file_sha(pack)==CURRENT_PACK_SHA else "HISTORICAL_PACK_IMAGE_INSPECTION_ONLY","attempted_layer_bytes":total,
            "layer_count":len(layers),"attempts":attempts,"found":found,
            "provider_ready":False}

def main():
    p=argparse.ArgumentParser();p.add_argument("--pack",type=Path,required=True);p.add_argument("--directory",type=Path,required=True);p.add_argument("--output",type=Path,required=True);a=p.parse_args()
    r=inspect(a.pack,a.directory);s=json.dumps(r,indent=2)+"\n";a.output.write_text(s);print(s,end="")
if __name__=="__main__":main()
