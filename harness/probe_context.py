"""Sonda de ventana de contexto real por proveedor fijado (a través del proxy, que registra todo).

Para cada tamaño objetivo envía un prompt de relleno variado con un código al INICIO y otro al FINAL y pide
devolver ambos. Distingue: rechazado (HTTP error), aceptado-con-recorte (prompt_tokens << esperado o códigos
perdidos) y aceptado-íntegro. Sin concurrencia: el TTFT a cada tamaño aproxima la latencia de prefill en la nube.

python3 harness/probe_context.py --models inkling,dsflash41 --out results/probe_context.jsonl
"""
import argparse, json, random, time, urllib.request, zlib
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
CFG = json.loads((ROOT / "config/models.json").read_text())
WORDS = ("almacén pedido proveedor factura cliente ruta camión incidencia retraso entrega inventario palé muelle turno "
         "conductor albarán devolución tarifa contrato auditoría informe reunión presupuesto previsión demanda stock "
         "lote caducidad etiqueta escáner transportista aduana puerto ferrocarril Valencia Zaragoza Sevilla Bilbao "
         "Madrid Barcelona lunes martes miércoles jueves viernes revisó confirmó aplazó canceló aprobó solicitó").split()
SIZES = [131072, 262144, 524288, 786432, 917504, 996147, 1040000]


def filler(n_chars, seed):
    r = random.Random(seed)
    out, n = [], 0
    while n < n_chars:
        s = " ".join(r.choice(WORDS) for _ in range(r.randint(8, 18))) + f" (ref {r.randint(1000, 99999)})."
        out.append(s.capitalize())
        n += len(s) + 1
    return " ".join(out)


def call(model_id, prompt, run_id, max_tokens=3000):
    body = {"model": model_id, "stream": True, "max_tokens": max_tokens, "reasoning": {"effort": "low"},
            "messages": [{"role": "user", "content": prompt}]}
    req = urllib.request.Request(f"http://127.0.0.1:8765/run/{run_id}/v1/chat/completions", json.dumps(body).encode(),
                                 {"Content-Type": "application/json"})
    text, t0 = "", time.time()
    try:
        with urllib.request.urlopen(req, timeout=1200) as r:
            for line in r:
                line = line.decode().strip()
                if line.startswith("data: ") and line != "data: [DONE]":
                    e = json.loads(line[6:])
                    for ch in e.get("choices") or []:
                        text += (ch.get("delta") or {}).get("content") or ""
        return 200, text, time.time() - t0
    except urllib.error.HTTPError as e:
        return e.code, e.read().decode(errors="replace")[:500], time.time() - t0
    except Exception as e:
        return 0, str(e)[:500], time.time() - t0


def proxy_recs(run_id):
    # el proxy escribe su registro justo después de cerrar el stream: reintentar unos segundos
    for _ in range(50):
        recs = [r for r in map(json.loads, (ROOT / "results/proxy.jsonl").read_text().splitlines()) if r["run_id"] == run_id]
        if recs:
            return recs
        time.sleep(0.2)
    return []


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--models", default="inkling,dsflash41")
    ap.add_argument("--out", default=str(ROOT / "results/probe_context.jsonl"))
    ap.add_argument("--sizes", default=",".join(map(str, SIZES)))
    a = ap.parse_args()
    for mk in a.models.split(","):
        mid = CFG["models"][mk]["id"]
        # calibración chars/token con ~20K tokens
        cal = filler(80000, 1)
        st, _, _ = call(mid, cal + "\nResponde solo: OK", f"probe-cal-{mk}", 50)
        recs = proxy_recs(f"probe-cal-{mk}")
        cpt = len(cal) / recs[-1]["prompt_tokens"]
        print(f"{mk}: {cpt:.2f} chars/token", flush=True)
        for size in map(int, a.sizes.split(",")):
            seed = zlib.crc32(f"{mk}:{size}".encode()) & 0xFFFF
            c_ini, c_fin = f"INI-{random.Random(seed).randint(10000, 99999)}", f"FIN-{random.Random(seed + 1).randint(10000, 99999)}"
            body = filler(int((size - 300) * cpt), seed)
            prompt = (f"Código de control inicial: {c_ini}.\n\n{body}\n\nCódigo de control final: {c_fin}.\n"
                      "Tarea: responde exactamente con los dos códigos de control (inicial y final) separados por '|', nada más.")
            run_id = f"probe-ctx-{mk}-{size}"
            st, text, dur = call(mid, prompt, run_id)
            pr = proxy_recs(run_id)
            p = pr[-1] if pr else {}
            row = dict(model=mk, target=size, status=st, prompt_tokens=p.get("prompt_tokens"), provider=p.get("provider"),
                       ttft=p.get("ttft"), dur=round(dur, 1), cost=p.get("cost"), ini_ok=c_ini in text, fin_ok=c_fin in text,
                       answer=text[:200] if st == 200 else None, error=None if st == 200 else text[:300])
            print(json.dumps(row, ensure_ascii=False), flush=True)
            with open(a.out, "a") as f:
                f.write(json.dumps(row, ensure_ascii=False) + "\n")
            if st != 200:
                print(f"{mk}: rechazado a {size}; no se prueban tamaños mayores", flush=True)
                break


if __name__ == "__main__":
    main()
