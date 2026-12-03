"""Proxy local OpenAI-compatible -> OpenRouter (u otro upstream) con registro por petición.

- Fija el proveedor por modelo (provider.order + allow_fallbacks:false) y quita fallbacks de modelo.
- Inyecta la API key (el agente sandboxeado nunca la ve).
- Registra por petición: run_id, modelo pedido/servido, proveedor servido, tokens (prompt, completion,
  reasoning, cached), coste, TTFT, duración, velocidad de generación, finish_reason, errores.
- Marca `mismatch` si el modelo o el proveedor servidos no son los fijados.

Rutas: POST /run/<run_id>/v1/chat/completions   (el run_id sale de la baseUrl del perfil de cada ejecución)
Uso:   ORK=<key> python3 proxy.py --port 8765 --log ../results/proxy.jsonl --pins pins.json
"""
import argparse, json, os, threading, time, http.client, ssl
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from urllib.parse import urlparse

LOCK = threading.Lock()
RETRY_STATUS = (429, 500, 502, 503, 504, 529)
BACKOFF = [2, 4, 8, 15, 30, 45, 60, 60]  # ~3,7 min máximo por petición


def load_pins(path):
    # {"thinkingmachines/inkling-2-mini": {"order": ["primeintellect/fp4"], "expect": "PrimeIntellect"}, ...}
    return json.load(open(path))


class H(BaseHTTPRequestHandler):
    protocol_version = "HTTP/1.1"

    def log_message(self, *a):
        pass

    def _send_json(self, code, obj):
        b = json.dumps(obj).encode()
        self.send_response(code)
        self.send_header("Content-Type", "application/json")
        self.send_header("Content-Length", str(len(b)))
        self.end_headers()
        self.wfile.write(b)

    def do_GET(self):
        self._send_json(200, {"object": "list", "data": []})

    def do_POST(self):
        parts = self.path.strip("/").split("/")
        run_id = parts[1] if len(parts) > 2 and parts[0] == "run" else "unknown"
        if not self.path.endswith("/chat/completions"):
            return self._send_json(404, {"error": "only chat/completions"})
        n = int(self.headers.get("Content-Length", 0))
        body = json.loads(self.rfile.read(n))
        model = body.get("model")
        pin = PINS.get(model)
        if pin is None:
            return self._send_json(400, {"error": {"message": f"modelo no fijado en pins: {model}"}})
        if UP.hostname == "openrouter.ai":  # campos propios de OpenRouter; otras APIs (SubQ) los rechazan
            body.pop("models", None)
            body["provider"] = {"order": pin["order"], "allow_fallbacks": False, "require_parameters": False}
            body["usage"] = {"include": True}
            body["transforms"] = []  # nunca "middle-out": un recorte silencioso invalidaría las pruebas de contexto
        if body.get("stream"):
            body.setdefault("stream_options", {})["include_usage"] = True
        n_msgs = len(body.get("messages", []))
        req_chars = sum(len(json.dumps(m.get("content", ""), ensure_ascii=False)) for m in body.get("messages", []))
        payload = json.dumps(body).encode()

        rec = dict(ts=time.time(), run_id=run_id, model_req=model, provider_pin=pin["order"], n_msgs=n_msgs,
                   req_chars=req_chars, stream=bool(body.get("stream")), reasoning=body.get("reasoning"),
                   reasoning_effort=body.get("reasoning_effort"), max_tokens=body.get("max_tokens") or body.get("max_completion_tokens"),
                   n_tools=len(body.get("tools") or []))
        t_start = time.time()
        # Reintentos transparentes ante fallos del PROVEEDOR antes de emitir nada (429 del pool compartido, 5xx):
        # se registran aparte (upstream_retries, retry_wait_s) para no confundirlos con fallos del modelo.
        retries, retry_errs = 0, []
        while True:
            t0 = time.time()
            if UP.scheme == "http":  # motores locales (llama-server, oMLX, Strata...) para futuras comparativas
                conn = http.client.HTTPConnection(UP.hostname, UP.port or 80, timeout=1800)
            else:
                conn = http.client.HTTPSConnection(UP.hostname, UP.port or 443, timeout=900, context=ssl.create_default_context(cafile="/etc/ssl/cert.pem"))
            try:
                conn.request("POST", UP.path.rstrip("/") + "/chat/completions", payload, {
                    "Authorization": f"Bearer {KEY}", "Content-Type": "application/json",
                    "HTTP-Referer": "https://localhost/agent-bench", "X-Title": "agent-bench"})
                r = conn.getresponse()
            except Exception as e:
                r, exc = None, e
            if r is not None and r.status not in RETRY_STATUS:
                break
            if retries >= len(BACKOFF):
                if r is None:
                    rec.update(status=599, error=f"upstream: {exc}", dur=time.time() - t_start, upstream_retries=retries,
                               retry_errors=retry_errs)
                    self._log(rec)
                    return self._send_json(502, {"error": {"message": f"upstream error: {exc}"}})
                break
            retry_errs.append(r.status if r is not None else f"exc:{str(exc)[:80]}")
            if r is not None:
                r.read()
            time.sleep(BACKOFF[retries])
            retries += 1
        rec.update(upstream_retries=retries, retry_errors=retry_errs, retry_wait_s=round(t0 - t_start, 1))

        self.send_response(r.status)
        ctype = r.getheader("Content-Type", "application/json")
        self.send_header("Content-Type", ctype)
        self.send_header("Transfer-Encoding", "chunked")
        self.end_headers()
        first = None
        served_model = provider = finish = None
        usage, err = None, None
        buf = b""
        raw_tail = b""

        def wchunk(b):
            self.wfile.write(f"{len(b):X}\r\n".encode() + b + b"\r\n")
            self.wfile.flush()

        try:
            while True:
                chunk = r.read1(65536) if hasattr(r, "read1") else r.read(4096)
                if not chunk:
                    break
                wchunk(chunk)
                raw_tail = (raw_tail + chunk)[-4000:]
                buf += chunk
                while b"\n" in buf:
                    line, buf = buf.split(b"\n", 1)
                    line = line.strip()
                    if not line.startswith(b"data:"):
                        continue
                    data = line[5:].strip()
                    if data == b"[DONE]":
                        continue
                    try:
                        e = json.loads(data)
                    except Exception:
                        continue
                    served_model = e.get("model", served_model)
                    provider = e.get("provider", provider)
                    if e.get("error"):
                        err = e["error"]
                    for ch in e.get("choices") or []:
                        d = ch.get("delta") or {}
                        if first is None and (d.get("content") or d.get("reasoning") or d.get("reasoning_content") or d.get("tool_calls")):
                            first = time.time()
                        finish = ch.get("finish_reason") or finish
                    if e.get("usage"):
                        usage = e["usage"]
            wchunk(b"")
        except (BrokenPipeError, ConnectionResetError) as e:
            err = err or f"client disconnected: {e}"
        t1 = time.time()
        if not rec["stream"] and r.status == 200:
            try:
                e = json.loads(raw_tail if len(raw_tail) < 4000 else b"{}")
                usage, served_model, provider = e.get("usage"), e.get("model"), e.get("provider")
            except Exception:
                pass
        if r.status != 200 and err is None:
            err = raw_tail.decode(errors="replace")[-1500:]
        u = usage or {}
        ct = u.get("completion_tokens") or 0
        ptd = u.get("prompt_tokens_details") or {}
        ctd = u.get("completion_tokens_details") or {}
        cost = u.get("cost")
        if cost is None and u and model in PRICES:  # APIs que no devuelven coste (SubQ): se calcula con config/models.json
            p, cached = PRICES[model], ptd.get("cached_tokens") or 0
            cost = ((u.get("prompt_tokens") or 0) - cached) * p["input"] / 1e6 + cached * p["cacheRead"] / 1e6 + ct * p["output"] / 1e6
        rec.update(status=r.status, served_model=served_model, provider=provider, finish=finish,
                   prompt_tokens=u.get("prompt_tokens"), completion_tokens=ct,
                   reasoning_tokens=ctd.get("reasoning_tokens"), cached_tokens=ptd.get("cached_tokens"),
                   cost=cost, ttft=round(first - t0, 3) if first else None, dur=round(t1 - t0, 3),
                   gen_tps=round(ct / (t1 - first), 1) if first and t1 > first and ct else None, error=err)
        rec["mismatch"] = bool(served_model and not served_model.startswith(model.split(":")[0])) or \
            bool(provider and pin.get("expect") and provider != pin["expect"])
        self._log(rec)

    def _log(self, rec):
        with LOCK, open(LOG, "a") as f:
            f.write(json.dumps(rec, ensure_ascii=False) + "\n")


if __name__ == "__main__":
    ap = argparse.ArgumentParser()
    ap.add_argument("--port", type=int, default=8765)
    ap.add_argument("--log", required=True)
    ap.add_argument("--pins", required=True)
    ap.add_argument("--upstream", default="https://openrouter.ai/api/v1")
    a = ap.parse_args()
    KEY = os.environ["ORK"]
    LOG = a.log
    PINS = load_pins(a.pins)
    PRICES = {m["id"]: m["cost_per_m"] for m in
              json.load(open(os.path.join(os.path.dirname(__file__), "..", "config", "models.json")))["models"].values()}
    UP = urlparse(a.upstream)
    print(f"proxy en 127.0.0.1:{a.port} -> {a.upstream}", flush=True)
    ThreadingHTTPServer(("127.0.0.1", a.port), H).serve_forever()
