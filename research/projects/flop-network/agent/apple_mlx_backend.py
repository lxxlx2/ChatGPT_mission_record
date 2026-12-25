#!/usr/bin/env python3
"""Local MLX inference backend prototype. No chain worker or network admission."""
import argparse
import hashlib
from http.server import BaseHTTPRequestHandler, HTTPServer
import json
from pathlib import Path
import platform
import threading
import time
from urllib.request import Request, urlopen
from apple_mlx_replay import MODEL, REVISION, WEIGHTS, file_sha

MAX_BODY=65536
MAX_PROMPT=4096
MAX_OUTPUT=256

def resolve_model_dir(snapshot=None, *, cache_dir=None):
    """Reuse the exact pinned cached revision, even if non-model docs are absent."""
    if snapshot is None:
        from huggingface_hub import snapshot_download
        snapshot=snapshot_download
    kwargs={"revision":REVISION,"allow_patterns":["*.json","*.safetensors","*.txt","*.model","*.jinja"],
            "local_files_only":True}
    if cache_dir is not None:
        kwargs["cache_dir"]=str(cache_dir)
    directory=Path(snapshot(MODEL,**kwargs))
    if directory.name!=REVISION:
        raise RuntimeError("SNAPSHOT_REVISION_MISMATCH")
    for name in ("config.json","tokenizer.json","tokenizer_config.json",*WEIGHTS):
        if not (directory/name).is_file():
            raise RuntimeError("MODEL_FILE_MISSING:"+name)
    return directory

def request_fields(body):
    if not isinstance(body,dict) or set(body)-{"prompt","max_tokens"}:
        raise ValueError("LOCAL_SCHEMA_ONLY")
    prompt=body.get("prompt")
    n=body.get("max_tokens",32)
    if not isinstance(prompt,str) or not prompt.strip() or len(prompt)>16000:
        raise ValueError("BAD_PROMPT")
    if type(n) is not int or not 1<=n<=MAX_OUTPUT:
        raise ValueError("BAD_MAX_TOKENS")
    return prompt,n

class Engine:
    def __init__(self, directory):
        if platform.system()!="Darwin" or platform.machine()!="arm64":
            raise RuntimeError("APPLE_SILICON_REQUIRED")
        for name,expected in WEIGHTS.items():
            if file_sha(directory/name)!=expected:
                raise RuntimeError("WEIGHT_MISMATCH:"+name)
        import mlx.core as mx
        import numpy as np
        from mlx_lm import load
        from mlx_lm.models.cache import make_prompt_cache
        from mlx.utils import tree_flatten
        self.mx,self.np,self.cache=mx,np,make_prompt_cache
        self.model,self.tok=load(str(directory))
        if any(v.dtype!=mx.bfloat16 for _,v in tree_flatten(self.model.parameters())):
            raise RuntimeError("NON_BF16_PARAMETERS")
        self.capture=[]
        original=self.model.model.norm
        capture=self.capture
        class Capture:
            def __call__(self,x):
                y=original(x)
                capture.append(y)
                return y
        self.model.model.norm=Capture()
        self.lock=threading.Lock()

    def infer(self,prompt,n):
        return self.infer_ids(self.tok.encode(prompt,add_special_tokens=False),n)

    def infer_ids(self,ids,n,*,sampled=False,ignore_eos=False,capture_rows=None,sampling_seed=1):
        mx=self.mx
        if not 1<=len(ids)<=MAX_PROMPT:
            raise ValueError("PROMPT_TOKEN_LIMIT")
        with self.lock:
            start=time.monotonic()
            if sampled:
                from mlx_lm.sample_utils import make_sampler
                mx.random.seed(sampling_seed)
                sampler=make_sampler(temp=0.7,top_p=0.95,top_k=40)
            cache=self.cache(self.model)
            output=[]
            digest=hashlib.sha256()
            prefill_digest=None
            prefill_rows=0
            eos=getattr(self.tok,"eos_token_ids",None)
            if eos is None:
                eos=getattr(self.tok,"eos_token_id",None)
            eos={eos} if isinstance(eos,int) else set(eos or [])
            stop="length"
            for i in range(n):
                self.capture.clear()
                logits=self.model(mx.array([ids if i==0 else [output[-1]]]),cache=cache)
                if len(self.capture)!=1:
                    raise RuntimeError("FINAL_NORM_CAPTURE_COUNT")
                hidden=self.capture[-1]
                if i==0:
                    mx.eval(hidden,logits)
                    if hidden.dtype!=mx.bfloat16 or tuple(hidden.shape)!=(1,len(ids),2048):
                        raise RuntimeError("PREFILL_CAPTURE_SHAPE_OR_DTYPE")
                    raw=self.np.asarray(hidden[0].view(mx.uint16),dtype="<u2").tobytes(order="C")
                    if len(raw)!=len(ids)*2048*2:
                        raise RuntimeError("PREFILL_CAPTURE_BYTE_COUNT")
                    prefill_digest=hashlib.sha256(raw).hexdigest()
                    prefill_rows=len(ids)
                row=hidden[0,-1]
                mx.eval(row,logits)
                if row.dtype!=mx.bfloat16 or row.shape!=(2048,):
                    raise RuntimeError("CAPTURE_SHAPE_OR_DTYPE")
                if capture_rows is not None:
                    # Every actual prefill row, then exactly one row per decode forward.
                    capture_rows.extend(self.np.asarray(hidden[0].astype(mx.float32)).tolist())
                digest.update(self.np.asarray(row.view(mx.uint16),dtype="<u2").tobytes())
                scores=logits[0,-1].astype(mx.float32)
                token=int((sampler(scores) if sampled else mx.argmax(scores)).item())
                output.append(token)
                if not ignore_eos and token in eos:
                    stop="stop"
                    break
            self.capture.clear()
            return {"model":MODEL,"revision":REVISION,"text":self.tok.decode(output),
                    "prompt_tokens":len(ids),"completion_tokens":len(output),
                    "token_ids":output,"finish_reason":stop,
                    "captured_bf16_rows":len(output),"captured_coordinates":len(output)*2048,
                    "local_activation_sha256":digest.hexdigest(),
                    "local_prefill_sha256":prefill_digest,"local_prefill_rows":prefill_rows,
                    "local_prefill_coordinates":prefill_rows*2048,
                    "local_prefill_format":"BF16_ROW_MAJOR_LE_LOCAL_ONLY",
                    "seconds":round(time.monotonic()-start,3),
                    "decode":"mlx_sampled_batch1" if sampled else "greedy_batch1","proof_format":"LOCAL_SHA256_NOT_TOPLOC",
                    "provider_ready":False}

def handler(engine):
    class Handler(BaseHTTPRequestHandler):
        def log_message(self,*args):
            pass
        def send_json(self,status,obj):
            data=json.dumps(obj,ensure_ascii=False).encode()
            self.send_response(status)
            self.send_header("Content-Type","application/json")
            self.send_header("Content-Length",str(len(data)))
            self.end_headers()
            self.wfile.write(data)
        def do_GET(self):
            if self.path=="/health":
                self.send_json(200,{"service":"flop-mlx-local","model_loaded":True,
                                    "provider_ready":False,"scope":"LOCAL_ONLY",
                                    "model":MODEL,"revision":REVISION})
            else:self.send_json(404,{"error":"NOT_FOUND"})
        def do_POST(self):
            if self.path!="/local/infer":
                self.send_json(501,{"error":"OFFICIAL_WORKER_CONTRACT_NOT_IMPLEMENTED"})
                return
            try:
                n=int(self.headers.get("Content-Length","0"))
                if not 0<n<=MAX_BODY:
                    raise ValueError("BAD_LENGTH")
                body=json.loads(self.rfile.read(n))
                prompt,max_tokens=request_fields(body)
                self.send_json(200,engine.infer(prompt,max_tokens))
            except (ValueError,TypeError):
                self.send_json(400,{"error":"INVALID_LOCAL_REQUEST"})
            except Exception as e:
                self.send_json(500,{"error":type(e).__name__})
    return Handler

def smoke(engine):
    server=HTTPServer(("127.0.0.1",0),handler(engine))
    thread=threading.Thread(target=server.serve_forever,daemon=True)
    thread.start()
    try:
        base="http://127.0.0.1:"+str(server.server_port)
        with urlopen(base+"/health",timeout=10) as r:
            health=json.load(r)
        req=Request(base+"/local/infer",data=json.dumps({"prompt":"Explain why a checksum can detect accidental data corruption.","max_tokens":32}).encode(),headers={"Content-Type":"application/json"})
        with urlopen(req,timeout=120) as r:
            a=json.load(r)
        if not (health["model_loaded"] is True and a["completion_tokens"]>0
                and len(a["token_ids"])==a["captured_bf16_rows"]==a["completion_tokens"]
                and a["captured_coordinates"]==2048*a["completion_tokens"]
                and len(a["local_activation_sha256"])==64
                and a["local_prefill_rows"]==a["prompt_tokens"]>0
                and a["local_prefill_coordinates"]==2048*a["prompt_tokens"]
                and len(a["local_prefill_sha256"])==64
                and a["provider_ready"] is False):
            raise RuntimeError("LOCAL_SMOKE_FAILED")
        return {"status":"LOCAL_HTTP_INFERENCE_PASS","health":health,"inference":a}
    finally:
        server.shutdown()
        server.server_close()
        thread.join()

def main():
    p=argparse.ArgumentParser(description=__doc__)
    p.add_argument("--model-dir",type=Path)
    p.add_argument("--cache-dir",type=Path)
    p.add_argument("--output",type=Path)
    p.add_argument("--serve",action="store_true")
    p.add_argument("--port",type=int,default=18767)
    args=p.parse_args()
    engine=Engine(args.model_dir or resolve_model_dir(cache_dir=args.cache_dir))
    if args.serve:
        with HTTPServer(("127.0.0.1",args.port),handler(engine)) as server:
            print("LOCAL_ONLY http://127.0.0.1:"+str(args.port),flush=True)
            server.serve_forever()
    else:
        report=smoke(engine)
        text=json.dumps(report,ensure_ascii=False,indent=2)
        if args.output:
            args.output.parent.mkdir(parents=True,exist_ok=True)
            args.output.write_text(text+"\n")
        print(text)

if __name__=="__main__":
    main()
