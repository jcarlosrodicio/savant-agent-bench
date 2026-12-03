import json, os, ssl, sys, time, http.client
key = os.environ["SUBQ_KEY"]; effort = sys.argv[1]
body = {"model": "subq-savant-1.4", "stream": True, "stream_options": {"include_usage": True}, "reasoning_effort": effort,
        "max_tokens": 20000, "messages": [{"role": "user", "content":
        "Un granjero tiene gallinas y conejos. Hay 35 cabezas y 94 patas. Además, el número de conejos es primo. "
        "Razona con cuidado y responde: ¿cuántos conejos hay y cuántas gallinas? Comprueba la respuesta."}]}
c = http.client.HTTPSConnection("api.subq.ai", timeout=900, context=ssl.create_default_context(cafile="/etc/ssl/cert.pem"))
t0 = time.time()
c.request("POST", "/v1/chat/completions", json.dumps(body), {"Authorization": f"Bearer {key}", "Content-Type": "application/json"})
r = c.getresponse(); print("status", r.status, "headers a %.2fs" % (time.time() - t0))
out = open(f"sse_{effort}.log", "w"); buf = b""; kinds = {}; firsts = {}
while True:
    ch = r.read1(65536)
    if not ch: break
    buf += ch
    while b"\n" in buf:
        line, buf = buf.split(b"\n", 1); t = time.time() - t0; s = line.decode(errors="replace")
        out.write("%.3f %s\n" % (t, s[:300]))
        if not s.strip(): continue
        k = "comment" if s.startswith(":") else "data"
        if s.startswith("data:") and s[5:].strip() != "[DONE]":
            e = json.loads(s[5:]); d = ((e.get("choices") or [{}])[0].get("delta") or {}) if e.get("choices") else {}
            k = "+".join(sorted(x for x in d if d[x] not in (None, "", []))) or ("usage" if e.get("usage") else "vacío")
            if e.get("usage"): print("usage", json.dumps(e["usage"]))
        kinds[k] = kinds.get(k, 0) + 1; firsts.setdefault(k, t)
print("total %.2fs" % (time.time() - t0)); print("tipos de evento (n, primer instante s):", {k: (kinds[k], round(firsts[k], 2)) for k in kinds})
