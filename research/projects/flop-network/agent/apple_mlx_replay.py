#!/usr/bin/env python3
"""Local Apple MLX replay experiment only. No wallet, signing, miner registration or network service."""
import argparse
import hashlib
import importlib.metadata
import json
import os
import platform
from pathlib import Path
import subprocess
import time

MODEL = "Qwen/Qwen3-1.7B"
REVISION = "70d244cc86ccca08cf5af4e1e306ecf908b1ad5e"
WEIGHTS = {
    "model-00001-of-00002.safetensors": "169ad53ec313c3a34b06c0809216e4fc072cce444a5d4ff2b59690d064130ed5",
    "model-00002-of-00002.safetensors": "912becff8d60672aa8628ef08c05898d9adf17c2ad4ae3caf99b065622fdeff9",
}
REFERENCE = {
    "all1024": "74f1b0ce33da66aa2009a76fc51d2e0aabc7bf480af596851ccbdf9c4eb68ef6",
    "tokens": "5dfc92d3615a305102e9fbb7d40de6bb0986e6fc917b87d2d2905b81b232994f",
    "long25": "890e3ce970f213096a0ceb28f5a5a492f7c7468166fb5e2fa9bd25e268297e6a",
}
SOURCE = "https://github.com/flop-labs/yellowpaper/issues/350#issuecomment-7543944347"

def prompts():
    # Exact public reproduction corpus from SOURCE; order and whitespace matter.
    topics = ["deterministic GPU arithmetic", "decentralized inference scheduling",
              "Merkle transcript commitments", "bfloat16 rounding semantics",
              "kv cache memory layout", "unified memory bandwidth",
              "cryptographic nonce binding", "state channel settlement"]
    cities = ["Tokyo", "Zurich", "Vilnius", "Reykjavik", "Kyoto", "Tallinn", "Lisbon", "Seoul"]
    for i in range(64):
        kind = i % 8
        if kind == 0:
            yield f"Compute ({17 + i * 3} * {23 + (i % 11)}) + {(i * 7) % 19}. Output only the integer result:"
        elif kind == 1:
            d = 2 + (i % 5)
            seq = [1 + k * k + d * k for k in range(5)]
            yield f"Continue the integer sequence with two more terms: {', '.join(map(str, seq))},"
        elif kind == 2:
            yield f"Write one concise technical sentence defining {topics[i % 8]}."
        elif kind == 3:
            yield f"Name one famous landmark or river associated with {cities[i % 8]}, plus its country, as compact JSON."
        elif kind == 4:
            yield f"Complete this Python function signature cleanly without markdown fences:\ndef sum_mod_{i}(xs: list[int], mod: int = {97 + i}) -> int:\n    acc = 0\n"
        elif kind == 5:
            yield f"日本語で番号{i}について一文で簡潔に説明してください。数値「{i * 11 + 3}」を含めてください。"
        elif kind == 6:
            yield f"Compare IEEE-754 float16 vs bfloat16 dynamic range for case #{i} in two short bullet points."
        else:
            body = " ".join(f"Sentence {j}: verifiable compute step {j} checks {topics[i % 8]} bit-exactness across seed {i * 31 + j}." for j in range(18))
            yield f"{body}\nSummarize the invariant checked across all 18 sentences in one sentence:"

def sha(data):
    return hashlib.sha256(data).hexdigest()

def file_sha(path):
    h = hashlib.sha256()
    with path.open("rb") as f:
        for chunk in iter(lambda: f.read(8*1024*1024), b""):
            h.update(chunk)
    return h.hexdigest()

def compare(observed):
    return {key: observed.get(key) == digest for key, digest in REFERENCE.items()}

def experiment(model_dir):
    import mlx.core as mx
    import numpy as np
    from mlx_lm import load
    from mlx_lm.models.cache import make_prompt_cache

    if platform.system() != "Darwin" or platform.machine() != "arm64":
        raise RuntimeError("APPLE_SILICON_MAC_REQUIRED")
    for name, expected in WEIGHTS.items():
        if file_sha(model_dir/name) != expected:
            raise RuntimeError("WEIGHT_HASH_MISMATCH:" + name)
    start = time.monotonic()
    model, tokenizer = load(str(model_dir))
    flat = __import__("mlx.utils", fromlist=["tree_flatten"]).tree_flatten(model.parameters())
    dtypes = sorted({str(v.dtype) for _,v in flat})
    if any(v.dtype != mx.bfloat16 for _,v in flat):
        raise RuntimeError("NON_BF16_MODEL_PARAMETERS:" + str(dtypes))
    captured = []
    original = model.model.norm

    class Capture:
        def __call__(self, x):
            y = original(x)
            captured.append(y)
            return y

    model.model.norm = Capture()
    def run(ids, length):
        cache = make_prompt_cache(model)
        rows, generated = [], []
        for step in range(length):
            captured.clear()
            logits = model(mx.array([ids if step == 0 else [generated[-1]]]), cache=cache)
            row = captured[-1][0, -1]
            mx.eval(row, logits)
            if row.dtype != mx.bfloat16 or row.shape != (2048,):
                raise RuntimeError("UNEXPECTED_HIDDEN_ROW")
            rows.append(row)
            generated.append(int(mx.argmax(logits[0,-1].astype(mx.float32)).item()))
        return np.asarray(mx.stack(rows).view(mx.uint16), dtype="<u2").tobytes(), generated

    all_rows = bytearray()
    tokens = []
    for i, prompt in enumerate(prompts(), 1):
        rows, gen = run(tokenizer.encode(prompt, add_special_tokens=False), 16)
        all_rows.extend(rows)
        tokens.extend(gen)
        if i % 8 == 0:
            print(f"PROMPTS_COMPLETED={i}/64", flush=True)
    long_row, _ = run([100,200,300,400,500]*500, 1)
    observed = {"all1024":sha(bytes(all_rows)), "tokens":sha(json.dumps(tokens).encode()), "long25":sha(long_row)}
    matches = compare(observed)
    result = {
        "source": SOURCE, "model": MODEL, "revision": REVISION,
        "hardware": subprocess.check_output(["sysctl","-n","machdep.cpu.brand_string"], text=True).strip(),
        "macos": platform.mac_ver()[0], "machine": platform.machine(),
        "python": platform.python_version(),
        "versions": {p: importlib.metadata.version(p) for p in ("mlx","mlx-metal","mlx-lm","numpy","transformers")},
        "effective_gpu_arch": mx.device_info().get("architecture"),
        "local_kernel_override": os.environ.get("MLX_METAL_GPU_ARCH"),
        "weight_hashes_verified": True, "parameter_dtypes": dtypes,
        "prompt_count": 64, "generated_tokens":len(tokens),
        "hidden_bf16_coordinates":len(all_rows)//2,
        "seconds":round(time.monotonic()-start,2),
        "digests":observed, "reference_matches":matches,
        "status":"REFERENCE_MATCH" if all(matches.values()) else "REFERENCE_MISMATCH",
        "scope":"LOCAL_REPLAY_ONLY_NOT_MINER_ADMISSION",
    }
    return result

def main():
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("--model-dir", type=Path)
    p.add_argument("--output", type=Path, required=True)
    args = p.parse_args()
    if args.model_dir is None:
        from huggingface_hub import snapshot_download
        directory = Path(snapshot_download(MODEL, revision=REVISION,
                         allow_patterns=["*.json","*.safetensors","*.txt","*.model","*.jinja"]))
    else:
        directory = args.model_dir
    result = experiment(directory)
    args.output.parent.mkdir(parents=True,exist_ok=True)
    args.output.write_text(json.dumps(result,ensure_ascii=False,indent=2)+"\n")
    print(json.dumps(result,ensure_ascii=False,indent=2))

if __name__ == "__main__":
    main()
