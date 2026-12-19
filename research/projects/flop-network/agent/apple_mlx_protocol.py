#!/usr/bin/env python3
"""Native MLX model-calibration evidence and text-turn rehearsal. Local only."""
from __future__ import annotations
import argparse
import ast
import hashlib
import json
import math
import struct
from pathlib import Path

from apple_mlx_backend import Engine, MAX_PROMPT, MAX_OUTPUT, resolve_model_dir
from apple_mlx_replay import MODEL, REVISION
from apple_mlx_lane_probe import reference, candidate

CALIBRATION_SHA = "25271660d2a8ebe26718a8819096f6d55f4abc04470cf680300df33f65012c0d"
CODEC_SHA = "7612a329efa05035163ea4e935784c38f5a878d3c0ead6058c2e707ba29fdbba"

def pinned_source(folder, name, digest):
    matches = [p for p in folder.glob("*-"+name)
               if hashlib.sha256(p.read_bytes()).hexdigest() == digest]
    if len(matches) != 1:
        raise ValueError("PINNED_SOURCE_NOT_FOUND:"+name)
    return ast.parse(matches[0].read_text())

def reference_functions(tree, constants, functions):
    # Reuse only the known evidence/math declarations of the digest-pinned release.
    nodes = []
    for n in tree.body:
        if isinstance(n, ast.Assign) and any(isinstance(t, ast.Name) and t.id in constants for t in n.targets):
            nodes.append(n)
        elif isinstance(n, ast.AnnAssign) and isinstance(n.target, ast.Name) and n.target.id in constants:
            nodes.append(n)
        elif isinstance(n, ast.FunctionDef) and n.name in functions:
            nodes.append(n)
    scope = {"hashlib": hashlib, "math": math, "struct": struct}
    exec(compile(ast.Module(body=nodes, type_ignores=[]), "<pinned-public-evidence>", "exec"), scope)
    for key in constants | functions:
        if key not in scope:
            raise ValueError("PINNED_DECLARATION_NOT_FOUND:"+key)
    return scope

def calibration(engine, folder):
    ns = reference_functions(
        pinned_source(folder, "calibration.py", CALIBRATION_SHA),
        {"EVIDENCE_VERSION", "EVIDENCE_K", "EVIDENCE_SCALE", "EVIDENCE_DOMAIN", "_I32"},
        {"evidence_row", "evidence_root", "calibration_evidence"},
    )
    ids = engine.tok.encode("Explain why a hash commits to its input.", add_special_tokens=False)
    generated = 16
    rows = []
    r = engine.infer_ids(ids, generated, ignore_eos=True, capture_rows=rows)
    if r["completion_tokens"] != generated or r["finish_reason"] != "length":
        raise ValueError("EXACT_CALIBRATION_LENGTH_NOT_MET")
    evidence = ns["calibration_evidence"](rows, prompt_tokens=len(ids),
                                           generated_tokens=generated, hidden=2048)
    return {"status": "LOCAL_MODEL_CALIBRATION_EVIDENCE_GENERATED",
            "official_reference_sha256": CALIBRATION_SHA,
            "prompt_token_ids": ids, "output_token_ids": r["token_ids"],
            "prompt_tokens": len(ids), "generated_tokens": generated,
            "captured_rows": len(rows), "evidence": evidence,
            "seconds": r["seconds"], "observer_verified": False}

def chat(engine, folder, model_dir):
    from transformers import AutoTokenizer
    tokenizer = AutoTokenizer.from_pretrained(str(model_dir), local_files_only=True)
    request = {"version": "flop.chat-turn.v2", "model": MODEL,
               "messages": [{"role":"user", "content":"Explain a checksum in one short sentence."}],
               "max_tokens": 32}
    raw = json.dumps(request, ensure_ascii=False, separators=(",",":"))
    template = tokenizer.get_chat_template(tools=None)
    rendered = tokenizer.apply_chat_template(request["messages"], tools=None, chat_template=template,
                    tokenize=False, add_generation_prompt=True, enable_thinking=False)
    ids = tokenizer.encode(rendered, add_special_tokens=False)
    if engine.tok.encode(rendered, add_special_tokens=False) != ids:
        raise ValueError("LOCAL_TOKENIZER_MISMATCH")
    if len(ids)>MAX_PROMPT or request["max_tokens"]>MAX_OUTPUT:
        raise ValueError("LOCAL_CONTEXT_LIMIT")
    rows = []
    r = engine.infer_ids(ids, request["max_tokens"], sampled=True, sampling_seed=1, capture_rows=rows)
    if len(rows) != len(ids)+r["completion_tokens"]-1:
        raise ValueError("LOCAL_CAPTURE_ROW_COUNT")
    token_hash = reference_functions(pinned_source(folder,"chat_codec.py",CODEC_SHA),
                                      set(), {"token_ids_hash"})["token_ids_hash"]
    official, scale = reference(folder)
    # Both plausible capture layouts are reported until the actual capture hook is inspected.
    layouts = {"full_prefill":[x for row in rows[:len(ids)] for x in row],
               "last_prefill_row": rows[len(ids)-1]}
    lanes = {}
    for name, hidden in layouts.items():
        a = candidate(hidden, 8, scale)
        b = official(hidden, k=8, scale=scale)
        if a != b:
            raise ValueError("TOPK_REFERENCE_MISMATCH:"+name)
        lanes[name] = {"lanes":a, "coordinates":len(hidden), "reference_match":True}
    return {"status":"LOCAL_TEXT_TURN_AND_TOPK_MATH_PASS",
            "request_sha256":hashlib.sha256(raw.encode()).hexdigest(),
            "template_sha256":hashlib.sha256(template.encode()).hexdigest(),
            "rendered_prompt_sha256":hashlib.sha256(rendered.encode()).hexdigest(),
            "prompt_token_ids_hash":token_hash(ids), "prompt_token_ids":ids,
            "output_token_ids":r["token_ids"], "output":r["text"],
            "finish_reason":r["finish_reason"], "prompt_tokens":len(ids),
            "completion_tokens":r["completion_tokens"], "prefill_rows":len(ids),
            "local_sampling":{"temperature":0.7,"top_p":0.95,"top_k":40,"seed":1},
            "lane_reference_matches":lanes, "lane_scale":scale,
            "capture_layout_verified":False, "official_sampling_replay_verified":False,
            "modelpack_root_verified":False, "seconds":r["seconds"]}

def main():
    p=argparse.ArgumentParser(description=__doc__)
    p.add_argument("--work",type=Path,required=True)
    p.add_argument("--output",type=Path,required=True)
    a=p.parse_args()
    folder=a.work/"upstream/backend-source-20261215"
    model_dir=a.work/"models/qwen3-1.7b"
    if not model_dir.is_dir():
        model_dir=resolve_model_dir(cache_dir=a.work/"huggingface/hub")
    engine=Engine(model_dir)
    report={"scope":"LOCAL_PROTOCOL_REHEARSAL_ONLY","model":MODEL,"revision":REVISION,
            "provider_ready":False,"mining_started":False,"official_toploc_verified":False,
            "modelpack_root_verified":False,"DA_verified":False}
    for key, action in (("calibration",lambda:calibration(engine,folder)),
                        ("chat",lambda:chat(engine,folder,model_dir))):
        try:
            report[key]=action()
        except Exception as e:
            report[key]={"status":"FAILED","error":type(e).__name__,"detail":str(e)}
    report["status"]="LOCAL_PROTOCOL_REHEARSAL_PASS" if all(report[k]["status"]!="FAILED" for k in ("calibration","chat")) else "LOCAL_PROTOCOL_REHEARSAL_INCOMPLETE"
    a.output.parent.mkdir(parents=True,exist_ok=True)
    a.output.write_text(json.dumps(report,ensure_ascii=False,indent=2)+"\n")
    print(json.dumps(report,ensure_ascii=False,indent=2))
    if report["status"]!="LOCAL_PROTOCOL_REHEARSAL_PASS":
        raise SystemExit(1)

if __name__=="__main__":
    main()
