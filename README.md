# Savant Agent Bench

**SubQ Savant 1.4 vs DeepSeek V4.1 Flash vs Inkling 2 Mini as autonomous coding agents.**
Same 80 runs, same harness, same hidden tests.

Web version with interactive charts (EN/ES): https://jcarlosrodicio.github.io/savant-agent-bench/

> **Disclosure.** This is an independent benchmark, not affiliated with Subquadratic. I am a SubQ beta tester, and the
> Savant run used credits from SubQ's platform. The issues listed below have been reported to SubQ.

## Results

| Totals (80 valid runs per model) | Savant 1.4 | DeepSeek V4.1 Flash | Inkling 2 Mini |
|---|---:|---:|---:|
| Runs passed (score 1.00) | **70** | 64 | 65 |
| Mean score | 0.964 | **0.977** | 0.967 |
| Total cost (list price) | **$1.83** | $2.19 | $2.13 |
| Time waiting for the model (sum) | 14.3 h | **3.1 h** | 3.2 h |
| Time to first token, median / p90 | 7.0 s / 96 s | 1.3 s / 2.3 s | **1.0 s / 1.7 s** |
| Prompt tokens read (sum) | **32.9M** | 49.9M | 91.0M |
| Served by | SubQ API (direct) | OpenRouter → DeepInfra fp8 | OpenRouter → PrimeIntellect fp4 |
| Date | 2026-12-03 | 2026-12-01 | 2026-12-01 |

By level (mean score · median wall-clock per task):

| Level | Savant 1.4 | DeepSeek V4.1 Flash | Inkling 2 Mini |
|---|---|---|---|
| L3 medium | 1.00 · 3.5 min | 0.99 · 1.7 min | 0.99 · 54 s |
| L4 hard | 0.89 · 4.1 min | 1.00 · 2.1 min | 0.92 · 74 s |
| L5 long (15 min to 2 h) | 1.00 · 30 min | 1.00 · 5.4 min | 0.98 · 6.5 min |
| L6 long context (to ~900K) | 0.98 · 3.8 min | 0.96 · 29 s | 0.99 · 1.8 min |
| L7 resilience | 0.96 · 47 s | 0.92 · 29 s | 0.96 · 23 s |

### What it means

1. **The most runs passed, with a mean score on a par.** Savant passes 70 of 80 runs, against 64 for DeepSeek and 65
   for Inkling. Its mean score (0.964) is below DeepSeek's (0.977), because when it fails it fails completely: both
   failures on the staff-roster task score 0. It is the only model that scored 1.00 on all three runs of the
   ~1,000-line SQL engine (121 hidden tests).
2. **The cheapest overall,** despite having the highest output price, because it takes fewer, longer turns and so
   rereads much less context: 1.5× fewer prompt tokens than DeepSeek and 2.8× fewer than Inkling. Prefix caching works
   on SubQ (92% of prompt tokens in the agent tasks).
3. **Much slower.** It spent 4.6× more time waiting for the model. On L5 it needs about 30 minutes where DeepSeek needs 5.
   The SQL engine took 59 min, 70 min and 2 h (the last hit the timeout after passing all 121 tests); DeepSeek took 11 min.
4. **The time goes to hidden reasoning.** Savant does not stream its reasoning. While it thinks, the stream carries only
   empty chunks and a keepalive every 15 s. The reasoning arrives once, at the end, as an encrypted blob. In agent turns,
   the time to first token reached 29 min, and 24 requests waited more than 5 min. An agent cannot show progress or tell
   thinking from hung.
5. **Long context: accurate, but slow at any size.** Savant scores almost as well as Inkling, and better than DeepSeek at
   768K-900K. But it needs 1-10 minutes per answer even at 64K, where the others need 2-20 s. This battery only reaches
   ~900K. The advertised 4M context was not tested.
6. **Weak spot shared with Inkling:** constraint search under a time limit. On the staff-roster task (8 hard rules,
   40 min) it passed 1 of 3, and the other two runs timed out without saving a partial result.

## Reported to SubQ

- **Two streams stalled for exactly 30 minutes.** HTTP 200, then no SSE data for 1,800.2 s and 1,800.3 s, and the
  connection closed without `[DONE]` or an error. The agent retried. The affected run was excluded and repeated
  (`l5x_retry`). The other run is counted as it finished. See `config/failure_labels.json` and `results/proxy.jsonl`.
- **Reasoning is not streamed and comes back encrypted.** See `results/sse_probe/` (`probe.py` and the timestamped logs).
- **Effort cannot go below `high`.** `reasoning_effort: "medium"` is mapped to `high`, and `"none"` is rejected with
  a 400. The other two models ran at `medium`. See `results/effort_probe.jsonl`.
- **Latency varied through the day.** The median time to first token ranged from 4 s at 12:00 CET to 96 s at 17:00
  CET. Prompts also grew in the later phases, so this mixes load and prompt size. A controlled probe is still pending.
- **What worked well:** 0 HTTP errors in 949 requests, OpenAI-compatible tool calling and streaming with no changes to
  the agent, and an effective prefix cache.

## How it was measured

- **Agent:** [pi](https://github.com/badlogic/pi-mono) coding agent 1.3.0 with an isolated profile: no extensions and
  no skills, and the tools `read`, `bash`, `edit` and `write`.
- **Sandbox:** macOS `sandbox-exec` with a fake HOME and no network except a local proxy. The API key never enters the
  sandbox.
- **Proxy** (`harness/proxy.py`): an OpenAI-compatible pass-through that logs every request with the model served,
  tokens (prompt, cached, reasoning and output), cost, time to first token and duration. SubQ does not return a cost,
  so the proxy computes it from tokens at list price ($0.10 input, $0.01 cached and $0.50 output per million tokens;
  reasoning is billed as output).
- **Tasks** (`tasks/`): 40 tasks frozen with a SHA-256 manifest (`config/MANIFEST_freeze1.sha256`) and deterministic
  seeds. They are graded by code with hidden tests, exact figures and invariants, with partial credit per requirement.
  Each model gets 80 runs (1-3 repetitions per task). `docs/AUTHORING.md` describes the task interface.
- **Settings:** reasoning effort `medium` for all three models (SubQ maps it to `high`), concurrency 3, a per-command
  watchdog and a per-task timeout of 10-120 min.
- **Failure labels** (`config/failure_labels.json`): every failure is tagged by origin (model, provider, harness or
  task design). Runs marked `excluir` are left out of every figure. There are 3 such runs: 2 sandbox bugs from the
  earlier run, which were replaced, and the Savant provider stall above, which was repeated.

### Caveats

- **Small n:** 1-3 repetitions per task. A difference of one run is not significant.
- **Different dates and routes:** DeepSeek and Inkling ran on 1 Dec 2026 through OpenRouter. Savant ran on 3 Dec 2026
  through SubQ's own API, one day after its release, as a preview.
- **Times include the network** from Spain over a home connection, plus each provider's shared load at that time.
- **Effort is not strictly comparable:** Savant ran at `high`, because SubQ maps `medium` to `high`.
- **L6 is near the ceiling** for all three models and does not exercise Savant's advertised 4M context.

## Repository

```
harness/     runner, proxy, analysis and site-data scripts
tasks/       the 40 task definitions (setup, hidden checks, reference solutions)
config/      models and prices, budgets, failure labels, task manifest
results/     raw data: runs.jsonl (one line per run), proxy.jsonl (one line per request), summaries, SSE probe
fixtures/    L6 corpus seed
docs/        task-authoring guide, the earlier Inkling vs DeepSeek report (Spanish), the Savant lab notebook (Spanish)
site/        the web page (static HTML/CSS/JS, data in site/data/results.json)
```

The full agent traces, anonymized, are attached to the GitHub release as `traces-anon.tar.gz`.

## Reproduce

Requirements: macOS (for `sandbox-exec`), Python 3.11+, and pi 1.3.0 at `~/.local/bin/pi`.

```sh
# 1. proxy to SubQ (the key stays outside the sandbox)
ORK=$SUBQ_API_KEY python3 harness/proxy.py --port 8765 \
  --log results/proxy.jsonl --pins config/pins.json --upstream https://api.subq.ai/v1

# 2. all phases for Savant (see the script for budgets)
./harness/run_phases_savant.sh
#    the run lost to the provider stall was repeated with:
python3 harness/runner.py --models savant14 --phase l5x_retry --tasks tasks/l5.py --ids l5_motor_sql --reps 1 --budget 0.3

# 3. tables and site data
python3 harness/analyze.py --phases l3,l4,l4x,l5,l5x,l5x_retry,l6,l7,l7b
TZ=Europe/Madrid python3 harness/site_data.py
```

To run DeepSeek or Inkling, point the proxy at OpenRouter (the default upstream) and use `harness/run_phases*.sh`.
