"""Valida módulos de tareas sin llamar a ningún modelo.

python3 harness/validate.py tasks/l3.py [tasks/l4.py ...]

Para cada tarea comprueba:
  1. Determinismo: dos setup() con la misma semilla producen árboles idénticos (work y hidden).
  2. Control negativo: setup() + check() sin hacer nada -> score < 1.
  3. Control positivo: setup() + solve() + check() -> score == 1  (o solve_trace() en tareas de traza).
  4. Fuga: ningún archivo de `work` contiene la solución literal de `hidden/expected*` (heurística).
"""
import hashlib, sys, tempfile, time, traceback
from pathlib import Path

sys.path.insert(0, str(Path(__file__).parent))
from taskapi import EMPTY_TRACE  # noqa: E402
from runner import load_tasks  # noqa: E402


def tree_hash(d: Path) -> str:
    h = hashlib.sha256()
    for p in sorted(d.rglob("*")):
        if p.is_file():
            h.update(str(p.relative_to(d)).encode())
            h.update(p.read_bytes())
    return h.hexdigest()


def fresh(task):
    base = Path(tempfile.mkdtemp(prefix=f"val-{task.id}-"))
    w, h = base / "work", base / "hidden"
    w.mkdir(); h.mkdir()
    task.setup(w, h, task.seed)
    return w, h


def main(paths):
    ok_all = True
    for t in load_tasks(paths):
        t0 = time.time()
        msgs = []
        try:
            w1, h1 = fresh(t)
            w2, h2 = fresh(t)
            det = tree_hash(w1) == tree_hash(w2) and tree_hash(h1) == tree_hash(h2)
            neg = t.check(w1, h1, dict(EMPTY_TRACE))["score"]
            if t.solve:
                t.solve(w2, h2)
                pos = t.check(w2, h2, dict(EMPTY_TRACE))
            elif t.solve_trace:
                pos = t.check(w2, h2, t.solve_trace(w2, h2))
            else:
                pos = None
            leak = []
            for e in h1.glob("expected*"):
                if e.is_file() and e.stat().st_size > 20:
                    sig = e.read_text(errors="ignore")[:200]
                    for f in w1.rglob("*"):
                        if f.is_file() and f.stat().st_size < 5_000_000 and sig in f.read_text(errors="ignore"):
                            leak.append(str(f.relative_to(w1)))
            n_files = sum(1 for _ in w1.rglob("*") if _.is_file())
            size = sum(f.stat().st_size for f in w1.rglob("*") if f.is_file())
            good = det and neg < 1 and (pos is None or pos["score"] >= 0.999) and not leak
            if not det: msgs.append("NO DETERMINISTA")
            if neg >= 1: msgs.append("control negativo ya puntúa 1")
            if pos is None: msgs.append("sin solve/solve_trace")
            elif pos["score"] < 0.999: msgs.append(f"control positivo={pos['score']} {pos['notes'][:300]} {[k for k,v in pos['reqs'].items() if not v]}")
            if leak: msgs.append(f"posible fuga de solución en {leak[:3]}")
            ok_all &= good
            print(f"{'OK ' if good else 'BAD'} L{t.level} {t.id:30s} neg={neg:.2f} pos={pos['score'] if pos else '-'} "
                  f"files={n_files} kB={size // 1024} prog={t.programming} {time.time() - t0:.1f}s {' | '.join(msgs)}")
        except Exception:
            ok_all = False
            print(f"BAD L{t.level} {t.id}: EXCEPCIÓN\n{traceback.format_exc()[-1500:]}")
    sys.exit(0 if ok_all else 1)


if __name__ == "__main__":
    main(sys.argv[1:])
