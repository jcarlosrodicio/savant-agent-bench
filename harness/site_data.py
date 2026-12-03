"""Genera site/data/results.json (lo que lee la web) a partir de los datos brutos.

python3 harness/site_data.py [--out site/data/results.json]
Fuentes: results/runs.jsonl, results/proxy.jsonl, config/failure_labels.json, config/models.json, results/sse_probe/sse_high.log
"""
import argparse, json, statistics as st, time
from collections import defaultdict
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
PHASES = ["l3", "l4", "l4x", "l5", "l5x", "l5x_retry", "l6", "l7", "l7b"]
ORDER = ["savant14", "dsflash41", "inkling"]
META = {
    "savant14": dict(name="SubQ Savant 1.4", short="Savant 1.4", served="SubQ API (direct)", date="2026-12-03",
                     effort="medium → high (SubQ maps it)"),
    "dsflash41": dict(name="DeepSeek V4.1 Flash", short="DeepSeek V4.1 Flash", served="OpenRouter → DeepInfra fp8",
                      date="2026-12-01", effort="medium"),
    "inkling": dict(name="Inkling 2 Mini", short="Inkling 2 Mini", served="OpenRouter → PrimeIntellect fp4",
                    date="2026-12-01", effort="medium"),
}


def pct(xs, p):
    xs = sorted(xs)
    if not xs:
        return None
    k = (len(xs) - 1) * p / 100
    lo, hi = int(k), min(int(k) + 1, len(xs) - 1)
    return round(xs[lo] + (xs[hi] - xs[lo]) * (k - lo), 3)


def level_of(r):
    return f"L{r['level']}"


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--out", default=str(ROOT / "site/data/results.json"))
    a = ap.parse_args()
    labels = json.loads((ROOT / "config/failure_labels.json").read_text())
    models_cfg = json.loads((ROOT / "config/models.json").read_text())["models"]
    runs = [json.loads(l) for l in (ROOT / "results/runs.jsonl").read_text().splitlines()]
    runs = [r for r in runs if r["phase"] in PHASES and not labels.get(r["run_id"], {}).get("excluir")]
    # mismas re-puntuaciones que analyze.py (verificadores corregidos sin volver a llamar al modelo; la última manda)
    resc = {}
    for l in (ROOT / "results/rescore.jsonl").read_text().splitlines():
        x = json.loads(l)
        resc[x["run_id"]] = x
    for r in runs:
        if r["run_id"] in resc:
            r.update(score=resc[r["run_id"]]["score"], status=resc[r["run_id"]]["status"])
    valid_ids = {r["run_id"] for r in runs}
    excluded = [dict(run_id=k, origin=v["origen"], note=v["nota"]) for k, v in labels.items() if v.get("excluir")]

    out = dict(generated=time.strftime("%Y-%m-%d"), models=[], totals={}, levels=[], tasks=[], latency={}, l6=[],
               ttft_by_hour=[], sse_probe={}, stalls=[], excluded=excluded)
    for m in ORDER:
        c = models_cfg[m]
        out["models"].append(dict(key=m, id=c["id"], price=c["cost_per_m"], context=c["context_window"], **META[m]))

    by_model = defaultdict(list)
    for r in runs:
        by_model[r["model"]].append(r)
    for m in ORDER:
        xs = by_model[m]
        out["totals"][m] = dict(
            runs=len(xs), passed=sum(x["status"] == "pass" for x in xs), mean_score=round(st.mean(x["score"] for x in xs), 4),
            cost=round(sum(x["cost"] or 0 for x in xs), 4), wall_h=round(sum(x["wall"] for x in xs) / 3600, 2),
            llm_h=round(sum(x["llm_time"] or 0 for x in xs) / 3600, 2), requests=sum(x["n_requests"] for x in xs),
            prompt_tokens=sum(x["prompt_tokens"] or 0 for x in xs), output_tokens=sum(x["completion_tokens"] or 0 for x in xs),
            reasoning_tokens=sum(x["reasoning_tokens"] or 0 for x in xs), cached_tokens=sum(x["cached_tokens"] or 0 for x in xs),
            timeouts=sum(bool(x["timeout"]) for x in xs), http_errors=sum(x["n_http_errors"] for x in xs))

    g = defaultdict(list)
    for r in runs:
        g[(level_of(r), r["model"])].append(r)
    for lv in ["L3", "L4", "L5", "L6", "L7"]:
        for m in ORDER:
            xs = g[(lv, m)]
            if not xs:
                continue
            walls = [x["wall"] for x in xs]
            out["levels"].append(dict(
                level=lv, model=m, runs=len(xs), passed=sum(x["status"] == "pass" for x in xs),
                mean_score=round(st.mean(x["score"] for x in xs), 4), wall_p50=pct(walls, 50), wall_p90=pct(walls, 90),
                cost_per_run=round(sum(x["cost"] or 0 for x in xs) / len(xs), 5),
                prompt_per_run=round(st.mean(x["prompt_tokens"] or 0 for x in xs)),
                output_per_run=round(st.mean(x["completion_tokens"] or 0 for x in xs)),
                tools_per_run=round(st.mean(x["n_tool_calls"] for x in xs), 1)))

    t = defaultdict(list)
    for r in runs:
        t[(r["task"], r["model"])].append(r)
    tasks = sorted({(r["level"], r["task"], r["category"], r["programming"]) for r in runs})
    for lv, task, cat, prog in tasks:
        row = dict(task=task, level=f"L{lv}", category=cat, programming=prog, models={})
        for m in ORDER:
            xs = sorted(t[(task, m)], key=lambda x: (x["phase"], x["rep"]))
            if xs:
                row["models"][m] = dict(scores=[round(x["score"], 3) for x in xs], walls=[round(x["wall"]) for x in xs],
                                        timeouts=[bool(x["timeout"]) for x in xs],
                                        cost=round(sum(x["cost"] or 0 for x in xs) / len(xs), 5))
        out["tasks"].append(row)

    proxy = [json.loads(l) for l in (ROOT / "results/proxy.jsonl").read_text().splitlines()]
    proxy = [p for p in proxy if p.get("run_id") in valid_ids]
    rev = {models_cfg[m]["id"]: m for m in ORDER}
    pm = defaultdict(list)
    for p in proxy:
        if p.get("model_req") in rev:
            pm[rev[p["model_req"]]].append(p)
    for m in ORDER:
        ok = [p for p in pm[m] if p.get("status") == 200 and p.get("finish")]
        durs = [p["dur"] for p in ok if p.get("dur") is not None]
        ttfts = [p["ttft"] for p in ok if p.get("ttft") is not None]
        tps = [p["gen_tps"] for p in ok if p.get("gen_tps") and (p.get("completion_tokens") or 0) > 500]
        out["latency"][m] = dict(
            requests=len(ok), dur={str(q): pct(durs, q) for q in (10, 25, 50, 75, 90, 99)}, dur_max=round(max(durs), 1),
            ttft={str(q): pct(ttfts, q) for q in (10, 25, 50, 75, 90, 99)}, ttft_max=round(max(ttfts), 1),
            ttft_over_60=sum(x > 60 for x in ttfts), ttft_over_300=sum(x > 300 for x in ttfts),
            tps_after_first_token_p50=pct(tps, 50),
            reasoning_per_turn_p50=pct([p.get("reasoning_tokens") or 0 for p in ok], 50),
            cache_pct=round(100 * sum(p.get("cached_tokens") or 0 for p in ok) / max(1, sum(p.get("prompt_tokens") or 0 for p in ok)), 1))
        # histograma logarítmico del TTFT (para la gráfica de distribución)
        edges = [0, 1, 2, 5, 10, 30, 60, 120, 300, 600, 1200]
        out["latency"][m]["ttft_hist"] = [dict(lo=lo, hi=hi, n=sum(lo <= x < hi for x in ttfts))
                                          for lo, hi in zip(edges, edges[1:] + [10 ** 9])]

    for r in runs:
        if r["phase"] == "l6":
            out["l6"].append(dict(task=r["task"], model=r["model"], rep=r["rep"], score=round(r["score"], 3),
                                  ttft_first=r["ttft_first"], wall=round(r["wall"], 1), peak_prompt=r["peak_prompt_tokens"],
                                  cost=round(r["cost"] or 0, 4)))

    hours = defaultdict(list)
    for p in pm["savant14"]:
        if p.get("status") == 200 and p.get("ttft") is not None:
            hours[time.strftime("%H", time.localtime(p["ts"]))].append(p)
    for h in sorted(hours):
        xs = hours[h]
        out["ttft_by_hour"].append(dict(hour_cet=int(h), n=len(xs), ttft_p50=pct([x["ttft"] for x in xs], 50),
                                        ttft_p90=pct([x["ttft"] for x in xs], 90),
                                        prompt_p50=pct([x.get("prompt_tokens") or 0 for x in xs], 50)))

    for p in pm["savant14"]:
        if p.get("status") == 200 and not p.get("finish") and (p.get("dur") or 0) > 1700:
            out["stalls"].append(dict(run_id=p["run_id"], ts=p["ts"], dur=p["dur"], tokens=p.get("completion_tokens") or 0))
    # la ejecución excluida por el corte del proveedor no está en valid_ids: se añade aparte
    for l in (ROOT / "results/proxy.jsonl").read_text().splitlines():
        p = json.loads(l)
        if p.get("run_id") in {e["run_id"] for e in excluded if e["origin"] == "proveedor"} and (p.get("dur") or 0) > 1700:
            out["stalls"].append(dict(run_id=p["run_id"], ts=p["ts"], dur=p["dur"], tokens=p.get("completion_tokens") or 0,
                                      excluded=True))

    ev = []
    for line in (ROOT / "results/sse_probe/sse_high.log").read_text().splitlines():
        tt, _, s = line.partition(" ")
        if not s.strip():
            continue
        if s.startswith(":"):
            kind = "keepalive"
        elif '"reasoning":"' in s:
            kind = "reasoning"
        elif '"content":"' in s and '"content":""' not in s:
            kind = "content"
        elif '"usage"' in s and '"usage":null' not in s:
            kind = "usage"
        elif "[DONE]" in s:
            kind = "done"
        else:
            kind = "empty"
        ev.append([round(float(tt), 3), kind])
    out["sse_probe"] = dict(effort="high", prompt_tokens=165, reasoning_tokens=221, completion_tokens=483, events=ev)

    Path(a.out).parent.mkdir(parents=True, exist_ok=True)
    Path(a.out).write_text(json.dumps(out, ensure_ascii=False, separators=(",", ":")))
    print(f"{a.out}: {Path(a.out).stat().st_size / 1e3:.0f} KB")


if __name__ == "__main__":
    main()
