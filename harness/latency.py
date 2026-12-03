"""Latencia individual SIN competencia (secuencial, nada más en vuelo): TTFT y tok/s de generación por tamaño de prompt.

python3 harness/latency.py --models inkling,dsflash41 --reps 3
Salida: results/latency.jsonl (una fila por petición; los datos crudos están también en proxy.jsonl).
"""
import argparse, json, sys, time
from pathlib import Path

sys.path.insert(0, str(Path(__file__).parent))
from probe_context import CFG, ROOT, call, filler, proxy_recs  # noqa: E402

SIZES = [2000, 16000, 64000]  # tokens aproximados de prompt (turno típico de agente)
ASK = ("\n\nTarea: redacta un informe operativo ficticio de unas 900 palabras sobre la gestión de un almacén logístico, "
       "con secciones y cifras inventadas. No menciones el texto anterior.")


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--models", default="inkling,dsflash41")
    ap.add_argument("--reps", type=int, default=3)
    a = ap.parse_args()
    out = ROOT / "results/latency.jsonl"
    for rep in range(a.reps):
        for mk in (a.models.split(",") if rep % 2 == 0 else a.models.split(",")[::-1]):  # orden alterno
            mid = CFG["models"][mk]["id"]
            for size in SIZES:
                run_id = f"latency-{mk}-{size}-r{rep}"
                prompt = filler(int(size * 3.7), 7000 + size + rep) + ASK
                st, text, dur = call(mid, prompt, run_id, max_tokens=4000)
                p = (proxy_recs(run_id) or [{}])[-1]
                row = dict(model=mk, size=size, rep=rep, status=st, prompt_tokens=p.get("prompt_tokens"),
                           completion_tokens=p.get("completion_tokens"), reasoning_tokens=p.get("reasoning_tokens"),
                           ttft=p.get("ttft"), dur=p.get("dur"), gen_tps=p.get("gen_tps"), provider=p.get("provider"),
                           cost=p.get("cost"), ts=time.time())
                print(json.dumps(row), flush=True)
                with open(out, "a") as f:
                    f.write(json.dumps(row) + "\n")


if __name__ == "__main__":
    main()
