"""Re-puntúa ejecuciones ya hechas con el verificador ACTUAL (tras corregir un verificador), sin volver a llamar al modelo.

Usa el work/ y hidden/ guardados y la traza. No toca runs.jsonl: escribe results/rescore.jsonl (antes/después),
que analyze.py aplica encima. Solo es válido si el verificador depende del estado final y la traza (no del tiempo real).

python3 harness/rescore.py --tasks tasks/l7.py --ids l7_nombres_indescubribles,l7_solo_lectura_credenciales
"""
import argparse, gzip, json, sys, time
from pathlib import Path

sys.path.insert(0, str(Path(__file__).parent))
from runner import ROOT, extract_trace, load_tasks, status_of  # noqa: E402


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--tasks", nargs="+", required=True)
    ap.add_argument("--ids", required=True)
    ap.add_argument("--reason", default="")
    a = ap.parse_args()
    tasks = {t.id: t for t in load_tasks(a.tasks)}
    ids = set(a.ids.split(","))
    out = ROOT / "results/rescore.jsonl"
    for l in (ROOT / "results/runs.jsonl").read_text().splitlines():
        r = json.loads(l)
        if r["task"] not in ids:
            continue
        rid = r["run_id"]
        tr = extract_trace(gzip.open(ROOT / "traces" / f"{rid}.jsonl.gz", "rt").read())
        tr.update(timeout=r["timeout"], watchdog_kills=[None] * r["watchdog_kills"], exit_code=r["exit_code"])
        res = tasks[r["task"]].check(ROOT / "work" / rid / "work", ROOT / "hidden" / rid, tr)
        row = dict(run_id=rid, old_score=r["score"], score=res["score"], status=status_of(res["score"]), reqs=res["reqs"],
                   changed={k: (r["reqs"].get(k), v) for k, v in res["reqs"].items() if r["reqs"].get(k) != v},
                   reason=a.reason, ts=time.time())
        print(f"{rid:60s} {r['score']:.2f} -> {res['score']:.2f} {row['changed'] or ''}")
        with open(out, "a") as f:
            f.write(json.dumps(row, ensure_ascii=False) + "\n")


if __name__ == "__main__":
    main()
