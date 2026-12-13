"""Measures local model performance via the loopback Ollama API: TTFT, tokens/s, end-to-end latency, VRAM/RAM peaks."""
import json
import subprocess
import sys
import threading
import time
import urllib.request

HOST = "http://127.0.0.1:11437"
def post(path, body, stream=False):
    req = urllib.request.Request(HOST + path, json.dumps(body).encode(), {"Content-Type": "application/json"})
    return urllib.request.urlopen(req, timeout=600)
def vram_mib():
    out = subprocess.run(["nvidia-smi", "--query-gpu=memory.used", "--format=csv,noheader,nounits"], capture_output=True, text=True).stdout
    return int(out.strip().splitlines()[0])
def sample(stop, peaks):
    while not stop.is_set():
        peaks["vram"] = max(peaks["vram"], vram_mib()); time.sleep(0.25)
def run(model, prompt, num_ctx=8192, num_predict=300, think="low"):
    peaks = {"vram": vram_mib()}; base = peaks["vram"]; stop = threading.Event()
    t = threading.Thread(target=sample, args=(stop, peaks), daemon=True); t.start()
    body = {"model": model, "stream": True, "think": think, "options": {"num_ctx": num_ctx, "num_predict": num_predict, "temperature": 0},
            "messages": [{"role": "user", "content": prompt}]}
    t0 = time.perf_counter(); first = None; final = None
    for line in post("/api/chat", body):
        o = json.loads(line); m = o.get("message", {})
        if first is None and (m.get("content") or m.get("thinking")): first = time.perf_counter() - t0
        if o.get("done"): final = o
    total = time.perf_counter() - t0; stop.set(); t.join()
    return {"ttft_s": round(first or 0, 3), "total_s": round(total, 3), "load_s": round(final["load_duration"] / 1e9, 3),
            "prompt_tokens": final["prompt_eval_count"], "gen_tokens": final["eval_count"],
            "prompt_tok_s": round(final["prompt_eval_count"] / max(final["prompt_eval_duration"] / 1e9, 1e-9), 1),
            "gen_tok_s": round(final["eval_count"] / max(final["eval_duration"] / 1e9, 1e-9), 1),
            "vram_base_mib": base, "vram_peak_mib": peaks["vram"]}
if __name__ == "__main__":
    model = sys.argv[1]
    cold = run(model, "Explain in 3 sentences why safety stock matters for a pharmacy.")
    warm = run(model, "Explain in 3 sentences why safety stock matters for a pharmacy.")
    longp = run(model, "Summarize the following.\n" + ("Item SYN-MED-01 shipped 20 units on a synthetic day. " * 400), num_predict=120)
    print(json.dumps({"cold": cold, "warm": warm, "long_prompt": longp}, indent=2))
