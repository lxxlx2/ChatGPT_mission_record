"""Local calibration shape and evidence-root candidate; no registration or oracle work."""
import ast, hashlib, json, math, struct
from pathlib import Path
from apple_mlx_backend import Engine

PIN="25271660d2a8ebe26718a8819096f6d55f4abc04470cf680300df33f65012c0d"
NAMES={"EVIDENCE_DOMAIN","EVIDENCE_VERSION","EVIDENCE_K","EVIDENCE_SCALE"}

def constants(folder):
    matches=[p for p in folder.glob("*-calibration.py") if hashlib.sha256(p.read_bytes()).hexdigest()==PIN]
    if len(matches)!=1:raise ValueError("PINNED_CALIBRATION_SOURCE_MISSING")
    result={}
    for node in ast.parse(matches[0].read_text()).body:
        if isinstance(node,ast.Assign):
            names=[t.id for t in node.targets if isinstance(t,ast.Name)]
        elif isinstance(node,ast.AnnAssign) and isinstance(node.target,ast.Name):
            names=[node.target.id]
        else:continue
        for name in names:
            if name in NAMES:result[name]=ast.literal_eval(node.value)
    if set(result)!=NAMES:raise ValueError("CALIBRATION_CONSTANTS_MISSING")
    if not isinstance(result["EVIDENCE_DOMAIN"],bytes) or any(type(result[k]) is not int or result[k]<=0 for k in NAMES-{"EVIDENCE_DOMAIN"}):
        raise ValueError("CALIBRATION_CONSTANT_TYPES")
    return result

def evidence(rows,p,d,width,c):
    k=c["EVIDENCE_K"];scale=c["EVIDENCE_SCALE"];version=c["EVIDENCE_VERSION"]
    if not (1<=k<=width and p>=1 and d>=1 and len(rows)==p+d-1):raise ValueError("BAD_EVIDENCE_SHAPE")
    digest=hashlib.sha256(c["EVIDENCE_DOMAIN"])
    digest.update(struct.pack("<6I",version,width,k,scale,p,d-1))
    for row in rows:
        if len(row)!=width or not all(math.isfinite(v) for v in row):raise ValueError("BAD_ROW")
        ranked=sorted(range(width),key=lambda i:(-abs(row[i]),i))[:k]
        for i in ranked:
            q=round(row[i]*scale)
            if not -(1<<31)<=q<(1<<31):raise ValueError("I32_RANGE")
            digest.update(struct.pack("<Ii",i,q))
    return digest.hexdigest()

def run(work):
    c=constants(work/"upstream/backend-source-local")
    engine=Engine(work/"models/qwen3-1.7b")
    mx=engine.mx
    ids=engine.tok.encode("Explain why checksums detect accidental errors.",add_special_tokens=False)
    d=8
    def once():
        cache=engine.cache(engine.model); output=[];rows=[]
        with engine.lock:
            try:
                for i in range(d):
                    engine.capture.clear()
                    logits=engine.model(mx.array([ids if i==0 else [output[-1]]]),cache=cache)
                    if len(engine.capture)!=1:raise ValueError("CAPTURE_COUNT")
                    h=engine.capture[0]
                    expected=len(ids) if i==0 else 1
                    if tuple(h.shape)!=(1,expected,2048) or h.dtype!=mx.bfloat16:raise ValueError("BF16_SHAPE")
                    mx.eval(h,logits)
                    rows.extend(engine.np.asarray(h[0].astype(mx.float32)).tolist())
                    output.append(int(mx.argmax(logits[0,-1].astype(mx.float32)).item()))
            finally:engine.capture.clear()
        return output,evidence(rows,len(ids),d,2048,c),len(rows)
    a=once();b=once()
    if a!=b:raise ValueError("LOCAL_CALIBRATION_REPLAY_MISMATCH")
    return {"status":"LOCAL_CALIBRATION_EVIDENCE_REPLAY_PASS","prompt_tokens":len(ids),"generated_tokens":d,
            "prefill_rows":len(ids),"decode_rows":d-1,"total_rows":a[2],"hidden":2048,
            "evidence_version":c["EVIDENCE_VERSION"],"k":c["EVIDENCE_K"],"scale":c["EVIDENCE_SCALE"],
            "domain_hex":c["EVIDENCE_DOMAIN"].hex(),"local_evidence_root":a[1],"generated_ids":a[0],
            "reference_source_sha256":PIN,"official_oracle_verified":False,"modelpack_root_verified":False,
            "provider_ready":False}
if __name__=="__main__":
    print(json.dumps(run(Path.home()/"Library/Application Support/FLOPMiner"),indent=2))
