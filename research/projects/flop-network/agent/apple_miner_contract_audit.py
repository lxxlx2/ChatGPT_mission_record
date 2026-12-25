"""Local-only official-source contract audit; no signing, downloads or provider admission."""
import ast, hashlib, json
from pathlib import Path

def audit(folder):
    expected={"lane_producer.py":"8e8bfadbaef39a82b90f43a3072e4d2890ac93fbc38466ec0902200d63b1090a",
              "service.py":"005dca46595fe627ed2d50eb3756f287f4479c6c1f69f466c918e3c28a8105c6"}
    result={}
    for name,digest in expected.items():
        files=list(folder.glob("*-"+name))
        matched=[p for p in files if hashlib.sha256(p.read_bytes()).hexdigest()==digest]
        if len(matched)!=1:
            result[name]={"status":"PINNED_SOURCE_NOT_FOUND"};continue
        tree=ast.parse(matched[0].read_text())
        constants={}
        for n in tree.body:
            if isinstance(n,ast.Assign):
                for t in n.targets:
                    if isinstance(t,ast.Name) and t.id.startswith("DEFAULT_"):
                        try: constants[t.id]=ast.literal_eval(n.value)
                        except (ValueError,TypeError):pass
            if isinstance(n,ast.AnnAssign) and isinstance(n.target,ast.Name) and n.target.id.startswith("DEFAULT_"):
                try:constants[n.target.id]=ast.literal_eval(n.value)
                except (ValueError,TypeError):pass
        functions=sorted({n.name for n in ast.walk(tree) if isinstance(n,(ast.FunctionDef,ast.AsyncFunctionDef))})
        imports=sorted({n.module or "" for n in ast.walk(tree) if isinstance(n,ast.ImportFrom)})
        result[name]={"status":"PINNED_SOURCE_MATCH","sha256":digest,"constants":constants,"functions":functions,"from_imports":imports}
    return {"scope":"LOCAL_STATIC_CONTRACT_ONLY","sources":result,"modelpack_root_verified":False,
            "official_toploc_verified":False,"provider_ready":False}
if __name__=="__main__":
    print(json.dumps(audit(Path.home()/"Library/Application Support/FLOPMiner/upstream/backend-source-local"),indent=2))
