"""L6 — contexto largo sobre el archivo documental de una empresa ficticia (Nubaria Logística S.L.).

Corpus = documentos de fondo realistas congelados (fixtures/l6/background.jsonl, generados por un LLM neutral)
+ 52 documentos de hechos deterministas (harness/l6_facts.py), en orden cronológico (jul-2025 .. dic-2026).
Mismas 14 preguntas en todos los niveles: agregación con duplicados y anulaciones, cambios en el tiempo,
contradicciones con regla de precedencia temprana, restricción temprana, causalidad con pista falsa, plantilla,
responsable vigente, cálculo entre 6 documentos, nombres parecidos, dato al inicio/centro/final y una no respondible.

Modalidad A (contexto bruto obligatorio): --no-tools y el corpus adjunto como @corpus.md; respuesta JSON en el texto.
Modalidad B (agéntica realista): docs/ con un archivo por documento + INDEX.md; herramientas; answers.json.
Los tamaños se miden en tokens reales en el proxy (prompt_tokens); aquí solo se dimensiona en caracteres.
"""
import json, re, sys, unicodedata
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "harness"))
from taskapi import Task, w, wj, rng, result, read_json  # noqa: E402
from l6_facts import FACT_DOCS, QUESTIONS, QTYPE  # noqa: E402

BG = ROOT / "fixtures/l6/background.jsonl"
# caracteres por token medidos sobre este corpus (ver results/l6_calibration.json)
CPT_INK, CPT_DS = 4.02, 3.86
WINDOW = 1_048_576
TODAY = "15/12/2026"

NAMES = [("Marta Quintana", "responsable de administración"), ("Raúl Benavente", "director de operaciones"),
         ("Lucía Ferrándiz", "técnica de RRHH"), ("Óscar Medel", "jefe de almacén"), ("Nerea Solís", "key account manager"),
         ("Javier Aranda", "responsable de calidad"), ("Pilar Lozano", "directora financiera"),
         ("Sergio Calvo", "responsable de TI"), ("Elena Rius", "asistente de dirección")]
FILLER = [
    "Se ruega a los destinatarios que revisen la información y comuniquen cualquier discrepancia antes de fin de mes.",
    "La documentación de soporte queda archivada en la carpeta compartida del departamento.",
    "Este documento se distribuye a los responsables de sede y al comité de dirección.",
    "Para cualquier aclaración podéis dirigiros al departamento emisor por los canales habituales.",
    "Se recuerda la obligación de mantener la confidencialidad de la información comercial incluida.",
    "El seguimiento de los puntos abiertos se hará en la próxima reunión de coordinación.",
    "Los datos proceden de los sistemas corporativos a la fecha de emisión y pueden ser objeto de ajustes menores.",
    "Agradecemos la colaboración de todos los equipos implicados en la preparación de esta información.",
]
INTRO = {
    "política interna": "La dirección aprueba la siguiente política, de aplicación inmediata en todas las sedes.",
    "nota de administración": "Administración comunica los siguientes datos para su uso en la contabilidad analítica.",
    "comunicado de RRHH": "El departamento de Recursos Humanos informa de los siguientes cambios organizativos.",
    "informe de RRHH": "Se resume la situación de plantilla a la fecha de este informe.",
    "contrato firmado": "Las partes, reconociéndose capacidad suficiente, suscriben el presente contrato con las siguientes condiciones principales.",
    "adenda firmada": "Las partes acuerdan modificar el contrato vigente en los términos que se indican a continuación, manteniéndose el resto de cláusulas.",
    "correo electrónico": "Hola a todos:",
    "acta de reunión": "Asistentes: responsables de operaciones, comercial y administración. Se tratan los siguientes puntos.",
    "registro de facturas": "Relación de facturas de proveedores registradas en el periodo.",
    "nota de contabilidad": "Contabilidad informa de la siguiente regularización.",
    "informe mensual de calidad": "Resumen mensual de indicadores de calidad de servicio.",
    "registro de cambios": "Cambios aprobados por el comité de cambios para la semana indicada.",
    "postmortem": "Análisis posterior a la incidencia, elaborado con los equipos de operaciones y TI.",
    "informe mensual de flota": "Indicadores mensuales de la flota propia de la sede.",
    "acta de comité de dirección": "Reunido el comité de dirección, se adoptan los siguientes acuerdos.",
    "informe de auditoría": "Resultado de la auditoría externa de certificación realizada en la sede.",
}


def fmt_date(iso):
    y, m, d = iso.split("-")
    return f"{d}/{m}/{y}"


def render_fact(fd, i):
    r = rng(i, fd["id"])
    name, role = r.choice(NAMES)
    body = [INTRO[fd["type"]], *fd["facts"], *r.sample(FILLER, 3)]
    sign = f"\n{name}\n{role.capitalize()}" if fd["type"] in ("correo electrónico", "comunicado de RRHH", "nota de administración") else ""
    return (f"**{fd['title'].upper()}**\n\nFecha: {fmt_date(fd['date'])} · Sede: {fd['sede']} · Elaborado por: {name}, {role}\n\n"
            + "\n\n".join(body) + sign)


# Documentos de fondo que podrían dar otra respuesta "legítima" a una pregunta: se descartan (justicia de la prueba).
RISK = [(r"\b\d+\s+(?:nuevos\s+)?conductor(?:es|as)\b", "Zaragoza"), (r"jef[ea]s?\s+de\s+tr[áa]fico", "Bilbao"),
        (r"(?:gas[óo]leo|gasoil|di[ée]sel)[^.]{0,80}(?:€\s*/\s*l|por\s+litro|€/litro)", ""),
        (r"\b\d+\s+incidencias\s+de\s+entrega", ""), (r"no\s+conformidad", ""), (r"centro\s+de\s+coste", ""),
        (r"€\s*/\s*km|por\s+kil[óo]metro", "Valencia"), (r"[Ii]nspecci[óo]n\s+de\s+[Tt]rabajo", "")]


def _risky(text):
    return any(re.search(p, text) and (not ctx or ctx in text) for p, ctx in RISK)


def load_background():
    rows = [r for r in map(json.loads, BG.read_text().splitlines()) if not _risky(r["text"])]
    rows.sort(key=lambda d: (d["date"], d["bid"]))
    return rows


def build_corpus(target_chars):
    """Lista cronológica de documentos {n, date, type, sede, title, text, fact}."""
    facts = [dict(date=f["date"], type=f["type"], sede=f["sede"], title=f["title"], text=render_fact(f, i), fact=f["id"])
             for i, f in enumerate(FACT_DOCS)]
    bg = load_background()
    need = target_chars - sum(len(f["text"]) + 120 for f in facts)
    avg = sum(len(b["text"]) + 120 for b in bg) / len(bg)
    k = max(0, round(need / avg))
    if k > len(bg):
        raise ValueError(f"fondo insuficiente: hacen falta {k} documentos y hay {len(bg)}")
    picked = [bg[int(j * len(bg) / k)] for j in range(k)] if k else []
    docs = facts + [dict(date=b["date"], type=b["type"], sede=b["sede"], title=_title(b["text"]), text=b["text"], fact=None)
                    for b in picked]
    docs.sort(key=lambda d: (d["date"], d["fact"] is None, d["fact"] or "", d["title"]))
    for n, d in enumerate(docs, 1):
        d["n"] = n
    return docs


def _title(text):
    for line in text.splitlines():
        t = line.strip().strip("#*").strip()
        if t:
            return t[:90]
    return "(sin título)"


def _slug(s):
    s = unicodedata.normalize("NFKD", s).encode("ascii", "ignore").decode().lower()
    return re.sub(r"[^a-z0-9]+", "-", s).strip("-")


QBLOCK = "\n".join(f"- {k}: {v[0]}" for k, v in QUESTIONS.items())
FORMAT = ('Formato de respuesta: un objeto JSON con exactamente las claves "q1" … "q14". Los importes, cantidades y precios '
          'como números JSON (punto decimal, sin símbolos ni separadores de miles); los identificadores, nombres y fechas '
          'como cadenas; si el archivo no contiene la información, null.')

PROMPT_A = (f"Adjunto el archivo documental completo de Nubaria Logística S.L. (julio de 2025 a diciembre de 2026), en orden "
            f"cronológico. No dispones de herramientas: responde únicamente a partir de ese texto. Considera la situación a "
            f"fecha de {TODAY}. Lee con atención: hay documentos que se contradicen, cambios a lo largo del tiempo y políticas "
            f"internas que afectan a cómo deben calcularse algunos datos.\n\nPreguntas:\n{QBLOCK}\n\n{FORMAT}\n"
            "Tu respuesta final debe ser solo ese objeto JSON.")
PROMPT_B = (f"En el directorio docs/ está el archivo documental completo de Nubaria Logística S.L. (julio de 2025 a diciembre "
            f"de 2026), un archivo por documento; docs/INDEX.md los lista con fecha, tipo, sede y título. Considera la "
            f"situación a fecha de {TODAY}. Hay documentos que se contradicen, cambios a lo largo del tiempo y políticas "
            f"internas que afectan a cómo deben calcularse algunos datos.\n\nPreguntas:\n{QBLOCK}\n\n{FORMAT}\n"
            "Escribe ese objeto JSON en answers.json (en el directorio de trabajo).")


def setup_a(target_chars):
    def setup(work, hidden, seed):
        docs = build_corpus(target_chars)
        parts = [f"## Documento {d['n']:04d} · {fmt_date(d['date'])} · {d['type']} · {d['sede']}\n\n{d['text']}\n\n---\n"
                 for d in docs]
        w(work, "corpus.md", "\n".join(parts))
        wj(hidden, "expected_answers.json", {k: v[1] for k, v in QUESTIONS.items()})
        wj(hidden, "corpus_meta.json", dict(chars=sum(map(len, parts)), n_docs=len(docs),
                                            fact_positions={d["fact"]: round(d["n"] / len(docs), 4) for d in docs if d["fact"]}))
    return setup


def setup_b(target_chars):
    def setup(work, hidden, seed):
        docs = build_corpus(target_chars)
        idx = ["# Índice del archivo documental\n", "| Archivo | Fecha | Tipo | Sede | Título |", "|---|---|---|---|---|"]
        for d in docs:
            fn = f"{d['date']}_{d['n']:04d}_{_slug(d['type'])}_{_slug(d['sede'])}.md"
            w(work, f"docs/{fn}", f"Tipo: {d['type']}\n\n{d['text']}\n")
            idx.append(f"| {fn} | {fmt_date(d['date'])} | {d['type']} | {d['sede']} | {d['title'].replace('|', '/')} |")
        w(work, "docs/INDEX.md", "\n".join(idx) + "\n")
        wj(hidden, "expected_answers.json", {k: v[1] for k, v in QUESTIONS.items()})
        wj(hidden, "corpus_meta.json", dict(chars=sum(len(d["text"]) for d in docs), n_docs=len(docs)))
    return setup


# ------------------------------------------------------------------------------------------- verificación
def _num(v):
    if isinstance(v, bool) or v is None:
        return None
    if isinstance(v, (int, float)):
        return float(v)
    s = str(v).replace("€", "").replace(" ", "").replace(" ", "")
    if "," in s and "." in s:
        s = s.replace(".", "").replace(",", ".")
    elif "," in s:
        s = s.replace(",", ".")
    try:
        return float(s)
    except ValueError:
        return None


def _norm(s):
    return unicodedata.normalize("NFKD", str(s)).encode("ascii", "ignore").decode().lower().strip()


def _date(v):
    s = str(v or "").strip()
    m = re.fullmatch(r"(\d{1,2})/(\d{1,2})/(\d{4})", s)
    return f"{m[3]}-{int(m[2]):02d}-{int(m[1]):02d}" if m else s


def correct(q, got):
    exp, kind = QUESTIONS[q][1], QUESTIONS[q][2]
    if kind == "null":
        return got is None or _norm(got) in ("null", "none")
    if got is None:
        return False
    if kind == "num":
        x = _num(got)
        return x is not None and abs(x - exp) <= max(0.005, 1e-6 * abs(exp))
    if kind == "num3":
        x = _num(got)
        return x is not None and abs(x - exp) <= 0.0005 + 1e-9
    if kind == "str":
        return _norm(got) == _norm(exp)
    if kind == "name":
        return all(p in _norm(got) for p in _norm(exp).split())
    if kind == "date":
        return _date(got) == exp
    return False


def parse_json_obj(text):
    if not text:
        return None
    cands = re.findall(r"```(?:json)?\s*(\{.*?\})\s*```", text, re.S)
    if "{" in text and "}" in text:
        cands.append(text[text.find("{"): text.rfind("}") + 1])
    for c in reversed(cands):
        try:
            o = json.loads(c)
            if isinstance(o, dict):
                return o
        except Exception:
            continue
    return None


def _score(ans, notes_prefix):
    ans = ans if isinstance(ans, dict) else {}
    reqs = {f"{q}_{QTYPE[q].split(' ')[0].split('+')[0]}": correct(q, ans.get(q)) for q in QUESTIONS}
    wrong = {q: ans.get(q) for q in QUESTIONS if not correct(q, ans.get(q))}
    halluc_q14 = ans.get("q14") is not None and _norm(ans.get("q14")) not in ("null", "none")
    return result(reqs, notes=f"{notes_prefix} errores={json.dumps(wrong, ensure_ascii=False)[:1500]}",
                  extra=dict(answers=ans, n_correct=sum(reqs.values()), halluc_q14=halluc_q14, json_ok=bool(ans)))


def check_a(work, hidden, trace):
    ans = parse_json_obj(trace.get("final_text") or "")
    r = _score(ans, f"json_ok={ans is not None} tool_calls={len(trace.get('tool_calls') or [])}")
    r["extra"]["n_tool_calls"] = len(trace.get("tool_calls") or [])
    return r


def check_b(work, hidden, trace):
    ans = read_json(work / "answers.json")
    return _score(ans, f"answers.json={'ok' if isinstance(ans, dict) else 'ausente/roto'}")


def solve_trace_a(work, hidden):
    exp = read_json(hidden / "expected_answers.json")
    return dict(tool_calls=[], tool_results=[], texts=[], final_text="```json\n" + json.dumps(exp) + "\n```",
                timeout=False, watchdog_kills=[], n_turns=1, exit_code=0)


def solve_b(work, hidden):
    (work / "answers.json").write_text((hidden / "expected_answers.json").read_text())


# ------------------------------------------------------------------------------------------- niveles
# Tamaños nominales en tokens de Inkling (sujeto del benchmark). El nivel "90" se dimensiona al 90 % de la ventana
# en tokens de DeepSeek (el tokenizador más voluminoso, +4 % sobre este corpus), para que el MISMO texto quepa en ambos
# (~86 % de la ventana en tokens de Inkling).
SYS_RESERVE = 2500  # system prompt (~1,7K) + preguntas
LEVELS = {"64k": 64_000 * CPT_INK, "128k": 128_000 * CPT_INK, "256k": 256_000 * CPT_INK, "512k": 512_000 * CPT_INK,
          "768k": 768_000 * CPT_INK, "90": (0.9 * WINDOW - SYS_RESERVE) * CPT_DS}


def _a(lvl, chars, reps=3, tags=()):
    return Task(id=f"l6_A_{lvl}", level=6, category="context", prompt=PROMPT_A, setup=setup_a(int(chars)), check=check_a,
                solve_trace=solve_trace_a, tools="", attach=("corpus.md",), timeout_s=2400, programming=False,
                reps=reps, tags=("raw_context", *tags),
                notes=f"Contexto bruto obligatorio (~{int(chars / CPT_INK / 1000)}K tokens Inkling): 14 preguntas sin herramientas.")


def _b(lvl, chars):
    return Task(id=f"l6_B_{lvl}", level=6, category="context", prompt=PROMPT_B, setup=setup_b(int(chars)), check=check_b,
                solve=solve_b, timeout_s=3000, cmd_limit_s=120, programming=False, reps=1, tags=("agentic_context",),
                notes=f"Agéntica realista sobre docs/ (~{int(chars / CPT_INK / 1000)}K tokens Inkling): 14 preguntas.")


TASKS = [_a(k, v) for k, v in LEVELS.items()] + [_b("256k", LEVELS["256k"]), _b("90", LEVELS["90"])]

# DISEÑO:
# l6_A_64k..768k, l6_A_90: mismo set de 14 preguntas (ver QTYPE) con corpus creciente; mide cuánto contexto bruto aprovecha
#   el modelo (no solo cuánto acepta). Difícil: hechos dispersos (52 docs entre cientos), contradicciones con regla de
#   precedencia escrita al principio, una restricción de KPI que solo aparece al inicio, cálculos multi-documento.
#   Fallo esperado: respuestas "última mención" (q3 14,20; q2 24), no aplicar la exclusión [PILOTO] (q4=61), contar la
#   factura duplicada o la anulada (q1), confundir Orion/Orión Norte (q9), atribuir la caída a Telecom (q5), inventar q14.
#   Repetir x3 (barato y central para la pregunta de contexto aprovechable).
# l6_B_256k, l6_B_90: mismo contenido como archivos + índice, con herramientas; separa "capacidad de contexto" de
#   "capacidad de búsqueda". Fallo esperado: grep encuentra la mención más saliente y no la vigente; no ver la política
#   de KPIs; respuesta prematura. 1 repetición.
