"""¿Cambia el nivel de reasoning_effort la cantidad de razonamiento? Mismo problema, effort none/low/medium/high, 2 reps."""
import json, sys, time, urllib.request
from pathlib import Path
sys.path.insert(0, str(Path(__file__).parent))
from probe_context import CFG, ROOT, proxy_recs
Q = ("Un almacén tiene 3 turnos (M, T, N). 7 operarios: Ana, Beto, Ceci, Dani, Eva, Fede, Gema. Cada turno necesita exactamente "
     "2 personas, nadie hace dos turnos, Ana y Beto no coinciden, Ceci solo puede de noche, Dani no puede de noche, Eva y Fede "
     "deben ir juntos, Gema no puede de mañana, y una persona libra. ¿Cuántas asignaciones válidas hay? Responde con el número y una línea de justificación.")
for rep in range(2):
    for mk in ("inkling", "dsflash41"):
        for eff in ("none", "low", "medium", "high"):
            rid = f"effort-{mk}-{eff}-r{rep}"
            body = {"model": CFG["models"][mk]["id"], "stream": True, "max_tokens": 16000, "messages": [{"role": "user", "content": Q}]}
            body["reasoning_effort" if eff != "none" else "reasoning"] = eff if eff != "none" else {"enabled": False}
            req = urllib.request.Request(f"http://127.0.0.1:8765/run/{rid}/v1/chat/completions", json.dumps(body).encode(), {"Content-Type": "application/json"})
            txt = ""
            with urllib.request.urlopen(req, timeout=600) as r:
                for line in r:
                    line = line.decode().strip()
                    if line.startswith("data: ") and line != "data: [DONE]":
                        for ch in json.loads(line[6:]).get("choices") or []:
                            txt += (ch.get("delta") or {}).get("content") or ""
            p = proxy_recs(rid)[-1]
            row = dict(model=mk, effort=eff, rep=rep, reasoning=p.get("reasoning_tokens"), completion=p.get("completion_tokens"), dur=p.get("dur"), answer=txt.strip()[:120])
            print(json.dumps(row, ensure_ascii=False), flush=True)
            with open(ROOT / "results/effort_probe.jsonl", "a") as f:
                f.write(json.dumps(row, ensure_ascii=False) + "\n")
