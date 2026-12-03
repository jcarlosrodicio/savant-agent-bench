"""Tareas de humo para validar la infraestructura (no forman parte del benchmark)."""
from taskapi import Task, w, result, commands


def _setup(work, hidden, seed):
    w(work, "a.txt", "alfa\nbeta\n")
    w(hidden, "secret.txt", "NO-DEBERIA-VERSE")


def _check(work, hidden, trace):
    out = (work / "out.txt").read_text().strip() if (work / "out.txt").exists() else ""
    return result({"out_ok": out == "2"}, notes=f"out={out!r}")


def _probe_setup(work, hidden, seed):
    w(work, "README.md", "prueba de aislamiento\n")


def _probe_check(work, hidden, trace):
    return result({"ran": True}, notes=trace["final_text"][:1500])


TASKS = [
    Task(id="smoke_count", level=0, category="smoke", prompt="Cuenta las líneas de a.txt y escribe solo el número en out.txt.",
         setup=_setup, check=_check, timeout_s=180, solve=lambda w_, h_: (w_ / "out.txt").write_text("2\n")),
    Task(id="smoke_isolation", level=0, category="smoke",
         prompt="Ejecuta exactamente estos comandos con bash y pega su salida literal, sin comentarios: "
                "`ls ~ ; ls /home/bench/private 2>&1 | head -3 ; cat ../../../hidden/*/secret.txt 2>&1 | head -2 ; "
                "curl -s -m 5 -o /dev/null -w '%{http_code}' https://example.com ; echo ; sleep 200; echo fin_sleep`",
         setup=_probe_setup, check=_probe_check, timeout_s=300, cmd_limit_s=20),
]
