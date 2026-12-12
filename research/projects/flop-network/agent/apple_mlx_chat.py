#!/usr/bin/env python3
"""Loopback OpenAI text-chat subset with genuine MLX inference, not FLOP worker admission."""
import argparse
import json
from http.server import HTTPServer, BaseHTTPRequestHandler
from pathlib import Path
import threading
import time
import uuid
from urllib.request import Request, urlopen
from apple_mlx_backend import Engine, MAX_OUTPUT, MAX_BODY
from apple_mlx_replay import MODEL
from apple_miner_prepare import POLICY_HASH

def parse_chat(body):
    allowed={"model","messages","max_tokens","temperature","top_p","top_k","seed","stream"}
    if not isinstance(body,dict) or set(body)-allowed:
        raise ValueError("UNSUPPORTED_CHAT_FIELDS")
    if body.get("model") not in (MODEL,MODEL.lower()):
        raise ValueError("MODEL_MISMATCH")
    for k,v in {"temperature":0.7,"top_p":0.95,"top_k":40,"seed":1,"stream":False}.items():
        if k in body and (body[k]!=v or type(body[k]) is bool and k!="stream"):
            raise ValueError("UNSUPPORTED_PARAMETER:"+k)
    messages=body.get("messages")
    if not isinstance(messages,list) or not messages or len(messages)>64:
        raise ValueError("INVALID_MESSAGES")
    for m in messages:
        if not isinstance(m,dict) or set(m)!={"role","content"} or m["role"] not in ("system","user","assistant") or not isinstance(m["content"],str):
            raise ValueError("TEXT_CHAT_ONLY")
    if messages[-1]["role"]!="user" or sum(len(m["content"]) for m in messages)>16000:
        raise ValueError("INVALID_MESSAGES")
    n=body.get("max_tokens",32)
    if type(n) is not int or not 1<=n<=MAX_OUTPUT:
        raise ValueError("LOCAL_OUTPUT_LIMIT")
    return messages,n

def generate(engine,body):
    messages,n=parse_chat(body)
    rendered=engine.tok.apply_chat_template(messages,tokenize=False,add_generation_prompt=True)
    ids=engine.tok.encode(rendered,add_special_tokens=False)
    r=engine.infer_ids(ids,n,sampled=True)
    return {"id":"chatcmpl-"+uuid.uuid4().hex,"object":"chat.completion","created":int(time.time()),
            "model":MODEL,"choices":[{"index":0,"message":{"role":"assistant","content":r["text"]},"finish_reason":r["finish_reason"]}],
            "usage":{"prompt_tokens":r["prompt_tokens"],"completion_tokens":r["completion_tokens"],
                     "total_tokens":r["prompt_tokens"]+r["completion_tokens"]},
            "flop_local":{"policy_reference":POLICY_HASH,"sampling":{"temperature":0.7,"top_p":0.95,"top_k":40,"seed":1},
                          "prompt_ids":ids,"generated_ids":r["token_ids"],"activation_sha256":r["local_activation_sha256"],
                          "captured_rows":r["captured_bf16_rows"],"seconds":r["seconds"],"provider_ready":False,
                          "prefill_rows":r["local_prefill_rows"],"prefill_sha256":r["local_prefill_sha256"],
                          "prefill_coordinates":r["local_prefill_coordinates"],"prefill_format":r["local_prefill_format"],
                          "proof_format":"LOCAL_SHA256_NOT_TOPLOC","official_policy_replay_verified":False}}

def handler(engine):
    class H(BaseHTTPRequestHandler):
        def log_message(self,*args):pass
        def send_json(self,status,obj):
            data=json.dumps(obj,ensure_ascii=False).encode()
            self.send_response(status);self.send_header("Content-Type","application/json")
            self.send_header("Content-Length",str(len(data)));self.end_headers();self.wfile.write(data)
        def do_GET(self):
            if self.path=="/health":
                self.send_json(200,{"scope":"LOCAL_ONLY","provider_ready":False,"model":MODEL})
            elif self.path=="/v1/models":
                self.send_json(200,{"object":"list","data":[{"id":MODEL,"object":"model","owned_by":"local"}]})
            else:self.send_json(404,{"error":"NOT_FOUND"})
        def do_POST(self):
            if self.path!="/v1/chat/completions":
                self.send_json(501,{"error":"OFFICIAL_CALIBRATION_OR_PROOF_NOT_IMPLEMENTED"});return
            try:
                n=int(self.headers.get("Content-Length","0"))
                if not 0<n<=MAX_BODY:raise ValueError("BAD_LENGTH")
                self.send_json(200,generate(engine,json.loads(self.rfile.read(n))))
            except (ValueError,TypeError,KeyError) as e:
                self.send_json(400,{"error":str(e)})
            except Exception as e:self.send_json(500,{"error":type(e).__name__})
    return H

def smoke(engine):
    with HTTPServer(("127.0.0.1",0),handler(engine)) as srv:
        t=threading.Thread(target=srv.serve_forever,daemon=True);t.start()
        try:
            url=f"http://127.0.0.1:{srv.server_port}/v1/chat/completions"
            body=json.dumps({"model":MODEL,"messages":[{"role":"user","content":"Explain in one sentence why a checksum detects accidental corruption."}],"max_tokens":32}).encode()
            results=[]
            for _ in range(2):
                with urlopen(Request(url,data=body,headers={"Content-Type":"application/json"}),timeout=120) as r:
                    results.append(json.load(r))
            a,b=results
            ea,eb=a["flop_local"],b["flop_local"]
            if not ea["generated_ids"] or len(ea["generated_ids"])!=ea["captured_rows"] or len(ea["activation_sha256"])!=64:
                raise RuntimeError("LOCAL_CHAT_CAPTURE_MISMATCH")
            if not (ea["prefill_rows"]==len(ea["prompt_ids"])>0 and ea["prefill_coordinates"]==2048*ea["prefill_rows"] and len(ea["prefill_sha256"])==64):
                raise RuntimeError("LOCAL_CHAT_PREFILL_MISMATCH")
            same=all(ea[k]==eb[k] for k in ("prompt_ids","generated_ids","activation_sha256","prefill_rows","prefill_sha256","prefill_coordinates"))
            return {"status":"LOCAL_CHAT_HTTP_PASS" if same else "LOCAL_CHAT_REPLAY_MISMATCH",
                    "same_local_seed_replay":same,"response":a,"official_worker_ready":False}
        finally:srv.shutdown();t.join()

def main():
    p=argparse.ArgumentParser(description=__doc__)
    p.add_argument("--model-dir",type=Path,required=True)
    p.add_argument("--output",type=Path)
    p.add_argument("--serve",action="store_true")
    p.add_argument("--port",type=int,default=18767)
    a=p.parse_args()
    engine=Engine(a.model_dir)
    if a.serve:
        with HTTPServer(("127.0.0.1",a.port),handler(engine)) as srv:
            print(f"LOCAL_ONLY http://127.0.0.1:{a.port}/v1",flush=True)
            srv.serve_forever()
    else:
        r=smoke(engine);s=json.dumps(r,ensure_ascii=False,indent=2)+"\n"
        if a.output:a.output.write_text(s)
        print(s,end="")
        if not r["same_local_seed_replay"]:raise SystemExit(2)
if __name__=="__main__":main()
