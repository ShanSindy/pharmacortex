"""Evaluation resource sampling must work without an NVIDIA GPU (Apple Silicon: Metal, unified memory) and must not
overwrite earlier evidence: results go to a chosen directory."""
import json
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "experiments"))
sys.path.insert(0, str(ROOT / "evals"))
import evaluate_runtime as er  # noqa: E402


def test_gpu_query_returns_none_without_nvidia_smi(monkeypatch):
    def missing(*a, **k):
        raise FileNotFoundError("nvidia-smi")
    monkeypatch.setattr(er.subprocess, "run", missing)
    assert er.gpu_query() == (None, None)


def test_gpu_query_parses_nvidia_smi(monkeypatch):
    monkeypatch.setattr(er.subprocess, "run", lambda *a, **k: subprocess.CompletedProcess(a, 0, stdout="9123, 87\n", stderr=""))
    assert er.gpu_query() == (9123, 87)


def test_model_memory_is_read_from_the_ollama_process_list(monkeypatch):
    class R:
        def __enter__(self): return self
        def __exit__(self, *a): return False
        def read(self): return json.dumps({"models": [{"name": "gpt-oss:20b", "size": 14_000_000_000, "size_vram": 13_500_000_000}]}).encode()
    monkeypatch.setattr(er.urllib.request, "urlopen", lambda *a, **k: R())
    assert er.model_memory_mib() == (round(14_000_000_000 / 2**20), round(13_500_000_000 / 2**20))
    monkeypatch.setattr(er.urllib.request, "urlopen", lambda *a, **k: (_ for _ in ()).throw(OSError("down")))
    assert er.model_memory_mib() == (None, None)


def test_sampler_runs_without_a_gpu_and_records_none(monkeypatch):
    monkeypatch.setattr(er, "gpu_query", lambda: (None, None))
    monkeypatch.setattr(er, "model_memory_mib", lambda: (100, 90))
    with er.Sampler() as sp:
        sp.stop.wait(0.2)
    assert sp.v is None and sp.g is None and sp.model_mib == 100 and sp.model_gpu_mib == 90


def test_ai_eval_writes_to_the_requested_directory():
    src = (ROOT / "evals" / "ai_eval.py").read_text()
    assert '"--out"' in src and "ai_eval_runs.csv" in src
    assert 'open("docs/results/ai_eval_summary.json", "w")' not in src  # never hard-coded: earlier evidence must not be overwritten by accident
