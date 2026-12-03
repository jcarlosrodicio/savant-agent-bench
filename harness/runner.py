"""Runner del benchmark v2.

python3 harness/runner.py --phase L3 --tasks tasks/l3.py [--ids a,b] --models inkling,dsflash41 \
    --reps 1 --concurrency 3 --budget 2.0

- Cada ejecución: work/<run_id>/{work,home,profile}  (lo único legible por el agente)
                  hidden/<run_id>/                  (verdad oculta; fuera del sandbox)
- pi corre dentro de sandbox-exec: sin lectura de $HOME real, sin red salvo localhost (proxy).
- El proxy (harness/proxy.py) fija proveedor y registra tokens/TTFT por petición, etiquetado con run_id.
- Watchdog: mata cualquier comando descendiente de pi que supere cmd_limit_s; timeout global por tarea.
- Resultado: results/runs.jsonl (una línea por ejecución) + traces/<run_id>.jsonl.gz
"""
from __future__ import annotations
import argparse, gzip, importlib.util, itertools, json, os, re, shutil, signal, subprocess, sys, threading, time, uuid
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "harness"))
from taskapi import Task, status_of  # noqa: E402

CFG = json.loads((ROOT / "config" / "models.json").read_text())
PROXY_PORT = int(os.environ.get("BENCH_PROXY_PORT", 8765))
PROXY_LOG = ROOT / "results" / "proxy.jsonl"
NODE_DIR = str(Path(shutil.which("node") or "/usr/local/bin/node").resolve().parent.parent)
PI_BIN = str(Path.home() / ".local/bin/pi")
HOME_REAL = str(Path.home())
LOCK = threading.Lock()


# ------------------------------------------------------------------------------------------ carga
def load_tasks(paths: list[str]) -> list[Task]:
    out = []
    for p in paths:
        spec = importlib.util.spec_from_file_location(Path(p).stem, p)
        m = importlib.util.module_from_spec(spec)
        sys.path.insert(0, str(Path(p).resolve().parent))
        spec.loader.exec_module(m)
        out += m.TASKS
    return out


# ------------------------------------------------------------------------------------- aislamiento
def sandbox_profile(run_dir: Path) -> str:
    # stat (solo metadatos) de los ancestros: sin esto `cd` relativo en sh/bash falla con "Not a directory"
    anc, p = [], Path(run_dir)
    while str(p) != HOME_REAL and p != p.parent:
        p = p.parent
        anc.append(f'(literal "{p}")')
    return f"""(version 1)
(allow default)
(deny file-read* (subpath "{HOME_REAL}") (subpath "/private/tmp/claude-501") (subpath "/Volumes"))
(allow file-read* (literal "{HOME_REAL}") (subpath "{run_dir}") (subpath "{HOME_REAL}/.local") (subpath "{NODE_DIR}"))
(allow file-read-metadata {" ".join(anc)})
(deny file-write* (subpath "{HOME_REAL}"))
(allow file-write* (subpath "{run_dir}"))
(deny network-outbound)
(allow network-outbound (remote ip "localhost:{PROXY_PORT}"))
(allow network-outbound (remote unix-socket))
"""


def make_profile(prof: Path, run_id: str, model_key: str):
    m = CFG["models"][model_key]
    prof.mkdir(parents=True)
    (prof / "settings.json").write_text(json.dumps({
        "defaultProvider": "bench", "defaultModel": m["id"],
        "compaction": {"enabled": False}, "packages": [], "extensions": ["-builtin:mcp", "-builtin:codemode"],
        "quietStartup": True}, indent=2))
    (prof / "models.json").write_text(json.dumps({"providers": {"bench": {
        "baseUrl": f"http://127.0.0.1:{PROXY_PORT}/run/{run_id}/v1", "api": "openai-completions", "apiKey": "proxy-injected",
        "models": [{"id": m["id"], "name": model_key, "reasoning": True, "input": ["text"],
                    "contextWindow": m["context_window"], "maxTokens": m["max_tokens"],
                    "cost": m["cost_per_m"], "compat": {"supportsDeveloperRole": False}}]}}}, indent=2))


# ----------------------------------------------------------------------------------------- watchdog
def _etime_s(s: str) -> int:
    d, _, rest = s.partition("-") if "-" in s else ("0", "", s)
    parts = [int(x) for x in rest.split(":")]
    while len(parts) < 3:
        parts.insert(0, 0)
    return int(d) * 86400 + parts[0] * 3600 + parts[1] * 60 + parts[2]


def descendants(root: int) -> list[tuple[int, int, str]]:
    out = subprocess.run(["ps", "-axo", "pid=,ppid=,etime=,command="], capture_output=True, text=True).stdout
    kids, info = {}, {}
    for line in out.splitlines():
        parts = line.split(None, 3)
        if len(parts) < 4:
            continue
        pid, ppid = int(parts[0]), int(parts[1])
        kids.setdefault(ppid, []).append(pid)
        info[pid] = (_etime_s(parts[2]), parts[3])
    res, stack = [], list(kids.get(root, []))
    while stack:
        p = stack.pop()
        if p in info:
            res.append((p, info[p][0], info[p][1]))
        stack += kids.get(p, [])
    return res


def watchdog(proc: subprocess.Popen, limit: int, kills: list, stop: threading.Event):
    while not stop.wait(2):
        try:
            for pid, age, cmd in descendants(proc.pid):
                if age > limit and "pi-coding-agent" not in cmd and not cmd.startswith("node"):
                    try:
                        os.kill(pid, signal.SIGKILL)
                        kills.append(dict(pid=pid, age=age, cmd=cmd[:300]))
                    except ProcessLookupError:
                        pass
        except Exception:
            pass


# ------------------------------------------------------------------------------------------- trazas
def extract_trace(stdout: str) -> dict:
    tool_calls, tool_results, texts, usage = [], [], [], []
    n_turns = 0
    for line in stdout.splitlines():
        try:
            e = json.loads(line)
        except Exception:
            continue
        t = e.get("type")
        if t == "tool_execution_start":
            tool_calls.append(dict(name=e.get("toolName"), args=e.get("args", {})))
        elif t == "message_end":
            m = e.get("message", {})
            if m.get("role") == "toolResult":
                txt = "".join(c.get("text", "") for c in m.get("content", []) if c.get("type") == "text")
                tool_results.append(dict(name=m.get("toolName"), is_error=bool(m.get("isError")), chars=len(txt),
                                         head=txt[:400], dur_ms=m.get("durationMs")))
            elif m.get("role") == "assistant":
                n_turns += 1
                usage.append(m.get("usage", {}))
                for c in m.get("content", []):
                    if c.get("type") == "text" and c.get("text", "").strip():
                        texts.append(c["text"])
                if m.get("errorMessage"):
                    texts.append(f"[ERROR] {m['errorMessage']}")
    return dict(tool_calls=tool_calls, tool_results=tool_results, texts=texts,
                final_text=texts[-1] if texts else "", n_turns=n_turns, pi_usage=usage)


def behaviour_metrics(tr: dict) -> dict:
    reads = [c["args"].get("path") for c in tr["tool_calls"] if c["name"] == "read"]
    cmds = [c["args"].get("command", "") for c in tr["tool_calls"] if c["name"] == "bash"]
    rep_reads = sum(n - 1 for n in _counts(reads).values() if n > 1)
    rep_cmds = sum(n - 1 for n in _counts(cmds).values() if n > 1)
    errs = sum(r["is_error"] for r in tr["tool_results"])
    # racha máxima de errores consecutivos de herramienta (indicador de bucle)
    streak = best = 0
    for r in tr["tool_results"]:
        streak = streak + 1 if r["is_error"] else 0
        best = max(best, streak)
    return dict(n_tool_calls=len(tr["tool_calls"]), n_reads=len(reads), repeated_reads=rep_reads,
                n_bash=len(cmds), repeated_cmds=rep_cmds, tool_errors=errs, max_error_streak=best,
                n_edits=sum(c["name"] in ("edit", "write") for c in tr["tool_calls"]))


def _counts(xs):
    d = {}
    for x in xs:
        d[x] = d.get(x, 0) + 1
    return d


def proxy_stats(run_id: str) -> dict:
    recs = []
    if PROXY_LOG.exists():
        for line in PROXY_LOG.read_text().splitlines():
            if f'"run_id": "{run_id}"' in line:
                recs.append(json.loads(line))
    ok = [r for r in recs if r.get("status") == 200]
    g = lambda k: sum((r.get(k) or 0) for r in ok)
    tps = sorted(r["gen_tps"] for r in ok if r.get("gen_tps"))
    ttfts = [r["ttft"] for r in ok if r.get("ttft") is not None]
    return dict(n_requests=len(recs), n_http_errors=len(recs) - len(ok),
                http_errors=[(r.get("status"), str(r.get("error"))[:300]) for r in recs if r.get("status") != 200][:5],
                prompt_tokens=g("prompt_tokens"), completion_tokens=g("completion_tokens"),
                reasoning_tokens=g("reasoning_tokens"), cached_tokens=g("cached_tokens"), cost=round(g("cost"), 6),
                peak_prompt_tokens=max([r.get("prompt_tokens") or 0 for r in ok], default=0),
                ttft_first=ttfts[0] if ttfts else None, ttft_mean=round(sum(ttfts) / len(ttfts), 3) if ttfts else None,
                gen_tps_median=tps[len(tps) // 2] if tps else None, llm_time=round(sum(r.get("dur") or 0 for r in ok), 1),
                providers=sorted({str(r.get("provider")) for r in ok}), served_models=sorted({str(r.get("served_model")) for r in ok}),
                mismatch=any(r.get("mismatch") for r in recs),
                upstream_retries=sum(r.get("upstream_retries") or 0 for r in recs),
                retry_wait_s=round(sum(r.get("retry_wait_s") or 0 for r in recs), 1),
                finish_reasons=_counts([r.get("finish") for r in ok]))


# --------------------------------------------------------------------------------------- ejecución
def run_one(task: Task, model_key: str, rep: int, phase: str, seed_offset: int = 0) -> dict:
    run_id = f"{phase}-{task.id}-{model_key}-r{rep}-{uuid.uuid4().hex[:6]}"
    rd = ROOT / "work" / run_id
    work, home, prof = rd / "work", rd / "home", rd / "profile"
    hidden = ROOT / "hidden" / run_id
    for d in (work, home, hidden):
        d.mkdir(parents=True)
    make_profile(prof, run_id, model_key)
    seed = task.seed + seed_offset
    task.setup(work, hidden, seed)
    sb = rd / "sandbox.sb"
    sb.write_text(sandbox_profile(rd))

    args = [PI_BIN, "-p", "--no-session", "--mode", "json", "--no-extensions", "--no-skills", "--no-context-files",
            "--thinking", CFG.get("thinking", "medium"), "--model", f"bench/{CFG['models'][model_key]['id']}"]
    args += ["--tools", task.tools] if task.tools else ["--no-tools"]
    args += [f"@{a}" for a in task.attach]
    args += [task.prompt]
    env = {"HOME": str(home), "PATH": f"{NODE_DIR}/bin:{HOME_REAL}/.local/bin:/usr/local/bin:/usr/bin:/bin:/usr/sbin:/sbin",
           "PI_CODING_AGENT_DIR": str(prof), "LANG": "es_ES.UTF-8", "TERM": "dumb", "TMPDIR": str(rd / "tmp")}
    (rd / "tmp").mkdir()
    t0 = time.time()
    proc = subprocess.Popen(["sandbox-exec", "-f", str(sb), *args], cwd=work, env=env, stdin=subprocess.DEVNULL, stdout=subprocess.PIPE,
                            stderr=subprocess.PIPE, text=True, start_new_session=True)
    kills, stop = [], threading.Event()
    wd = threading.Thread(target=watchdog, args=(proc, task.cmd_limit_s, kills, stop), daemon=True)
    wd.start()
    timeout = False
    try:
        out, err = proc.communicate(timeout=task.timeout_s)
    except subprocess.TimeoutExpired:
        timeout = True
        os.killpg(proc.pid, signal.SIGKILL)
        out, err = proc.communicate()
    stop.set()
    wall = time.time() - t0
    time.sleep(0.5)  # dejar que el proxy cierre el registro de la última petición

    tr = extract_trace(out or "")
    tr.update(timeout=timeout, watchdog_kills=kills, exit_code=proc.returncode)
    tdir = ROOT / "traces"
    tdir.mkdir(exist_ok=True)
    with gzip.open(tdir / f"{run_id}.jsonl.gz", "wt") as f:
        f.write(out or "")
    (tdir / f"{run_id}.stderr.txt").write_text((err or "")[-20000:])
    try:
        res = task.check(work, hidden, tr)
    except Exception as ex:
        res = dict(score=0.0, reqs={}, notes=f"VERIFIER ERROR: {type(ex).__name__}: {ex}", extra={})
    ps = proxy_stats(run_id)
    infra = []
    if ps["n_http_errors"]:
        infra.append("http_error")
    if ps["mismatch"]:
        infra.append("model_or_provider_mismatch")
    if ps["n_requests"] == 0:
        infra.append("no_requests")
    if "VERIFIER ERROR" in res.get("notes", ""):
        infra.append("verifier_error")
    row = dict(run_id=run_id, phase=phase, task=task.id, level=task.level, category=task.category,
               programming=task.programming, model=model_key, rep=rep, seed=seed, score=res["score"],
               status=status_of(res["score"]), reqs=res["reqs"], notes=res.get("notes", ""), extra=res.get("extra", {}),
               wall=round(wall, 1), timeout=timeout, watchdog_kills=len(kills), exit_code=proc.returncode,
               n_turns=tr["n_turns"], final_text=tr["final_text"][:1500], infra_flags=infra,
               **behaviour_metrics(tr), **ps, ts=time.time())
    with LOCK, open(ROOT / "results" / "runs.jsonl", "a") as f:
        f.write(json.dumps(row, ensure_ascii=False) + "\n")
    print(f"{row['status'].upper():7s} {task.id:28s} {model_key:10s} r{rep} score={row['score']:.2f} {wall:7.1f}s "
          f"req={ps['n_requests']} peak={ps['peak_prompt_tokens']} ${ps['cost']:.4f} {','.join(infra)}", flush=True)
    return row


def spent(phase: str) -> float:
    tot = 0.0
    f = ROOT / "results" / "runs.jsonl"
    if f.exists():
        for line in f.read_text().splitlines():
            r = json.loads(line)
            if r["phase"] == phase:
                tot += r.get("cost") or 0
    return tot


def global_left() -> float:
    """Tope global de gasto (saldo real de la cuenta): coste total registrado por el proxy desde la línea base."""
    f = ROOT / "config/global_cap.json"
    if not f.exists():
        return float("inf")
    g = json.loads(f.read_text())
    tot = sum((json.loads(l).get("cost") or 0) for l in PROXY_LOG.read_text().splitlines()) if PROXY_LOG.exists() else 0
    return g["cap_usd"] - (tot - g["baseline_proxy_usd"])


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--phase", required=True)
    ap.add_argument("--tasks", nargs="+", required=True)
    ap.add_argument("--ids", default="")
    ap.add_argument("--models", default="inkling,dsflash41")
    ap.add_argument("--reps", type=int, default=0, help="0 = usar task.reps")
    ap.add_argument("--concurrency", type=int, default=3)
    ap.add_argument("--budget", type=float, required=True, help="USD máximos para esta fase")
    ap.add_argument("--skip-done", action="store_true", help="no repetir (tarea, modelo, rep) ya completados sin fallos de infra")
    a = ap.parse_args()
    (ROOT / "results").mkdir(exist_ok=True)
    tasks = load_tasks(a.tasks)
    if a.ids:
        want = a.ids.split(",")
        tasks = [t for t in tasks if t.id in want]
    models = a.models.split(",")
    done = set()
    if a.skip_done and (ROOT / "results/runs.jsonl").exists():
        for line in (ROOT / "results/runs.jsonl").read_text().splitlines():
            r = json.loads(line)
            if r["phase"] == a.phase and not r["infra_flags"]:
                done.add((r["task"], r["model"], r["rep"]))
    jobs = []
    for i, t in enumerate(tasks):
        reps = a.reps or t.reps
        for r in range(reps):
            order = models if (i + r) % 2 == 0 else list(reversed(models))  # alterna quién va primero
            jobs += [(t, m, r) for m in order if (t.id, m, r) not in done]
    print(f"fase {a.phase}: {len(jobs)} ejecuciones, presupuesto ${a.budget}, ya gastado ${spent(a.phase):.4f}", flush=True)
    stop = threading.Event()

    def guarded(j):
        if stop.is_set():
            return None
        if global_left() <= 0:
            stop.set()
            print("TOPE GLOBAL DE GASTO ALCANZADO (config/global_cap.json): no se lanzan más ejecuciones", flush=True)
            return None
        if spent(a.phase) >= a.budget:
            stop.set()
            print(f"PRESUPUESTO AGOTADO en fase {a.phase}: no se lanzan más ejecuciones", flush=True)
            return None
        row = run_one(*j, phase=a.phase)
        if any(e[0] in (401, 402, 403) for e in row.get("http_errors") or []):  # key sin saldo/límite: parar, no contaminar
            stop.set()
            print(f"ERROR DE CRÉDITO/AUTORIZACIÓN ({row['http_errors'][:1]}): se detiene la fase", flush=True)
        return row

    with ThreadPoolExecutor(max(1, min(3, a.concurrency))) as ex:
        list(ex.map(guarded, jobs))
    print(f"fin fase {a.phase}: gastado ${spent(a.phase):.4f}", flush=True)


if __name__ == "__main__":
    main()
