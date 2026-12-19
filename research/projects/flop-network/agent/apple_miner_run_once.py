#!/usr/bin/env python3
"""One local invocation, independent stages, concise report. No live miner or Agent changes."""
import argparse
import json
import os
from pathlib import Path
import subprocess
import sys
from datetime import datetime, timezone
from urllib.request import Request,urlopen

HERE=Path(__file__).resolve().parent
def run(work,cli,output):
    results=work/"results";results.mkdir(parents=True,exist_ok=True)
    pack=work/"upstream/miner-pack.tar.gz"
    model=work/"models/qwen3-1.7b"
    env=dict(os.environ,HF_HOME=str(work/"huggingface"))
    env.pop("MLX_METAL_GPU_ARCH",None)
    steps=[]
    def step(name,args,timeout):
        log=results/(name+".log")
        print("=== "+name+" ===",flush=True)
        with log.open("w") as f:
            try:
                r=subprocess.run(args,cwd=HERE,env=env,stdout=f,stderr=subprocess.STDOUT,timeout=timeout)
                rc=r.returncode
            except subprocess.TimeoutExpired:rc=124
            except OSError:rc=127
        lines=log.read_text(errors="replace").splitlines()
        # Print last diagnostic lines rather than thousands of manifest lines.
        print("\n".join(lines[-12:]),flush=True)
        steps.append({"step":name,"exit":rc,"log":log.name})
        return rc==0
    py=sys.executable
    tested=step("new-unit-tests",[py,"-m","unittest","-v","test_apple_miner_prepare","test_apple_mlx_chat"],90)
    prepared=False
    if tested:
        prepared=step("model-package",[py,"apple_miner_prepare.py","--pack",str(pack),"--model-dir",str(model),"--output",str(results/"model-policy.json")],1200)
    if prepared:
        step("local-sampled-chat",[py,"apple_mlx_chat.py","--model-dir",str(model),"--output",str(results/"chat.json")],240)
    else:steps.append({"step":"local-sampled-chat","status":"SKIPPED_MODEL_OR_TEST_FAILURE"})
    step("finalized-chain-policy",["node","apple_miner_policy_check.cjs",str(cli)],80)
    step("upstream-interface",[py,"apple_miner_inspect.py","--pack",str(pack),"--directory",str(work/"upstream/backend-source-local"),"--output",str(results/"upstream-interface.json")],720)
    try:
        with urlopen(Request("https://faucet.flop.network/limits",headers={"User-Agent":"flop-local-apple-review"}),timeout=30) as r:
            sponsor=json.load(r)["sponsor"]["miner"]
        (results/"sponsor.json").write_text(json.dumps(sponsor,indent=2)+"\n")
        steps.append({"step":"sponsor-read-only","status":"OBSERVED","sponsor":sponsor})
    except Exception as e:steps.append({"step":"sponsor-read-only","status":"UNAVAILABLE","error":type(e).__name__})
    report={"observed_at":datetime.now(timezone.utc).isoformat(),"steps":steps,
            "provider_ready":False,"mining_started":False,"scope":"LOCAL_PREPARATION_ONLY",
            "remaining":["official modelpack verity root","worker contract and TOPLOC","calibration and official Apple eligibility","sponsorship and actual settlement"]}
    for name in ("model-policy","chat","upstream-interface"):
        filename=results/(name+".json")
        if filename.is_file():
            # Only use an output from a successful step of this run, not an older report.
            mapping={"model-policy":"model-package","chat":"local-sampled-chat","upstream-interface":"upstream-interface"}
            if any(x["step"]==mapping[name] and x.get("exit")==0 for x in steps):
                r=json.loads(filename.read_text())
                report[name]={k:r[k] for k in ("status","model","revision","policy_hash","file_count","package_bytes","same_local_seed_replay","image","found") if k in r}
    output.parent.mkdir(parents=True,exist_ok=True)
    output.write_text(json.dumps(report,ensure_ascii=False,indent=2)+"\n")
    print("REPORT="+str(output));print(json.dumps(report,ensure_ascii=False,indent=2))
def main():
    p=argparse.ArgumentParser();p.add_argument("--work",type=Path,required=True);p.add_argument("--cli",type=Path,required=True);p.add_argument("--output",type=Path,required=True);a=p.parse_args()
    run(a.work,a.cli,a.output)
if __name__=="__main__":main()
