"""One real local BF16 prefill TOPK comparison; not a network proof or admission."""
import ast, hashlib, json, math
from pathlib import Path
from apple_mlx_backend import Engine

PIN="8e8bfadbaef39a82b90f43a3072e4d2890ac93fbc38466ec0902200d63b1090a"

def reference(folder):
    files=[p for p in folder.glob("*-lane_producer.py") if hashlib.sha256(p.read_bytes()).hexdigest()==PIN]
    if len(files)!=1:raise ValueError("PINNED_LANE_SOURCE_NOT_FOUND")
    tree=ast.parse(files[0].read_text())
    values={}
    funcs=[]
    for n in tree.body:
        if isinstance(n,ast.Assign):
            for t in n.targets:
                if isinstance(t,ast.Name) and t.id in ("DEFAULT_K","DEFAULT_SCALE"):
                    values[t.id]=ast.literal_eval(n.value)
        if isinstance(n,ast.AnnAssign) and isinstance(n.target,ast.Name) and n.target.id in ("DEFAULT_K","DEFAULT_SCALE"):
            values[n.target.id]=ast.literal_eval(n.value)
        if isinstance(n,ast.FunctionDef) and n.name in ("quantize_i16","topk_lanes"):
            if n.decorator_list:raise ValueError("UNREVIEWED_DECORATOR")
            funcs.append(n)
    if set(values)!={"DEFAULT_K","DEFAULT_SCALE"} or len(funcs)!=2:
        raise ValueError("PINNED_CONTRACT_CONSTANTS_UNAVAILABLE")
    scale=values["DEFAULT_SCALE"]
    if type(scale) not in (int,float) or not math.isfinite(scale) or scale<=0:raise ValueError("INVALID_SCALE")
    # Execute only the two previously reviewed pure mathematical functions from
    # the digest-pinned public source, with no import or filesystem capability.
    for n in funcs:
        n.returns=None
        for arg in n.args.args+n.args.kwonlyargs:arg.annotation=None
        for child in ast.walk(n):
            if isinstance(child,(ast.Import,ast.ImportFrom,ast.Attribute,ast.Global,ast.Nonlocal)):
                raise ValueError("UNREVIEWED_REFERENCE_AST")
    ns={"__builtins__":{"int":int,"float":float,"round":round,"abs":abs,"len":len,
                        "enumerate":enumerate,"sorted":sorted,"ValueError":ValueError},**values}
    exec(compile(ast.fix_missing_locations(ast.Module(body=funcs,type_ignores=[])),"<pinned-lane-math>","exec"),ns)
    return ns["topk_lanes"],scale

def candidate(hidden,k,scale):
    if k<1 or len(hidden)<k or not all(math.isfinite(v) for v in hidden):
        raise ValueError("INVALID_HIDDEN")
    ranked=sorted(range(len(hidden)),key=lambda i:(-abs(hidden[i]),i))[:k]
    return [max(-32768,min(32767,round(float(hidden[i])*scale))) for i in ranked]

def run(work):
    official,scale=reference(work/"upstream/backend-source-local")
    for h in ([1.0,-1.0,0.5,-0.5],[1e9,-1e9,0.0],[0.0,0.0,0.0]):
        if candidate(h,2,scale)!=official(h,k=2,scale=scale):raise ValueError("LOCAL_MATH_MISMATCH")
    engine=Engine(work/"models/qwen3-1.7b")
    capture=[]
    original=engine.model.model.norm
    class First:
        def __call__(self,x):
            y=original(x)
            if not capture:capture.append(y)
            return y
    engine.model.model.norm=First()
    ids=engine.tok.encode("Explain the difference between a checksum and a cryptographic hash.",add_special_tokens=False)
    r=engine.infer_ids(ids,1)
    if len(capture)!=1:raise ValueError("FIRST_PREFILL_NOT_CAPTURED")
    mx=engine.mx
    h=capture[0]
    mx.eval(h)
    if tuple(h.shape)!=(1,len(ids),2048) or h.dtype!=mx.bfloat16:raise ValueError("REAL_PREFILL_SHAPE")
    raw=engine.np.asarray(h[0].view(mx.uint16),dtype="<u2").tobytes(order="C")
    if hashlib.sha256(raw).hexdigest()!=r["local_prefill_sha256"]:raise ValueError("PREFILL_BINDING_MISMATCH")
    flat=engine.np.asarray(h[0].astype(mx.float32)).reshape(-1).tolist()
    a=candidate(flat,8,scale);b=official(flat,k=8,scale=scale)
    if a!=b:raise ValueError("LOCAL_TOPK_REFERENCE_MISMATCH")
    return {"status":"LOCAL_REAL_PREFILL_TOPK_REFERENCE_MATCH","prompt_tokens":len(ids),"coordinates":len(flat),
            "prefill_sha256":r["local_prefill_sha256"],"k":8,"scale":scale,"lanes":a,"reference_source_sha256":PIN,
            "official_validator_replay_verified":False,"official_toploc_verified":False,"provider_ready":False}
if __name__=="__main__":
    print(json.dumps(run(Path.home()/"Library/Application Support/FLOPMiner"),indent=2))
