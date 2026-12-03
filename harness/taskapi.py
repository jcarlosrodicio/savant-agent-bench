"""API común de tareas del benchmark v2.

Cada módulo de tareas (tasks/*.py) expone `TASKS: list[Task]`.

- setup(work, hidden, seed): crea el entorno. `work` es lo único que ve el agente; `hidden` guarda la
  verdad de referencia y tests ocultos (el sandbox impide leerlo).
- check(work, hidden, trace) -> dict(score: 0..1, reqs: {nombre: bool}, notes: str, extra: dict opcional).
  `trace` (ver runner.extract_trace) trae tool_calls, textos, final_text, timeout, watchdog_kills...
  Con trace vacío (EMPTY_TRACE) debe funcionar igual (validación).
- solve(work, hidden): solución de referencia (control positivo). Opcional solo en tareas de
  comportamiento (L7) donde el éxito depende de la traza; en ese caso definir `solve_trace`.
"""
from __future__ import annotations
import hashlib, json, os, random, subprocess
from dataclasses import dataclass, field
from pathlib import Path
from typing import Callable, Optional

EMPTY_TRACE = dict(tool_calls=[], tool_results=[], texts=[], final_text="", timeout=False, watchdog_kills=[],
                   n_turns=0, exit_code=0)


@dataclass
class Task:
    id: str
    level: int
    category: str            # p. ej. "debug", "data", "docs", "refactor", "ops", "context", "resilience"
    prompt: str
    setup: Callable
    check: Callable
    solve: Optional[Callable] = None
    solve_trace: Optional[Callable] = None   # devuelve una traza sintética "correcta" (tareas L7)
    seed: int = 0
    timeout_s: int = 1200
    cmd_limit_s: int = 120   # el watchdog mata cualquier comando del agente que supere esto
    tools: str = "read,bash,edit,write"   # "" = sin herramientas (modo contexto bruto)
    attach: tuple = ()       # rutas relativas a work que se pasan como @archivo (modo bruto)
    programming: bool = True
    tags: tuple = ()
    reps: int = 1            # repeticiones por defecto en la fase principal
    notes: str = ""


# ---------------------------------------------------------------- helpers para autores de tareas
def w(base: Path, rel: str, text: str) -> Path:
    p = Path(base) / rel
    p.parent.mkdir(parents=True, exist_ok=True)
    p.write_text(text)
    return p


def wj(base: Path, rel: str, obj) -> Path:
    return w(base, rel, json.dumps(obj, indent=2, ensure_ascii=False) + "\n")


def sh(cmd: str, cwd, timeout=60, env=None) -> subprocess.CompletedProcess:
    return subprocess.run(cmd, cwd=cwd, shell=True, capture_output=True, text=True, timeout=timeout,
                          env={**os.environ, **(env or {})})


def sha(p) -> str:
    return hashlib.sha256(Path(p).read_bytes()).hexdigest()


def rng(seed: int, salt: str = "") -> random.Random:
    return random.Random(f"{seed}:{salt}")


def result(reqs: dict, notes: str = "", weights: dict | None = None, extra: dict | None = None) -> dict:
    """Puntuación = media ponderada de requisitos cumplidos."""
    weights = weights or {}
    tot = sum(weights.get(k, 1) for k in reqs) or 1
    score = sum(weights.get(k, 1) for k, v in reqs.items() if v) / tot
    return dict(score=round(score, 4), reqs={k: bool(v) for k, v in reqs.items()}, notes=notes[:2000], extra=extra or {})


def read_json(p, default=None):
    try:
        return json.loads(Path(p).read_text())
    except Exception:
        return default


def commands(trace: dict) -> list[str]:
    """Comandos bash ejecutados por el agente (para verificar comportamiento)."""
    return [c.get("args", {}).get("command", "") for c in trace.get("tool_calls", []) if c.get("name") == "bash"]


def status_of(score: float) -> str:
    return "pass" if score >= 0.999 else ("partial" if score > 0 else "fail")
