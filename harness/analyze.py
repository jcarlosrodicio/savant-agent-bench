"""Análisis de resultados v2: CSV plano, tablas por nivel/tarea/modelo, L6 por pregunta y nivel, catálogo de fallos.

python3 harness/analyze.py [--phases l3,l4,...]   ->  results/runs.csv, results/summary.md, results/failures.md
Clasificación de fallos: automática (infra/proveedor por flags del proxy) + etiquetas manuales en
config/failure_labels.json  {"<run_id>": {"origen": "modelo|proveedor|arnes|diseno", "nota": "..."}}.
"""
import argparse, csv, gzip, json, statistics as st, sys
from collections import defaultdict
from pathlib import Path

sys.path.insert(0, str(Path(__file__).parent))
from runner import extract_trace  # noqa: E402

ROOT = Path(__file__).resolve().parent.parent
R = ROOT / "results"


def med(xs):
    xs = [x for x in xs if x is not None]
    return st.median(xs) if xs else None


def autonomy(run_id):
    """Señales de autonomía a partir de la traza: verificación tras la última edición, fin con error de herramienta."""
    p = ROOT / "traces" / f"{run_id}.jsonl.gz"
    if not p.exists():
        return {}
    tr = extract_trace(gzip.open(p, "rt").read())
    calls = tr["tool_calls"]
    last_edit = max((i for i, c in enumerate(calls) if c["name"] in ("edit", "write")), default=-1)
    verified = any(c["name"] in ("bash", "read") for c in calls[last_edit + 1:]) if last_edit >= 0 else None
    return dict(verified_after_last_edit=verified, n_assistant_turns=tr["n_turns"],
                final_chars=len(tr["final_text"]), ended_with_error_msg=tr["final_text"].startswith("[ERROR]"))


def load(phases):
    rows = [json.loads(l) for l in (R / "runs.jsonl").read_text().splitlines()]
    rows = [r for r in rows if r["phase"] in phases]
    labels = json.loads((ROOT / "config/failure_labels.json").read_text()) if (ROOT / "config/failure_labels.json").exists() else {}
    rows = [r for r in rows if not labels.get(r["run_id"], {}).get("excluir")]  # sustituidas por una repetición válida
    resc = {}
    if (R / "rescore.jsonl").exists():
        for l in (R / "rescore.jsonl").read_text().splitlines():
            x = json.loads(l)
            resc[x["run_id"]] = x  # la última re-puntuación manda
    for r in rows:
        if r["run_id"] in resc:
            x = resc[r["run_id"]]
            r.update(score=x["score"], status=x["status"], reqs=x["reqs"], rescored=x["old_score"] != x["score"])
        r.update(autonomy(r["run_id"]))
        if r["infra_flags"]:
            r["origen"] = "proveedor" if any(f in r["infra_flags"] for f in ("http_error", "model_or_provider_mismatch")) else "arnes"
        elif r["status"] != "pass":
            r["origen"] = "modelo"
        else:
            r["origen"] = ""
        if r["run_id"] in labels:
            r["origen"] = labels[r["run_id"]]["origen"]
            r["nota_manual"] = labels[r["run_id"]].get("nota", "")
        reqs = r.get("reqs") or {}
        r["req_pct"] = round(100 * sum(reqs.values()) / len(reqs), 1) if reqs else None
    return rows


COLS = ["run_id", "phase", "task", "level", "category", "programming", "model", "rep", "status", "score", "req_pct",
        "wall", "timeout", "watchdog_kills", "n_turns", "n_requests", "n_http_errors", "upstream_retries", "retry_wait_s",
        "prompt_tokens", "completion_tokens", "reasoning_tokens", "cached_tokens", "peak_prompt_tokens", "cost",
        "ttft_first", "ttft_mean", "gen_tps_median", "llm_time", "n_tool_calls", "n_reads", "repeated_reads", "n_bash",
        "repeated_cmds", "tool_errors", "max_error_streak", "n_edits", "verified_after_last_edit", "rescored", "origen", "infra_flags"]


def table(rows, key):
    g = defaultdict(list)
    for r in rows:
        g[key(r)].append(r)
    out = ["| grupo | modelo | n | pass | partial | fail | score medio | % req | wall med (s) | coste/run $ | coste/éxito $ "
           "| prompt tok/run | salida tok/run | razon. tok/run | caché % | tools/run | lecturas repetidas | racha err máx | timeouts |",
           "|" + "---|" * 19]
    for (grp, m), rs in sorted(g.items()):
        n = len(rs)
        p = sum(r["status"] == "pass" for r in rs)
        cost = sum(r["cost"] or 0 for r in rs)
        pt = sum(r["prompt_tokens"] or 0 for r in rs)
        ca = sum(r["cached_tokens"] or 0 for r in rs)
        out.append(f"| {grp} | {m} | {n} | {p} | {sum(r['status'] == 'partial' for r in rs)} | {sum(r['status'] == 'fail' for r in rs)} "
                   f"| {st.mean(r['score'] for r in rs):.2f} | {st.mean(r['req_pct'] or 0 for r in rs):.0f} | {med(r['wall'] for r in rs):.0f} "
                   f"| {cost / n:.4f} | {(cost / p if p else float('nan')):.4f} | {pt / n:,.0f} | {st.mean(r['completion_tokens'] or 0 for r in rs):,.0f} "
                   f"| {st.mean(r['reasoning_tokens'] or 0 for r in rs):,.0f} | {100 * ca / pt if pt else 0:.0f} | {st.mean(r['n_tool_calls'] for r in rs):.0f} "
                   f"| {st.mean(r['repeated_reads'] for r in rs):.1f} | {max(r['max_error_streak'] for r in rs)} | {sum(bool(r['timeout']) for r in rs)} |")
    return "\n".join(out)


def l6_table(rows):
    rs = [r for r in rows if r["level"] == 6]
    if not rs:
        return ""
    qs = sorted({k for r in rs for k in r["reqs"]}, key=lambda k: int(k.split("_")[0][1:]))
    g = defaultdict(list)
    for r in rs:
        g[(r["task"], r["model"])].append(r)
    out = ["| tarea | modelo | n | peak prompt tok | TTFT 1.º (s) | " + " | ".join(q.split("_")[0] for q in qs) + " | aciertos medios |",
           "|" + "---|" * (len(qs) + 6)]
    order = ["64k", "128k", "256k", "512k", "768k", "90"]
    for (t, m), xs in sorted(g.items(), key=lambda kv: (kv[0][0][3], order.index(kv[0][0].split("_")[-1]), kv[0][1])):
        cells = [f"{sum(x['reqs'].get(q, False) for x in xs)}/{len(xs)}" for q in qs]
        out.append(f"| {t} | {m} | {len(xs)} | {max(x['peak_prompt_tokens'] for x in xs):,} | {med(x['ttft_first'] for x in xs) or 0:.1f} | "
                   + " | ".join(cells) + f" | {st.mean(sum(x['reqs'].values()) for x in xs):.1f}/14 |")
    return "\n".join(out)


def failures(rows):
    out = ["# Catálogo de fallos\n", "Origen: modelo / proveedor / arnés / diseño (auto + config/failure_labels.json).\n"]
    for r in sorted(rows, key=lambda r: (r["level"], r["task"], r["model"], r["rep"])):
        if r["status"] == "pass" and not r["infra_flags"]:
            continue
        bad = [k for k, v in (r.get("reqs") or {}).items() if not v]
        out.append(f"## {r['task']} · {r['model']} · r{r['rep']} · {r['status']} ({r['score']:.2f}) · origen={r['origen']}\n"
                   f"- run_id: `{r['run_id']}` · wall {r['wall']} s · timeout={r['timeout']} · kills={r['watchdog_kills']} "
                   f"· tools={r['n_tool_calls']} · racha_err={r['max_error_streak']} · flags={r['infra_flags']}\n"
                   f"- requisitos fallidos: {', '.join(bad) or '—'}\n- notas: {r['notes'][:700]}\n"
                   + (f"- nota manual: {r['nota_manual']}\n" if r.get("nota_manual") else "")
                   + f"- final: {(r.get('final_text') or '')[:400]!r}\n")
    return "\n".join(out)


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--phases", default="l3,l4,l4x,l5,l5x,l6,l7,l7b,diag")
    a = ap.parse_args()
    rows = load(a.phases.split(","))
    with open(R / "runs.csv", "w", newline="") as f:
        wr = csv.DictWriter(f, COLS, extrasaction="ignore")
        wr.writeheader()
        for r in rows:
            wr.writerow({**r, "infra_flags": ";".join(r["infra_flags"])})
    md = ["# Resumen v2\n", "## Por nivel\n", table(rows, lambda r: (f"L{r['level']}", r["model"])),
          "\n## Por nivel y tipo (programación / no)\n",
          table(rows, lambda r: (f"L{r['level']} {'prog' if r['programming'] else 'no-prog'}", r["model"])),
          "\n## Por tarea\n", table(rows, lambda r: (r["task"], r["model"])),
          "\n## L6 por pregunta y nivel (aciertos/repeticiones)\n", l6_table(rows),
          "\n## Proveedor: reintentos y errores\n",
          "\n".join(f"- {m}: peticiones={sum(r['n_requests'] for r in rows if r['model'] == m)}, "
                    f"reintentos 429/5xx={sum(r.get('upstream_retries') or 0 for r in rows if r['model'] == m)}, "
                    f"espera por reintentos={sum(r.get('retry_wait_s') or 0 for r in rows if r['model'] == m):.0f} s, "
                    f"errores HTTP finales={sum(r['n_http_errors'] for r in rows if r['model'] == m)}, "
                    f"mismatch={sum(bool(r['mismatch']) for r in rows if r['model'] == m)}"
                    for m in sorted({r['model'] for r in rows})),
          "\n## Verificación tras la última edición (autonomía)\n",
          "\n".join(f"- {m}: {sum(r.get('verified_after_last_edit') is True for r in rows if r['model'] == m)}/"
                    f"{sum(r.get('verified_after_last_edit') is not None for r in rows if r['model'] == m)} ejecuciones con edición"
                    for m in sorted({r['model'] for r in rows}))]
    (R / "summary.md").write_text("\n".join(md) + "\n")
    (R / "failures.md").write_text(failures(rows))
    print("\n".join(md[:3]))


if __name__ == "__main__":
    main()
