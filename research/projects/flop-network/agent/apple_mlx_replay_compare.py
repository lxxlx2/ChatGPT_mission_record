#!/usr/bin/env python3
"""Local cross-engine BF16 prefill comparison; not official CUDA replay or admission."""
import argparse
import hashlib
import json
import math
import platform
import time
from pathlib import Path

from apple_mlx_lane_probe import reference

def load_inputs(work):
    identity=json.loads((work/"results/model-identity-20261215.json").read_text())
    if identity["modelpack"]["modelpack_root_verified"] is not True:
        raise ValueError("LOCAL_MODEL_ROOT_NOT_VERIFIED")
    previous=json.loads((work/"results/local-protocol-20261215.json").read_text())
    chat=previous["chat"]
    if chat["status"]!="LOCAL_TEXT_TURN_AND_TOPK_MATH_PASS":
        raise ValueError("LOCAL_CHAT_NOT_ACCEPTED")
    return Path(identity["modelpack"]["model_dir"]), chat["prompt_token_ids"], chat["lane_reference_matches"]["last_prefill_row"]["lanes"]

def dump(path, report):
    path.parent.mkdir(parents=True,exist_ok=True)
    path.write_text(json.dumps(report,indent=2)+"\n")

def mlx_capture(work, destination):
    from apple_mlx_backend import Engine
    from importlib.metadata import version
    model_dir, ids, prior_lanes=load_inputs(work)
    engine=Engine(model_dir)
    rows=[]
    r=engine.infer_ids(ids,1,capture_rows=rows)
    if len(rows)!=len(ids) or len(rows[-1])!=2048:
        raise ValueError("PREFILL_SHAPE_MISMATCH")
    official,scale=reference(work/"upstream/backend-source-20261215")
    lanes=official(rows[-1],k=8,scale=scale)
    report={"status":"NATIVE_MLX_PREFILL_CAPTURED","model_dir":str(model_dir),
            "prompt_token_ids":ids,"row":rows[-1],"lanes":lanes,"scale":scale,
            "previous_lane_match":lanes==prior_lanes,"hardware":platform.machine(),
            "mlx_version":version("mlx"),"seconds":r["seconds"]}
    dump(destination,report)
    print(json.dumps({k:v for k,v in report.items() if k!="row"},indent=2))

def hf_compare(work, capture, destination):
    import torch
    import transformers
    from transformers import AutoModelForCausalLM
    model_dir, ids, _=load_inputs(work)
    native=json.loads(capture.read_text())
    if native["prompt_token_ids"]!=ids or native["model_dir"]!=str(model_dir):
        raise ValueError("REPLAY_INPUT_MISMATCH")
    torch.set_num_threads(4)
    t0=time.monotonic()
    model=AutoModelForCausalLM.from_pretrained(str(model_dir),dtype=torch.bfloat16,
                                               attn_implementation="sdpa",local_files_only=True).eval()
    if any(p.dtype!=torch.bfloat16 for p in model.parameters()):
        raise ValueError("CPU_REFERENCE_NOT_BF16")
    rows=[]
    def hook(_module,_args,out):
        rows.append(out.detach().float().cpu())
    handle=model.model.norm.register_forward_hook(hook)
    try:
        with torch.inference_mode():
            model(input_ids=torch.tensor([ids],dtype=torch.long),use_cache=False)
    finally:
        handle.remove()
    if len(rows)!=1 or tuple(rows[0].shape)!=(1,len(ids),2048):
        raise ValueError("CPU_REFERENCE_CAPTURE_SHAPE")
    cpu=rows[0][0,-1].tolist()
    mlx=native["row"]
    if len(mlx)!=2048 or not all(math.isfinite(x) for x in mlx+cpu):
        raise ValueError("NONFINITE_OR_BAD_SHAPE")
    official,scale=reference(work/"upstream/backend-source-20261215")
    a=official(mlx,k=8,scale=scale)
    b=official(cpu,k=8,scale=scale)
    if a!=native["lanes"]:
        raise ValueError("NATIVE_EVIDENCE_LANE_MISMATCH")
    errors=[abs(x-y) for x,y in zip(mlx,cpu)]
    ranked=lambda row: sorted(range(len(row)),key=lambda i:(-abs(row[i]),i))
    ra,rb=ranked(mlx),ranked(cpu)
    saturation=lambda lanes:sum(x in (-32768,32767) for x in lanes)
    cosine=sum(x*y for x,y in zip(mlx,cpu))/(math.sqrt(sum(x*x for x in mlx))*math.sqrt(sum(y*y for y in cpu)))
    report={"status":"LOCAL_CROSS_ENGINE_COMPARISON_COMPLETE",
            "scope":"CPU_HF_VS_NATIVE_MLX_NOT_OFFICIAL_CUDA_REPLAY",
            "prompt_token_ids":ids,"dimensions":2048,"mlx_lanes":a,"hf_cpu_lanes":b,
            "exact_lane_match":a==b,"mlx_saturated_lanes":saturation(a),"hf_cpu_saturated_lanes":saturation(b),
            "exact_row_match":mlx==cpu,"exact_coordinate_matches":sum(x==y for x,y in zip(mlx,cpu)),
            "top8_index_overlap":len(set(ra[:8])&set(rb[:8])),
            "top128_index_overlap":len(set(ra[:128])&set(rb[:128])),
            "mae":sum(errors)/len(errors),"max_abs_error":max(errors),"cosine_similarity":cosine,
            "mlx_previous_lane_match":native["previous_lane_match"],
            "torch_version":torch.__version__,"transformers_version":transformers.__version__,
            "cpu_reference_seconds_including_load":round(time.monotonic()-t0,3),
            "official_toploc_verified":False,"DA_verified":False,"provider_ready":False}
    dump(destination,{"summary":report,"mlx_row":mlx,"hf_cpu_row":cpu})
    print(json.dumps(report,indent=2))

def main():
    p=argparse.ArgumentParser(description=__doc__)
    p.add_argument("mode",choices=("capture","compare"))
    p.add_argument("--work",required=True,type=Path)
    p.add_argument("--capture",required=True,type=Path)
    p.add_argument("--output",type=Path)
    a=p.parse_args()
    if a.mode=="capture":
        mlx_capture(a.work,a.capture)
    else:
        if not a.output:
            p.error("compare requires --output")
        hf_compare(a.work,a.capture,a.output)

if __name__=="__main__":
    main()
