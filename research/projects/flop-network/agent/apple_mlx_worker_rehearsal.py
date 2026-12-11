"""Loopback-only, one-shot Worker wire-contract rehearsal. Never starts a worker."""
import hashlib, hmac, json, math, re, secrets, threading
from http.server import HTTPServer, BaseHTTPRequestHandler
from pathlib import Path
from urllib.request import Request,urlopen
from urllib.error import HTTPError
from apple_mlx_backend import Engine, MODEL, MAX_PROMPT, MAX_OUTPUT
from apple_miner_prepare import MODEL_HASH, POLICY_HASH
from apple_mlx_calibration_probe import constants,evidence
from apple_mlx_lane_probe import candidate

H=re.compile(r"(?:0x)?[0-9a-fA-F]{64}")
LAYER=4294967295

def hex32(value):
    if not isinstance(value,str) or not H.fullmatch(value):raise ValueError("BAD_HASH")
    return value.removeprefix("0x").lower()

def strict_int(v,lo,hi):
    if type(v) is not int or not lo<=v<=hi:raise ValueError("BAD_INTEGER")
    return v

def calibration_request(body,vocab):
    if not isinstance(body,dict) or set(body)!={"prompt_token_ids","generated_tokens"}:
        raise ValueError("CALIBRATION_FIELDS")
    ids=body["prompt_token_ids"]
    if not isinstance(ids,list) or not 1<=len(ids)<=MAX_PROMPT:
        raise ValueError("LOCAL_PROMPT_LIMIT")
    for i in ids:strict_int(i,0,vocab-1)
    d=strict_int(body["generated_tokens"],1,MAX_OUTPUT)
    if len(ids)+d>40960:raise ValueError("CONTEXT_LIMIT")
    return ids,d

def chat_request(body):
    # Historical raw text path only. Structured/tool turns and DIFR are not
    # silently substituted with an approximation.
    if not isinstance(body,dict) or set(body)-{"model","prompt","max_tokens","temperature","top_p","top_k","toploc","stream"}:
        raise ValueError("UNSUPPORTED_LOCAL_CHAT_FIELDS")
    if body.get("model")!=MODEL or body.get("stream",False) is not False:
        raise ValueError("MODEL_OR_STREAM")
    prompt=body.get("prompt")
    if not isinstance(prompt,str) or not prompt or len(prompt)>16000:raise ValueError("PROMPT")
    d=strict_int(body.get("max_tokens",32),1,MAX_OUTPUT)
    for name,want in (("temperature",0.7),("top_p",0.95),("top_k",40)):
        value=body.get(name,want)
        if type(value) not in (int,float) or value!=want:raise ValueError("POLICY_SAMPLING_CONFLICT")
    t=body.get("toploc")
    if not isinstance(t,dict) or set(t)-{"task_hash","model_hash","prompt_hash","decode_policy_hash","seed","precision","layer_index","turn","producer","k"}:
        raise ValueError("TOPLOC_BINDING_FIELDS")
    bind={k:hex32(t.get(k)) for k in ("task_hash","model_hash","prompt_hash","decode_policy_hash","seed")}
    if bind["model_hash"]!=hex32(MODEL_HASH) or bind["decode_policy_hash"]!=hex32(POLICY_HASH):
        raise ValueError("MODEL_POLICY_HASH_MISMATCH")
    if bind["prompt_hash"]!=hashlib.sha256(prompt.encode()).hexdigest():raise ValueError("PROMPT_HASH_MISMATCH")
    if t.get("precision")!="bf16" or t.get("producer","topk")!="topk":raise ValueError("UNSUPPORTED_PRECISION_OR_PRODUCER")
    layer=t.get("layer_index",LAYER)
    if type(layer) is not int or layer not in (-1,LAYER):raise ValueError("LAYER")
    bind.update(precision="bf16",layer_index=LAYER,turn=strict_int(t.get("turn",0),0,2**32-1))
    k=strict_int(t.get("k",8),1,8)
    return prompt,d,bind,k

def full_evidence(rows,p,d,c):
    root=evidence(rows,p,d,2048,c)
    k=c["EVIDENCE_K"];scale=c["EVIDENCE_SCALE"]
    pairs=[[[i,round(row[i]*scale)] for i in sorted(range(2048),key=lambda i:(-abs(row[i]),i))[:k]] for row in rows]
    return {"version":c["EVIDENCE_VERSION"],"hidden":2048,"k":k,"scale":scale,
            "prefill_rows":p,"decode_rows":d-1,"rows":pairs,"root":root}

class LocalWire:
    def __init__(self,engine,c):
        self.e=engine;self.c=c
        # Actual checkpoint embedding table, not a guessed vocabulary.
        self.vocab=int(engine.model.model.embed_tokens.weight.shape[0])
    def generate(self,ids,d,seed=None):
        e=self.e;mx=e.mx
        if not 1<=len(ids)<=MAX_PROMPT:raise ValueError("LOCAL_PROMPT_LIMIT")
        output=[];rows=[];prefill=None;stop="length"
        with e.lock:
            cache=e.cache(e.model)
            if seed is not None:
                from mlx_lm.sample_utils import make_sampler
                mx.random.seed(seed)
                sampler=make_sampler(temp=0.7,top_p=0.95,top_k=40)
            eos=getattr(e.tok,"eos_token_ids",None)
            if eos is None:eos=getattr(e.tok,"eos_token_id",None)
            eos={eos} if isinstance(eos,int) else set(eos or [])
            try:
                for i in range(d):
                    e.capture.clear()
                    logits=e.model(mx.array([ids if i==0 else [output[-1]]]),cache=cache)
                    if len(e.capture)!=1:raise RuntimeError("CAPTURE_COUNT")
                    h=e.capture[0]
                    expected=len(ids) if i==0 else 1
                    if tuple(h.shape)!=(1,expected,2048) or h.dtype!=mx.bfloat16:raise RuntimeError("CAPTURE_SHAPE")
                    mx.eval(h,logits)
                    rr=e.np.asarray(h[0].astype(mx.float32)).tolist()
                    if i==0:
                        prefill=hashlib.sha256(e.np.asarray(h[0].view(mx.uint16),dtype="<u2").tobytes(order="C")).hexdigest()
                    rows.extend(rr)
                    s=logits[0,-1].astype(mx.float32)
                    output.append(int((mx.argmax(s) if seed is None else sampler(s)).item()))
                    if seed is not None and output[-1] in eos:
                        stop="stop";break
            finally:e.capture.clear()
        return output,rows,prefill,stop
    def calibrate(self,body):
        ids,d=calibration_request(body,self.vocab)
        output,rows,_,_=self.generate(ids,d)
        if len(output)!=d:raise RuntimeError("CALIBRATION_LENGTH")
        return {"model":MODEL,"model_hash":MODEL_HASH,"prompt_tokens":len(ids),"output_token_ids":output,
                "evidence":full_evidence(rows,len(ids),d,self.c),"local_rehearsal":True,"provider_ready":False}
    def chat(self,body):
        prompt,d,bind,k=chat_request(body)
        # Historical raw path uses native tokenizer defaults; no claim of
        # vLLM/HF tokenization or sampled replay equivalence.
        ids=self.e.tok.encode(prompt)
        output,rows,sha,stop=self.generate(ids,d,int(bind["seed"][:16],16))
        flat=[v for row in rows[:len(ids)] for v in row]
        lanes=candidate(flat,k,1000.0)
        return {"model":MODEL,"choices":[{"index":0,"message":{"role":"assistant","content":self.e.tok.decode(output)},"finish_reason":stop}],
                "usage":{"prompt_tokens":len(ids),"completion_tokens":len(output)},
                "local_toploc_candidate":{"binding":bind,"producer":"topk","lanes":lanes,"precision":"bf16",
                   "capture":{"shape":[len(ids),2048],"prefill_sha256":sha},
                   "sampling":{"seed":bind["seed"],"temperature":0.7,"top_p":0.95,"top_k":40,"token_ids":output},
                   "prompt_token_ids":ids,"saturated_lanes":sum(x in (-32768,32767) for x in lanes)},
                "local_rehearsal":True,"provider_ready":False,"official_toploc_verified":False}

def handler(wire,key):
    class Hdl(BaseHTTPRequestHandler):
        def log_message(self,*a):pass
        def send(self,status,data):
            raw=json.dumps(data,allow_nan=False).encode()
            self.send_response(status);self.send_header("Content-Type","application/json")
            self.send_header("Content-Length",str(len(raw)));self.end_headers();self.wfile.write(raw)
        def authorized(self):
            return hmac.compare_digest(self.headers.get("Authorization",""),"Bearer "+key)
        def do_GET(self):
            if not self.authorized():return self.send(401,{"error":"UNAUTHORIZED"})
            if self.path!="/health":return self.send(404,{"error":"NOT_FOUND"})
            self.send(200,{"ok":True,"local_rehearsal":True,"provider_ready":False,"official_worker_ready":False})
        def do_POST(self):
            if not self.authorized():return self.send(401,{"error":"UNAUTHORIZED"})
            if self.path not in ("/v1/calibration/generate","/v1/chat/completions"):
                return self.send(404,{"error":"NOT_FOUND"})
            try:
                n=int(self.headers.get("Content-Length","0"))
                if not 0<n<=65536:raise ValueError("BODY_LIMIT")
                def pairs(items):
                    result={}
                    for k,v in items:
                        if k in result:raise ValueError("DUPLICATE_FIELD")
                        result[k]=v
                    return result
                def bad_constant(_):raise ValueError("NONFINITE_JSON")
                body=json.loads(self.rfile.read(n),object_pairs_hook=pairs,parse_constant=bad_constant)
                result=wire.calibrate(body) if self.path.endswith("generate") else wire.chat(body)
                self.send(200,result)
            except (ValueError,TypeError,OverflowError):self.send(400,{"error":"INVALID_LOCAL_REQUEST"})
            except Exception as e:self.send(500,{"error":type(e).__name__})
    return Hdl

def smoke(work):
    wire=LocalWire(Engine(work/"models/qwen3-1.7b"),constants(work/"upstream/backend-source-local"))
    key=secrets.token_hex(32)
    server=HTTPServer(("127.0.0.1",0),handler(wire,key))
    thread=threading.Thread(target=server.serve_forever,daemon=True);thread.start()
    base=f"http://127.0.0.1:{server.server_port}"
    def call(path,body=None,auth=True,expect=200):
        headers={"Authorization":"Bearer "+key} if auth else {}
        data=None if body is None else json.dumps(body).encode()
        if data is not None:headers["Content-Type"]="application/json"
        try:
            with urlopen(Request(base+path,data=data,headers=headers),timeout=120) as r:
                status=r.status;obj=json.load(r)
        except HTTPError as err:
            status=err.code;obj=json.load(err)
        if status!=expect:raise RuntimeError("HTTP_STATUS_"+str(status)+"_EXPECTED_"+str(expect))
        return obj
    try:
        call("/health",auth=False,expect=401)
        health=call("/health")
        if health["provider_ready"] is not False:raise RuntimeError("READINESS_GATE")
        ids=wire.e.tok.encode("Define a checksum.",add_special_tokens=False)
        cal=call("/v1/calibration/generate",{"prompt_token_ids":ids,"generated_tokens":3})
        ev=cal["evidence"]
        if ev["prefill_rows"]!=len(ids) or ev["decode_rows"]!=2 or len(ev["rows"])!=len(ids)+2 or len(cal["output_token_ids"])!=3:
            raise RuntimeError("WIRE_CALIBRATION_SHAPE")
        call("/v1/calibration/generate",{"prompt_token_ids":[True],"generated_tokens":3},expect=400)
        prompt="Define a checksum."
        body={"model":MODEL,"prompt":prompt,"max_tokens":4,"toploc":{"task_hash":hashlib.sha256(b"local-only-test").hexdigest(),
          "model_hash":MODEL_HASH,"decode_policy_hash":POLICY_HASH,"prompt_hash":hashlib.sha256(prompt.encode()).hexdigest(),
          "seed":"0000000000000002"+"0"*48,"precision":"bf16","turn":0,"k":8}}
        result=call("/v1/chat/completions",body)
        a=result["local_toploc_candidate"]
        bad={**body,"toploc":{**body["toploc"],"prompt_hash":"0"*64}}
        call("/v1/chat/completions",bad,expect=400)
        call("/v1/chat/completions",{**body,"temperature":0},expect=400)
        call("/v1/chat/completions",{**body,"chat_request":"{}"},expect=400)
        return {"status":"LOCAL_WORKER_WIRE_REHEARSAL_PASS","authentication_negative_pass":True,
                "calibration":{"prompt_tokens":len(ids),"decode_rows":2,"root":ev["root"],"rows":len(ev["rows"])},
                "chat":{"usage":result["usage"],"seed":a["binding"]["seed"],"lanes":a["lanes"],
                        "saturated_lanes":a["saturated_lanes"],"prefill_sha256":a["capture"]["prefill_sha256"]},
                "negative_binding_policy_and_schema_pass":True,"official_worker_connected":False,
                "official_toploc_verified":False,"official_oracle_verified":False,"provider_ready":False}
    finally:server.shutdown();server.server_close();thread.join()
if __name__=="__main__":
    print(json.dumps(smoke(Path.home()/"Library/Application Support/FLOPMiner"),indent=2))
