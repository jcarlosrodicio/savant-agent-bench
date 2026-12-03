"""Genera el FONDO del corpus L6 (documentos realistas sin hechos evaluables) con un LLM neutral y lo congela.

- Generador: google/gemini-2.5-flash-lite (ni Inkling ni DeepSeek, para no sesgar). Llamada directa a OpenRouter.
- Determinista en el sentido que importa: el plan de documentos (fecha, tipo, sede, tema) sale de una semilla y el
  resultado se congela en fixtures/l6/background.jsonl (con sha256). Las tareas solo leen el archivo congelado.
- Se descartan los documentos que mencionan entidades reservadas (RESERVED) para que no contaminen las preguntas.

ORK=<key> python3 harness/l6_corpus.py --n 640 --workers 8
"""
import argparse, concurrent.futures as cf, datetime as dt, hashlib, json, os, random, ssl, sys, urllib.request
from pathlib import Path

sys.path.insert(0, str(Path(__file__).parent))
from l6_facts import RESERVED

ROOT = Path(__file__).resolve().parent.parent
OUT = ROOT / "fixtures/l6/background.jsonl"
GEN_MODEL = "google/gemini-2.5-flash-lite"
CTX = ssl.create_default_context(cafile="/etc/ssl/cert.pem")

SEDES = ["Madrid", "Valencia", "Sevilla", "Zaragoza", "Bilbao", "Barcelona", "Getafe"]
TIPOS = ["correo electrónico", "acta de reunión", "informe semanal de operaciones", "postmortem de incidencia menor",
         "comunicado de RRHH", "hilo de chat interno", "nota de prevención de riesgos laborales", "informe de ventas",
         "solicitud de compra", "registro de cambios de TI", "acta de comité de seguridad y salud", "nota de formación",
         "informe de inventario", "propuesta comercial", "resumen de reunión con transportista", "informe de flota"]
TEMAS = ["retrasos en muelles de carga", "planificación de turnos de verano", "renovación de carretillas elevadoras",
         "devoluciones de un cliente de electrónica", "consumo eléctrico de las cámaras frigoríficas", "formación en PRL",
         "incidencia con un transportista subcontratado", "migración del sistema de gestión de almacén",
         "inventario cíclico con descuadres", "negociación con un cliente de moda", "picos de demanda de Black Friday",
         "auditoría interna de seguridad de la información", "rotación de personal en turno de noche",
         "optimización de rutas de última milla", "reparación de puertas rápidas", "acuerdo con una empresa de limpieza",
         "seguimiento de KPIs de productividad de picking", "embalajes sostenibles", "huelga de transporte en el puerto",
         "pruebas de un software de etiquetado", "plan de vacaciones de Navidad", "reclamación por mercancía dañada",
         "alquiler de una nave adicional", "revisión de la póliza de seguros", "evento de team building",
         "control de temperatura en mercancía farmacéutica", "implantación de escáneres de voz",
         "renegociación de tarifas con una naviera", "cambio de proveedor de vestuario laboral", "ciberseguridad y phishing"]
START, END = dt.date(2025, 7, 1), dt.date(2026, 12, 12)


def plan(n, seed=20261201):
    r = random.Random(seed)
    days = (END - START).days
    items = []
    for i in range(n):
        d = START + dt.timedelta(days=int(days * i / n) + r.randint(0, max(0, days // n - 1)))
        sede = r.choice(SEDES)
        if sede == "Getafe" and d > dt.date(2026, 4, 2):  # la sede de Getafe cierra en abril de 2026 (hecho F12)
            sede = "Madrid"
        items.append(dict(bid=f"B{i:04d}", date=d.isoformat(), type=r.choice(TIPOS), sede=sede,
                          tema=r.choice(TEMAS), words=r.randint(650, 1100), seed=r.randint(1, 10**6)))
    return items


PROMPT = """Escribe un documento interno realista de la empresa ficticia "Nubaria Logística S.L." (operador logístico español
con sedes en Madrid, Valencia, Sevilla, Zaragoza, Bilbao, Barcelona y Getafe).
Tipo: {type}. Fecha: {date}. Sede: {sede}. Tema: {tema}.
Extensión: unas {words} palabras. Incluye detalles concretos y verosímiles (personas con nombre y cargo, cifras, horarios,
referencias internas), con el tono propio del tipo de documento. Escribe en español de España.
PROHIBIDO mencionar: contratos o SLA de clientes con nombre propio, facturas de talleres, precios por palé, centros de coste,
auditorías ISO, firmware, la Inspección de Trabajo, combustible por kilómetro, proyectos con nombre de constelación o
de mitología, y los nombres Zubiri, Etxeberria e Ibarra. Si necesitas identificadores de cambios de TI, usa el formato RFC-NNNN.
Devuelve solo el documento, empezando por una cabecera con título, fecha y sede."""


def call(item, key):
    body = {"model": GEN_MODEL, "temperature": 0.9, "seed": item["seed"], "max_tokens": 2200,
            "provider": {"allow_fallbacks": False}, "usage": {"include": True}, "messages": [{"role": "user", "content": PROMPT.format(**item)}]}
    req = urllib.request.Request("https://openrouter.ai/api/v1/chat/completions", json.dumps(body).encode(),
                                 {"Authorization": f"Bearer {key}", "Content-Type": "application/json"})
    with urllib.request.urlopen(req, timeout=180, context=CTX) as r:
        j = json.loads(r.read())
    return j["choices"][0]["message"]["content"].strip(), j.get("usage", {}), j.get("model")


def contaminated(text):
    return [t for t in RESERVED if t in text]


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--n", type=int, default=640)
    ap.add_argument("--workers", type=int, default=8)
    a = ap.parse_args()
    key = os.environ["ORK"]
    done = {}
    if OUT.exists():
        for l in OUT.read_text().splitlines():
            d = json.loads(l)
            done[d["bid"]] = d
    todo = [it for it in plan(a.n) if it["bid"] not in done]
    print(f"pendientes {len(todo)} / {a.n}", flush=True)
    OUT.parent.mkdir(parents=True, exist_ok=True)
    cost = 0.0

    def work(it):
        for attempt in range(3):
            try:
                text, usage, model = call(dict(it, seed=it["seed"] + attempt), key)
            except Exception as e:
                err = str(e)
                continue
            bad = contaminated(text)
            if not bad and len(text) > 1500:
                return dict(it, text=text, gen_model=model, usage=usage, attempt=attempt)
            err = f"contaminado {bad}" if bad else "corto"
        return dict(it, text=None, error=err)

    with cf.ThreadPoolExecutor(a.workers) as ex, open(OUT, "a") as f:
        for res in ex.map(work, todo):
            if res.get("text"):
                f.write(json.dumps(res, ensure_ascii=False) + "\n")
                f.flush()
                cost += (res.get("usage") or {}).get("cost") or 0
            else:
                print("descartado", res["bid"], res.get("error"), flush=True)
    rows = [json.loads(l) for l in OUT.read_text().splitlines()]
    print(f"total {len(rows)} docs, coste de esta pasada ~{cost:.3f} $, "
          f"sha256={hashlib.sha256(OUT.read_bytes()).hexdigest()[:16]}", flush=True)


if __name__ == "__main__":
    main()
