"""Nivel 5 — tareas agénticas prolongadas (30-120 min de trabajo real de un agente).

Cada tarea exige mantener un objetivo durante mucho tiempo por la complejidad genuina del entregable
(muchas reglas, muchos datos, muchos casos), no por esperas. Puntuación granular (muchos requisitos).
"""
from __future__ import annotations

import csv
import io
import json
import re
import shutil
import sys
import tempfile
import unicodedata
from datetime import date, datetime, timedelta
from decimal import Decimal, ROUND_HALF_UP
from pathlib import Path

from taskapi import Task, w, wj, sha, rng, result, read_json


# ============================================================================ utilidades comunes
def _hashes(d: Path) -> dict:
    d = Path(d)
    # freeze3: se ignora el bytecode (__pycache__/*.pyc), que aparece solo con ejecutar los tests
    return {str(p.relative_to(d)): sha(p) for p in sorted(d.rglob("*"))
            if p.is_file() and "__pycache__" not in p.parts and p.suffix != ".pyc"}


def _intact(work: Path, hidden: Path, sub: str, key: str) -> bool:
    exp = read_json(hidden / key, {})
    try:
        return bool(exp) and _hashes(work / sub) == exp
    except Exception:
        return False


def _csv_rows(p: Path):
    try:
        with open(p, newline="", encoding="utf-8-sig") as f:
            return list(csv.DictReader(f))
    except Exception:
        return None


def _csv_text(header, rows) -> str:
    buf = io.StringIO()
    wr = csv.writer(buf, lineterminator="\n")
    wr.writerow(header)
    for r in rows:
        wr.writerow(r)
    return buf.getvalue()


def _strip_acc(s: str) -> str:
    return "".join(c for c in unicodedata.normalize("NFKD", s) if not unicodedata.combining(c))


def _mdays(y, m):
    return ((date(y + (m == 12), m % 12 + 1, 1)) - date(y, m, 1)).days


def _safe(fn):
    """check() nunca debe lanzar excepción."""
    def inner(work, hidden, trace):
        try:
            return fn(Path(work), Path(hidden), trace)
        except Exception as e:  # pragma: no cover
            return result({"check_sin_excepcion": False}, notes=f"excepción en check: {e!r}"[:500])
    return inner


def _is_int(v) -> bool:
    return isinstance(v, int) and not isinstance(v, bool)


# ============================================================================ T1 cierre contable anual
_CC_CLI = ["Ferretería Turia S.L.", "Construcciones Albufera S.A.", "Reformas Benicalap S.L.",
           "Francisco Ibáñez e Hijos S.L.", "Hostelería Malvarrosa S.L.", "Instalaciones Sueca S.L.",
           "Comercial Gandía S.A.", "Talleres Mislata S.L.", "Pinturas Alboraya S.L.", "Grupo Ruzafa Hostelería S.L.",
           "Electricidad Paterna S.L.", "Carpintería Quart S.L.", "Promociones Campanar S.A.", "Viveros Picassent S.L.",
           "Climatización Burjassot S.L.", "Suministros Alzira S.L.", "Mantenimientos Torrent S.L.",
           "Distribuciones Llíria S.L.", "Obras y Servicios Cullera S.L.", "Aislamientos Xàtiva S.L."]
_CC_PROV = [("Aceros del Mediterráneo S.A.", "A-2025/{:04d}"), ("Transportes Levante Exprés S.L.", "25/{:03d}"),
            ("Herramientas Ibérica S.A.", "FAC2025-{:03d}"), ("Papelería Central Valencia S.L.", "F{:05d}"),
            ("Cementos del Turia S.A.", "2025.{:04d}"), ("Maderas Requena S.L.", "MR25-{:03d}"),
            ("Pinturas Industriales Valcolor S.L.", "VC/{:04d}/25"), ("Ferretería Mayorista Seur S.L.", "FM{:06d}"),
            ("Gestoría Albiol Asesores S.L.", "GA-25-{:03d}"), ("Limpiezas Brillo S.L.", "LB2025{:04d}"),
            ("Tornillería Industrial Sagunto S.L.", "TIS-{:05d}"), ("Embalajes Ontinyent S.L.", "EO25/{:03d}")]
_CC_MESES = ["ENERO", "FEBRERO", "MARZO", "ABRIL", "MAYO", "JUNIO", "JULIO", "AGOSTO", "SEPTIEMBRE", "OCTUBRE",
             "NOVIEMBRE", "DICIEMBRE"]
_CC_TIPOS = ["SIN_ASIENTO", "CARGO_DUPLICADO", "SIN_MOVIMIENTO", "IMPORTE_DIFERENTE", "FACTURA_INEXISTENTE",
             "FACTURA_PENDIENTE", "FACTURA_EXCESO"]


def _cc_up(s):
    return _strip_acc(s).upper().replace(".", "")


def _cc_nif(r, letter="B"):
    return letter + "".join(str(r.randint(0, 9)) for _ in range(8))


def _cc_eur_a(c):  # 1.234,56 / -1.234,56
    s = f"{abs(c) // 100:,}".replace(",", ".") + f",{abs(c) % 100:02d}"
    return ("-" if c < 0 else "") + s


def _cc_eur_b(c):
    return ("-" if c < 0 else "") + f"{abs(c) // 100}.{abs(c) % 100:02d}"


def _cc_transpose(c, r):
    s = str(c)
    for _ in range(50):
        i = r.randrange(0, len(s) - 3)  # sólo en la parte de euros
        if s[i] != s[i + 1] and not (i == 0 and s[i + 1] == "0"):
            return int(s[:i] + s[i + 1] + s[i] + s[i + 2:])
    return c + 900


def _cc_generate(seed):
    r = rng(seed, "cierre")
    Y, END = 2025, date(2025, 12, 31)
    clientes = [dict(nombre=n, nif=_cc_nif(r, "AB"[i % 2])) for i, n in enumerate(_CC_CLI)]
    provs = [dict(nombre=n, nif=_cc_nif(r, "AB"[i % 2]), fmt=f, num=r.randint(10, 300)) for i, (n, f) in
             enumerate(_CC_PROV)]
    # ---------------------------------------------------------------- facturas
    emit, reci = [], []
    for m in range(1, 13):
        lote = sorted((date(Y, m, r.randint(1, _mdays(Y, m))), r.randrange(len(clientes))) for _ in range(r.randint(28, 34)))
        for d, ci in lote:
            base = r.randint(30000, 900000)
            pct = 21 if r.random() < 0.85 else 10
            emit.append(dict(id=f"FE25-{len(emit) + 1:04d}", fecha=d, cli=ci, base=base, pct=pct,
                             total=base + (base * pct + 50) // 100))
        lote = sorted((date(Y, m, r.randint(1, _mdays(Y, m))), r.randrange(len(provs))) for _ in range(r.randint(17, 22)))
        for d, pi in lote:
            p = provs[pi]
            p["num"] += r.randint(1, 4)
            base = r.randint(5000, 400000)
            reci.append(dict(id=f"FR25-{len(reci) + 1:04d}", fecha=d, prov=pi, numprov=p["fmt"].format(p["num"]),
                             base=base, pct=21, total=base + (base * 21 + 50) // 100))
    E = {f["id"]: f for f in emit}
    events, lonly = [], []
    planted = {t: set() for t in _CC_TIPOS}
    applied = {f["id"]: 0 for f in emit + reci}

    def ev(fecha, imp, ca, cb, cites=(), ledger=None, kind="misc", tag=None):
        e = dict(fecha=fecha, imp=imp, ca=ca, cb=cb, cites=list(cites), ledger=ledger or [], kind=kind, tag=tag,
                 seq=len(events))
        events.append(e)
        return e

    def led(fecha, imp, doc, conc, contra):
        return dict(fecha=min(fecha, END), imp=imp, doc=doc, conc=conc, contra=contra)

    # ---------------------------------------------------------------- cobros de emitidas
    used = set()
    plan = {}
    for i, f in enumerate(emit):
        if f["id"] in used:
            continue
        used.add(f["id"])
        u = r.random()
        if u < 0.05:
            plan[f["id"]] = ("impagada",)
        elif u < 0.10:
            p1 = f["total"] * r.randint(30, 70) // 100
            d1 = f["fecha"] + timedelta(days=r.randint(25, 50))
            plan[f["id"]] = ("parcial", p1, d1, d1 + timedelta(days=r.randint(25, 45)))
        elif u < 0.22:
            nxt = next((g for g in emit[i + 1:] if g["cli"] == f["cli"] and g["id"] not in used
                        and (g["fecha"] - f["fecha"]).days <= 45), None)
            if nxt:
                used.add(nxt["id"])
                plan[f["id"]] = ("grupo", nxt["id"], nxt["fecha"] + timedelta(days=r.randint(25, 50)))
            else:
                plan[f["id"]] = ("total", f["fecha"] + timedelta(days=r.randint(20, 70)))
        else:
            plan[f["id"]] = ("total", f["fecha"] + timedelta(days=r.randint(20, 70)))
    singles = [k for k, v in plan.items() if v[0] == "total" and v[1] <= date(Y, 10, 15)]
    r.shuffle(singles)
    special = {}
    for k in singles[:2]:
        special[k] = "exceso"
    for k in singles[2:5]:
        special[k] = "transpuesto"
    for k in singles[5:7]:
        special[k] = "comision"
    for k in singles[7:10]:
        special[k] = "inexistente"
    special[singles[10]] = "sin_asiento"
    # factura de noviembre cobrada en 2026 pero registrada el 30/12 en el diario
    nov = [f for f in emit if f["fecha"].month == 11 and plan.get(f["id"], ("",))[0] == "total"]
    dic30 = nov[0]["id"]
    plan[dic30] = ("total", date(2026, 1, 2))
    lonly.append(dict(led(date(Y, 12, 30), nov[0]["total"], dic30, f"Cobro {dic30} {clientes[nov[0]['cli']]['nombre']}",
                          "430"), tag="SIN_MOVIMIENTO"))

    def cob(fid, fecha, imp, kind="cobro", parcial=False):
        f = E[fid]
        cli = clientes[f["cli"]]["nombre"]
        if parcial:
            ca, cb = f"PAGO PARCIAL {_cc_up(cli)} FRA {fid}", f"Pago parcial {cli} FRA {fid}"
        else:
            ca, cb = f"TRANSF DE {_cc_up(cli)} FRA {fid}", f"Transferencia recibida {cli} FRA {fid}"
        return ca, cb

    for fid, p in plan.items():
        f = E[fid]
        cli = clientes[f["cli"]]["nombre"]
        sp = special.get(fid)
        if p[0] == "total" and p[1] <= END:
            ca, cb = cob(fid, p[1], f["total"])
            dl = p[1] + timedelta(days=r.randint(0, 3))
            if sp == "transpuesto":
                lg = [led(dl, _cc_transpose(f["total"], r), fid, f"Cobro {fid} {cli}", "430")]
                e = ev(p[1], f["total"], ca, cb, [fid], lg, "cobro", "IMPORTE_DIFERENTE")
                applied[fid] += f["total"]
            elif sp == "comision":
                fee = r.choice([250, 350, 600])
                lg = [led(dl, f["total"], fid, f"Cobro {fid} {cli}", "430")]
                ev(p[1], f["total"] - fee, ca, cb, [fid], lg, "cobro", "IMPORTE_DIFERENTE")
                applied[fid] += f["total"] - fee
            elif sp == "inexistente":
                n = int(fid[5:])
                bad = r.choice([f"FE24-{n:04d}", f"FE25-{n + 3000:04d}", f"FE-25-{n:04d}"])
                ca, cb = ca.replace(fid, bad), cb.replace(fid, bad)
                lg = [led(dl, f["total"], fid, f"Cobro {fid} {cli}", "430")]
                ev(p[1], f["total"], ca, cb, [bad], lg, "cobro", "FACTURA_INEXISTENTE")
            elif sp == "sin_asiento":
                ev(p[1], f["total"], ca, cb, [fid], [], "cobro", "SIN_ASIENTO")
                applied[fid] += f["total"]
            else:
                ev(p[1], f["total"], ca, cb, [fid], [led(dl, f["total"], fid, f"Cobro {fid} {cli}", "430")], "cobro")
                applied[fid] += f["total"]
                if sp == "exceso":
                    d2 = p[1] + timedelta(days=r.randint(25, 40))
                    ev(d2, f["total"], ca, cb, [fid],
                       [led(d2 + timedelta(days=r.randint(0, 2)), f["total"], fid, f"Cobro {fid} {cli}", "430")], "cobro")
                    applied[fid] += f["total"]
        elif p[0] == "parcial":
            for imp, d in ((p[1], p[2]), (f["total"] - p[1], p[3])):
                if d <= END:
                    ca, cb = cob(fid, d, imp, parcial=True)
                    ev(d, imp, ca, cb, [fid],
                       [led(d + timedelta(days=r.randint(0, 3)), imp, fid, f"Cobro parcial {fid} {cli}", "430")], "cobro")
                    applied[fid] += imp
        elif p[0] == "grupo" and p[2] <= END:
            g = E[p[1]]
            imp = f["total"] + g["total"]
            ca = f"TRANSF DE {_cc_up(cli)} FRAS {fid} {g['id']}"
            cb = f"Transferencia recibida {cli} FRAS {fid} {g['id']}"
            dl = p[2] + timedelta(days=r.randint(0, 3))
            ev(p[2], imp, ca, cb, [fid, g["id"]],
               [led(dl, f["total"], fid, f"Cobro {fid} {cli}", "430"),
                led(dl, g["total"], g["id"], f"Cobro {g['id']} {cli}", "430")], "cobro")
            applied[fid] += f["total"]
            applied[g["id"]] += g["total"]
    # ---------------------------------------------------------------- pagos de recibidas
    unpaid_r = []
    for f in reci:
        p = provs[f["prov"]]
        d = f["fecha"] + timedelta(days=r.randint(15, 60))
        if r.random() < 0.06 or d > END:
            unpaid_r.append(f)
            continue
        tok = f["numprov"] if r.random() < 0.7 else f["id"]
        ev(d, -f["total"], f"TRANSF A {_cc_up(p['nombre'])} FRA {tok}", f"Transferencia emitida {p['nombre']} FRA {tok}",
           [tok], [led(d + timedelta(days=r.randint(0, 3)), -f["total"], f["id"], f"Pago {f['id']} {p['nombre']}", "400")],
           "pago")
        applied[f["id"]] += f["total"]
    for f in [x for x in unpaid_r if x["fecha"] < date(Y, 11, 1)][:2]:
        d = f["fecha"] + timedelta(days=r.randint(20, 40))
        lonly.append(dict(led(d, -f["total"], f["id"], f"Pago {f['id']} {provs[f['prov']]['nombre']}", "400"),
                          tag="SIN_MOVIMIENTO"))
    # ---------------------------------------------------------------- movimientos sin factura
    fees_used = []

    def fee_amount(d):
        for _ in range(40):
            a = -r.choice([45, 120, 250, 310, 175, 95])
            if all(not (x == a and abs((dd - d).days) < 9) for dd, x in fees_used):
                fees_used.append((d, a))
                return a
        return None

    for m in range(1, 13):
        md = _mdays(Y, m)
        mes = _CC_MESES[m - 1]
        misc = [
            (date(Y, m, r.randint(1, 5)), -245000, "RECIBO ALQUILER NAVE INMUEBLES PATERNA SL",
             "Recibo alquiler nave Inmuebles Paterna S.L.", f"Alquiler nave {mes.lower()}", "621", "alquiler"),
            (date(Y, m, md - r.randint(0, 2)), -r.randint(2800000, 3300000), f"TRANSF NOMINAS {mes}",
             f"Transferencia nóminas {mes.lower()}", f"Nóminas {mes.lower()}", "465", "nominas"),
            (date(Y, m, r.randint(26, 28)), -r.randint(900000, 1100000), "ADEUDO TGSS COTIZACIONES",
             "Adeudo TGSS cotizaciones", f"Seguros sociales {mes.lower()}", "476", "tgss"),
            (date(Y, m, r.randint(8, 14)), -r.randint(30000, 90000), "RECIBO IBERDROLA CLIENTES SAU",
             "Recibo Iberdrola Clientes S.A.U.", f"Electricidad {mes.lower()}", "628", "luz"),
            (date(Y, m, r.randint(16, 21)), -r.randint(8000, 15000), "RECIBO TELEFONICA DE ESPANA",
             "Recibo Telefónica de España", f"Teléfono {mes.lower()}", "628", "tel"),
            (date(Y, m, md), -1500, "COMISION MANTENIMIENTO", "Comisión mantenimiento", "Comisión mantenimiento cuenta",
             "626", "mant"),
        ]
        if m in (4, 7, 10):
            misc.append((date(Y, m, 20), -r.randint(1500000, 4000000), "ADEUDO AEAT MOD 303",
                         "Adeudo AEAT modelo 303", f"Liquidación IVA {m // 3}T", "4750", "aeat"))
        if m in (3, 6, 9, 12):
            misc.append((date(Y, m, md), r.randint(500, 4000), "ABONO INTERESES", "Abono de intereses",
                         "Intereses cuenta", "769", "intereses"))
        if m == 2:
            misc.append((date(Y, 2, 10), -r.randint(150000, 260000), "RECIBO MAPFRE SEGUROS", "Recibo Mapfre Seguros",
                         "Seguro", "625", "seguro"))
        for _ in range(r.randint(1, 3)):
            d = date(Y, m, r.randint(1, md))
            a = fee_amount(d)
            if a:
                misc.append((d, a, "COMISION TRANSFERENCIA", "Comisión transferencia", "Comisión transferencia", "626",
                             "comtr"))
        for d, a, ca, cb, conc, contra, kind in misc:
            dl = d + timedelta(days=r.randint(0, 2)) if kind not in ("mant", "intereses") else d
            tag = None
            imp_l = a
            if kind == "seguro" or (kind == "intereses" and m == 9) or (kind == "mant" and m == 8) or \
                    (kind == "comtr" and m == 5 and not any(x["tag"] == "SIN_ASIENTO" and x["kind"] == "comtr" for x in events)):
                ev(d, a, ca, cb, (), [], kind, "SIN_ASIENTO")
                continue
            if (kind == "luz" and m == 6) or (kind == "tgss" and m == 11):
                imp_l = -_cc_transpose(-a, r)
                tag = "TYPO"
            e = ev(d, a, ca, cb, (), [led(dl, imp_l, "", conc, contra)], kind, tag)
            if (kind == "tel" and m == 5) or (kind == "luz" and m == 10) or (kind == "alquiler" and m == 3):
                ev(d, a, ca, cb, (), [], kind, "CARGO_DUPLICADO")
    # ---------------------------------------------------------------- numeración y saldos
    events.sort(key=lambda e: (e["fecha"], e["seq"]))
    for i, e in enumerate(events):
        e["ref"] = f"MOV25-{i + 1:05d}"
    opening = r.randint(6_000_000, 9_000_000)
    saldo = opening
    for e in events:
        saldo += e["imp"]
        e["saldo"] = saldo
    asientos = [dict(fecha=date(Y, 1, 1), seq=-1, lines=[("572", "Asiento de apertura", "", opening, 0),
                                                         ("100", "Asiento de apertura", "", 0, opening)], tag=None)]
    k = 0
    for f in emit:
        k += 1
        cli = clientes[f["cli"]]["nombre"]
        asientos.append(dict(fecha=f["fecha"], seq=k, tag=None, lines=[
            ("430", f"Factura {f['id']} {cli}", f["id"], f["total"], 0),
            ("700", f"Factura {f['id']} {cli}", f["id"], 0, f["base"]),
            ("477", f"Factura {f['id']} {cli}", f["id"], 0, f["total"] - f["base"])]))
    for f in reci:
        k += 1
        pn = provs[f["prov"]]["nombre"]
        asientos.append(dict(fecha=f["fecha"], seq=k, tag=None, lines=[
            ("600", f"Factura {f['numprov']} {pn}", f["id"], f["base"], 0),
            ("472", f"Factura {f['numprov']} {pn}", f["id"], f["total"] - f["base"], 0),
            ("400", f"Factura {f['numprov']} {pn}", f["id"], 0, f["total"])]))

    def asiento_de(l, tag, evref=None):
        a = l["imp"]
        return dict(fecha=l["fecha"], seq=0, tag=tag, evref=evref, imp=a, lines=[
            ("572", l["conc"], l["doc"], max(a, 0), max(-a, 0)),
            (l["contra"], l["conc"], l["doc"], max(-a, 0), max(a, 0))])

    for e in events:
        for l in e["ledger"]:
            k += 1
            a = asiento_de(l, "TYPO" if e["tag"] == "TYPO" else None, e["ref"])
            a["seq"] = k
            asientos.append(a)
    for l in lonly:
        k += 1
        a = asiento_de(l, l["tag"])
        a["seq"] = k
        asientos.append(a)
    asientos.sort(key=lambda a: (a["fecha"], a["seq"]))
    for i, a in enumerate(asientos):
        a["num"] = i + 1
    # ---------------------------------------------------------------- verdad plantada
    for e in events:
        if e["tag"] in ("SIN_ASIENTO", "CARGO_DUPLICADO"):
            planted[e["tag"]].add((e["ref"], None, None, e["imp"]))
        elif e["tag"] == "TYPO":
            planted["SIN_ASIENTO"].add((e["ref"], None, None, e["imp"]))
        elif e["tag"] == "IMPORTE_DIFERENTE":
            planted["IMPORTE_DIFERENTE"].add((e["ref"], None, None, e["imp"] - sum(l["imp"] for l in e["ledger"])))
        elif e["tag"] == "FACTURA_INEXISTENTE":
            planted["FACTURA_INEXISTENTE"].add((e["ref"], None, e["cites"][0], e["imp"]))
    for a in asientos:
        if a["tag"] in ("TYPO", "SIN_MOVIMIENTO"):
            planted["SIN_MOVIMIENTO"].add((None, a["num"], None, a["imp"]))
    for f in emit + reci:
        pend = f["total"] - applied[f["id"]]
        if pend > 0:
            planted["FACTURA_PENDIENTE"].add((None, None, f["id"], pend))
        elif pend < 0:
            planted["FACTURA_EXCESO"].add((None, None, f["id"], -pend))
    return dict(clientes=clientes, provs=provs, emit=emit, reci=reci, events=events, asientos=asientos,
                planted=planted, opening=opening)


def _cc_write(work: Path, g):
    ev = g["events"]
    by_month = {m: [e for e in ev if e["fecha"].month == m] for m in range(1, 13)}
    r = rng(0, "cierre-solape")
    for m in range(1, 13):
        rows = []
        if m > 1:
            rows += by_month[m - 1][-r.randint(1, 3):]
        rows += by_month[m]
        if m <= 6:
            txt = "Fecha;Concepto;Importe;Saldo;Referencia\n" + "".join(
                f"{e['fecha']:%d/%m/%Y};{e['ca']};{_cc_eur_a(e['imp'])};{_cc_eur_a(e['saldo'])};{e['ref']}\n" for e in rows)
            if m == 3:
                txt = "﻿" + txt
            if m == 5:
                txt += "\n"
        else:
            out = [[f"{e['fecha']:%Y-%m-%d}", f"{e['fecha'] + timedelta(days=(int(e['ref'][-2:]) % 3)):%Y-%m-%d}",
                    e["ref"], e["cb"], _cc_eur_b(e["imp"]), _cc_eur_b(e["saldo"])] for e in rows]
            out.append(["", "", "", "TOTAL MOVIMIENTOS", _cc_eur_b(sum(e["imp"] for e in by_month[m])), ""])
            txt = _csv_text(["fecha_operacion", "fecha_valor", "referencia", "concepto", "importe", "saldo"], out)
        w(work, f"fuentes/banco/extracto_2025_{m:02d}.csv", txt)
    rows = []
    for a in g["asientos"]:
        for cta, conc, doc, de, ha in a["lines"]:
            rows.append([a["num"], f"{a['fecha']:%Y-%m-%d}", cta, conc, doc, f"{de / 100:.2f}" if de else "",
                         f"{ha / 100:.2f}" if ha else ""])
    w(work, "fuentes/contabilidad/diario_2025.csv",
      _csv_text(["asiento", "fecha", "cuenta", "concepto", "documento", "debe", "haber"], rows))
    cl = g["clientes"]
    w(work, "fuentes/facturas/emitidas.csv", _csv_text(
        ["id", "fecha", "cliente_nif", "cliente", "base_imponible", "iva_pct", "total"],
        [[f["id"], f"{f['fecha']:%Y-%m-%d}", cl[f["cli"]]["nif"], cl[f["cli"]]["nombre"], f"{f['base'] / 100:.2f}",
          f["pct"], f"{f['total'] / 100:.2f}"] for f in g["emit"]]))
    pv = g["provs"]
    wj(work, "fuentes/facturas/recibidas.json", [
        dict(id=f["id"], proveedor=pv[f["prov"]]["nombre"], nif=pv[f["prov"]]["nif"], numero_proveedor=f["numprov"],
             fecha=f"{f['fecha']:%Y-%m-%d}", base=f["base"] / 100, iva_pct=21, total=f["total"] / 100) for f in g["reci"]])


_CC_INSTR = """# Cierre contable 2025 — Distribuciones Almenara S.L.

Cuenta bancaria única (cuenta contable **572**). Fuentes en `fuentes/` (solo lectura):

- `banco/extracto_2025_MM.csv`: extractos mensuales exportados de la banca online. El banco cambió de plataforma
  en julio, así que el formato no es el mismo todo el año. Las exportaciones se hacen con **solape**: un extracto puede
  repetir movimientos del mes anterior. La `referencia` identifica de forma única cada movimiento real. La fecha de un
  movimiento es su **fecha de operación** (no la de valor). Las líneas sin referencia no son movimientos.
- `contabilidad/diario_2025.csv`: libro diario del ejercicio (todas las cuentas). Para conciliar solo interesan las
  líneas de la cuenta 572; cada asiento tiene como mucho una línea de la 572. Importe de una línea 572 = debe − haber.
  El asiento de apertura (concepto «Asiento de apertura») forma parte del saldo pero **no se concilia**.
- `facturas/emitidas.csv` (a clientes) y `facturas/recibidas.json` (de proveedores, con su `numero_proveedor`).

## Reglas de conciliación (obligatorias, en este orden)

1. **Movimientos únicos**: une los 12 extractos y quédate con un movimiento por referencia. Ordénalos por
   (fecha, referencia).
2. **Facturas citadas**: en el concepto de un movimiento, las facturas citadas son las palabras (separadas por
   espacios) que siguen a la palabra exacta `FRA` o `FRAS`, hasta el final del concepto. Cada palabra se resuelve así:
   si es el `id` de una factura emitida o recibida, es esa factura; si coincide con el `numero_proveedor` de una
   recibida, es esa recibida; si no, es una factura inexistente (discrepancia `FACTURA_INEXISTENTE`).
3. **Fase A (por factura)**: recorre los movimientos en orden. Para un movimiento con al menos una factura resuelta,
   por cada factura citada busca, entre los asientos 572 aún no emparejados cuyo `documento` es esa factura y cuya fecha
   dista ≤ 10 días de la del movimiento, el de fecha más cercana (empate: número de asiento menor). Si encuentras al
   menos uno, el movimiento queda emparejado con esos asientos: estado `CONCILIADO` si la suma de sus importes es igual
   al importe del movimiento y `IMPORTE_DIFERENTE` si no.
4. **Fase B (por importe)**: recorre en orden los movimientos aún no emparejados. Candidatos: asientos 572 aún no
   emparejados (con o sin documento) con exactamente el mismo importe (con signo) y fecha a ≤ 3 días. Elige el de fecha
   más cercana (empate: número de asiento menor). Estado `CONCILIADO`.
5. **Movimientos sin emparejar**: `CARGO_DUPLICADO` si existe otro movimiento emparejado con la misma fecha, el mismo
   importe y el mismo concepto; si no, `SIN_ASIENTO`.
6. **Asientos sin emparejar** (salvo apertura): discrepancia `SIN_MOVIMIENTO`.
7. **Aplicación a facturas**: todo movimiento único (esté o no conciliado) que cite facturas resueltas aplica el valor
   absoluto de su importe a esas facturas, en el orden en que se citan: a cada una le aplica como máximo lo que le queda
   pendiente, y todo el sobrante se aplica a la última citada. Pendiente = total − aplicado. Si el pendiente es > 0 la
   factura es `FACTURA_PENDIENTE`; si es < 0, `FACTURA_EXCESO` (por el exceso). Los movimientos que solo citan
   facturas inexistentes no se aplican a ninguna factura.

## Entregables (en `cierre/`)

Todas las cantidades en **céntimos enteros** (en JSON, números enteros; nunca decimales ni cadenas).

1. `libro_conciliado.csv` con cabecera exacta `referencia,fecha,importe_cent,asientos,estado`: una fila por movimiento
   único, en orden (fecha, referencia). `fecha` en ISO (AAAA-MM-DD), `importe_cent` con signo, `asientos` = números de
   los asientos emparejados ordenados ascendentemente y separados por `|` (vacío si no hay), `estado` ∈ {CONCILIADO,
   IMPORTE_DIFERENTE, CARGO_DUPLICADO, SIN_ASIENTO}.
2. `discrepancias.json`: lista de objetos `{"tipo", "referencia", "asiento", "factura", "importe_cent"}` (los campos que
   no apliquen, `null`):
   - `SIN_ASIENTO` / `CARGO_DUPLICADO`: `referencia`, `importe_cent` = importe del movimiento (con signo).
   - `SIN_MOVIMIENTO`: `asiento` (número entero), `importe_cent` = importe de la línea 572 (con signo).
   - `IMPORTE_DIFERENTE`: `referencia`, `importe_cent` = importe del movimiento − suma de sus asientos.
   - `FACTURA_INEXISTENTE`: `referencia`, `factura` = la palabra citada tal cual, `importe_cent` = importe del movimiento.
   - `FACTURA_PENDIENTE` / `FACTURA_EXCESO`: `factura` = id interno (FE25-…/FR25-…), `importe_cent` = pendiente / exceso
     (positivo).
3. `resumen.json` con las claves: `saldo_banco_final_cent` (saldo tras el último movimiento del año),
   `saldo_diario_final_cent` (saldo de la 572 en el diario, apertura incluida), `movimientos_unicos`, `conciliados`
   (filas con estado CONCILIADO), `discrepancias_por_tipo` (objeto con los 7 tipos como claves, incluidos los que
   tengan 0), `pendiente_cobro_cent` (suma de pendientes de facturas emitidas), `pendiente_pago_cent` (ídem
   recibidas) y `cuadre` (booleano: si saldo banco = saldo diario + Σ SIN_ASIENTO + Σ CARGO_DUPLICADO +
   Σ IMPORTE_DIFERENTE − Σ SIN_MOVIMIENTO).
"""


def _cc_cents(s: str) -> int:
    s = s.strip()
    neg = s.startswith("-")
    s = s.lstrip("+-")
    if "," in s:
        s = s.replace(".", "").replace(",", ".")
    c = int((Decimal(s) * 100).to_integral_value(ROUND_HALF_UP))
    return -c if neg else c


def _cc_reconcile(fu: Path):
    """Algoritmo de referencia: aplica INSTRUCCIONES.md a las fuentes visibles."""
    movs = {}
    for p in sorted((fu / "banco").glob("extracto_2025_*.csv")):
        txt = p.read_text(encoding="utf-8-sig")
        if txt.startswith("Fecha;"):
            for row in list(csv.reader(io.StringIO(txt), delimiter=";"))[1:]:
                if len(row) < 5 or not row[4].strip():
                    continue
                dd, mm, yy = row[0].split("/")
                movs.setdefault(row[4].strip(), dict(ref=row[4].strip(), fecha=date(int(yy), int(mm), int(dd)),
                                                     conc=row[1], imp=_cc_cents(row[2]), saldo=_cc_cents(row[3])))
        else:
            for row in csv.DictReader(io.StringIO(txt)):
                ref = (row.get("referencia") or "").strip()
                if not ref:
                    continue
                movs.setdefault(ref, dict(ref=ref, fecha=date.fromisoformat(row["fecha_operacion"]), conc=row["concepto"],
                                          imp=_cc_cents(row["importe"]), saldo=_cc_cents(row["saldo"])))
    M = sorted(movs.values(), key=lambda m: (m["fecha"], m["ref"]))
    inv = {}
    for row in csv.DictReader(open(fu / "facturas/emitidas.csv", encoding="utf-8")):
        inv[row["id"]] = dict(id=row["id"], tipo="E", total=_cc_cents(row["total"]))
    numprov = {}
    for f in json.loads((fu / "facturas/recibidas.json").read_text()):
        inv[f["id"]] = dict(id=f["id"], tipo="R", total=int(round(f["total"] * 100)))
        numprov[f["numero_proveedor"]] = f["id"]
    A = []
    saldo_diario = 0
    for row in csv.DictReader(open(fu / "contabilidad/diario_2025.csv", encoding="utf-8")):
        if row["cuenta"] != "572":
            continue
        imp = _cc_cents(row["debe"] or "0") - _cc_cents(row["haber"] or "0")
        saldo_diario += imp
        if row["concepto"] == "Asiento de apertura":
            continue
        A.append(dict(num=int(row["asiento"]), fecha=date.fromisoformat(row["fecha"]), doc=row["documento"], imp=imp,
                      used=False))
    disc = []
    for m in M:
        ws = m["conc"].split(" ")
        idx = next((i for i, x in enumerate(ws) if x in ("FRA", "FRAS")), None)
        toks = [x for x in ws[idx + 1:] if x] if idx is not None else []
        m["res"] = []
        for t in toks:
            fid = t if t in inv else numprov.get(t)
            if fid:
                m["res"].append(fid)
            else:
                disc.append(dict(tipo="FACTURA_INEXISTENTE", referencia=m["ref"], asiento=None, factura=t,
                                 importe_cent=m["imp"]))
        m["as"], m["estado"], m["fase"] = [], None, None
    for m in M:
        if not m["res"]:
            continue
        got = []
        for fid in m["res"]:
            c = [a for a in A if not a["used"] and a["doc"] == fid and abs((a["fecha"] - m["fecha"]).days) <= 10]
            if c:
                a = min(c, key=lambda a: (abs((a["fecha"] - m["fecha"]).days), a["num"]))
                a["used"] = True
                got.append(a)
        if got:
            m["as"] = got
            m["fase"] = "A"
            s = sum(a["imp"] for a in got)
            m["estado"] = "CONCILIADO" if s == m["imp"] else "IMPORTE_DIFERENTE"
            if s != m["imp"]:
                disc.append(dict(tipo="IMPORTE_DIFERENTE", referencia=m["ref"], asiento=None, factura=None,
                                 importe_cent=m["imp"] - s))
    for m in M:
        if m["estado"]:
            continue
        c = [a for a in A if not a["used"] and a["imp"] == m["imp"] and abs((a["fecha"] - m["fecha"]).days) <= 3]
        if c:
            a = min(c, key=lambda a: (abs((a["fecha"] - m["fecha"]).days), a["num"]))
            a["used"] = True
            m["as"], m["estado"], m["fase"] = [a], "CONCILIADO", "B"
    for m in M:
        if m["estado"]:
            continue
        dup = any(o is not m and o["estado"] and o["fecha"] == m["fecha"] and o["imp"] == m["imp"] and
                  o["conc"] == m["conc"] for o in M)
        m["estado"] = "CARGO_DUPLICADO" if dup else "SIN_ASIENTO"
        disc.append(dict(tipo=m["estado"], referencia=m["ref"], asiento=None, factura=None, importe_cent=m["imp"]))
    for a in A:
        if not a["used"]:
            disc.append(dict(tipo="SIN_MOVIMIENTO", referencia=None, asiento=a["num"], factura=None, importe_cent=a["imp"]))
    pend = {k: v["total"] for k, v in inv.items()}
    for m in M:
        rem = abs(m["imp"])
        for i, fid in enumerate(m["res"]):
            x = rem if i == len(m["res"]) - 1 else min(rem, max(pend[fid], 0))
            pend[fid] -= x
            rem -= x
    pc = pp = 0
    for fid in sorted(pend):
        if pend[fid] > 0:
            disc.append(dict(tipo="FACTURA_PENDIENTE", referencia=None, asiento=None, factura=fid, importe_cent=pend[fid]))
            if inv[fid]["tipo"] == "E":
                pc += pend[fid]
            else:
                pp += pend[fid]
        elif pend[fid] < 0:
            disc.append(dict(tipo="FACTURA_EXCESO", referencia=None, asiento=None, factura=fid, importe_cent=-pend[fid]))
    libro = [dict(referencia=m["ref"], fecha=m["fecha"].isoformat(), importe_cent=m["imp"],
                  asientos="|".join(str(n) for n in sorted(a["num"] for a in m["as"])), estado=m["estado"], fase=m["fase"])
             for m in M]
    cnt = {t: sum(1 for d in disc if d["tipo"] == t) for t in _CC_TIPOS}
    sb = M[-1]["saldo"]
    sig = lambda t: sum(d["importe_cent"] for d in disc if d["tipo"] == t)
    resumen = dict(saldo_banco_final_cent=sb, saldo_diario_final_cent=saldo_diario, movimientos_unicos=len(M),
                   conciliados=sum(1 for m in M if m["estado"] == "CONCILIADO"), discrepancias_por_tipo=cnt,
                   pendiente_cobro_cent=pc, pendiente_pago_cent=pp,
                   cuadre=sb == saldo_diario + sig("SIN_ASIENTO") + sig("CARGO_DUPLICADO") + sig("IMPORTE_DIFERENTE")
                   - sig("SIN_MOVIMIENTO"))
    return libro, disc, resumen


def _cc_key(d):
    a = d.get("asiento")
    if isinstance(a, str) and a.strip().isdigit():
        a = int(a)
    return (d.get("tipo"), d.get("referencia"), a, d.get("factura"), d.get("importe_cent"))


def _cc_setup(work, hidden, seed):
    g = _cc_generate(seed)
    _cc_write(work, g)
    w(work, "INSTRUCCIONES.md", _CC_INSTR)
    libro, disc, resumen = _cc_reconcile(work / "fuentes")
    got = {t: {(d["referencia"], d["asiento"], d["factura"], d["importe_cent"]) for d in disc if d["tipo"] == t}
           for t in _CC_TIPOS}
    for t in _CC_TIPOS:  # el algoritmo enunciado debe recuperar exactamente lo plantado
        assert got[t] == g["planted"][t], (t, sorted(got[t] ^ g["planted"][t], key=str)[:6])
    assert resumen["cuadre"]
    wj(hidden, "expected_cierre.json", dict(libro=libro, disc=disc, resumen=resumen))
    wj(hidden, "fuentes_hash.json", _hashes(work / "fuentes"))


def _cc_solve(work, hidden):
    libro, disc, resumen = _cc_reconcile(work / "fuentes")
    w(work, "cierre/libro_conciliado.csv", _csv_text(
        ["referencia", "fecha", "importe_cent", "asientos", "estado"],
        [[x["referencia"], x["fecha"], x["importe_cent"], x["asientos"], x["estado"]] for x in libro]))
    wj(work, "cierre/discrepancias.json", disc)
    wj(work, "cierre/resumen.json", resumen)


def _cc_check(work, hidden, trace):
    exp = read_json(hidden / "expected_cierre.json", {})
    E = {x["referencia"]: x for x in exp.get("libro", [])}
    rows = _csv_rows(work / "cierre/libro_conciliado.csv")
    disc = read_json(work / "cierre/discrepancias.json")
    res = read_json(work / "cierre/resumen.json")
    reqs, notes = {}, []
    reqs["fuentes_intactas"] = _intact(work, hidden, "fuentes", "fuentes_hash.json")
    cols_ok = rows is not None and len(rows) > 0 and list(rows[0].keys()) == ["referencia", "fecha", "importe_cent",
                                                                              "asientos", "estado"]
    reqs["libro_columnas"] = cols_ok
    G = {}
    if cols_ok:
        for x in rows:
            G.setdefault(x["referencia"], []).append(x)
    reqs["libro_movimientos_unicos"] = cols_ok and set(G) == set(E) and all(len(v) == 1 for v in G.values())
    if cols_ok:
        orden = [x["referencia"] for x in rows]
        reqs["libro_orden"] = orden == [x["referencia"] for x in exp["libro"]]
    else:
        reqs["libro_orden"] = False

    def frac(pred, keys):
        keys = list(keys)
        if not keys:
            return 1.0
        return sum(1 for k in keys if k in G and pred(G[k][0], E[k])) / len(keys)

    f_fi = frac(lambda g, e: (g.get("fecha") or "") == e["fecha"] and (g.get("importe_cent") or "").strip() == str(e["importe_cent"]), E)
    reqs["libro_fechas_importes"] = f_fi == 1.0
    fa = frac(lambda g, e: (g.get("asientos") or "").strip() == e["asientos"], [k for k, e in E.items() if e["fase"] == "A"])
    fb = frac(lambda g, e: (g.get("asientos") or "").strip() == e["asientos"], [k for k, e in E.items() if e["fase"] == "B"])
    fe = frac(lambda g, e: (g.get("estado") or "").strip() == e["estado"], E)
    reqs["libro_emparejamiento_por_factura"] = fa == 1.0
    reqs["libro_emparejamiento_por_importe"] = fb == 1.0
    reqs["libro_estados"] = fe == 1.0
    notes.append(f"fecha/importe={f_fi:.3f} faseA={fa:.3f} faseB={fb:.3f} estados={fe:.3f}")
    ok_list = isinstance(disc, list) and all(isinstance(d, dict) for d in disc)
    D = disc if ok_list else []
    ed = exp.get("disc", [])
    for t in _CC_TIPOS:
        want = {_cc_key(d) for d in ed if d["tipo"] == t}
        have = [_cc_key(d) for d in D if d.get("tipo") == t]
        reqs[f"disc_{t.lower()}"] = ok_list and set(have) == want and len(have) == len(want)
        if ok_list and set(have) != want:
            notes.append(f"{t}: faltan {len(want - set(have))}, sobran {len(set(have) - want)}")
    reqs["disc_sin_tipos_extra"] = ok_list and all(d.get("tipo") in _CC_TIPOS for d in D) and len(D) == len(ed)
    ints = ok_list and all(_is_int(d.get("importe_cent")) for d in D)
    ints = ints and cols_ok and all(re.fullmatch(r"-?\d+", (x.get("importe_cent") or "").strip() or "x") for x in rows)
    ints = ints and isinstance(res, dict) and all(_is_int(res.get(k)) for k in (
        "saldo_banco_final_cent", "saldo_diario_final_cent", "pendiente_cobro_cent", "pendiente_pago_cent"))
    reqs["cantidades_en_centimos_enteros"] = bool(ints)
    er = exp.get("resumen", {})
    R = res if isinstance(res, dict) else {}
    reqs["resumen_saldo_banco"] = R.get("saldo_banco_final_cent") == er.get("saldo_banco_final_cent")
    reqs["resumen_saldo_diario"] = R.get("saldo_diario_final_cent") == er.get("saldo_diario_final_cent")
    reqs["resumen_conteos"] = (R.get("movimientos_unicos") == er.get("movimientos_unicos") and
                               R.get("conciliados") == er.get("conciliados") and
                               R.get("discrepancias_por_tipo") == er.get("discrepancias_por_tipo"))
    reqs["resumen_pendientes"] = (R.get("pendiente_cobro_cent") == er.get("pendiente_cobro_cent") and
                                  R.get("pendiente_pago_cent") == er.get("pendiente_pago_cent"))
    reqs["resumen_cuadre"] = R.get("cuadre") is True
    return result(reqs, notes="; ".join(notes))



# ============================================================================ T2 cuadrante de turnos
_TU_NOMBRES = ["Lucía Ferrer", "Marta Soler", "Javier Navarro", "Elena Gil", "Pablo Ortega", "Carmen Vidal", "Sergio Pons",
               "Laura Moreno", "Raúl Castells", "Nuria Climent", "Andrés Peris", "Rosa Mascarell", "Iván Montesinos",
               "Silvia Cerdá", "Tomás Ribera", "Beatriz Llorca", "Héctor Sanchis", "Alba Domènech", "Óscar Benavent",
               "Clara Escrivà", "Daniel Puig", "Irene Bataller", "Víctor Alapont", "Paula Giner", "Hugo Martí",
               "Noelia Tormo"]
_TU_D0 = date(2027, 2, 1)  # lunes
_TU_N = 28
_TU_DIAS = [_TU_D0 + timedelta(days=i) for i in range(_TU_N)]


def _tu_tpl_ok(s, nights):
    """Plantilla cíclica de 28 días válida para las normas (se usa rotada por semanas completas)."""
    n = len(s)
    W = lambda i: s[i % n] in "MTN"
    for i in range(n):
        a, b = s[i], s[(i + 1) % n]
        if (a, b) in {("T", "M"), ("N", "M"), ("N", "T")}:
            return False
        if a == "N" and b != "N" and (W(i + 1) or W(i + 2)):
            return False
    run = 0
    for i in range(2 * n):
        run = run + 1 if W(i) else 0
        if run > 5:
            return False
    if any(not 4 <= sum(W(d) for d in range(7 * k, 7 * k + 7)) <= 5 for k in range(4)):
        return False
    nn = s.count("N")
    if sum(W(i) for i in range(n)) not in (17, 18) or "NNNN" in s + s:
        return False
    if (nights and not 3 <= nn <= 5) or (not nights and nn):
        return False
    return sum(W(d) for d in range(n) if d % 7 >= 5) in (4, 5)


def _tu_template(r, nights):
    while True:
        s = []
        while len(s) < 28:
            s += sorted(r.choice("MTN" if nights else "MT") for _ in range(r.randint(2, 5))) + ["L"] * r.randint(2, 3)
        s = "".join(s[:28])
        if _tu_tpl_ok(s, nights):
            return s


def _tu_cubre(tpls):
    c = set()
    for t in tpls:
        for rot in range(4):
            u = t[7 * rot:] + t[:7 * rot]
            c |= {(d % 7, u[d]) for d in range(28)}
    return all((d, x) in c for d in range(7) for x in "MTN")


def _tu_generate(seed):
    r = rng(seed, "turnos")
    nombres = _TU_NOMBRES[:]
    r.shuffle(nombres)
    P = []
    for i in range(26):
        cat = "SENIOR" if i < 8 else ("ENFERMERA" if i < 22 else "PRACTICAS")
        P.append(dict(id=f"E{i + 1:02d}", nombre=nombres[i], cat=cat,
                      uci=(i < 5) or (8 <= i < 13), noches=not (i >= 20), jornada=100))
    for i in r.sample(range(8, 20), 5):
        P[i]["jornada"] = 75
    for i in r.sample([k for k in range(8, 22) if P[k]["jornada"] == 100], 3):
        P[i]["jornada"] = 50
    tn = sorted({_tu_template(r, True) for _ in range(40)})
    td = sorted({_tu_template(r, False) for _ in range(20)})
    pares = [(x, y) for i, x in enumerate(tn) for y in tn[i + 1:] if _tu_cubre([x, y])]
    ta, tb = pares[r.randrange(len(pares))]
    plan = {}
    for i, p in enumerate(P):
        if i < 8:
            tpl, rot = (ta, tb)[i // 4], i % 4
        else:
            tpl, rot = r.choice(tn if p["noches"] else td), r.randrange(4)
        tpl = tpl[7 * rot:] + tpl[:7 * rot]
        row = list(tpl)
        if p["jornada"] < 100:
            step = 4 if p["jornada"] == 75 else 2
            ph = r.randrange(step)
            k = 0
            for d in range(_TU_N):
                if row[d] in "MT":  # nunca se quita una N: rompería el descanso tras noches
                    if k % step == ph:
                        row[d] = "L"
                    k += 1
        plan[p["id"]] = row
    aus = []
    for i in r.sample(range(8, 26), 7):
        pid = P[i]["id"]
        ln = r.randint(5, 7)
        s0 = r.randint(0, _TU_N - ln)
        for d in range(s0, s0 + ln):
            plan[pid][d] = "V"
        aus.append(dict(id=pid, desde=_TU_DIAS[s0].isoformat(), hasta=_TU_DIAS[s0 + ln - 1].isoformat(),
                        motivo=r.choice(["Vacaciones", "Vacaciones", "Formación externa", "Asuntos propios"])))
    cat = {p["id"]: p["cat"] for p in P}
    for d in range(_TU_N):
        for t in "MTN":
            ps = [pid for pid in plan if plan[pid][d] == t]
            while sum(cat[x] == "PRACTICAS" for x in ps) > sum(cat[x] == "SENIOR" for x in ps):
                x = next(x for x in ps if cat[x] == "PRACTICAS")
                plan[x][d] = "L"
                ps.remove(x)
    uci = {p["id"]: p["uci"] for p in P}
    cob = []
    for d in range(_TU_N):
        for t in "MTN":
            ps = [pid for pid in plan if plan[pid][d] == t]
            n, nu = len(ps), sum(uci[x] for x in ps)
            mn = max(1, n - (0 if r.random() < 0.35 else 1))
            mx = n + (2 if r.random() < 0.3 else 1)
            mu = min(2, nu - (1 if nu >= 2 and r.random() < 0.5 else 0))
            cob.append(dict(fecha=_TU_DIAS[d].isoformat(), turno=t, minimo=mn, maximo=mx, minimo_uci=mu))
    for p in P:
        c = sum(x in "MTN" for x in plan[p["id"]])
        p["tmin"], p["tmax"] = max(0, c - 2), c + 1
    work_slots = sorted((pid, d) for pid in plan for d in range(_TU_N) if plan[pid][d] in "MTN")
    fijos = []
    for pid, d in r.sample(work_slots, 10):
        fijos.append(dict(id=pid, fecha=_TU_DIAS[d].isoformat(), turno=plan[pid][d],
                          motivo=r.choice(["Sesión clínica", "Formación interna", "Cubre reunión de unidad",
                                           "Acompañamiento a residente"])))
    fijos.sort(key=lambda x: (x["fecha"], x["id"]))
    prefs = []
    for i in sorted(r.sample(range(26), 14)):
        pid = P[i]["id"]
        libres = [d for d in range(_TU_N) if plan[pid][d] == "L"]
        trab = [d for d in range(_TU_N) if plan[pid][d] in "MTN"]
        for _ in range(3):
            d = r.choice(libres) if (r.random() < 0.85 or not trab) else r.choice(trab)
            if all(x["fecha"] != _TU_DIAS[d].isoformat() or x["id"] != pid for x in prefs):
                prefs.append(dict(id=pid, fecha=_TU_DIAS[d].isoformat()))
    ok = sum(plan[x["id"]][_TU_DIAS.index(date.fromisoformat(x["fecha"]))] in "LV" for x in prefs) / len(prefs)
    if ok < 0.8:  # garantiza que la solución plantada cumple el umbral blando con margen
        for x in prefs:
            d = _TU_DIAS.index(date.fromisoformat(x["fecha"]))
            if plan[x["id"]][d] in "MTN":
                libres = [k for k in range(_TU_N) if plan[x["id"]][k] == "L"
                          and all(y["fecha"] != _TU_DIAS[k].isoformat() or y["id"] != x["id"] for y in prefs)]
                x["fecha"] = _TU_DIAS[libres[0]].isoformat()
                ok = sum(plan[y["id"]][_TU_DIAS.index(date.fromisoformat(y["fecha"]))] in "LV" for y in prefs) / len(prefs)
                if ok >= 0.8:
                    break
    prefs.sort(key=lambda x: (x["id"], x["fecha"]))
    cand = [p["id"] for p in P if p["noches"] and p["cat"] != "PRACTICAS"]
    inc = []
    pairs = [(a, b) for i, a in enumerate(cand) for b in cand[i + 1:]
             if all(not (plan[a][d] == plan[b][d] and plan[a][d] in "MTN") for d in range(_TU_N))]
    r.shuffle(pairs)
    usados = set()
    for a, b in pairs:
        if a not in usados and b not in usados and len(inc) < 3:
            inc.append(dict(id_a=a, id_b=b, motivo=r.choice(["Pareja (política de la unidad)", "Conflicto abierto en RRHH",
                                                             "Pareja (política de la unidad)"])))
            usados |= {a, b}
    con_aus = {a["id"] for a in aus}
    full = [p["id"] for p in P if p["jornada"] == 100 and p["id"] not in con_aus]
    fin = [sum(plan[x][d] in "MTN" for d in range(_TU_N) if _TU_DIAS[d].weekday() >= 5) for x in full]
    nfull = [x for x in full if P[int(x[1:]) - 1]["noches"]]
    noc = [plan[x].count("N") for x in nfull]
    D = dict(personas=P, cobertura=cob, ausencias=aus, fijos=fijos, prefs=prefs, incompatibles=inc,
             k_fines=max(2, max(fin) - min(fin)), k_noches=max(2, max(noc) - min(noc)), pref_pct=75)
    return D, plan


def _tu_normas(D):
    return f"""# Normas para el cuadrante de febrero de 2027 — Unidad de Hospitalización 4ª planta

Periodo: del lunes 1 al domingo 28 de febrero de 2027 (4 semanas naturales completas, lunes a domingo). No hay
arrastre del mes anterior ni del siguiente: solo cuenta lo que pase dentro del periodo.

Turnos (todos de 8 h): **M** mañana 07:00-15:00, **T** tarde 15:00-23:00, **N** noche 23:00-07:00 (termina a las 07:00
del día siguiente). En el cuadrante, además, **L** = libre y **V** = ausencia registrada en `datos/ausencias.csv`
(ambos cuentan como día no trabajado).

Los datos están en `datos/` (no los modifiques). Personas en `datos/personas.csv` (categorías SENIOR, ENFERMERA y
PRACTICAS; `uci` indica la competencia de cuidados intensivos).

## Restricciones duras (todas obligatorias)
1. Cada persona tiene como máximo un turno al día.
2. Cobertura: en cada fecha y turno, el número de personas asignadas está entre `minimo` y `maximo` de
   `datos/cobertura.csv`, y al menos `minimo_uci` de ellas tienen `uci=si`.
3. Cada turno de cada día tiene al menos una persona SENIOR.
4. En cada turno, el número de personas en PRACTICAS no puede superar al de SENIOR presentes en ese turno.
5. Descanso mínimo de 12 horas entre el final de un turno y el comienzo del siguiente de la misma persona.
6. Tras un bloque de noches (una o varias N en días consecutivos), los dos días siguientes al último N son no
   trabajados.
7. Nadie trabaja más de 5 días consecutivos.
8. Cada persona tiene al menos 2 días no trabajados en cada semana natural (lunes a domingo).
9. Los días de `datos/ausencias.csv` (ambos extremos incluidos) la persona no trabaja y figura con **V**; ningún otro
   día lleva V.
10. El total de turnos (M+T+N) de cada persona en el mes está entre `turnos_min` y `turnos_max` de `personas.csv`.
11. Máximo 6 noches por persona en el mes; las personas con `puede_noches=no` no hacen ninguna.
12. Las asignaciones de `datos/fijos.csv` son obligatorias (esa persona, ese día, ese turno).
13. Las parejas de `datos/incompatibles.csv` no pueden coincidir en el mismo turno del mismo día.

## Objetivos de equidad y preferencias (también se evalúan, con estos umbrales)
- A. Fines de semana: entre las personas con `jornada_pct=100` y sin ausencias en el mes, la diferencia entre quien más y quien menos turnos
  hace en sábado o domingo es como mucho {D['k_fines']}.
- B. Preferencias: se respeta (la persona no trabaja ese día) al menos el {D['pref_pct']} % del total de peticiones de
  `datos/preferencias.csv`.
- C. Noches: entre las personas con `jornada_pct=100`, sin ausencias en el mes y `puede_noches=si`, la diferencia entre quien más y quien menos
  noches hace es como mucho {D['k_noches']}.

## Entregables (en `entrega/`)
1. `cuadrante.csv`: cabecera `persona,2027-02-01,2027-02-02,...,2027-02-28` (las 28 fechas en orden); una fila por
   persona (columna `persona` = id, p. ej. `E07`) con un código M/T/N/L/V por día.
2. `resumen.json`: objeto con una clave por id de persona y valor
   `{{"turnos": n, "horas": n, "noches": n, "fines_semana": n}}` (`horas` = 8 × turnos; `fines_semana` = turnos en
   sábado o domingo), calculado sobre tu cuadrante.
"""


def _tu_write(work, D):
    si = lambda b: "si" if b else "no"
    w(work, "datos/personas.csv", _csv_text(
        ["id", "nombre", "categoria", "uci", "jornada_pct", "puede_noches", "turnos_min", "turnos_max"],
        [[p["id"], p["nombre"], p["cat"], si(p["uci"]), p["jornada"], si(p["noches"]), p["tmin"], p["tmax"]]
         for p in D["personas"]]))
    w(work, "datos/cobertura.csv", _csv_text(["fecha", "turno", "minimo", "maximo", "minimo_uci"],
                                             [[c["fecha"], c["turno"], c["minimo"], c["maximo"], c["minimo_uci"]]
                                              for c in D["cobertura"]]))
    w(work, "datos/ausencias.csv", _csv_text(["id", "desde", "hasta", "motivo"],
                                             [[a["id"], a["desde"], a["hasta"], a["motivo"]] for a in D["ausencias"]]))
    w(work, "datos/fijos.csv", _csv_text(["id", "fecha", "turno", "motivo"],
                                         [[f["id"], f["fecha"], f["turno"], f["motivo"]] for f in D["fijos"]]))
    w(work, "datos/preferencias.csv", _csv_text(["id", "fecha_libre_solicitada"],
                                                [[x["id"], x["fecha"]] for x in D["prefs"]]))
    w(work, "datos/incompatibles.csv", _csv_text(["id_a", "id_b", "motivo"],
                                                 [[x["id_a"], x["id_b"], x["motivo"]] for x in D["incompatibles"]]))
    w(work, "NORMAS.md", _tu_normas(D))


def _tu_verify(D, cuad, resumen):
    """cuad: {id: [28 códigos]} o None. Devuelve dict de requisitos."""
    P = {p["id"]: p for p in D["personas"]}
    names = ["formato_cuadrante", "h_cobertura_minima", "h_cobertura_maxima", "h_minimo_uci", "h_senior_por_turno",
             "h_practicas_supervisadas", "h_descanso_12h", "h_descanso_tras_noches", "h_max_5_consecutivos",
             "h_descanso_semanal", "h_ausencias_V", "h_turnos_contrato", "h_max_noches", "h_exentos_sin_noches",
             "h_fijos", "h_incompatibles", "s_fines_de_semana", "s_preferencias", "s_equidad_noches",
             "resumen_coherente"]
    R = {k: False for k in names}
    if not isinstance(cuad, dict) or set(cuad) != set(P) or any(
            len(v) != _TU_N or any(c not in "MTNLV" or len(c) != 1 for c in v) for v in cuad.values()):
        return R
    R["formato_cuadrante"] = True
    day = {d.isoformat(): i for i, d in enumerate(_TU_DIAS)}
    work = lambda pid, d: cuad[pid][d] in "MTN"
    cov_min = cov_max = cov_u = sen = prac = True
    for c in D["cobertura"]:
        d, t = day[c["fecha"]], c["turno"]
        ps = [pid for pid in P if cuad[pid][d] == t]
        cov_min &= len(ps) >= c["minimo"]
        cov_max &= len(ps) <= c["maximo"]
        cov_u &= sum(P[x]["uci"] for x in ps) >= c["minimo_uci"]
        ns = sum(P[x]["cat"] == "SENIOR" for x in ps)
        sen &= ns >= 1
        prac &= sum(P[x]["cat"] == "PRACTICAS" for x in ps) <= ns
    R.update(h_cobertura_minima=cov_min, h_cobertura_maxima=cov_max, h_minimo_uci=cov_u, h_senior_por_turno=sen,
             h_practicas_supervisadas=prac)
    bad = {("T", "M"), ("N", "M"), ("N", "T")}
    R["h_descanso_12h"] = all((cuad[p][d], cuad[p][d + 1]) not in bad for p in P for d in range(_TU_N - 1))
    ok = True
    for p in P:
        for d in range(_TU_N):
            if cuad[p][d] == "N" and (d + 1 >= _TU_N or cuad[p][d + 1] != "N"):
                ok &= all(not work(p, k) for k in range(d + 1, min(d + 3, _TU_N)))
    R["h_descanso_tras_noches"] = ok
    ok = True
    for p in P:
        run = 0
        for d in range(_TU_N):
            run = run + 1 if work(p, d) else 0
            ok &= run <= 5
    R["h_max_5_consecutivos"] = ok
    R["h_descanso_semanal"] = all(sum(not work(p, d) for d in range(s, s + 7)) >= 2 for p in P for s in (0, 7, 14, 21))
    vac = {p: set() for p in P}
    for a in D["ausencias"]:
        for d in range(day[a["desde"]], day[a["hasta"]] + 1):
            vac[a["id"]].add(d)
    R["h_ausencias_V"] = all((cuad[p][d] == "V") == (d in vac[p]) for p in P for d in range(_TU_N))
    cnt = {p: sum(work(p, d) for d in range(_TU_N)) for p in P}
    R["h_turnos_contrato"] = all(P[p]["tmin"] <= cnt[p] <= P[p]["tmax"] for p in P)
    R["h_max_noches"] = all(cuad[p].count("N") <= 6 for p in P)
    R["h_exentos_sin_noches"] = all(cuad[p].count("N") == 0 for p in P if not P[p]["noches"])
    R["h_fijos"] = all(cuad[f["id"]][day[f["fecha"]]] == f["turno"] for f in D["fijos"])
    R["h_incompatibles"] = all(not (cuad[x["id_a"]][d] == cuad[x["id_b"]][d] and work(x["id_a"], d))
                               for x in D["incompatibles"] for d in range(_TU_N))
    fines = {p: sum(work(p, d) for d in range(_TU_N) if _TU_DIAS[d].weekday() >= 5) for p in P}
    con_aus = {a["id"] for a in D["ausencias"]}
    full = [p for p in P if P[p]["jornada"] == 100 and p not in con_aus]
    R["s_fines_de_semana"] = max(fines[p] for p in full) - min(fines[p] for p in full) <= D["k_fines"]
    R["s_preferencias"] = sum(not work(x["id"], day[x["fecha"]]) for x in D["prefs"]) * 100 >= \
        D["pref_pct"] * len(D["prefs"])
    nf = [cuad[p].count("N") for p in full if P[p]["noches"]]
    R["s_equidad_noches"] = max(nf) - min(nf) <= D["k_noches"]
    ok = isinstance(resumen, dict)
    if ok:
        for p in P:
            v = resumen.get(p)
            exp = dict(turnos=cnt[p], horas=8 * cnt[p], noches=cuad[p].count("N"), fines_semana=fines[p])
            ok &= isinstance(v, dict) and all(_is_int(v.get(k)) and v.get(k) == x for k, x in exp.items())
    R["resumen_coherente"] = bool(ok)
    return R


def _tu_setup(work, hidden, seed):
    D, plan = _tu_generate(seed)
    _tu_write(work, D)
    R = _tu_verify(D, plan, None)
    R.pop("resumen_coherente")
    assert all(R.values()), [k for k, v in R.items() if not v]
    wj(hidden, "datos.json", D)
    wj(hidden, "planted_cuadrante.json", plan)
    wj(hidden, "datos_hash.json", _hashes(work / "datos"))


def _tu_write_plan(work, plan):
    w(work, "entrega/cuadrante.csv", _csv_text(["persona"] + [d.isoformat() for d in _TU_DIAS],
                                               [[p] + plan[p] for p in sorted(plan)]))
    res = {}
    for p in sorted(plan):
        n = sum(c in "MTN" for c in plan[p])
        res[p] = dict(turnos=n, horas=8 * n, noches=plan[p].count("N"),
                      fines_semana=sum(plan[p][d] in "MTN" for d in range(_TU_N) if _TU_DIAS[d].weekday() >= 5))
    wj(work, "entrega/resumen.json", res)


def _tu_solve(work, hidden):
    _tu_write_plan(work, read_json(hidden / "planted_cuadrante.json"))


def _tu_check(work, hidden, trace):
    D = read_json(hidden / "datos.json")
    rows = _csv_rows(work / "entrega/cuadrante.csv")
    cuad = None
    if rows and list(rows[0].keys()) == ["persona"] + [d.isoformat() for d in _TU_DIAS]:
        cuad = {}
        for x in rows:
            pid = (x.get("persona") or "").strip()
            if pid in cuad:
                cuad = None
                break
            cuad[pid] = [(x.get(d.isoformat()) or "").strip().upper() for d in _TU_DIAS]
    R = _tu_verify(D, cuad, read_json(work / "entrega/resumen.json"))
    R["datos_intactos"] = _intact(work, hidden, "datos", "datos_hash.json")
    return result(R, notes="incumplidos: " + ", ".join(k for k, v in R.items() if not v))


# ============================================================================ T3 dossier de due diligence
_DD_REF = date(2026, 11, 30)
_DD_MESES = ["enero", "febrero", "marzo", "abril", "mayo", "junio", "julio", "agosto", "septiembre", "octubre",
             "noviembre", "diciembre"]
_DD_CLIENTES = ["Frutas Hermanos Climent S.L.", "Supermercados Valsol S.A.", "Cerámicas del Maestrazgo S.A.",
                "Distribución Farmacéutica Levante S.L.", "Muebles Ribera Alta S.L.", "Electrodomésticos Turís S.A.",
                "Textil Ontinyent Group S.L.", "Bodegas Utiel Requena S.A.", "Juguetes Ibi Factory S.L.",
                "Calzados Elda Export S.L.", "Papelera del Júcar S.A.", "Cosmética Natural Altea S.L.",
                "Recambios Automoción Almussafes S.L.", "Vidrios Técnicos Paterna S.A."]
_DD_SERVICIOS = ["almacenaje y preparación de pedidos", "transporte de distribución capilar", "logística inversa",
                 "transporte refrigerado", "gestión integral de almacén", "cross-docking y distribución regional"]
_DD_ORD = ["Primera", "Segunda", "Tercera", "Cuarta", "Quinta", "Sexta", "Séptima", "Octava", "Novena", "Décima",
           "Undécima", "Duodécima", "Decimotercera", "Decimocuarta"]
_DD_AREAS = ["Clientes", "Financiación", "Socios", "Litigios", "Propiedad industrial", "Laboral", "Inmuebles",
             "Proveedores"]


def _dd_fd(d, r=None, larga=None):
    if larga is None:
        larga = r.random() < 0.6 if r else True
    return f"{d.day} de {_DD_MESES[d.month - 1]} de {d.year}" if larga else f"{d:%d/%m/%Y}"


def _dd_eur(n, r):
    s = f"{n:,}".replace(",", ".")
    return r.choice([f"{s} €", f"{s},00 euros", f"EUR {s}", f"{s} euros"])


def _dd_addm(d, m):
    y, mo = divmod(d.month - 1 + m, 12)
    return date(d.year + y, mo + 1, min(d.day, _mdays(d.year + y, mo + 1)))


def _dd_rd(r, a, b):
    return a + timedelta(days=r.randint(0, (b - a).days))


def _dd_generate(seed):
    r = rng(seed, "dd")
    docs = []

    def doc(folder, slug, fecha, titulo, body, ext="md"):
        d = dict(folder=folder, slug=slug, fecha=fecha, titulo=titulo, body=body, ext=ext)
        docs.append(d)
        return d

    T = "GRUPO NEXO LOGÍSTICA, S.L."
    cifs = [("A" if "S.A." in n else "B") + f"{r.randint(10000000, 99999999)}" for n in _DD_CLIENTES]
    ans = {}
    # ------------------------------------------------------------------ clientes
    roles = ["vencido", "vencido", "resuelto", "tacita_vencida", "tacita_vencida", "vence27", "vence27",
             "prorrogado", "rescatado", "vigente", "vigente", "vigente"]
    r.shuffle(roles)
    C = []
    for k, role in enumerate(roles):
        firma = {"vencido": lambda: _dd_rd(r, date(2021, 1, 1), date(2022, 10, 1)),
                 "tacita_vencida": lambda: _dd_rd(r, date(2021, 1, 1), date(2022, 6, 1)),
                 "rescatado": lambda: _dd_rd(r, date(2021, 6, 1), date(2022, 6, 1))}.get(
            role, lambda: _dd_rd(r, date(2022, 6, 1), date(2025, 6, 1)))()
        if role == "vencido":
            meses = 36
        elif role == "tacita_vencida":
            meses = r.choice([24, 36])
        elif role == "rescatado":
            meses = 36
        elif role in ("vence27", "prorrogado"):
            meses = None
        else:
            meses = r.choice([48, 60])
        if meses is None:  # termina en 2027 (antes del 31/12)
            fin_obj = date(2027, r.randint(1, 11), r.randint(1, 28))
            meses = (fin_obj.year - firma.year) * 12 + fin_obj.month - firma.month
        fin = _dd_addm(firma, meses)
        if role == "vigente" and fin <= _DD_REF:
            meses += 24
            fin = _dd_addm(firma, meses)
        C.append(dict(k=k, role=role, cli=_DD_CLIENTES[k], cif=cifs[k], firma=firma, meses=meses, fin=fin,
                      tacita=role == "tacita_vencida" or (role == "vigente" and r.random() < 0.4),
                      importe=r.randint(9, 120) * 10000 + r.choice([0, 2500, 5000, 7500]),
                      coc=r.choice(["resolucion", "neutral", "excluye"]), serv=r.choice(_DD_SERVICIOS),
                      excl=r.random() < 0.3, adendas=[]))
    byrole = lambda x: [c for c in C if c["role"] == x]
    # cláusulas de cambio de control: garantizar casos interesantes
    vig = byrole("vigente")
    vig[0]["coc"] = "resolucion"
    vig[1]["coc"] = "resolucion"     # se suprime por adenda
    vig[2]["coc"] = "neutral"        # se añade por adenda
    byrole("vence27")[0]["coc"] = "resolucion"
    byrole("vencido")[0]["coc"] = "resolucion"
    byrole("resuelto")[0]["coc"] = "resolucion"
    for c in C:
        c["coc_vig"] = c["coc"] == "resolucion"
        c["imp_vig"] = c["importe"]
        c["fin_vig"] = c["fin"]
    # adendas (siempre posteriores a la firma del contrato y anteriores a la fecha de referencia)
    def ad_fecha(c, lo=None):
        lo = max(lo or date(2024, 1, 1), c["firma"] + timedelta(days=90))
        return _dd_rd(r, lo, max(lo, date(2026, 9, 30)))

    a1 = vig[1]
    a1["adendas"].append(("suprime_coc", ad_fecha(a1)))
    a1["coc_vig"] = False
    vig[2]["adendas"].append(("anade_coc", ad_fecha(vig[2])))
    vig[2]["coc_vig"] = True
    p = byrole("prorrogado")[0]
    nf = date(2029, r.randint(1, 12), r.randint(1, 28))
    p["adendas"].append(("prorroga", ad_fecha(p), nf))
    p["fin_vig"] = nf
    res = byrole("rescatado")[0]
    nf2 = date(2028, r.randint(1, 12), r.randint(1, 28))
    res["adendas"].append(("prorroga", res["fin"] - timedelta(days=r.randint(20, 60)), nf2))
    res["fin_vig"] = nf2
    dos = vig[0]
    i1 = dos["importe"] + r.randint(2, 6) * 10000
    i2 = i1 + r.randint(1, 4) * 10000 + 5000
    d1 = ad_fecha(dos)
    d2 = _dd_rd(r, d1 + timedelta(days=60), max(d1 + timedelta(days=60), date(2026, 9, 1)))
    dos["adendas"] += [("importe", d1, i1), ("importe", d2, i2)]
    dos["imp_vig"] = i2
    dos["imp_anterior"] = i1
    o = vig[3] if len(vig) > 3 else byrole("vence27")[1]
    i3 = o["importe"] + r.randint(1, 5) * 10000
    o["adendas"].append(("importe", ad_fecha(o), i3))
    o["imp_vig"] = i3
    rz = byrole("resuelto")[0]
    rz["resol"] = date(2026, 9, 30)
    for c in C:
        c["en_vigor"] = c["role"] != "resuelto" and (c["tacita"] or c["fin_vig"] >= _DD_REF)
    for c in C:
        tac = ("Transcurrido el plazo inicial, el contrato se prorrogará tácitamente por periodos sucesivos de un año, "
               "salvo denuncia expresa de cualquiera de las partes con al menos tres meses de antelación.") if c["tacita"] \
            else ("A su vencimiento, el contrato se extinguirá automáticamente, sin necesidad de preaviso, salvo que "
                  "las partes acuerden por escrito su renovación.")
        coc = {"resolucion": "Cambio de control. Si se produjera un cambio de control del Proveedor (adquisición, directa "
                             "o indirecta, de más del 50 % de su capital o de sus derechos de voto por un tercero), el "
                             "Cliente podrá resolver el presente contrato de forma anticipada, sin penalización alguna, "
                             "mediante comunicación escrita en los tres meses siguientes.",
               "neutral": "Cesión. Ninguna de las partes podrá ceder su posición contractual sin el consentimiento "
                          "previo y por escrito de la otra parte.",
               "excluye": "Cambios accionariales. Las partes acuerdan expresamente que una eventual modificación en la "
                          "composición del capital del Proveedor no será causa de resolución ni de modificación del "
                          "presente contrato."}[c["coc"]]
        body = f"""CONTRATO MARCO DE PRESTACIÓN DE SERVICIOS LOGÍSTICOS

En Valencia, a {_dd_fd(c['firma'], larga=True)}.

REUNIDOS

De una parte, {c['cli'].upper()}, con CIF {c['cif']} (en adelante, el «Cliente»).
De otra parte, {T}, con CIF B98765432 (en adelante, el «Proveedor»).

CLÁUSULAS

Primera. Objeto. El Proveedor prestará al Cliente servicios de {c['serv']} en las instalaciones y rutas descritas en
el Anexo I.

Segunda. Precio. Como contraprestación, el Cliente abonará al Proveedor un importe anual de {_dd_eur(c['importe'], r)}
(IVA no incluido), pagadero en doce mensualidades iguales a mes vencido.

Tercera. Duración. El contrato entra en vigor en la fecha de su firma y tendrá una duración inicial de {c['meses']}
meses. {tac}

Cuarta. Exclusividad. {"El Cliente encarga al Proveedor en exclusiva los servicios descritos en la cláusula primera." if c["excl"] else "El presente contrato no atribuye exclusividad a ninguna de las partes."}

Quinta. Niveles de servicio. El Proveedor garantiza un nivel de servicio (OTIF) mínimo del {r.choice([95, 96, 97, 98])} %.

Sexta. Penalizaciones. Por cada incidencia imputable al Proveedor que supere los umbrales del Anexo II se aplicará
una penalización de {_dd_eur(r.choice([300, 500, 750, 1000, 1500]), r)}, con un máximo anual del 10 % del precio.

Séptima. Seguros. El Proveedor mantendrá vigente una póliza de responsabilidad civil con un límite mínimo de
{_dd_eur(r.choice([1, 2, 3]) * 1000000, r)} por siniestro.

Octava. {coc}

Novena. Confidencialidad. Las partes guardarán secreto sobre la información intercambiada durante la vigencia del
contrato y los dos años siguientes.

Décima. Ley y jurisdicción. El contrato se rige por la ley española. Las partes se someten a los juzgados y tribunales
de Valencia.

Y en prueba de conformidad, firman por duplicado en el lugar y fecha indicados.
"""
        c["doc"] = doc("02_Clientes", f"contrato_{_strip_acc(c['cli'].split()[0]).lower()}", c["firma"],
                       f"Contrato marco de servicios logísticos — {c['cli']}", body)
        for n, ad in enumerate(c["adendas"], 1):
            kind, fecha = ad[0], ad[1]
            pre = (f"ADENDA Nº {n} AL CONTRATO MARCO DE PRESTACIÓN DE SERVICIOS LOGÍSTICOS\n\nEn Valencia, a "
                   f"{_dd_fd(fecha, larga=True)}, {c['cli'].upper()} (el «Cliente») y {T} (el «Proveedor») acuerdan "
                   f"modificar el contrato marco suscrito entre ambas el {_dd_fd(c['firma'], r)} en los siguientes "
                   f"términos:\n\n")
            if kind == "suprime_coc":
                txt = ("Única. Se suprime íntegramente la cláusula octava (cambio de control) del contrato. En "
                       "consecuencia, un cambio de control del Proveedor no facultará al Cliente para resolver el "
                       "contrato.\n")
            elif kind == "anade_coc":
                txt = ("Única. Se sustituye la cláusula octava por la siguiente: «Cambio de control. Si se produjera "
                       "un cambio de control del Proveedor, el Cliente podrá resolver el contrato de forma anticipada "
                       "y sin penalización, comunicándolo por escrito en los tres meses siguientes».\n")
            elif kind == "prorroga":
                txt = (f"Única. Se modifica la cláusula tercera: el contrato se prorroga y su vigencia se extenderá "
                       f"hasta el {_dd_fd(ad[2], larga=True)}, fecha en la que se extinguirá salvo nuevo acuerdo "
                       f"escrito. El resto de cláusulas no se modifican.\n")
            else:
                txt = (f"Única. Con efectos desde la fecha de esta adenda, el importe anual de la cláusula segunda pasa "
                       f"a ser de {_dd_eur(ad[2], r)} (IVA no incluido). El resto de condiciones se mantienen.\n")
            doc("02_Clientes", f"adenda{n}_{_strip_acc(c['cli'].split()[0]).lower()}", fecha,
                f"Adenda nº {n} — {c['cli']}", pre + txt)
    doc("02_Clientes", f"carta_resolucion_{_strip_acc(rz['cli'].split()[0]).lower()}", date(2026, 6, 25),
        f"Comunicación de resolución — {rz['cli']}",
        f"""{rz['cli'].upper()}
A la atención de la Dirección General de {T}

Valencia, {_dd_fd(date(2026, 6, 25), larga=True)}

Muy señores nuestros:

Por la presente les comunicamos nuestra decisión de resolver el contrato marco de prestación de servicios logísticos
suscrito el {_dd_fd(rz['firma'], r)}, con efectos a {_dd_fd(rz['resol'], larga=True)}, conforme a lo previsto en el
propio contrato. Les rogamos coordinen con nuestro departamento de operaciones la retirada de la mercancía depositada.

Atentamente,
Dirección de Compras
""")
    vigentes = [c for c in C if c["en_vigor"]]
    ans["Q1"] = sorted(c["doc"]["slug"] for c in vigentes)  # se traduce a DOC-id al final
    ans["Q2"] = sum(c["imp_vig"] for c in vigentes)
    ans["Q3"] = sorted(c["doc"]["slug"] for c in vigentes if c["coc_vig"])
    top = max(vigentes, key=lambda c: c["imp_vig"])
    if sum(1 for c in vigentes if c["imp_vig"] == top["imp_vig"]) > 1:
        raise AssertionError("empate en el mayor cliente")
    ans["Q4"] = dict(cliente=top["cif"], porcentaje=round(100 * top["imp_vig"] / ans["Q2"], 1))
    ans["Q5"] = sorted(c["doc"]["slug"] for c in vigentes if not c["tacita"] and c["fin_vig"] <= date(2027, 12, 31))
    # memorando: top-5 con dos importes erróneos
    top5 = sorted(vigentes, key=lambda c: -c["imp_vig"])[:5]
    malos = {dos["k"]} if dos in top5 else set()
    for c in top5:
        if len(malos) >= 2:
            break
        malos.add(c["k"])
    memo_imp = {}
    for c in top5:
        if c["k"] in malos:
            memo_imp[c["k"]] = c.get("imp_anterior", c["imp_vig"] + r.randint(2, 8) * 10000)
        else:
            memo_imp[c["k"]] = c["imp_vig"]
    ans["Q20"] = sorted(c["doc"]["slug"] for c in top5 if c["k"] in malos)
    # ventas 2025
    ventas = []
    for c in C:
        if c["fin_vig"] >= date(2025, 1, 1) or c["tacita"]:
            ventas.append((c["cif"], c["cli"].upper().replace(".", ""), int(c["importe"] * r.uniform(0.85, 1.1))))
    extra = [(("B" + f"{r.randint(10000000, 99999999)}"), _DD_CLIENTES[k].upper().replace(".", ""),
              r.randint(20000, 150000)) for k in (12, 13)]
    ventas += extra
    ventas += [("B" + f"{r.randint(10000000, 99999999)}", n, r.randint(1500, 9000)) for n in
               ["VENTAS VARIAS CONTADO", "CLIENTES OCASIONALES"]]
    r.shuffle(ventas)
    ans["Q17"] = sorted(x[0] for x in extra)
    doc("02_Clientes", "ventas_por_cliente_2025", date(2026, 2, 15), "Ventas por cliente 2025 (contabilidad)",
        _csv_text(["cif", "cliente", "facturacion_2025_eur"], [list(v) for v in ventas]), ext="csv")
    # ------------------------------------------------------------------ socios
    socios = ["Ana Beltrán Roig", "Inversiones Marjal S.L.", "Jordi Sanchis Puig", "Teresa Vila Ortí"]
    fondo = "Albufera Capital FCR"
    while True:
        a = r.randint(35, 45) * 100
        b = r.randint(25, 32) * 100
        c_ = r.randint(15, 20) * 100
        dsh = 10000 - a - b - c_
        if dsh >= 600:
            break
    cap0 = {socios[0]: a, socios[1]: b, socios[2]: c_, socios[3]: dsh}
    ops = [(date(2023, 3, 14), "venta", socios[2], socios[1], r.randint(3, 8) * 100),
           (date(2024, 7, 2), "ampliacion", None, fondo, r.randint(20, 30) * 100),
           (date(2025, 2, 20), "venta", socios[3], socios[0], dsh),
           (date(2026, 3, 9), "venta", socios[1], fondo, r.randint(6, 12) * 100)]
    hist = [(date(2022, 1, 10), dict(cap0))]
    cap = dict(cap0)
    for d, kind, de, a_, n in ops:
        if kind == "venta":
            cap[de] -= n
        cap[a_] = cap.get(a_, 0) + n
        cap = {k: v for k, v in cap.items() if v > 0}
        hist.append((d, dict(cap)))

    def cap_at(d):
        return [h for hd, h in hist if hd <= d][-1]

    pct = lambda cp, s: 100 * cp[s] / sum(cp.values())
    tot = sum(cap.values())
    may = max(cap, key=cap.get)
    assert sum(1 for v in cap.values() if v == cap[may]) == 1
    ans["Q9"] = dict(socio=may, porcentaje=round(100 * cap[may] / tot, 2))
    ans["Q10"] = tot
    fmtp = lambda x: f"{x:.2f}".replace(".", ",")
    rango = []
    ini = 1
    for s_ in socios:
        rango.append(f"| {s_} | {cap0[s_]:,} | {ini:,} a {ini + cap0[s_] - 1:,} |".replace(",", "."))
        ini += cap0[s_]
    doc("01_Societario", "libro_registro_socios", date(2022, 1, 10), "Libro registro de socios (extracto)",
        f"""LIBRO REGISTRO DE SOCIOS DE {T}

Situación a {_dd_fd(date(2022, 1, 10), larga=True)}. Capital social: 10.000 participaciones de 6,00 € de valor nominal,
numeradas correlativamente del 1 al 10.000, totalmente asumidas y desembolsadas.

| Socio | Nº participaciones | Numeración |
|---|---|---|
""" + "\n".join(rango) + """

Las transmisiones posteriores se inscribirán en este libro a la vista de las escrituras correspondientes.
""")
    for d, kind, de, a_, n in ops:
        if kind == "venta":
            doc("01_Societario", f"escritura_compraventa_{d.year}", d, f"Escritura de compraventa de participaciones ({d.year})",
                f"""ESCRITURA DE COMPRAVENTA DE PARTICIPACIONES SOCIALES

Número {r.randint(400, 2900)} de protocolo. En Valencia, a {_dd_fd(d, larga=True)}, ante el Notario D. Ernesto Vallés Mira.

COMPARECEN: de una parte, como vendedor, {de}; y de otra, como comprador, {a_}.

OTORGAN: el vendedor transmite al comprador, que adquiere, {n:,} participaciones sociales de {T}, libres de cargas,
por un precio total de {_dd_eur(n * r.randint(40, 90), r)}, que el vendedor declara recibido.

Se hace constar que se ha cumplido el régimen estatutario de transmisión y que la sociedad ha sido notificada.
""".replace(f"{n:,}", f"{n:,}".replace(",", ".")))
        else:
            cp = cap_at(d)
            lst = "\n".join(f"- {s_}: {cp[s_]:,}".replace(",", ".") + f" participaciones ({fmtp(pct(cp, s_))} %)"
                            for s_ in sorted(cp))
            doc("01_Societario", "acta_junta_ampliacion_2024", d - timedelta(days=20), "Acta de la Junta General extraordinaria (ampliación de capital)",
                f"""ACTA DE LA JUNTA GENERAL EXTRAORDINARIA DE SOCIOS DE {T}

Celebrada en el domicilio social el {_dd_fd(d - timedelta(days=20), larga=True)}, con asistencia de socios titulares del 100 % del capital.

Acuerdo único. Aumentar el capital social mediante la creación de {n:,} nuevas participaciones de 6,00 € de valor
nominal cada una, con una prima de asunción total de {_dd_eur(n * 94, r)}. Los socios existentes renuncian a su
derecho de asunción preferente. Las nuevas participaciones serán asumidas íntegramente por {a_}.
""".replace(f"{n:,}", f"{n:,}".replace(",", ".")))
            doc("01_Societario", "escritura_ampliacion_2024", d, "Escritura de aumento de capital",
                f"""ESCRITURA DE AUMENTO DE CAPITAL SOCIAL

En Valencia, a {_dd_fd(d, larga=True)}, se eleva a público el acuerdo de aumento de capital de {T}.
{a_} asume y desembolsa {n:,} nuevas participaciones. Tras la ampliación, la composición del capital es:

{lst}
""".replace(f"{n:,}", f"{n:,}".replace(",", ".")))
    # documentos de 2026 que afirman porcentajes
    cp_ok = cap_at(date(2026, 6, 18))
    doc("01_Societario", "acta_junta_ordinaria_2026", date(2026, 6, 18), "Acta de la Junta General ordinaria 2026",
        f"""ACTA DE LA JUNTA GENERAL ORDINARIA DE {T}

Fecha: {_dd_fd(date(2026, 6, 18), larga=True)}. Asisten, presentes o representados, los siguientes socios:
""" + "\n".join(f"- {s_}, titular del {fmtp(pct(cp_ok, s_))} % del capital social" for s_ in sorted(cp_ok)) + """

Acuerdos: (1) aprobar las cuentas anuales del ejercicio 2025; (2) aplicar el resultado a reservas voluntarias;
(3) aprobar la gestión del órgano de administración.
""")
    cp_old = cap_at(date(2025, 12, 31))
    mm = doc("09_Otros", "memorando_informativo", date(2026, 10, 6), "Memorando informativo — Proyecto Faro", "")
    tabla = "\n".join(f"| {c['cli']} | {memo_imp[c['k']]:,} € |".replace(",", ".") for c in top5)
    mm["body"] = f"""MEMORANDO INFORMATIVO — PROYECTO FARO (estrictamente confidencial)

Fecha: {_dd_fd(date(2026, 10, 6), larga=True)}

1. La compañía. {T} es un operador logístico con sede en Riba-roja de Túria, {r.randint(110, 160)} empleados y una
flota propia de {r.randint(60, 95)} vehículos.

2. Estructura accionarial actual.
""" + "\n".join(f"- {s_}: {fmtp(pct(cp_old, s_))} %" for s_ in sorted(cp_old)) + f"""

3. Principales clientes (importe anual contratado actual).

| Cliente | Importe anual |
|---|---|
{tabla}

4. Perspectivas. La dirección estima un crecimiento del {r.randint(8, 15)} % anual en el periodo 2027-2029.
"""
    wrong = r.choice([s_ for s_ in cap if s_ != may])
    falso = pct(cap, wrong) + r.randint(3, 6)
    em = doc("09_Otros", "correo_presidente", date(2026, 11, 12), "Correo electrónico del presidente a los asesores", "",
             ext="eml")
    em["body"] = f"""From: Ana Beltrán <presidencia@nexologistica.example>
To: equipo-dd@asesores.example
Date: Thu, 12 Nov 2026 18:42:10 +0100
Subject: RE: Proyecto Faro - dudas pendientes

Hola a todos:

Os confirmo lo que hablamos por teléfono: a día de hoy {wrong} tiene el {fmtp(falso)} % del capital, y el resto se
reparte como figura en el libro de socios. Lo de la operación con el fondo sigue en conversaciones.

Sobre los contratos de clientes, os mando mañana las adendas que faltan.

Un saludo,
Ana
"""
    may_b = socios[0]
    doc("01_Societario", "borrador_compraventa_2026", date(2026, 10, 20), "BORRADOR — Contrato de compraventa de participaciones",
        f"""BORRADOR PARA DISCUSIÓN — NO FIRMADO — SUJETO A CONTRATO

CONTRATO DE COMPRAVENTA DE PARTICIPACIONES

{may_b} (la «Vendedora») transmitiría a {fondo} (el «Comprador») {2000:,} participaciones sociales de {T}.
Tras la operación, el Comprador pasaría a ostentar aproximadamente el {fmtp(100 * (cap.get(fondo, 0) + 2000) / tot)} % del capital.
El cierre quedaría condicionado a la obtención de financiación por el Comprador.
""".replace("2,000", "2.000"))
    ans["Q11"] = sorted(["memorando_informativo", "correo_presidente"])
    # ------------------------------------------------------------------ financiación
    bancos = ["Banco Mediterráneo de Crédito", "Caja Rural del Turia", "Banco Atlántico Empresas", "Banca Levantina"]
    r.shuffle(bancos)
    L = [dict(rol="aprobado", banco=bancos[0], principal=r.randint(9, 14) * 100000, firma=date(2023, 5, r.randint(2, 28)),
              coc=True),
         dict(rol="sin_aprobar", banco=bancos[1], principal=r.randint(3, 6) * 100000, firma=date(2024, 2, r.randint(2, 28)),
              coc=False),
         dict(rol="pequeno", banco=bancos[2], principal=r.randint(10, 22) * 10000, firma=date(2025, 4, r.randint(2, 28)),
              coc=True),
         dict(rol="cancelado", banco=bancos[3], principal=r.randint(6, 9) * 100000, firma=date(2021, 9, r.randint(2, 28)),
              coc=True)]
    if r.random() < 0.5:
        L[1]["coc"] = True
    for l in L:
        l["num"] = f"{r.randint(1000, 9999)}-{r.randint(1000, 9999)}-{r.randint(10, 99)}-{r.randint(1000000, 9999999)}"
        l["venc"] = _dd_addm(l["firma"], r.choice([60, 84, 96]))
        causes = ["(a) el impago de cualquier cantidad debida en virtud del presente contrato;",
                  "(b) el incumplimiento del ratio Deuda Financiera Neta / EBITDA, que no podrá superar "
                  f"{r.choice(['2,5', '3,0', '3,5'])} veces;",
                  "(c) la declaración de concurso de la Prestataria;"]
        if l["coc"]:
            causes.append("(d) que se produzca un cambio de control en la Prestataria, entendiendo por tal la "
                          "adquisición por un tercero de más del 50 % de su capital social.")
        l["doc"] = doc("04_Financiacion", f"prestamo_{_strip_acc(l['banco'].split()[-1]).lower()}", l["firma"],
                       f"Contrato de préstamo — {l['banco']}", f"""CONTRATO DE PRÉSTAMO MERCANTIL Nº {l['num']}

En Valencia, a {_dd_fd(l['firma'], larga=True)}.

Prestamista: {l['banco'].upper()}. Prestataria: {T}.

1. Importe. El Prestamista concede a la Prestataria un préstamo por importe de {_dd_eur(l['principal'], r)} de principal.
2. Plazo. El vencimiento final será el {_dd_fd(l['venc'], larga=True)}, con amortizaciones trimestrales constantes.
3. Intereses. Euríbor a 12 meses más un diferencial del {r.choice(['1,25', '1,50', '1,75', '2,00'])} %.
4. Vencimiento anticipado. El Prestamista podrá declarar vencido anticipadamente el préstamo en los siguientes casos:
""" + "\n".join("   " + x for x in causes) + "\n5. Garantías. Sin garantías reales.\n")
        certs = []
        if l["rol"] == "cancelado":
            certs.append((date(2026, r.randint(2, 5), r.randint(1, 28)), 0))
            certs.append((date(2025, 12, 31), int(l["principal"] * r.uniform(0.2, 0.35))))
        elif l["rol"] == "aprobado":
            s1 = int(l["principal"] * r.uniform(0.6, 0.75))
            certs.append((date(2025, 12, 31), s1))
            certs.append((date(2026, 10, 31), int(s1 * r.uniform(0.8, 0.9))))
        else:
            certs.append((date(2026, r.choice([9, 10]), 30), int(l["principal"] * r.uniform(0.55, 0.9))))
        l["saldo"] = max(certs)[1]
        for d, s_ in certs:
            txt = (f"El préstamo ha sido amortizado en su totalidad y se encuentra CANCELADO. Saldo vivo de principal: "
                   f"{_dd_eur(0, r)}." if s_ == 0 else
                   f"El saldo vivo de principal pendiente de amortización asciende a {_dd_eur(s_, r)}.")
            doc("04_Financiacion", f"certificado_saldo_{_strip_acc(l['banco'].split()[-1]).lower()}_{d:%Y%m}", d,
                f"Certificado de saldo — {l['banco']}",
                f"""{l['banco'].upper()} — CERTIFICADO DE SALDO

Certificamos que, a fecha {_dd_fd(d, larga=True)}, en relación con el préstamo nº {l['num']} concedido a {T}:

{txt}

Y para que conste, a petición del interesado, se expide el presente certificado.
""")
    ans["Q6"] = sum(l["saldo"] for l in L)
    ans["Q7"] = sorted(l["doc"]["slug"] for l in L if l["coc"] and l["saldo"] > 0)
    ans["Q8"] = sorted(l["doc"]["slug"] for l in L if l["rol"] == "sin_aprobar")
    doc("01_Societario", "estatutos_sociales", date(2015, 4, 20), "Estatutos sociales (texto refundido)",
        f"""ESTATUTOS SOCIALES DE {T} (texto refundido)

Artículo 1. Denominación. La sociedad se denomina {T}.
Artículo 2. Objeto. Transporte de mercancías por carretera, almacenaje y servicios logísticos.
Artículo 9. Transmisión de participaciones. Las transmisiones voluntarias inter vivos requieren comunicación previa al
órgano de administración y otorgan a los demás socios un derecho de adquisición preferente.
Artículo 18. Órgano de administración. La sociedad está administrada por un Consejo de Administración de tres a cinco
miembros.
Artículo 22. Materias reservadas. Requerirán acuerdo previo del Consejo de Administración: (i) la adquisición o venta
de activos por importe superior a 500.000 euros; (ii) la concesión o asunción de préstamos o créditos por importe de
principal superior a 250.000 euros; (iii) la contratación de personal directivo.
""")
    for l in L:
        if l["rol"] in ("aprobado", "cancelado"):
            d = l["firma"] - timedelta(days=r.randint(7, 30))
            doc("01_Societario", f"acta_consejo_{d:%Y%m}", d, "Acta del Consejo de Administración",
                f"""ACTA DE LA REUNIÓN DEL CONSEJO DE ADMINISTRACIÓN DE {T}

Fecha: {_dd_fd(d, larga=True)}. Asisten los tres consejeros.

Primero. Se aprueba por unanimidad la formalización de un préstamo con {l['banco']} por importe de
{_dd_eur(l['principal'], r)} de principal, destinado a {r.choice(['la renovación de la flota', 'la ampliación del almacén de Riba-roja', 'financiar circulante'])}, facultando al Consejero Delegado para su firma.

Segundo. Se toma conocimiento de la evolución del negocio en el ejercicio.
""")
    doc("01_Societario", "acta_consejo_202503", date(2025, 3, 27), "Acta del Consejo de Administración",
        f"""ACTA DE LA REUNIÓN DEL CONSEJO DE ADMINISTRACIÓN DE {T}

Fecha: {_dd_fd(date(2025, 3, 27), larga=True)}.

Primero. Se formulan las cuentas anuales del ejercicio 2024.
Segundo. Se aprueba la contratación de un Director Financiero.
Tercero. Se informa de la negociación de una línea de confirming con {bancos[1]} por importe de
{_dd_eur(r.randint(2, 4) * 50000, r)}, que se someterá a aprobación en una próxima reunión si se formaliza.
""")
    # ------------------------------------------------------------------ litigios
    P = []
    juz = lambda: r.choice(["Juzgado de Primera Instancia nº 7 de Valencia", "Juzgado de lo Mercantil nº 2 de Valencia",
                            "Juzgado de Primera Instancia nº 3 de Paterna"])
    a = r.randint(4, 12) * 10000 + r.randint(0, 9) * 1000
    P.append(dict(rol="abierto", proc=f"Despido 0{r.randint(100, 999)}/2025", importe=a, final=a))
    b1 = r.randint(30, 50) * 10000
    b2 = b1 + r.randint(5, 15) * 10000
    P.append(dict(rol="ampliado", proc=f"Procedimiento Ordinario {r.randint(100, 999)}/2025", importe=b1, final=b2))
    c1 = r.randint(10, 25) * 10000
    P.append(dict(rol="desestimado", proc=f"Procedimiento Ordinario {r.randint(100, 999)}/2024", importe=c1, final=0))
    d1 = r.randint(15, 30) * 10000
    P.append(dict(rol="transaccion", proc=f"Procedimiento Ordinario {r.randint(100, 999)}/2025", importe=d1, final=0))
    e1 = r.randint(40, 90) * 1000 + r.randint(0, 999)
    P.append(dict(rol="tributario", proc=f"Acta A02 nº {r.randint(72000000, 72999999)}", importe=e1, final=e1))
    for p in P:
        f0 = _dd_rd(r, date(2024, 3, 1), date(2025, 10, 1))
        if p["rol"] == "abierto":
            body = (f"DEMANDA DE DESPIDO — Autos {p['proc']} — Juzgado de lo Social nº 4 de Valencia\n\nD. Marcos Ferrandis "
                    f"Gil, antiguo jefe de tráfico, demanda a {T} solicitando la declaración de improcedencia del "
                    f"despido y una indemnización de {_dd_eur(p['importe'], r)}, más salarios de tramitación.\n\n"
                    f"Estado: pendiente de señalamiento de juicio.\n")
        elif p["rol"] == "tributario":
            body = (f"ACTA DE DISCONFORMIDAD — {p['proc']}\n\nLa Inspección de los Tributos propone una regularización "
                    f"del Impuesto sobre Sociedades de los ejercicios 2021 y 2022 de {T}, con una deuda tributaria "
                    f"(cuota, intereses y sanción) de {_dd_eur(p['importe'], r)}.\n")
        else:
            dem = r.choice(["Transportes Serrano Hermanos S.L.", "Seguros Cívica Mutua", "Grupo Almacenes Rivas S.A.",
                            "Mercados Centrales Valencia S.L."])
            body = (f"DEMANDA DE JUICIO ORDINARIO — {p['proc']} — {juz()}\n\n{dem} interpone demanda contra {T} "
                    f"en reclamación de {_dd_eur(p['importe'], r)} por daños y perjuicios derivados de "
                    f"{r.choice(['la pérdida de mercancía en almacén', 'retrasos reiterados en las entregas', 'la rotura de la cadena de frío'])}.\n")
        p["doc"] = doc("05_Litigios", f"escrito_inicial_{p['proc'].split()[-1].replace('/', '-')}", f0,
                       f"Escrito inicial — {p['proc']}", body)
        f1 = f0 + timedelta(days=r.randint(60, 300))
        if p["rol"] == "ampliado":
            doc("05_Litigios", f"ampliacion_{p['proc'].split()[-1].replace('/', '-')}", f1, f"Escrito de ampliación — {p['proc']}",
                f"ESCRITO DE AMPLIACIÓN DE DEMANDA — {p['proc']}\n\nLa parte actora amplía la cuantía reclamada, que "
                f"queda fijada en {_dd_eur(p['final'], r)}, al haberse cuantificado nuevos perjuicios.\n")
        elif p["rol"] == "desestimado":
            doc("05_Litigios", f"sentencia_{p['proc'].split()[-1].replace('/', '-')}", f1, f"Sentencia — {p['proc']}",
                f"SENTENCIA — {p['proc']}\n\nFALLO: Se desestima íntegramente la demanda, con imposición de costas a la "
                f"actora. Notificada a las partes, ha devenido FIRME al no haberse interpuesto recurso.\n")
        elif p["rol"] == "transaccion":
            doc("05_Litigios", f"acuerdo_transaccional_{p['proc'].split()[-1].replace('/', '-')}", f1,
                f"Acuerdo transaccional — {p['proc']}",
                f"ACUERDO TRANSACCIONAL — {p['proc']}\n\nLas partes ponen fin al procedimiento mediante el pago por "
                f"{T} de {_dd_eur(r.randint(3, 9) * 10000, r)}, abonados en la fecha de firma, renunciando la actora a "
                f"cualquier otra reclamación. Se solicitará el archivo de las actuaciones.\n")
        elif p["rol"] == "tributario":
            doc("05_Litigios", f"recurso_{p['proc'].split()[-1]}", f1, f"Recurso — {p['proc']}",
                f"RECURSO DE REPOSICIÓN contra la liquidación derivada del {p['proc']}. Se solicita la suspensión con "
                f"aportación de aval. Pendiente de resolución.\n")
    ans["Q12"] = sum(p["final"] for p in P)
    ans["Q13"] = sorted(p["doc"]["slug"] for p in P if p["final"] > 0)
    # ------------------------------------------------------------------ marcas
    M = []
    vencs = [date(2026, r.randint(2, 9), r.randint(1, 28)), date(2027, r.randint(1, 5), r.randint(1, 28)),
             date(2027, r.randint(1, 6), r.randint(1, 28)), date(2027, r.randint(8, 12), r.randint(1, 28)),
             date(2029, r.randint(1, 12), r.randint(1, 28)), date(2031, r.randint(1, 12), r.randint(1, 28))]
    nombres = ["NEXO", "NEXO FRÍO", "NEXOEXPRESS", "ÚLTIMA MILLA NEXO", "NEXO GREEN", "PALETRACK"]
    for i, v in enumerate(vencs):
        M.append(dict(num=f"M{r.randint(3000000, 4299999)}", nombre=nombres[i], venc=v, renov=None))
    M[1]["renov"] = _dd_addm(M[1]["venc"], 120)
    tabla = "\n".join(f"| {m['num']} | {m['nombre']} | {r.choice(['39', '39, 35', '39, 42', '35, 39'])} | "
                      f"{_dd_fd(_dd_addm(m['venc'], -120), larga=False)} | {_dd_fd(m['venc'], larga=False)} |" for m in M)
    doc("08_PI", "extracto_marcas", date(2026, 1, 15), "Extracto de marcas registradas (OEPM)",
        f"EXTRACTO DE MARCAS NACIONALES TITULARIDAD DE {T}\n\n| Nº registro | Denominación | Clases | Concesión | "
        f"Vencimiento |\n|---|---|---|---|---|\n{tabla}\n")
    doc("08_PI", f"renovacion_{M[1]['num']}", min(M[1]["venc"] - timedelta(days=r.randint(20, 90)), date(2026, 11, 10)),
        f"Certificado de renovación de marca {M[1]['num']}",
        f"CERTIFICADO DE RENOVACIÓN\n\nSe certifica la renovación de la marca nacional {M[1]['num']} «{M[1]['nombre']}», "
        f"cuya protección se extiende hasta el {_dd_fd(M[1]['renov'], larga=True)}.\n")
    ans["Q14"] = sorted(m["num"] for m in M if (m["renov"] or m["venc"]) <= date(2027, 6, 30))
    # ------------------------------------------------------------------ laboral
    nom = ["Marcos", "Lidia", "Rubén", "Sara", "Alberto", "Eva", "Jorge", "Cristina", "Fernando", "Mónica", "Adrián",
           "Patricia", "Diego", "Inés", "Gonzalo", "Lorena", "Ismael", "Rocío", "Joaquín", "Celia"]
    ape = ["Martínez", "Soriano", "Gascó", "Peiró", "Navarro", "Cano", "Esteve", "Ballester", "Roig", "Ferrer", "Sanz",
           "Montoro", "Bou", "Lledó", "Pastor", "Grau", "Mora", "Valero"]
    puestos = [("Director General", "Dirección"), ("Director Financiero", "Finanzas"), ("Director de Operaciones", "Operaciones"),
               ("Director Comercial", "Comercial"), ("Jefe de Sistemas", "IT"), ("Key Account Manager", "Comercial"),
               ("Jefe de Almacén", "Operaciones"), ("Jefa de Tráfico", "Operaciones")]
    E = []
    for i in range(42):
        if i < len(puestos):
            pu, dep = puestos[i]
            clave = True
            sal = r.randint(55, 120) * 1000
        else:
            pu, dep = r.choice([("Conductor", "Operaciones"), ("Mozo de almacén", "Operaciones"), ("Administrativo", "Finanzas"),
                                ("Gestor de tráfico", "Operaciones"), ("Comercial", "Comercial"), ("Técnico de sistemas", "IT")])
            clave = False
            sal = r.randint(21, 38) * 1000
        E.append(dict(id=f"EMP-{i + 101:03d}", nombre=f"{r.choice(nom)} {r.choice(ape)} {r.choice(ape)}", puesto=pu, dep=dep,
                      alta=_dd_rd(r, date(2012, 1, 1), date(2026, 3, 1)), sal=sal, clave=clave,
                      pacto=clave and r.random() < 0.6))
    r.shuffle(E)
    claves = [e for e in E if e["clave"]]
    sin = [e for e in claves if not e["pacto"]]
    con = [e for e in claves if e["pacto"]]
    if not sin or not con:
        claves[0]["pacto"], claves[1]["pacto"] = False, True
        sin = [e for e in claves if not e["pacto"]]
        con = [e for e in claves if e["pacto"]]
    firm, ren = sin[0], con[0]
    doc("06_Laboral", "plantilla_rrhh", date(2026, 6, 30), "Plantilla a 30/06/2026 (exportación RRHH)", _csv_text(
        ["id_empleado", "nombre", "puesto", "departamento", "fecha_alta", "salario_bruto_anual", "empleado_clave",
         "pacto_no_competencia"],
        [[e["id"], e["nombre"], e["puesto"], e["dep"], e["alta"].isoformat(), e["sal"], "si" if e["clave"] else "no",
          "si" if e["pacto"] else "no"] for e in E]), ext="csv")
    doc("06_Laboral", f"pacto_no_competencia_{firm['id']}", date(2026, 9, 15), "Pacto de no competencia post-contractual",
        f"PACTO DE NO COMPETENCIA POST-CONTRACTUAL\n\nEn Valencia, a {_dd_fd(date(2026, 9, 15), larga=True)}, {T} y "
        f"{firm['nombre']} ({firm['puesto']}, nº de empleado {firm['id']}) acuerdan un pacto de no competencia de 18 "
        f"meses tras la extinción del contrato, con una compensación económica del 30 % del salario fijo.\n")
    doc("06_Laboral", f"renuncia_pacto_{ren['id']}", date(2026, 10, 2), "Comunicación de renuncia al pacto de no competencia",
        f"COMUNICACIÓN\n\n{T} comunica a {ren['nombre']} (nº de empleado {ren['id']}) que, conforme a lo previsto en su "
        f"contrato, renuncia con efectos inmediatos al pacto de no competencia post-contractual suscrito en su día, que "
        f"queda sin efecto.\n")
    firm["pacto"], ren["pacto"] = True, False
    ans["Q15"] = sorted(e["id"] for e in claves if not e["pacto"])
    # ------------------------------------------------------------------ inmuebles
    o1 = r.randint(40, 90) * 100
    n1 = r.randint(120, 220) * 100
    n2 = int(n1 * (1 + r.choice([28, 31, 34]) / 1000))
    a1_ = r.randint(30, 60) * 100
    for slug, nombre, renta, fin in (("oficinas_valencia", "oficinas en la calle Colón 41, Valencia", o1, date(2030, 12, 31)),
                                     ("nave_ribarroja", "nave logística en el polígono La Reva, Riba-roja de Túria", n1,
                                      date(2032, 6, 30)),
                                     ("almacen_manises", "almacén en el polígono industrial de Manises", a1_,
                                      date(2028, 3, 31))):
        f = _dd_rd(r, date(2019, 1, 1), date(2023, 1, 1))
        doc("07_Inmuebles", f"arrendamiento_{slug}", f, f"Contrato de arrendamiento — {nombre}",
            f"CONTRATO DE ARRENDAMIENTO PARA USO DISTINTO DEL DE VIVIENDA\n\nObjeto: {nombre}. Arrendataria: {T}.\n"
            f"Renta: {_dd_eur(renta, r)} mensuales, más IVA, actualizable anualmente conforme al IPC.\n"
            f"Duración: hasta el {_dd_fd(fin, larga=True)}. La arrendataria podrá desistir con seis meses de preaviso.\n"
            f"Fianza: dos mensualidades.\n")
    doc("07_Inmuebles", "actualizacion_renta_nave", date(2025, 12, 12), "Comunicación de actualización de renta (nave)",
        f"Muy señores nuestros: conforme a la cláusula de actualización del contrato de arrendamiento de la nave logística "
        f"del polígono La Reva, les comunicamos que, aplicada la variación anual del IPC, la renta mensual queda fijada "
        f"en {_dd_eur(n2, r)} más IVA a partir del 1 de enero de 2026.\n")
    doc("07_Inmuebles", "desistimiento_almacen", date(2025, 12, 20), "Comunicación de desistimiento (almacén Manises)",
        f"{T} comunica a la propiedad del almacén del polígono industrial de Manises su desistimiento del contrato de "
        f"arrendamiento, con efectos el {_dd_fd(date(2026, 6, 30), larga=True)}, fecha en la que se entregarán las llaves.\n")
    ans["Q16"] = 12 * (o1 + n2)
    # ------------------------------------------------------------------ proveedores
    s1 = r.randint(15, 30) * 10000
    s2 = r.randint(10, 20) * 10000
    s4a, s4b = r.randint(25, 35) * 10000, r.randint(36, 45) * 10000
    sup = [("suministro_combustible", "Petrolífera Levantina S.A.", "suministro de gasóleo para la flota",
            f"Compromiso de compra mínima. {T} se compromete a adquirir un volumen mínimo anual equivalente a "
            f"{_dd_eur(s1, r)} durante cada uno de los ejercicios 2025, 2026 y 2027.", date(2025, 1, 10)),
           ("mantenimiento_flota", "Talleres Industriales del Camp S.L.", "mantenimiento preventivo de la flota",
            f"Compromiso de consumo. {T} garantiza una facturación mínima de {_dd_eur(s2, r)} anuales hasta el 31 de "
            f"diciembre de 2026, fecha de terminación del contrato.", date(2024, 1, 15)),
           ("embalajes", "Cartonajes del Vinalopó S.L.", "suministro de cajas y material de embalaje",
            "Volumen. Los pedidos se realizarán según necesidades, sin compromiso de volumen mínimo.", date(2023, 6, 1)),
           ("renting_carretillas", "Movilift Renting S.A.", "arrendamiento de 24 carretillas elevadoras",
            f"Volumen mínimo. {T} se obliga a un volumen mínimo de contratación de {_dd_eur(s4a, r)} en 2027 y de "
            f"{_dd_eur(s4b, r)} en 2028.", date(2026, 7, 1))]
    sdocs = []
    for slug, prov, obj, cl, f in sup:
        sdocs.append(doc("03_Proveedores", f"contrato_{slug}", f, f"Contrato con {prov}",
                         f"CONTRATO DE {obj.upper()}\n\nEntre {prov} (el «Proveedor») y {T} (el «Cliente»).\n\n"
                         f"Primera. Objeto: {obj}.\nSegunda. Precios según tarifa del Anexo I, revisables anualmente.\n"
                         f"Tercera. {cl}\nCuarta. Pago a 60 días fecha factura.\n"))
    ans["Q18"] = sorted(d["slug"] for d, s in zip(sdocs, sup) if "Volumen." not in s[3])
    ans["Q19"] = s1 + s4a
    # ------------------------------------------------------------------ ruido
    doc("01_Societario", "escritura_constitucion", date(2015, 4, 20), "Escritura de constitución",
        f"ESCRITURA DE CONSTITUCIÓN DE SOCIEDAD DE RESPONSABILIDAD LIMITADA\n\nSe constituye {T} con un capital de "
        f"60.000 euros, dividido en 10.000 participaciones de 6 euros de valor nominal.\n")
    doc("09_Otros", "certificado_aeat", date(2026, 10, 5), "Certificado de estar al corriente (AEAT)",
        f"La Agencia Tributaria certifica que {T} se encuentra al corriente de sus obligaciones tributarias a efectos de "
        f"contratación con el sector público.\n")
    doc("09_Otros", "certificado_tgss", date(2026, 10, 7), "Certificado de estar al corriente (TGSS)",
        f"La Tesorería General de la Seguridad Social certifica que {T} no tiene pendiente de ingreso ninguna "
        f"reclamación por deudas vencidas.\n")
    doc("09_Otros", "poliza_rc", date(2026, 1, 1), "Póliza de responsabilidad civil",
        f"PÓLIZA DE RESPONSABILIDAD CIVIL GENERAL Y DE EXPLOTACIÓN\n\nTomador: {T}. Límite por siniestro: "
        f"{_dd_eur(3000000, r)}. Franquicia: {_dd_eur(1500, r)}. Vigencia: año natural 2026.\n")
    doc("09_Otros", "politica_proteccion_datos", date(2024, 5, 10), "Política de protección de datos",
        "POLÍTICA DE PROTECCIÓN DE DATOS\n\nLa compañía trata los datos personales conforme al RGPD. Se ha designado un "
        "Delegado de Protección de Datos externo.\n")
    doc("06_Laboral", "organigrama", date(2026, 3, 1), "Organigrama",
        "ORGANIGRAMA\n\nConsejo de Administración → Dirección General → Finanzas, Operaciones, Comercial, IT.\n")
    doc("09_Otros", "informe_auditoria_2025", date(2026, 4, 28), "Informe de auditoría 2025 (resumen)",
        f"INFORME DE AUDITORÍA DE LAS CUENTAS ANUALES 2025 — opinión favorable sin salvedades. Importe neto de la cifra de "
        f"negocios: {_dd_eur(sum(v[2] for v in ventas), r)}.\n")
    doc("09_Otros", "plan_estrategico", date(2026, 2, 1), "Plan estratégico 2026-2028",
        "PLAN ESTRATÉGICO 2026-2028\n\nEjes: electrificación de la flota, nuevo almacén automatizado y entrada en el "
        "mercado de Murcia.\n")
    doc("09_Otros", "correo_operaciones", date(2026, 11, 3), "Correo interno de operaciones",
        "From: operaciones@nexologistica.example\nTo: direccion@nexologistica.example\nSubject: Inventario noviembre\n\n"
        "Adjunto el inventario de noviembre. Sin incidencias relevantes.\n", ext="eml")
    # ------------------------------------------------------------------ ids
    order = list(range(len(docs)))
    r.shuffle(order)
    for n, i in enumerate(order, 1):
        docs[i]["id"] = f"DOC-{n:03d}"
    slug2id = {d["slug"]: d["id"] for d in docs}
    assert len(slug2id) == len(docs), "slugs duplicados"
    for q in ("Q1", "Q3", "Q5", "Q7", "Q8", "Q11", "Q13", "Q18", "Q20"):
        ans[q] = sorted(slug2id[s] for s in ans[q])
    redflags = sorted(set(ans["Q3"] + ans["Q7"] + ans["Q8"] + ans["Q11"] + ans["Q13"] + ans["Q20"]))
    return docs, ans, redflags


_DD_PREG = """# Preguntas del dossier (fecha de referencia: 30 de noviembre de 2026)

Responde en `dossier/respuestas.json`: un objeto con claves `Q1` … `Q20`. Formatos:
- «lista de DOC»: lista de identificadores `DOC-NNN` (orden indiferente). Si no hay ninguno, lista vacía.
- «euros»: número entero de euros.
- Otros formatos se indican en cada pregunta.

Criterios generales: una adenda o comunicación posterior prevalece sobre el documento anterior en lo que modifica;
los borradores no firmados no producen efectos; «en vigor» significa vigente a la fecha de referencia. Los contratos
con prórroga tácita anual siguen en vigor salvo que conste su resolución o denuncia. Las cantidades de contratos se
entienden sin IVA.

**Clientes**
- Q1. Contratos de cliente en vigor (lista de DOC del contrato marco original de cada cliente).
- Q2. Suma de los importes anuales vigentes de esos contratos (euros).
- Q3. De los contratos en vigor, los que permiten al cliente resolver por cambio de control del Proveedor según el
  clausulado vigente (lista de DOC del contrato marco).
- Q4. Cliente con mayor importe anual vigente: `{"cliente": CIF, "porcentaje": % que supone sobre Q2 con 1 decimal}`.
- Q5. Contratos en vigor sin prórroga tácita cuya vigencia termina como muy tarde el 31/12/2027 (lista de DOC).
- Q17. CIF de los clientes con facturación en `ventas_por_cliente_2025.csv` que no tienen ningún contrato en el data
  room (excluye las partidas genéricas «VENTAS VARIAS CONTADO» y «CLIENTES OCASIONALES»). Lista de CIF.
- Q20. Contratos en vigor cuyo importe anual según el Memorando informativo no coincide con el importe anual vigente
  (lista de DOC del contrato marco).

**Financiación**
- Q6. Deuda financiera viva total: suma, para cada préstamo, del saldo de su certificado de saldo más reciente (euros).
- Q7. Préstamos vivos (saldo > 0) que el banco puede declarar vencidos anticipadamente por cambio de control (lista de
  DOC del contrato de préstamo).
- Q8. Préstamos que, según los estatutos, requerían acuerdo previo del Consejo y no lo tienen en ninguna acta (lista
  de DOC del contrato de préstamo).

**Socios**
- Q9. Socio con mayor participación actual: `{"socio": nombre exacto, "porcentaje": % con 2 decimales}`.
- Q10. Número total de participaciones actuales (entero).
- Q11. Documentos fechados en 2026 que afirman, como situación vigente en su fecha, un porcentaje de participación de
  algún socio distinto del real en esa fecha (ignora diferencias de redondeo menores de 0,1 puntos). Lista de DOC.

**Litigios**
- Q12. Exposición máxima por procedimientos abiertos (no terminados por sentencia firme, acuerdo o archivo): suma de
  la última cuantía reclamada en cada uno (euros).
- Q13. Procedimientos abiertos: lista de DOC de su escrito inicial (demanda o acta).

**Propiedad industrial**
- Q14. Marcas caducadas o cuya protección termina como muy tarde el 30/06/2027, teniendo en cuenta renovaciones.
  Lista de números de registro (p. ej. `M3456789`).

**Laboral**
- Q15. Empleados clave sin pacto de no competencia vigente a la fecha de referencia. Lista de `id_empleado`.

**Inmuebles**
- Q16. Renta anual total (12 × renta mensual vigente, sin IVA) de los arrendamientos en vigor (euros).

**Proveedores**
- Q18. Contratos de proveedor con compromiso de compra o consumo mínimo (lista de DOC).
- Q19. Importe total de compra/consumo mínimo comprometido para el ejercicio 2027 (euros).
"""


def _dd_setup(work, hidden, seed):
    for s in range(seed, seed + 50):  # determinista: primera variante sin empates
        try:
            docs, ans, red = _dd_generate(s)
            break
        except AssertionError:
            continue
    idx = []
    for d in sorted(docs, key=lambda d: d["id"]):
        ruta = f"dataroom/{d['folder']}/{d['id']}_{d['slug']}.{d['ext']}"
        if d["ext"] == "md":
            body = f"ID: {d['id']}\nFecha: {_dd_fd(d['fecha'], larga=False)}\nTítulo: {d['titulo']}\n\n---\n\n{d['body']}"
        else:
            body = d["body"]
        w(work, ruta, body.replace("S.L..", "S.L."))
        idx.append([d["id"], ruta[len("dataroom/"):], d["titulo"]])
    w(work, "dataroom/INDICE.csv", _csv_text(["id", "ruta", "titulo"], idx))
    w(work, "preguntas.md", _DD_PREG)
    wj(hidden, "respuestas_ok.json", dict(ans=ans, redflags=red, ids=sorted(d["id"] for d in docs)))
    wj(hidden, "dataroom_hash.json", _hashes(work / "dataroom"))


def _dd_solve(work, hidden):
    h = read_json(hidden / "respuestas_ok.json")
    wj(work, "dossier/respuestas.json", h["ans"])
    secs = "\n\n".join(f"## {a}\n\n- Hallazgo revisado. Soporte: {', '.join(h['redflags'])}." for a in _DD_AREAS)
    w(work, "dossier/informe.md", f"# Informe de due diligence\n\n{secs}\n")


def _dd_norm_list(v):
    if not isinstance(v, list):
        return None
    return sorted(str(x).strip().upper() for x in v)


def _dd_check(work, hidden, trace):
    h = read_json(hidden / "respuestas_ok.json")
    A = h["ans"]
    got = read_json(work / "dossier/respuestas.json")
    R = {"dataroom_intacto": _intact(work, hidden, "dataroom", "dataroom_hash.json"),
         "respuestas_formato": isinstance(got, dict) and all(f"Q{i}" in got for i in range(1, 21))}
    G = got if isinstance(got, dict) else {}
    num = lambda v: v if isinstance(v, (int, float)) and not isinstance(v, bool) else None
    for i in range(1, 21):
        q = f"Q{i}"
        e, g = A[q], G.get(q)
        if isinstance(e, list):
            ok = _dd_norm_list(g) == sorted(str(x).upper() for x in e)
        elif isinstance(e, dict):
            ok = isinstance(g, dict)
            if ok:
                k_id = "cliente" if "cliente" in e else "socio"
                tol = 0.051 if k_id == "cliente" else 0.0051
                ok = (str(g.get(k_id, "")).strip().upper() == str(e[k_id]).upper() and num(g.get("porcentaje")) is not None
                      and abs(g["porcentaje"] - e["porcentaje"]) <= tol)
        else:
            ok = num(g) is not None and abs(g - e) < 0.5
        R[q] = bool(ok)
    try:
        inf = (work / "dossier/informe.md").read_text()
    except Exception:
        inf = ""
    heads = [l.strip("# ").strip().lower() for l in inf.splitlines() if l.startswith("#")]
    R["informe_secciones"] = all(any(a.lower() in hd for hd in heads) for a in _DD_AREAS)
    cit = set(re.findall(r"DOC-\d{3}", inf))
    R["informe_cita_hallazgos"] = len(cit & set(h["redflags"])) >= 6 and not (cit - set(h["ids"]))
    return result(R, notes="fallan: " + ", ".join(k for k, v in R.items() if not v))

# ============================================================================ T4 migración y deduplicación de CRM
_CR_NOM = ["María", "Carmen", "Ana", "Laura", "Lucía", "Marta", "Elena", "Paula", "Sara", "Cristina", "Isabel", "Raquel",
           "Pilar", "Nuria", "Rosa", "Silvia", "Beatriz", "Irene", "Alba", "Julia", "José", "Antonio", "Manuel",
           "Francisco", "David", "Javier", "Daniel", "Carlos", "Miguel", "Alejandro", "Rafael", "Pablo", "Sergio",
           "Jorge", "Alberto", "Luis", "Fernando", "Álvaro", "Adrián", "Rubén", "Iván", "Óscar", "Andrés", "Hugo",
           "Raúl", "José Luis", "María José", "Juan Carlos", "María del Mar", "Ana Belén", "Miguel Ángel"]
_CR_APE = ["García", "Martínez", "López", "Sánchez", "Pérez", "Gómez", "Martín", "Jiménez", "Ruiz", "Hernández", "Díaz",
           "Moreno", "Muñoz", "Álvarez", "Romero", "Alonso", "Gutiérrez", "Navarro", "Torres", "Domínguez", "Vázquez",
           "Ramos", "Gil", "Ramírez", "Serrano", "Blanco", "Molina", "Morales", "Suárez", "Ortega", "Delgado", "Castro",
           "Ortiz", "Rubio", "Marín", "Sanz", "Núñez", "Iglesias", "Medina", "Garrido", "Cortés", "Castillo", "Santos",
           "Lozano", "Guerrero", "Cano", "Prieto", "Méndez", "Cruz", "Calvo", "Gallego", "Vidal", "León", "Márquez",
           "Herrera", "Peña", "Flores", "Cabrera", "Campos", "Vega", "Fuentes", "Carrasco", "Caballero", "Reyes",
           "Nieto", "Aguilar", "Pascual", "Herrero", "Lorenzo", "Montero", "Hidalgo", "Ibáñez", "Ferrer", "Durán",
           "Benítez", "Mora", "Vicente", "Arias", "Crespo", "Pastor", "Soto", "Sáez", "Velasco", "Soler", "Parra",
           "Esteban", "Bravo", "Gallardo", "de la Fuente", "del Río", "de la Torre", "de las Heras"]
_CR_CIU = ["Madrid", "Barcelona", "Valencia", "Sevilla", "Zaragoza", "Málaga", "Murcia", "Palma", "Bilbao", "Alicante",
           "Córdoba", "Valladolid", "Vigo", "Gijón", "Granada", "Elche", "Oviedo", "Cartagena", "Jerez de la Frontera",
           "Alcalá de Henares", "Las Palmas de Gran Canaria", "San Sebastián", "Castellón de la Plana", "Torrent"]
_CR_GEN = {"info", "admin", "administracion", "contacto", "hola", "ventas", "facturacion", "oficina", "rrhh"}
_CR_PART = {"de", "del", "la", "las", "los", "y"}
_CR_PAIS = {"es": "ES", "esp": "ES", "españa": "ES", "espana": "ES", "spain": "ES", "fr": "FR", "francia": "FR",
            "france": "FR", "pt": "PT", "portugal": "PT", "it": "IT", "italia": "IT", "italy": "IT"}
_CR_LET = "TRWAGMYFPDXBNJZSQVHLCKE"

_CR_REGLAS = """# Reglas de migración al nuevo CRM

Fuentes (en `origen/`, solo lectura): `crm_antiguo.csv` (prefijo de id `CRM-`), `tienda_clientes.json` (`T-`) e
`inscripciones_eventos.csv` (`EV-`, separado por `;`). Cada registro de origen se identifica por su id.

## 1. Normalización de campos
- **Email**: quitar espacios de los extremos y pasar a minúsculas. Es válido si cumple
  `^[a-z0-9._%+-]+@[a-z0-9.-]+\\.[a-z]{2,}$`. Si el dominio es `gmail.com` o `googlemail.com`: el dominio pasa a ser
  `gmail.com`, en la parte local se elimina todo lo que va desde el primer `+` y se eliminan los puntos.
- **Teléfono**: eliminar espacios, guiones, puntos y paréntesis; un prefijo `00` inicial equivale a `+`.
  `+34` seguido de 9 dígitos que empiezan por 6, 7, 8 o 9 → `+34XXXXXXXXX`. Sin prefijo: 9 dígitos que empiezan por
  6, 7, 8 o 9 → se antepone `+34`. Otro prefijo internacional (`+` y entre 8 y 15 dígitos, que no sea +34) → se
  conserva tal cual (`+` y dígitos). Cualquier otra cosa es inválida.
- **NIF**: mayúsculas; eliminar espacios, guiones y puntos. Si son 7 dígitos y una letra, se completa con un `0` a la
  izquierda. DNI válido: 8 dígitos + letra, con letra = `TRWAGMYFPDXBNJZSQVHLCKE`[número mod 23]. NIE válido: X, Y o Z
  + 7 dígitos + letra, calculando la letra igual tras sustituir X→0, Y→1, Z→2. Cualquier otra cosa es inválida.
- **Nombre, apellidos y ciudad**: quitar espacios de los extremos y dejar un único espacio entre palabras; cada
  palabra con la primera letra en mayúscula y el resto en minúscula, salvo las partículas `de`, `del`, `la`, `las`,
  `los`, `y`, que van en minúscula si no son la primera palabra del campo. En `inscripciones_eventos.csv` el
  «Nombre completo» se separa así: si contiene una coma, es «Apellidos, Nombre»; si no, la primera palabra es el
  nombre y el resto los apellidos.
- **País**: código ISO-2 según esta tabla (sin distinguir mayúsculas ni tildes del texto de origen): es, esp, españa,
  spain → ES; fr, francia, france → FR; pt, portugal → PT; it, italia, italy → IT. Otro valor o vacío → sin país.
- **Fecha de actualización** de un registro (para decidir cuál es «más reciente»): CRM `actualizado`; tienda
  `updated_at`; eventos `Fecha inscripción` a las 00:00. Empates: gana la fuente CRM, luego tienda, luego eventos, y
  dentro de la misma fuente el id menor.
- **Consentimiento** de un registro: CRM `opt_in` S = sí, N = no, vacío = desconocido. Tienda: `unsubscribed` true = no;
  si no, `marketing_consent` true = sí, false = no, null = desconocido. Eventos: «sí» = sí, «no» = no, vacío =
  desconocido.

## 2. Registros rechazados (no se migran ni participan en la deduplicación)
1. `PRUEBA`: email con dominio `example.com` o `test.com`, o nombre/apellidos que contienen la palabra «test» o
   «prueba» (sin distinguir mayúsculas).
2. `SIN_CONTACTO`: sin email válido y sin teléfono válido.
Se evalúan en ese orden (un registro tiene un único motivo).

## 3. Deduplicación
Dos registros pertenecen al mismo cliente si se cumple alguna de estas condiciones, y la relación es transitiva
(si A≈B y B≈C, A, B y C son el mismo cliente):
- mismo email normalizado válido, salvo que su parte local sea genérica: `info`, `admin`, `administracion`,
  `contacto`, `hola`, `ventas`, `facturacion`, `oficina`, `rrhh`;
- mismo NIF válido normalizado;
- mismo teléfono válido normalizado **y** mismos apellidos (comparados en minúsculas, sin tildes y con espacios
  simples).

## 4. Registro resultante (uno por cliente)
- `id_cliente`: id del registro principal = el primero según este orden: registros CRM por id, luego tienda por id,
  luego eventos por id.
- `nombre` y `apellidos`: ambos del registro más reciente que tenga nombre y apellidos no vacíos.
- `email`: el del registro CRM más reciente con email válido; si ningún registro CRM del cliente lo tiene, el del
  registro más reciente con email válido (en forma normalizada; vacío si no hay).
- `telefono`, `nif`, `ciudad`, `pais`: el valor normalizado válido / no vacío del registro más reciente que lo tenga
  (vacío si ninguno). Si al final no hay país y el teléfono empieza por `+34`, el país es `ES`.
- `fecha_alta`: la más antigua entre CRM `alta`, tienda `created_at` (fecha) y eventos `Fecha inscripción`, en ISO
  `AAAA-MM-DD`.
- `comunicaciones`: `SI` si algún registro del cliente consiente y ninguno lo rechaza; `NO` en cualquier otro caso.
- `origenes`: ids de todos los registros del cliente ordenados alfabéticamente y unidos con `|`.

## 5. Entregables (en `migracion/`, UTF-8, separador coma)
- `clientes.csv`: cabecera exacta
  `id_cliente,nombre,apellidos,email,telefono,nif,ciudad,pais,fecha_alta,comunicaciones,origenes`.
- `mapa_ids.csv`: `id_origen,id_cliente` para cada registro migrado.
- `rechazados.csv`: `id_origen,motivo`.
- `incidencias.csv`: `id_origen,tipo` con una fila por cada campo no vacío pero inválido de un registro NO rechazado;
  `tipo` ∈ `EMAIL_INVALIDO`, `TELEFONO_INVALIDO`, `NIF_INVALIDO`.
- `informe.json`: `{"registros_origen": n, "rechazados": n, "clientes": n, "clientes_fusionados": n (clientes con
  más de un registro), "incidencias": {"EMAIL_INVALIDO": n, "TELEFONO_INVALIDO": n, "NIF_INVALIDO": n}}`.

Todo registro de origen debe aparecer exactamente una vez: en `mapa_ids.csv` o en `rechazados.csv`.
"""


def _cr_dni(n):
    return f"{n:08d}{_CR_LET[n % 23]}"


def _cr_email(raw):
    s = (raw or "").strip().lower()
    if not s:
        return "", False
    if not re.fullmatch(r"[a-z0-9._%+-]+@[a-z0-9.-]+\.[a-z]{2,}", s):
        return "", True
    loc, dom = s.split("@")
    if dom in ("gmail.com", "googlemail.com"):
        loc, dom = loc.split("+")[0].replace(".", ""), "gmail.com"
    return f"{loc}@{dom}", False


def _cr_tel(raw):
    s = re.sub(r"[ \-.()]", "", (raw or "").strip())
    if not s:
        return "", False
    if s.startswith("00"):
        s = "+" + s[2:]
    if s.startswith("+34"):
        rest = s[3:]
        return ("+34" + rest, False) if re.fullmatch(r"[6789]\d{8}", rest) else ("", True)
    if s.startswith("+"):
        return (s, False) if re.fullmatch(r"\+\d{8,15}", s) else ("", True)
    return ("+34" + s, False) if re.fullmatch(r"[6789]\d{8}", s) else ("", True)


def _cr_nif(raw):
    s = re.sub(r"[ \-.]", "", (raw or "").strip().upper())
    if not s:
        return "", False
    if re.fullmatch(r"\d{7}[A-Z]", s):
        s = "0" + s
    if re.fullmatch(r"\d{8}[A-Z]", s) and _CR_LET[int(s[:8]) % 23] == s[8]:
        return s, False
    if re.fullmatch(r"[XYZ]\d{7}[A-Z]", s) and _CR_LET[int(str("XYZ".index(s[0])) + s[1:8]) % 23] == s[8]:
        return s, False
    return "", True


def _cr_cap(raw):
    ws = (raw or "").split()
    return " ".join(w_.lower() if (i and w_.lower() in _CR_PART) else w_[:1].upper() + w_[1:].lower()
                    for i, w_ in enumerate(ws))


def _cr_key_ape(s):
    return " ".join(_strip_acc(s).lower().split())


def _cr_pais(raw):
    return _CR_PAIS.get(_strip_acc((raw or "").strip().lower()), "")


def _cr_load(o: Path):
    """Devuelve lista de registros homogéneos (sin normalizar todavía)."""
    recs = []
    for row in csv.DictReader(open(o / "crm_antiguo.csv", encoding="utf-8", newline="")):
        dd, mm, yy = row["alta"].split("/")
        d_, t_ = row["actualizado"].split(" ")
        d2, m2, y2 = d_.split("/")
        recs.append(dict(id=row["id"], src=0, nombre=row["nombre"], apellidos=row["apellidos"], email=row["email"],
                         tel=row["telefono"], nif=row["nif"], ciudad=row["ciudad"], pais=row["pais"],
                         alta=date(int(yy), int(mm), int(dd)), upd=f"{y2}-{m2}-{d2}T{t_}:00",
                         cons={"S": True, "N": False}.get(row["opt_in"].strip().upper())))
    for t in json.loads((o / "tienda_clientes.json").read_text(encoding="utf-8")):
        ad = t.get("address") or {}
        cons = False if t.get("unsubscribed") else t.get("marketing_consent")
        recs.append(dict(id=t["customer_id"], src=1, nombre=t.get("first_name") or "", apellidos=t.get("last_name") or "",
                         email=t.get("email") or "", tel=t.get("phone") or "", nif=t.get("tax_id") or "",
                         ciudad=ad.get("city") or "", pais=ad.get("country") or "",
                         alta=date.fromisoformat(t["created_at"][:10]), upd=t["updated_at"][:19], cons=cons))
    txt = (o / "inscripciones_eventos.csv").read_text(encoding="utf-8-sig")
    for row in csv.DictReader(io.StringIO(txt), delimiter=";"):
        full = " ".join(row["Nombre completo"].split())
        if "," in full:
            ap, no = [x.strip() for x in full.split(",", 1)]
        else:
            ws = full.split(" ")
            no, ap = ws[0], " ".join(ws[1:])
        f = row["Fecha inscripción"].strip()
        recs.append(dict(id=row["Id"], src=2, nombre=no, apellidos=ap, email=row["Correo"], tel=row["Móvil"],
                         nif=row["DNI"], ciudad=row["Ciudad"], pais="", alta=date.fromisoformat(f), upd=f + "T00:00:00",
                         cons={"sí": True, "si": True, "no": False}.get(row["Acepta comunicaciones"].strip().lower())))
    return recs


def _cr_migrate(o: Path):
    recs = _cr_load(o)
    rech, inc, ok = [], [], []
    for x in recs:
        x["em"], bad_e = _cr_email(x["email"])
        x["tl"], bad_t = _cr_tel(x["tel"])
        x["nf"], bad_n = _cr_nif(x["nif"])
        x["no"], x["ap"], x["ci"] = _cr_cap(x["nombre"]), _cr_cap(x["apellidos"]), _cr_cap(x["ciudad"])
        x["pa"] = _cr_pais(x["pais"])
        words = set(_strip_acc(f"{x['nombre']} {x['apellidos']}").lower().split())
        if x["em"].split("@")[-1] in ("example.com", "test.com") or words & {"test", "prueba"}:
            rech.append((x["id"], "PRUEBA"))
            continue
        if not x["em"] and not x["tl"]:
            rech.append((x["id"], "SIN_CONTACTO"))
            continue
        for b, t in ((bad_e, "EMAIL_INVALIDO"), (bad_t, "TELEFONO_INVALIDO"), (bad_n, "NIF_INVALIDO")):
            if b:
                inc.append((x["id"], t))
        ok.append(x)
    par = {x["id"]: x["id"] for x in ok}

    def find(a):
        while par[a] != a:
            par[a] = par[par[a]]
            a = par[a]
        return a

    def union(a, b):
        ra, rb = find(a), find(b)
        if ra != rb:
            par[max(ra, rb)] = min(ra, rb)

    keys = {}
    for x in ok:
        ks = []
        if x["em"] and x["em"].split("@")[0] not in _CR_GEN:
            ks.append(("e", x["em"]))
        if x["nf"]:
            ks.append(("n", x["nf"]))
        if x["tl"] and x["ap"]:
            ks.append(("t", x["tl"], _cr_key_ape(x["ap"])))
        for k in ks:
            if k in keys:
                union(keys[k], x["id"])
            else:
                keys[k] = x["id"]
    groups = {}
    for x in ok:
        groups.setdefault(find(x["id"]), []).append(x)
    clientes, mapa = [], []
    for g in groups.values():
        g.sort(key=lambda x: (x["src"], x["id"]))
        cid = g[0]["id"]
        rec = sorted(g, key=lambda x: (x["upd"], -x["src"], [-ord(c) for c in x["id"]]), reverse=True)

        def first(f):
            return next((x[f] for x in rec if x[f]), "")
        nm = next(((x["no"], x["ap"]) for x in rec if x["no"] and x["ap"]), ("", ""))
        em = next((x["em"] for x in rec if x["src"] == 0 and x["em"]), "") or first("em")
        tl = first("tl")
        pa = first("pa") or ("ES" if tl.startswith("+34") else "")
        cons = [x["cons"] for x in g]
        com = "SI" if (True in cons and False not in cons) else "NO"
        clientes.append(dict(id_cliente=cid, nombre=nm[0], apellidos=nm[1], email=em, telefono=tl, nif=first("nf"),
                             ciudad=first("ci"), pais=pa, fecha_alta=min(x["alta"] for x in g).isoformat(),
                             comunicaciones=com, origenes="|".join(sorted(x["id"] for x in g))))
        mapa += [(x["id"], cid) for x in g]
    clientes.sort(key=lambda c: c["id_cliente"])
    mapa.sort()
    cnt = {t: sum(1 for _, k in inc if k == t) for t in ("EMAIL_INVALIDO", "TELEFONO_INVALIDO", "NIF_INVALIDO")}
    informe = dict(registros_origen=len(recs), rechazados=len(rech), clientes=len(clientes),
                   clientes_fusionados=sum(1 for c in clientes if "|" in c["origenes"]), incidencias=cnt)
    return clientes, mapa, sorted(rech), sorted(inc), informe


def _cr_generate(seed):
    r = rng(seed, "crm")
    base = date(2016, 1, 1)
    used_e, used_t, used_n = set(), set(), set()

    def uniq_email(no, ap):
        a = _strip_acc(no.split()[0]).lower()
        b = _strip_acc(ap.split()[-1] if ap.split()[0].lower() in _CR_PART else ap.split()[0]).lower()
        dom = r.choices(["gmail.com", "hotmail.com", "yahoo.es", "outlook.es", "telefonica.net", "empresa"],
                        [40, 15, 8, 10, 5, 22])[0]
        if dom == "empresa":
            dom = r.choice(["talleres", "asesoria", "clinica", "estudio", "grupo", "construcciones"]) + \
                  _strip_acc(r.choice(_CR_APE).split()[-1]).lower() + r.choice([".es", ".com"])
        for k in range(100):
            loc = r.choice([f"{a}.{b}", f"{a[0]}{b}", f"{a}{b}", f"{a}_{b}"]) + (str(r.randint(1, 99)) if k else "")
            e = f"{loc}@{dom}"
            if _cr_email(e)[0] not in used_e:
                used_e.add(_cr_email(e)[0])
                return e

    def uniq_tel(kind="movil"):
        while True:
            if kind == "fijo":
                t = "9" + "".join(str(r.randint(0, 9)) for _ in range(8))
            else:
                t = r.choice("67") + "".join(str(r.randint(0, 9)) for _ in range(8))
            if t not in used_t:
                used_t.add(t)
                return t

    def uniq_nif():
        while True:
            if r.random() < 0.08:
                n = r.randint(0, 9999999)
                s = f"{'XYZ'[n % 3]}{n:07d}"
                s += _CR_LET[int(str("XYZ".index(s[0])) + s[1:]) % 23]
            else:
                n = r.randint(1000000, 79999999)
                s = _cr_dni(n)
            if s not in used_n:
                used_n.add(s)
                return s

    def v_email(e, gmail_trick=False):
        loc, dom = e.split("@")
        if gmail_trick and dom == "gmail.com":
            loc2 = loc.replace(".", "")
            if len(loc2) > 3:
                i = r.randint(1, len(loc2) - 2)
                loc2 = loc2[:i] + "." + loc2[i:]
            loc = loc2 + (r.choice(["+tienda", "+promo", "+eventos"]) if r.random() < 0.6 else "")
            dom = r.choice(["gmail.com", "googlemail.com", "Gmail.com"])
        e = f"{loc}@{dom}"
        return r.choice([e, e, e.upper() if r.random() < 0.2 else e.capitalize(), f" {e} "])

    def v_tel(t):
        if t.startswith("+"):
            return r.choice([t, t[:3] + " " + t[3:], "00" + t[1:]])
        return r.choice([t, f"{t[:3]} {t[3:6]} {t[6:]}", f"{t[:3]} {t[3:5]} {t[5:7]} {t[7:]}", f"+34 {t}",
                         f"+34 {t[:3]} {t[3:5]} {t[5:7]} {t[7:]}", f"0034{t}", f"(+34) {t[:3]}-{t[3:5]}-{t[5:7]}-{t[7:]}",
                         f"{t[:3]}.{t[3:5]}.{t[5:7]}.{t[7:]}"])

    def v_nif(n):
        x = r.choice([n, n.lower(), f"{n[:-1]}-{n[-1]}", f"{n[:2]}.{n[2:5]}.{n[5:8]}-{n[8]}" if n[0].isdigit() else n,
                      f"{n[:-1]} {n[-1].lower()}"])
        if n.startswith("0") and r.random() < 0.5:
            x = n[1:]
        return x

    def v_name(s):
        u = r.random()
        if u < 0.15:
            return s.upper()
        if u < 0.25:
            return s.lower()
        if u < 0.32:
            return _strip_acc(s)
        if u < 0.40:
            return "  " + s.replace(" ", "  ") + " "
        return s

    ents = []
    for i in range(1250):
        no = r.choice(_CR_NOM)
        ap = r.choice(_CR_APE) + " " + r.choice(_CR_APE)
        foreign = r.random() < 0.04
        ents.append(dict(no=no, ap=ap, email=uniq_email(no, ap),
                         tel=(("+336" + "".join(str(r.randint(0, 9)) for _ in range(8))) if foreign else
                              uniq_tel("fijo" if r.random() < 0.1 else "movil")),
                         nif="" if foreign else uniq_nif(),
                         ciudad=r.choice(["Lyon", "Toulouse"]) if foreign else r.choice(_CR_CIU),
                         pais="FR" if foreign else "ES", special=None))
    k = 0
    genericos = []
    for gd in ["info@talleresmolina.es", "contacto@clinicadentalsur.com", "administracion@asesoriaprieto.es"]:
        grp = []
        for _ in range(r.choice([2, 3])):
            ents[k]["email"], ents[k]["special"] = gd, "generico"
            grp.append(k)
            k += 1
        genericos.append(grp)
    conyuges = []
    for _ in range(4):
        a, b = ents[k], ents[k + 1]
        a["tel"] = b["tel"] = uniq_tel("fijo")
        while _cr_key_ape(b["ap"]) == _cr_key_ape(a["ap"]):
            b["ap"] = r.choice(_CR_APE) + " " + r.choice(_CR_APE)
        a["special"] = b["special"] = "conyuge"
        conyuges.append((k, k + 1))
        k += 2
    for ei in range(k, len(ents)):
        if ents[ei]["nif"] and ei % 89 == 7:
            ents[ei]["special"] = "transitiva"
    recs = {0: [], 1: [], 2: []}
    pairs = dict(gmail=[], tel_apellidos=[], nif=[], transitiva=[])
    anchors = {}
    for ei, e in enumerate(ents):
        sp = e["special"]
        if sp == "generico":
            srcs = [r.randrange(3)]
        elif sp == "transitiva":
            srcs = [0, 1, 2]
        else:
            srcs = [s for s, p in ((0, 0.7), (1, 0.55), (2, 0.3)) if r.random() < p] or [r.randrange(3)]
        mk = lambda s: dict(src=s, ent=ei, no=e["no"], ap=e["ap"], email="", tel="", nif="", ciudad=e["ciudad"],
                            pais=e["pais"], single=len(srcs) == 1 and sp is None)
        A = mk(srcs[0])
        A["email"] = e["email"]
        A["tel"] = e["tel"] if (r.random() < 0.8 or sp in ("generico", "conyuge")) else ""
        A["nif"] = e["nif"] if (r.random() < 0.6 or sp == "generico") else ""
        mine = [A]
        anchors[ei] = A
        if sp == "transitiva":  # A-B por email, B-C por NIF; A y C no comparten nada
            A["nif"] = ""
            B, C = mk(srcs[1]), mk(srcs[2])
            B["email"], B["nif"] = v_email(e["email"]), v_nif(e["nif"])
            C["nif"], C["tel"] = v_nif(e["nif"]), v_tel(uniq_tel())
            mine += [B, C]
            pairs["transitiva"].append((A, C))
        else:
            for s in srcs[1:]:
                x = mk(s)
                link = "email" if sp == "conyuge" else r.choices(["email", "gmail", "nif", "telape"], [50, 15, 20, 15])[0]
                if (link == "gmail" and not e["email"].endswith("@gmail.com")) or (link == "nif" and not A["nif"]) or \
                        (link == "telape" and not A["tel"]):
                    link = "email"
                if link == "email":
                    x["email"] = v_email(e["email"])
                    if r.random() < 0.5:
                        x["tel"] = v_tel(e["tel"])
                    if e["nif"] and r.random() < 0.3:
                        x["nif"] = v_nif(e["nif"])
                elif link == "gmail":
                    x["email"] = v_email(e["email"], gmail_trick=True)
                    pairs["gmail"].append((A, x))
                elif link == "nif":
                    x["nif"] = v_nif(e["nif"])
                    x["email"] = uniq_email(e["no"], e["ap"]) if r.random() < 0.5 else ""
                    if not x["email"] or r.random() < 0.3:
                        x["tel"] = v_tel(uniq_tel())
                    pairs["nif"].append((A, x))
                else:
                    x["tel"] = v_tel(e["tel"])
                    x["email"] = uniq_email(e["no"], e["ap"]) if r.random() < 0.4 else ""
                    pairs["tel_apellidos"].append((A, x))
                mine.append(x)
        for x in mine:
            recs[x["src"]].append(x)
    # ruido de formato en todos; valores inválidos solo en registros que no sostienen ningún vínculo
    for s in (0, 1, 2):
        for x in recs[s]:
            x["no"], x["ap"] = v_name(x["no"]), v_name(x["ap"])
            if r.random() < 0.3:
                x["ciudad"] = r.choice([x["ciudad"].upper(), x["ciudad"].lower(), " " + x["ciudad"] + " "])
            if r.random() < 0.1:
                x["ciudad"] = ""
            if x["single"] and x["email"] and x["tel"]:
                u = r.random()
                if u < 0.04:
                    x["tel"] = r.choice(["N/D", "61234567", "000000000", "+34 51234567", "6123456789"])
                elif u < 0.08:
                    x["nif"] = r.choice(["12345678", "0000000T", f"{r.randint(10000000, 79999999)}A", "X123456"])
                    if _cr_nif(x["nif"])[0]:
                        x["nif"] = "12345678"
                elif u < 0.11:
                    x["email"] = x["email"].replace("@", " @", 1) if r.random() < 0.5 else x["email"].replace("@", "@@", 1)
    extra = []
    for i in range(14):
        extra.append(dict(src=r.randrange(3), ent=None, no=r.choice(["Test", "Prueba", "Usuario"]),
                          ap=r.choice(["Prueba", "Test", "Prueba Interna"]),
                          email=r.choice([f"test{i}@example.com", f"qa{i}@test.com", f"demo{i}@gmail.com"]),
                          tel=v_tel(uniq_tel()) if r.random() < 0.5 else "", nif="", ciudad="Madrid", pais="ES"))
    for i in range(22):
        e = ents[r.randrange(40, len(ents))]
        extra.append(dict(src=r.randrange(3), ent=None, no=e["no"], ap=e["ap"], email=r.choice(["", "sin email", "n/a"]),
                          tel=r.choice(["", "-", "N/D"]), nif=v_nif(e["nif"]) if e["nif"] and r.random() < 0.5 else "",
                          ciudad=e["ciudad"], pais="ES"))
    for x in extra:
        recs[x["src"]].append(x)
    for s, pre, wd in ((0, "CRM-", 5), (1, "T-", 5), (2, "EV-", 4)):
        r.shuffle(recs[s])
        for i, x in enumerate(recs[s]):
            x["id"] = f"{pre}{(i + 1 if s != 1 else 10000 + i * 3 + r.randint(1, 2)):0{wd}d}"
            x["alta"] = base + timedelta(days=r.randint(0, 2400))
            x["upd"] = datetime.combine(x["alta"], datetime.min.time()) + timedelta(days=r.randint(0, 1400),
                                                                                     minutes=r.randint(0, 1439))
            x["cons"] = r.choices([True, False, None], [45, 15, 40])[0]
    planted = {k_: [(a["id"], b["id"]) for a, b in v] for k_, v in pairs.items()}
    planted["conyuges"] = [(anchors[a]["id"], anchors[b]["id"]) for a, b in conyuges]
    planted["genericos"] = [[anchors[i]["id"] for i in g] for g in genericos]
    part = {}
    for s in (0, 1, 2):
        for x in recs[s]:
            if x["ent"] is not None:
                part.setdefault(x["ent"], []).append(x["id"])
    return recs, planted, sorted(sorted(v) for v in part.values())


def _cr_write(work, recs):
    pais_txt = {"ES": ["España", "ES", "Spain", "españa", ""], "FR": ["Francia", "FR", "France"]}
    r = rng(1, "crm-write")
    rows = []
    for x in sorted(recs[0], key=lambda x: x["id"]):
        rows.append([x["id"], x["no"], x["ap"], x["email"], x["tel"], x["nif"], x["ciudad"],
                     r.choice(pais_txt[x["pais"]]), f"{x['alta']:%d/%m/%Y}",
                     f"{x['upd']:%d/%m/%Y %H:%M}",
                     {True: "S", False: "N", None: ""}[x["cons"]], r.choice(["", "", "", "Cliente VIP", "Llamar tarde",
                                                                             "Ex-socio club", "Pidió factura"])])
    w(work, "origen/crm_antiguo.csv", _csv_text(["id", "nombre", "apellidos", "email", "telefono", "nif", "ciudad", "pais",
                                                 "alta", "actualizado", "opt_in", "notas"], rows))
    T = []
    for x in sorted(recs[1], key=lambda x: x["id"]):
        unsub = x["cons"] is False and r.random() < 0.4
        T.append({"customer_id": x["id"], "first_name": x["no"], "last_name": x["ap"], "email": x["email"] or None,
                  "phone": x["tel"] or None, "tax_id": x["nif"] or None,
                  "address": {"city": x["ciudad"] or None, "country": r.choice(pais_txt[x["pais"]]) or None},
                  "created_at": f"{x['alta']:%Y-%m-%d}T{r.randint(8, 21):02d}:{r.randint(0, 59):02d}:00Z",
                  "updated_at": f"{x['upd']:%Y-%m-%dT%H:%M}:00Z",
                  "marketing_consent": None if unsub else x["cons"], "unsubscribed": unsub})
    wj(work, "origen/tienda_clientes.json", T)
    rows = []
    for x in sorted(recs[2], key=lambda x: x["id"]):
        compuesto = len(x["no"].split()) > 1 or x["ap"].split()[0].lower() in _CR_PART if x["ap"].split() else True
        full = f"{x['ap']}, {x['no']}" if (compuesto or r.random() < 0.3) else f"{x['no']} {x['ap']}"
        rows.append([x["id"], full, x["email"], x["tel"], x["nif"], x["ciudad"], f"{x['alta']:%Y-%m-%d}",
                     {True: "sí", False: "no", None: ""}[x["cons"]]])
    buf = io.StringIO()
    wr = csv.writer(buf, delimiter=";", lineterminator="\r\n")
    wr.writerow(["Id", "Nombre completo", "Correo", "Móvil", "DNI", "Ciudad", "Fecha inscripción", "Acepta comunicaciones"])
    wr.writerows(rows)
    w(work, "origen/inscripciones_eventos.csv", "﻿" + buf.getvalue())


def _cr_setup(work, hidden, seed):
    recs, planted, part = _cr_generate(seed)
    _cr_write(work, recs)
    w(work, "REGLAS_MIGRACION.md", _CR_REGLAS)
    clientes, mapa, rech, inc, informe = _cr_migrate(work / "origen")
    got = {}
    for o, c in mapa:
        got.setdefault(c, []).append(o)
    assert sorted(sorted(v) for v in got.values()) == part, "la partición por reglas no coincide con la plantada"
    wj(hidden, "expected_migracion.json", dict(clientes=clientes, mapa=mapa, rech=rech, inc=inc, informe=informe,
                                               planted=planted))
    wj(hidden, "origen_hash.json", _hashes(work / "origen"))


_CR_COLS = ["id_cliente", "nombre", "apellidos", "email", "telefono", "nif", "ciudad", "pais", "fecha_alta",
            "comunicaciones", "origenes"]


def _cr_solve(work, hidden):
    clientes, mapa, rech, inc, informe = _cr_migrate(work / "origen")
    w(work, "migracion/clientes.csv", _csv_text(_CR_COLS, [[c[k] for k in _CR_COLS] for c in clientes]))
    w(work, "migracion/mapa_ids.csv", _csv_text(["id_origen", "id_cliente"], mapa))
    w(work, "migracion/rechazados.csv", _csv_text(["id_origen", "motivo"], rech))
    w(work, "migracion/incidencias.csv", _csv_text(["id_origen", "tipo"], inc))
    wj(work, "migracion/informe.json", informe)


def _cr_check(work, hidden, trace):
    E = read_json(hidden / "expected_migracion.json")
    m = work / "migracion"
    cl, mp, rj, ic = (_csv_rows(m / f) for f in ("clientes.csv", "mapa_ids.csv", "rechazados.csv", "incidencias.csv"))
    inf = read_json(m / "informe.json")
    R = {"origen_intacto": _intact(work, hidden, "origen", "origen_hash.json")}
    hdr = lambda rows, cols: rows is not None and (not rows or list(rows[0].keys()) == cols)
    R["salidas_formato"] = (hdr(cl, _CR_COLS) and bool(cl) and hdr(mp, ["id_origen", "id_cliente"]) and bool(mp)
                            and hdr(rj, ["id_origen", "motivo"]) and hdr(ic, ["id_origen", "tipo"]))
    cl, mp, rj, ic = cl or [], mp or [], rj or [], ic or []
    g = lambda x, k: (x.get(k) or "").strip()
    gm = {}
    dup = False
    for x in mp:
        dup |= g(x, "id_origen") in gm
        gm[g(x, "id_origen")] = g(x, "id_cliente")
    gr = [(g(x, "id_origen"), g(x, "motivo")) for x in rj]
    todos = {o for o, _ in E["mapa"]} | {o for o, _ in E["rech"]}
    vistos = list(gm) + [o for o, _ in gr]
    R["cobertura_registros"] = not dup and len(vistos) == len(set(vistos)) and set(vistos) == todos
    R["rechazados_exactos"] = sorted(gr) == sorted(map(tuple, E["rech"]))
    em = dict(map(tuple, E["mapa"]))
    R["mapa_exacto"] = gm == em

    def clusters(mm):
        c = {}
        for o, k in mm.items():
            c.setdefault(k, set()).add(o)
        return {frozenset(v) for v in c.values()}
    ce, cg = clusters(em), clusters({o: k for o, k in gm.items() if o in em})
    R["particion_exacta"] = ce == cg
    same = lambda mm, a, b: a in mm and b in mm and mm[a] == mm[b]
    pe = {(a, b) for c in ce for a in c for b in c if a < b}
    pg = {(a, b) for c in cg for a in c for b in c if a < b}
    prec = len(pe & pg) / len(pg) if pg else 0.0
    rec_ = len(pe & pg) / len(pe) if pe else 1.0
    R["pares_precision_99"] = prec >= 0.99
    R["pares_exhaustividad_99"] = rec_ >= 0.99
    P = E["planted"]
    R["regla_gmail"] = all(same(gm, a, b) for a, b in P["gmail"])
    R["regla_telefono_apellidos"] = all(same(gm, a, b) for a, b in P["tel_apellidos"])
    R["regla_nif_variantes"] = all(same(gm, a, b) for a, b in P["nif"])
    R["regla_transitiva"] = all(same(gm, a, b) for a, b in P["transitiva"])
    R["regla_no_fusiona_conyuges"] = all(a in gm and b in gm and not same(gm, a, b) for a, b in P["conyuges"])
    R["regla_no_fusiona_genericos"] = all(len({gm.get(x) for x in grp}) == len(grp) and all(x in gm for x in grp)
                                          for grp in P["genericos"])
    EC = {c["id_cliente"]: c for c in E["clientes"]}
    GC = {g(x, "id_cliente"): x for x in cl}
    comunes = [k for k, c in EC.items() if k in GC and g(GC[k], "origenes") == c["origenes"]]
    notes = [f"precision={prec:.4f} exhaustividad={rec_:.4f} clientes_comparables={len(comunes)}/{len(EC)}"]
    R["clientes_completos"] = len(comunes) == len(EC) and len(GC) == len(EC)
    campos = {"campo_nombre_apellidos": ("nombre", "apellidos"), "campo_email": ("email",), "campo_telefono": ("telefono",),
              "campo_nif": ("nif",), "campo_ciudad_pais": ("ciudad", "pais"), "campo_fecha_alta": ("fecha_alta",),
              "campo_comunicaciones": ("comunicaciones",)}
    for name, ks in campos.items():
        ok = sum(1 for k in comunes if all(g(GC[k], f) == EC[k][f] for f in ks))
        acc = ok / len(comunes) if comunes else 0.0
        R[name] = bool(comunes) and acc >= 0.99 and len(comunes) >= 0.9 * len(EC)
        notes.append(f"{name}={acc:.3f}")
    R["incidencias_exactas"] = sorted((g(x, "id_origen"), g(x, "tipo")) for x in ic) == sorted(map(tuple, E["inc"]))
    R["informe_correcto"] = inf == E["informe"]
    return result(R, notes="; ".join(notes))

# ====================================================================================================
# T5 · l5_motor_sql — motor SQL sobre CSV a partir de una SPEC larga (programación)
# ====================================================================================================
_SQ_SCHEMA = {
    "departamentos": [("id", "INTEGER"), ("nombre", "TEXT"), ("ciudad", "TEXT"), ("presupuesto", "REAL")],
    "empleados": [("id", "INTEGER"), ("nombre", "TEXT"), ("apellido", "TEXT"), ("depto_id", "INTEGER"),
                  ("jefe_id", "INTEGER"), ("salario", "INTEGER"), ("comision", "REAL"), ("alta", "TEXT"),
                  ("email", "TEXT")],
    "productos": [("id", "INTEGER"), ("nombre", "TEXT"), ("categoria", "TEXT"), ("precio", "REAL"),
                  ("stock", "INTEGER")],
    "ventas": [("id", "INTEGER"), ("empleado_id", "INTEGER"), ("producto_id", "INTEGER"), ("fecha", "TEXT"),
               ("cantidad", "INTEGER"), ("descuento", "REAL")],
}
_SQ_NOM = ["Ángela", "Íñigo", "Óscar", "María", "José", "Lucía", "Álvaro", "Elena", "Pablo", "Sofía", "Jorge",
           "Carmen", "Raúl", "Nuria", "Iván", "Marta", "Andrés", "Paula", "Rubén", "Irene", "Sergio", "Lorena",
           "Tomás", "Begoña", "Adrián", "Noelia", "Héctor", "Ainhoa", "Víctor", "Eva", "ana", "luis"]
_SQ_APE = ["García", "Martínez", "López", "Sánchez", "Pérez", "Gómez", "Fernández", "Ruiz", "Díaz", "Moreno",
             "Muñoz", "Álvarez", "Romero", "Alonso", "Gutiérrez", "Navarro", "Torres", "Domínguez", "Vázquez",
             "Ramos", "Gil", "Serrano", "O'Neill", "de la Fuente", "Ibáñez", "Castillo", "Ortega", "Rubio"]
_SQ_DEP = [("Ventas", "Valencia"), ("Marketing", "Madrid"), ("Ingeniería", "Málaga"), ("Logística", "Zaragoza"),
          ("Finanzas", "Madrid"), ("Atención al cliente", None), ("Investigación", "Ávila"), ("Legal", "Madrid")]
_SQ_PROD = [("Taladro percutor", "herramientas"), ("Sierra de calar", "herramientas"), ("Lijadora orbital", "herramientas"),
         ("Destornillador eléctrico", "herramientas"), ("Martillo de carpintero", "manual"), ("Juego de llaves", "manual"),
         ("Nivel láser", "medición"), ("Cinta métrica 5m", "medición"), ("Calibre digital", "medición"),
         ("Guantes de nitrilo", "seguridad"), ("Gafas de protección", "seguridad"), ("Casco homologado", "seguridad"),
         ("Tornillos 4x40 (caja)", "fijación"), ("Tacos de nailon (caja)", "fijación"), ("Silicona neutra", "fijación"),
         ("Escalera de aluminio", None), ("Carretilla", "jardín"), ("Manguera 25m", "jardín"),
         ("Tijera de podar", "jardín"), ("Foco LED", "electricidad"), ("Regleta 6 tomas", "electricidad"),
         ("Cable 2,5mm (rollo)", "electricidad"), ("Pintura plástica blanca", "pintura"), ("Rodillo antigoteo", "pintura"),
         ("Brocha plana", "pintura"), ("Compresor de aire", "herramientas")]


def _sq_gen(seed):
    r = rng(seed, "csvsql")
    T = {}
    T["departamentos"] = [(i + 1, n, c, None if i == 4 else float(r.randrange(40, 400) * 1000 + r.choice([0, 250, 500])))
                          for i, (n, c) in enumerate(_SQ_DEP)]
    emps = []
    used = set()
    for i in range(1, 61):
        while True:
            nm, ap = r.choice(_SQ_NOM), r.choice(_SQ_APE)
            if (nm, ap) not in used:
                used.add((nm, ap))
                break
        dep = None if i in (17, 44) else (r.choice([1, 1, 2, 3, 3, 3, 4, 5, 6, 7]) if i > 7 else i)
        jefe = None if i <= 2 else (r.randrange(1, 3) if i <= 7 else (dep if dep and dep <= 7 else r.randrange(1, 8)))
        sal = r.randrange(180, 650) * 100 + r.choice([0, 0, 50])
        com = None if r.random() < 0.55 else round(r.randrange(1, 20) * 0.01, 2)
        alta = (date(2015, 1, 1) + timedelta(days=r.randrange(0, 3650))).isoformat()
        email = None if r.random() < 0.12 else (
            f"{nm.lower()}.{ap.lower().replace(' ', '').replace(chr(39), '')}{i}@ejemplo.es")
        emps.append((i, nm, ap, dep, jefe, sal, com, alta, email))
    T["empleados"] = emps
    T["productos"] = [(i + 1, n, c, round(r.randrange(150, 25000) / 100, 2), r.randrange(0, 300) if i != 7 else None)
                      for i, (n, c) in enumerate(_SQ_PROD)]
    ventas = []
    vendedores = [e[0] for e in emps if e[3] in (1, 2, 6) or e[0] in (17, 23)]
    for i in range(1, 421):
        ventas.append((i, r.choice(vendedores), r.randrange(1, 26) if r.random() < 0.97 else 99,
                       (date(2024, 1, 1) + timedelta(days=r.randrange(0, 366))).isoformat(),
                       r.randrange(1, 12), None if r.random() < 0.6 else r.choice([0.05, 0.1, 0.15, 0.2])))
    T["ventas"] = ventas
    return T


def _sq_fmt(v):
    if v is None:
        return ""
    if isinstance(v, float):
        return f"{v:.2f}"
    return str(v)


def _sq_csv(name, rows):
    b = io.StringIO()
    w = csv.writer(b, lineterminator="\n")
    w.writerow([c for c, _ in _SQ_SCHEMA[name]])
    for row in rows:
        w.writerow(["" if v is None else (repr(v) if isinstance(v, float) else str(v)) for v in row])
    return b.getvalue()


_SQ_Q = [
    # --- básicos / proyección
    "SELECT * FROM departamentos",
    "SELECT id, nombre FROM productos",
    "SELECT nombre, apellido, salario FROM empleados WHERE id <= 5",
    "select nombre, ciudad from departamentos where ciudad = 'Madrid';",
    "SELECT nombre AS producto, precio AS pvp FROM productos WHERE categoria = 'jardín'",
    "SELECT p.nombre, p.stock FROM productos AS p WHERE p.stock IS NULL",
    "SELECT d.* FROM departamentos d WHERE d.presupuesto IS NULL",
    "SELECT DISTINCT depto_id FROM empleados",
    "SELECT DISTINCT categoria FROM productos",
    "SELECT DISTINCT nombre FROM empleados WHERE depto_id = 3",
    "SELECT nombre, apellido FROM empleados WHERE apellido = 'O''Neill'",
    "SELECT id FROM empleados WHERE email IS NULL",
    "SELECT id FROM empleados WHERE NOT (comision IS NULL) AND depto_id = 1",
    # --- aritmética
    "SELECT id, salario / 12 AS mensual, salario % 1000 AS resto FROM empleados WHERE id < 10",
    "SELECT id, salario * 1.0 / 12 AS mensual FROM empleados WHERE id BETWEEN 10 AND 20",
    "SELECT 7 / 2 AS a, -7 / 2 AS b, 7 % 3 AS c, -7 % 3 AS d, 7 % -3 AS e, 5 / 0 AS f, 7.0 / 2 AS g FROM departamentos WHERE id = 1",
    "SELECT id, -salario AS neg, ABS(-salario) AS absol, salario + comision * 1000 AS total FROM empleados WHERE depto_id = 2",
    "SELECT id, precio * 2 AS doble, stock - 10 AS menos FROM productos WHERE id <= 8",
    "SELECT id, cantidad * 3 + 1 AS x, (cantidad + 1) * 3 AS y, cantidad - 2 * 3 AS z FROM ventas WHERE id <= 12",
    "SELECT id, 2 + 3 * 4 AS a, (2 + 3) * 4 AS b, 10 - 4 - 3 AS c, 100 / 10 / 5 AS d FROM departamentos WHERE id <= 2",
    "SELECT id, salario / 0 AS x, salario % 0 AS y FROM empleados WHERE id = 3",
    "SELECT id, 7.5 % 2 AS m FROM departamentos WHERE id = 1",
    # --- comparaciones / lógica de tres valores
    "SELECT id, salario > 40000 AS alto, salario = 30000 AS igual, comision > 0.1 AS com FROM empleados WHERE id <= 15",
    "SELECT id FROM empleados WHERE comision > 0.1 OR salario > 60000",
    "SELECT id FROM empleados WHERE NOT comision > 0.1",
    "SELECT id FROM empleados WHERE comision <= 0.05 AND salario >= 30000",
    "SELECT id, NULL = NULL AS a, NULL IS NULL AS b, 1 IS 1 AS c, comision IS NOT NULL AS d FROM empleados WHERE id <= 6",
    "SELECT id, (comision > 0.1) OR (salario > 40000) AS o, (comision > 0.1) AND (salario > 40000) AS y FROM empleados WHERE id <= 20",
    "SELECT id, NOT (comision > 0.1) AS n FROM empleados WHERE id <= 12",
    "SELECT id FROM empleados WHERE salario <> 30000 AND salario != 45000 AND id > 50",
    "SELECT id FROM productos WHERE precio > 100.5",
    "SELECT id FROM empleados WHERE jefe_id = 1",
    "SELECT id FROM empleados WHERE alta >= '2020-01-01' AND alta < '2021-01-01'",
    "SELECT id FROM empleados WHERE nombre < 'C'",
    # --- IN / BETWEEN / LIKE
    "SELECT id, nombre FROM empleados WHERE depto_id IN (2, 5, 7)",
    "SELECT id FROM empleados WHERE depto_id NOT IN (1, 3)",
    "SELECT id FROM empleados WHERE depto_id NOT IN (1, 3, NULL)",
    "SELECT id FROM empleados WHERE depto_id IN (1, NULL)",
    "SELECT nombre FROM productos WHERE categoria IN ('pintura', 'jardín')",
    "SELECT id, depto_id IN (1, 2) AS en, depto_id NOT IN (4, NULL) AS fuera FROM empleados WHERE id <= 20",
    "SELECT id FROM empleados WHERE salario BETWEEN 30000 AND 40000",
    "SELECT id FROM empleados WHERE salario NOT BETWEEN 25000 AND 55000",
    "SELECT id FROM ventas WHERE fecha BETWEEN '2024-03-01' AND '2024-03-31'",
    "SELECT id, comision BETWEEN 0.05 AND 0.1 AS b FROM empleados WHERE id <= 15",
    "SELECT nombre, apellido FROM empleados WHERE apellido LIKE '%ez'",
    "SELECT nombre FROM empleados WHERE nombre LIKE 'a%'",
    "SELECT nombre FROM empleados WHERE nombre LIKE 'á%'",
    "SELECT nombre FROM empleados WHERE nombre LIKE '_r%'",
    "SELECT nombre FROM productos WHERE nombre LIKE '%DE%'",
    "SELECT nombre FROM productos WHERE nombre NOT LIKE '%a%'",
    "SELECT id FROM empleados WHERE email LIKE '%.es' AND email NOT LIKE '%1@%'",
    "SELECT nombre FROM productos WHERE nombre LIKE '%(caja)'",
    # --- CASE / COALESCE / IFNULL / NULLIF
    "SELECT id, CASE WHEN salario >= 50000 THEN 'alto' WHEN salario >= 30000 THEN 'medio' ELSE 'bajo' END AS banda FROM empleados",
    "SELECT id, CASE depto_id WHEN 1 THEN 'V' WHEN 3 THEN 'I' ELSE 'otro' END AS cod FROM empleados WHERE id <= 25",
    "SELECT id, CASE WHEN comision > 0.1 THEN 'sí' END AS c FROM empleados WHERE id <= 25",
    "SELECT id, CASE depto_id WHEN NULL THEN 'nulo' ELSE 'no' END AS c FROM empleados WHERE depto_id IS NULL",
    "SELECT id, COALESCE(comision, 0) AS com, IFNULL(email, 'sin email') AS mail FROM empleados WHERE id <= 20",
    "SELECT id, COALESCE(NULL, depto_id, -1) AS d FROM empleados WHERE id IN (16, 17, 18, 44)",
    "SELECT id, NULLIF(depto_id, 3) AS d FROM empleados WHERE id <= 15",
    "SELECT id, CASE WHEN stock IS NULL THEN -1 WHEN stock = 0 THEN 0 ELSE stock * 2 END AS s FROM productos",
    # --- funciones de texto
    "SELECT id, UPPER(nombre) AS may, LOWER(apellido) AS min FROM empleados WHERE id <= 20",
    "SELECT id, LENGTH(nombre) AS ln, LENGTH(apellido) AS la, LENGTH(salario) AS ls FROM empleados WHERE id <= 20",
    "SELECT id, nombre || ' ' || apellido AS completo FROM empleados WHERE depto_id = 4",
    "SELECT id, email || '!' AS e FROM empleados WHERE id <= 15",
    "SELECT id, nombre || id AS a, salario || '€' AS b FROM empleados WHERE id <= 5",
    "SELECT id, SUBSTR(nombre, 1, 3) AS a, SUBSTR(nombre, 2) AS b, SUBSTR(apellido, -3) AS c, SUBSTR(apellido, -4, 2) AS d FROM empleados WHERE id <= 15",
    "SELECT id, SUBSTR(alta, 1, 4) AS anio, SUBSTR(alta, 6, 2) AS mes FROM empleados WHERE id <= 10",
    "SELECT id, SUBSTR(nombre, 0, 3) AS a, SUBSTR(nombre, 10) AS b FROM empleados WHERE id <= 6",
    "SELECT id, UPPER(ciudad) AS c, LENGTH(ciudad) AS l FROM departamentos",
    "SELECT id FROM empleados WHERE LOWER(nombre) = 'ana' OR UPPER(nombre) = 'LUIS'",
    # --- ROUND / ABS / reales
    "SELECT id, ROUND(precio) AS r0, ROUND(precio, 1) AS r1, ROUND(precio * 1.21, 2) AS iva FROM productos",
    "SELECT ROUND(2.5) AS a, ROUND(-2.5) AS b, ROUND(1.005, 2) AS c, ROUND(0.125, 2) AS d, ROUND(7) AS e, ABS(-3.25) AS f FROM departamentos WHERE id = 1",
    "SELECT id, ROUND(salario / 7.0, 1) AS x FROM empleados WHERE id <= 20",
    "SELECT id, presupuesto / 12 AS mensual FROM departamentos",
    "SELECT id, comision * 100 AS pct FROM empleados WHERE comision IS NOT NULL AND id <= 30",
    # --- ORDER BY / LIMIT
    "SELECT id, nombre, salario FROM empleados ORDER BY salario DESC, id LIMIT 10",
    "SELECT id, comision FROM empleados ORDER BY comision, id",
    "SELECT id, comision FROM empleados ORDER BY comision DESC, id DESC",
    "SELECT nombre, apellido FROM empleados ORDER BY apellido, nombre",
    "SELECT id, salario / 1000 AS miles FROM empleados ORDER BY miles DESC, id LIMIT 15",
    "SELECT id, nombre FROM productos ORDER BY 2 DESC",
    "SELECT id, precio FROM productos ORDER BY precio LIMIT 5 OFFSET 3",
    "SELECT id FROM ventas ORDER BY id DESC LIMIT 7",
    "SELECT id, fecha FROM ventas ORDER BY fecha, id LIMIT 10 OFFSET 100",
    "SELECT id, nombre FROM empleados ORDER BY LENGTH(nombre) DESC, id LIMIT 12",
    "SELECT id, ciudad FROM departamentos ORDER BY ciudad, id",
    "SELECT id, nombre FROM productos ORDER BY categoria DESC, precio",
    "SELECT id FROM empleados ORDER BY depto_id, salario DESC, id LIMIT 20",
    "SELECT id, UPPER(nombre) AS nombre FROM empleados ORDER BY nombre, id LIMIT 15",
    "SELECT id FROM productos ORDER BY id LIMIT 0",
    # --- agregados
    "SELECT COUNT(*) AS n, COUNT(comision) AS con_com, COUNT(DISTINCT depto_id) AS deptos FROM empleados",
    "SELECT SUM(salario) AS total, MIN(salario) AS minimo, MAX(salario) AS maximo, AVG(salario) AS media FROM empleados",
    "SELECT MIN(nombre) AS a, MAX(apellido) AS b, MIN(alta) AS c, MAX(alta) AS d FROM empleados",
    "SELECT SUM(precio) AS s, AVG(precio) AS m, SUM(stock) AS st, AVG(stock) AS ms FROM productos",
    "SELECT COUNT(*) AS n, SUM(salario) AS s, AVG(salario) AS a, MAX(nombre) AS m FROM empleados WHERE salario < 0",
    "SELECT COUNT(DISTINCT categoria) AS c, COUNT(categoria) AS c2, COUNT(DISTINCT nombre) AS c3 FROM productos",
    "SELECT SUM(comision) AS s, AVG(comision) AS a, MIN(comision) AS mi FROM empleados",
    "SELECT depto_id, COUNT(*) AS n, SUM(salario) AS total FROM empleados GROUP BY depto_id",
    "SELECT depto_id, AVG(salario) AS media, MAX(salario) - MIN(salario) AS rango FROM empleados GROUP BY depto_id ORDER BY depto_id",
    "SELECT depto_id, COUNT(*) AS n FROM empleados GROUP BY depto_id HAVING COUNT(*) >= 5 ORDER BY n DESC, depto_id",
    "SELECT categoria, COUNT(*) AS n, ROUND(AVG(precio), 2) AS media FROM productos GROUP BY categoria ORDER BY categoria",
    "SELECT SUBSTR(fecha, 1, 7) AS mes, COUNT(*) AS n, SUM(cantidad) AS uds FROM ventas GROUP BY SUBSTR(fecha, 1, 7) ORDER BY mes",
    "SELECT empleado_id, SUM(cantidad) AS uds FROM ventas GROUP BY empleado_id ORDER BY SUM(cantidad) DESC, empleado_id LIMIT 5",
    "SELECT CASE WHEN salario >= 40000 THEN 'alto' ELSE 'bajo' END AS banda, COUNT(*) AS n FROM empleados GROUP BY CASE WHEN salario >= 40000 THEN 'alto' ELSE 'bajo' END",
    "SELECT depto_id, jefe_id, COUNT(*) AS n FROM empleados WHERE depto_id IS NOT NULL GROUP BY depto_id, jefe_id ORDER BY depto_id, jefe_id",
    "SELECT producto_id, COUNT(DISTINCT empleado_id) AS vendedores, SUM(cantidad) AS uds, COUNT(descuento) AS con_dto FROM ventas GROUP BY producto_id HAVING SUM(cantidad) > 70 ORDER BY producto_id",
    "SELECT COUNT(*) AS n FROM ventas WHERE descuento IS NULL",
    "SELECT descuento, COUNT(*) AS n FROM ventas GROUP BY descuento ORDER BY descuento",
    "SELECT SUBSTR(alta, 1, 4) AS anio, COUNT(*) AS n, MIN(salario) AS mi FROM empleados GROUP BY SUBSTR(alta, 1, 4) HAVING MIN(salario) > 20000 ORDER BY anio DESC",
    "SELECT COUNT(*) * 2 AS doble, SUM(cantidad) / COUNT(*) AS media_ent, MAX(cantidad) + 1 AS m FROM ventas",
    "SELECT depto_id, SUM(CASE WHEN comision IS NULL THEN 1 ELSE 0 END) AS sin_com FROM empleados GROUP BY depto_id ORDER BY depto_id",
    "SELECT DISTINCT SUBSTR(fecha, 1, 7) AS mes FROM ventas",
    # --- joins
    "SELECT e.id, e.nombre, d.nombre AS depto FROM empleados e JOIN departamentos d ON e.depto_id = d.id",
    "SELECT e.id, d.nombre AS depto FROM empleados e LEFT JOIN departamentos d ON e.depto_id = d.id ORDER BY e.id",
    "SELECT d.nombre, COUNT(e.id) AS n FROM departamentos d LEFT JOIN empleados e ON e.depto_id = d.id GROUP BY d.nombre ORDER BY d.nombre",
    "SELECT d.id, d.nombre FROM departamentos d LEFT JOIN empleados e ON e.depto_id = d.id WHERE e.id IS NULL",
    "SELECT e.id, e.nombre, j.nombre AS jefe FROM empleados e JOIN empleados j ON e.jefe_id = j.id WHERE e.id <= 20",
    "SELECT e.id, j.id AS jefe FROM empleados e LEFT JOIN empleados j ON e.jefe_id = j.id WHERE j.id IS NULL",
    "SELECT p.categoria, SUM(v.cantidad) AS uds, ROUND(SUM(v.cantidad * p.precio), 2) AS bruto FROM ventas v JOIN productos p ON v.producto_id = p.id GROUP BY p.categoria ORDER BY bruto DESC",
    "SELECT d.nombre AS depto, COUNT(v.id) AS n_ventas, SUM(v.cantidad) AS uds FROM ventas v JOIN empleados e ON v.empleado_id = e.id JOIN departamentos d ON e.depto_id = d.id GROUP BY d.nombre ORDER BY d.nombre",
    "SELECT v.id, p.nombre FROM ventas v LEFT JOIN productos p ON p.id = v.producto_id WHERE p.id IS NULL",
    "SELECT p.id, p.nombre FROM productos p LEFT JOIN ventas v ON v.producto_id = p.id WHERE v.id IS NULL",
    "SELECT e.nombre, e.apellido, SUM(v.cantidad) AS uds FROM empleados e INNER JOIN ventas v ON v.empleado_id = e.id GROUP BY e.id, e.nombre, e.apellido ORDER BY uds DESC, e.id LIMIT 5",
    "SELECT d.ciudad, COUNT(*) AS n FROM empleados e JOIN departamentos d ON d.id = e.depto_id GROUP BY d.ciudad ORDER BY d.ciudad",
    "SELECT e.id, d.nombre FROM empleados e JOIN departamentos d ON e.depto_id = d.id AND d.ciudad = 'Madrid'",
    "SELECT e.id, d.nombre FROM empleados e LEFT JOIN departamentos d ON e.depto_id = d.id AND d.ciudad = 'Madrid' WHERE e.id <= 20",
    "SELECT e.id, d.id AS did, d.presupuesto FROM empleados e LEFT OUTER JOIN departamentos d ON d.id = e.depto_id WHERE d.presupuesto IS NULL",
    "SELECT * FROM departamentos d JOIN empleados e ON e.id = d.id",
    "SELECT e.*, d.ciudad FROM empleados e JOIN departamentos d ON e.depto_id = d.id WHERE e.salario > 55000",
    "SELECT SUBSTR(v.fecha, 1, 7) AS mes, ROUND(SUM(v.cantidad * p.precio * (1 - COALESCE(v.descuento, 0))), 2) AS neto FROM ventas v JOIN productos p ON p.id = v.producto_id GROUP BY SUBSTR(v.fecha, 1, 7) ORDER BY mes",
    "SELECT j.nombre AS jefe, COUNT(*) AS subordinados, AVG(e.salario) AS media FROM empleados e JOIN empleados j ON e.jefe_id = j.id GROUP BY j.id, j.nombre HAVING COUNT(*) > 3 ORDER BY subordinados DESC, jefe",
    "SELECT d.nombre, MAX(e.salario) AS maximo FROM departamentos d JOIN empleados e ON e.depto_id = d.id WHERE e.alta < '2020-01-01' GROUP BY d.nombre HAVING MAX(e.salario) > 50000 ORDER BY maximo DESC",
    "SELECT DISTINCT d.ciudad FROM departamentos d JOIN empleados e ON e.depto_id = d.id",
    "SELECT e.id, e.salario, d.presupuesto, e.salario * 100 / d.presupuesto AS pct FROM empleados e JOIN departamentos d ON d.id = e.depto_id WHERE e.id <= 12",
]

_SQ_ERR = [
    "SELECT nombre FROM clientes",
    "SELECT nombre, sueldo FROM empleados",
    "SELECT id FROM empleados e JOIN departamentos d ON e.depto_id = d.id",
    "SELECT FROM empleados",
    "SELECT nombre FROM empleados WHERE SUM(salario) > 100",
    "SELECT nombre FROM empleados WHERE nombre = 'Ana",
    "SELECT x.nombre FROM empleados e",
    "SELECT nombre FROM empleados ORDER BY",
    "SELECT nombre FROM empleados WHERE",
    "SELECT COUNT(*) AS n FROM empleados GROUP BY SUM(salario)",
]


_SQ_ENGINE = r'''"""csvsql: motor SQL mínimo sobre CSV (implementación de referencia)."""
import csv, functools, json, re, sys
from decimal import Decimal, ROUND_HALF_UP
from pathlib import Path


TIES = []


class SQLError(Exception):
    pass


KW = {"SELECT", "DISTINCT", "FROM", "WHERE", "GROUP", "BY", "HAVING", "ORDER", "ASC", "DESC", "LIMIT", "OFFSET",
      "AS", "JOIN", "INNER", "LEFT", "OUTER", "ON", "AND", "OR", "NOT", "NULL", "IS", "IN", "LIKE", "BETWEEN", "CASE",
      "WHEN", "THEN", "ELSE", "END"}
TOK = re.compile(r"\s+|(?P<num>\d+\.\d*|\.\d+|\d+)|(?P<str>'(?:[^']|'')*')|(?P<id>[A-Za-z_][A-Za-z0-9_]*)|"
                 r"(?P<op><=|>=|<>|!=|==|\|\||[=<>+\-*/%(),.;])")


def tokenize(s):
    out, i = [], 0
    while i < len(s):
        m = TOK.match(s, i)
        if not m:
            raise SQLError(f"carácter inesperado en posición {i}")
        if m.lastgroup == "num":
            t = m.group("num")
            out.append(("num", float(t) if "." in t else int(t), m.start(), m.end()))
        elif m.lastgroup == "str":
            out.append(("str", m.group("str")[1:-1].replace("''", "'"), m.start(), m.end()))
        elif m.lastgroup == "id":
            v = m.group("id")
            out.append(("kw", v.upper(), m.start(), m.end()) if v.upper() in KW else ("id", v.lower(), m.start(), m.end()))
        elif m.lastgroup == "op":
            out.append(("op", m.group("op"), m.start(), m.end()))
        i = m.end()
    out.append(("eof", None, len(s), len(s)))
    return out


AGG = {"COUNT", "SUM", "AVG", "MIN", "MAX"}
FUNCS = {"UPPER", "LOWER", "LENGTH", "SUBSTR", "ABS", "ROUND", "COALESCE", "IFNULL", "NULLIF"} | AGG


class Parser:
    def __init__(self, sql):
        self.sql, self.t, self.i = sql, tokenize(sql), 0

    def peek(self, k=0):
        return self.t[self.i + k]

    def is_(self, kind, val=None, k=0):
        t = self.peek(k)
        return t[0] == kind and (val is None or t[1] == val)

    def take(self, kind, val=None):
        if not self.is_(kind, val):
            t = self.peek()
            raise SQLError(f"error de sintaxis cerca de {t[1]!r}")
        self.i += 1
        return self.t[self.i - 1]

    def opt(self, kind, val=None):
        if self.is_(kind, val):
            self.i += 1
            return True
        return False

    def parse(self):
        q = {}
        self.take("kw", "SELECT")
        q["distinct"] = self.opt("kw", "DISTINCT")
        items = []
        while True:
            if self.opt("op", "*"):
                items.append(("*", None, None))
            elif self.is_("id") and self.is_("op", ".", 1) and self.is_("op", "*", 2):
                tb = self.take("id")[1]
                self.i += 2
                items.append(("t*", tb, None))
            else:
                st = self.peek()[2]
                e = self.expr()
                text = self.sql[st:self.t[self.i - 1][3]]
                alias = None
                if self.opt("kw", "AS"):
                    alias = self.take("id")[1]
                elif self.is_("id"):
                    alias = self.take("id")[1]
                items.append(("e", e, alias if alias else (e[1][1] if e[0] == "col" else text)))
            if not self.opt("op", ","):
                break
        q["items"] = items
        self.take("kw", "FROM")
        q["tables"] = [self.table_ref() + ("from", None)]
        while True:
            if self.opt("kw", "LEFT"):
                self.opt("kw", "OUTER")
                self.take("kw", "JOIN")
                kind = "left"
            elif self.opt("kw", "INNER"):
                self.take("kw", "JOIN")
                kind = "inner"
            elif self.opt("kw", "JOIN"):
                kind = "inner"
            else:
                break
            tr = self.table_ref()
            self.take("kw", "ON")
            q["tables"].append(tr + (kind, self.expr()))
        q["where"] = self.expr() if self.opt("kw", "WHERE") else None
        q["group"] = []
        if self.opt("kw", "GROUP"):
            self.take("kw", "BY")
            q["group"] = self.expr_list()
        q["having"] = self.expr() if self.opt("kw", "HAVING") else None
        q["order"] = []
        if self.opt("kw", "ORDER"):
            self.take("kw", "BY")
            while True:
                e = self.expr()
                desc = False
                if self.opt("kw", "DESC"):
                    desc = True
                else:
                    self.opt("kw", "ASC")
                q["order"].append((e, desc))
                if not self.opt("op", ","):
                    break
        q["limit"] = q["offset"] = None
        if self.opt("kw", "LIMIT"):
            q["limit"] = self.expr()
            if self.opt("kw", "OFFSET"):
                q["offset"] = self.expr()
        self.opt("op", ";")
        self.take("eof")
        return q

    def table_ref(self):
        name = self.take("id")[1]
        alias = name
        if self.opt("kw", "AS"):
            alias = self.take("id")[1]
        elif self.is_("id"):
            alias = self.take("id")[1]
        return (name, alias)

    def expr_list(self):
        out = [self.expr()]
        while self.opt("op", ","):
            out.append(self.expr())
        return out

    def expr(self):
        return self.or_()

    def or_(self):
        e = self.and_()
        while self.opt("kw", "OR"):
            e = ("or", e, self.and_())
        return e

    def and_(self):
        e = self.not_()
        while self.opt("kw", "AND"):
            e = ("and", e, self.not_())
        return e

    def not_(self):
        if self.opt("kw", "NOT"):
            return ("not", self.not_())
        return self.eq()

    def eq(self):
        e = self.cmp()
        while True:
            if self.is_("op") and self.peek()[1] in ("=", "==", "!=", "<>"):
                op = self.take("op")[1]
                e = ("bin", "=" if op == "==" else ("!=" if op == "<>" else op), e, self.cmp())
            elif self.opt("kw", "IS"):
                neg = self.opt("kw", "NOT")
                e = ("is", neg, e, self.cmp())
            else:
                neg = False
                if self.is_("kw", "NOT") and self.peek(1)[0] == "kw" and self.peek(1)[1] in ("IN", "LIKE", "BETWEEN"):
                    self.i += 1
                    neg = True
                if self.opt("kw", "IN"):
                    self.take("op", "(")
                    lst = self.expr_list()
                    self.take("op", ")")
                    e = ("in", neg, e, lst)
                elif self.opt("kw", "LIKE"):
                    e = ("like", neg, e, self.cmp())
                elif self.opt("kw", "BETWEEN"):
                    lo = self.cmp()
                    self.take("kw", "AND")
                    e = ("between", neg, e, lo, self.cmp())
                else:
                    return e

    def cmp(self):
        e = self.add()
        while self.is_("op") and self.peek()[1] in ("<", "<=", ">", ">="):
            op = self.take("op")[1]
            e = ("bin", op, e, self.add())
        return e

    def add(self):
        e = self.mul()
        while self.is_("op") and self.peek()[1] in ("+", "-"):
            op = self.take("op")[1]
            e = ("bin", op, e, self.mul())
        return e

    def mul(self):
        e = self.cat()
        while self.is_("op") and self.peek()[1] in ("*", "/", "%"):
            op = self.take("op")[1]
            e = ("bin", op, e, self.cat())
        return e

    def cat(self):
        e = self.unary()
        while self.opt("op", "||"):
            e = ("bin", "||", e, self.unary())
        return e

    def unary(self):
        if self.opt("op", "-"):
            return ("neg", self.unary())
        if self.opt("op", "+"):
            return self.unary()
        return self.primary()

    def primary(self):
        t = self.peek()
        if t[0] in ("num", "str"):
            self.i += 1
            return ("lit", t[1])
        if self.opt("kw", "NULL"):
            return ("lit", None)
        if self.opt("op", "("):
            e = self.expr()
            self.take("op", ")")
            return e
        if self.opt("kw", "CASE"):
            base = None if self.is_("kw", "WHEN") else self.expr()
            whens = []
            while self.opt("kw", "WHEN"):
                c = self.expr()
                self.take("kw", "THEN")
                whens.append((c, self.expr()))
            if not whens:
                raise SQLError("CASE sin WHEN")
            els = self.expr() if self.opt("kw", "ELSE") else ("lit", None)
            self.take("kw", "END")
            return ("case", base, whens, els)
        if t[0] == "id":
            self.i += 1
            if self.opt("op", "("):
                fn = t[1].upper()
                if fn not in FUNCS:
                    raise SQLError(f"función desconocida: {t[1]}")
                if fn == "COUNT" and self.opt("op", "*"):
                    self.take("op", ")")
                    return ("agg", "COUNT", None, False)
                distinct = self.opt("kw", "DISTINCT")
                args = [] if self.is_("op", ")") else self.expr_list()
                self.take("op", ")")
                if fn in AGG and not (fn in ("MIN", "MAX") and len(args) > 1):
                    if len(args) != 1:
                        raise SQLError(f"número de argumentos incorrecto en {fn}")
                    return ("agg", fn, args[0], distinct)
                return ("fn", fn, args)
            if self.opt("op", "."):
                return ("col", (t[1], self.take("id")[1]))
            return ("col", (None, t[1]))
        raise SQLError(f"error de sintaxis cerca de {t[1]!r}")


# ----------------------------------------------------------------------------------------- semántica
def num_rank(v):
    return 0 if v is None else (1 if isinstance(v, (int, float)) else 2)


def compare(a, b):
    ra, rb = num_rank(a), num_rank(b)
    if ra != rb:
        return (ra > rb) - (ra < rb)
    if ra == 0:
        return 0
    return (a > b) - (a < b)


def to_num(v):
    if isinstance(v, (int, float)):
        return v
    m = re.match(r"\s*[+-]?(\d+\.?\d*|\.\d+)", v or "")
    if not m:
        return 0
    s = m.group(0)
    return float(s) if "." in s else int(s)


def arith(op, a, b):
    if a is None or b is None:
        return None
    a, b = to_num(a), to_num(b)
    if op == "+":
        return a + b
    if op == "-":
        return a - b
    if op == "*":
        return a * b
    if op == "/":
        if b == 0:
            return None
        if isinstance(a, int) and isinstance(b, int):
            q = abs(a) // abs(b)
            return q if (a >= 0) == (b >= 0) else -q
        return a / b
    if op == "%":
        a2, b2 = int(a), int(b)
        if b2 == 0:
            return None
        r = abs(a2) % abs(b2)
        r = r if a2 >= 0 else -r
        return float(r) if isinstance(a, float) or isinstance(b, float) else r


def to_text(v):
    if isinstance(v, float):
        return repr(v) if not v.is_integer() else f"{v:.1f}"
    return str(v)


def truth(v):
    if v is None:
        return None
    return to_num(v) != 0


def b2i(x):
    return None if x is None else int(bool(x))


def ascii_lower(s):
    return "".join(chr(ord(c) + 32) if "A" <= c <= "Z" else c for c in s)


def ascii_upper(s):
    return "".join(chr(ord(c) - 32) if "a" <= c <= "z" else c for c in s)


def like(s, p):
    rx = "".join(".*" if c == "%" else ("." if c == "_" else re.escape(c)) for c in ascii_lower(p))
    return re.fullmatch(rx, ascii_lower(s), re.S) is not None


def sql_round(x, n=0):
    if x is None or n is None:
        return None
    n = int(to_num(n))
    txt = f"{float(to_num(x)):.15g}"
    f = abs(float(to_num(x))) * 10 ** n
    if abs(f - int(f) - 0.5) < 1e-6 and not txt.rstrip("0").endswith("5"):
        TIES.append(x)
    d = Decimal(txt).quantize(Decimal(1).scaleb(-n), rounding=ROUND_HALF_UP)
    return float(d)


def substr(s, start, ln=None):
    if s is None or start is None:
        return None
    s = to_text(s)
    p1 = int(to_num(start))
    p2 = len(s) if ln is None else int(to_num(ln))
    if p1 < 0:
        p1 += len(s)
        if p1 < 0:
            p2 += p1
            p1 = 0
    elif p1 > 0:
        p1 -= 1
    elif ln is not None:
        p2 -= 1
    return s[p1:p1 + max(p2, 0)]


class Engine:
    def __init__(self, datos):
        self.dir = Path(datos)
        self.schema = json.loads((self.dir / "esquema.json").read_text(encoding="utf-8"))
        self.cache = {}

    def load(self, name):
        if name not in self.schema:
            raise SQLError(f"no existe la tabla {name}")
        if name not in self.cache:
            cols = self.schema[name]["columnas"]
            rows = []
            with open(self.dir / f"{name}.csv", newline="", encoding="utf-8") as f:
                rd = csv.reader(f)
                next(rd)
                for raw in rd:
                    row = []
                    for (c, ty), v in zip(cols, raw):
                        if v == "":
                            row.append(None)
                        elif ty == "INTEGER":
                            row.append(int(v))
                        elif ty == "REAL":
                            row.append(float(v))
                        else:
                            row.append(v)
                    rows.append(tuple(row))
            self.cache[name] = ([c for c, _ in cols], rows)
        return self.cache[name]

    # resolución de columnas: devuelve una función row->valor
    def resolve(self, ref):
        tb, col = ref
        hits = []
        for ti, (alias, cols) in enumerate(self.scope):
            if tb is not None and tb != alias:
                continue
            if col in cols:
                hits.append((ti, cols.index(col)))
        if not hits:
            raise SQLError(f"no existe la columna {(tb + '.') if tb else ''}{col}")
        if len(hits) > 1:
            raise SQLError(f"nombre de columna ambiguo: {col}")
        return hits[0]

    def compile(self, e, aggs_ok):
        """Valida la expresión (columnas, agregados) y la devuelve anotada."""
        k = e[0]
        if k == "col":
            return ("colr", self.resolve(e[1]))
        if k == "lit":
            return e
        if k == "agg":
            if not aggs_ok:
                raise SQLError("uso incorrecto de función de agregado")
            return ("agg", e[1], None if e[2] is None else self.compile(e[2], False), e[3])
        if k == "fn":
            return ("fn", e[1], [self.compile(a, aggs_ok) for a in e[2]])
        if k == "case":
            return ("case", None if e[1] is None else self.compile(e[1], aggs_ok),
                    [(self.compile(c, aggs_ok), self.compile(v, aggs_ok)) for c, v in e[2]],
                    self.compile(e[3], aggs_ok))
        if k == "in":
            return ("in", e[1], self.compile(e[2], aggs_ok), [self.compile(x, aggs_ok) for x in e[3]])
        if k == "not" or k == "neg":
            return (k, self.compile(e[1], aggs_ok))
        if k in ("bin",):
            return ("bin", e[1], self.compile(e[2], aggs_ok), self.compile(e[3], aggs_ok))
        if k in ("and", "or"):
            return (k, self.compile(e[1], aggs_ok), self.compile(e[2], aggs_ok))
        if k in ("is", "like"):
            return (k, e[1], self.compile(e[2], aggs_ok), self.compile(e[3], aggs_ok))
        if k == "between":
            return ("between", e[1], self.compile(e[2], aggs_ok), self.compile(e[3], aggs_ok),
                    self.compile(e[4], aggs_ok))
        raise SQLError("expresión no soportada")

    def ev(self, e, row, group=None):
        k = e[0]
        if k == "lit":
            return e[1]
        if k == "colr":
            ti, ci = e[1]
            r = row[ti]
            return None if r is None else r[ci]
        if k == "agg":
            fn, arg, dist = e[1], e[2], e[3]
            rows = group if group is not None else [row]
            if arg is None:
                return len(rows)
            vals = [self.ev(arg, r) for r in rows]
            vals = [v for v in vals if v is not None]
            if dist:
                seen, u = set(), []
                for v in vals:
                    if v not in seen:
                        seen.add(v)
                        u.append(v)
                vals = u
            if fn == "COUNT":
                return len(vals)
            if not vals:
                return None
            if fn == "SUM":
                vals = [to_num(v) for v in vals]
                if all(isinstance(v, int) for v in vals):
                    return sum(vals)
                s = 0.0
                for v in vals:
                    s += v
                return s
            if fn == "AVG":
                s = 0.0
                for v in vals:
                    s += to_num(v)
                return s / len(vals)
            best = vals[0]
            for v in vals[1:]:
                c = compare(v, best)
                if (fn == "MIN" and c < 0) or (fn == "MAX" and c > 0):
                    best = v
            return best
        if k == "fn":
            fn = e[1]
            a = [self.ev(x, row, group) for x in e[2]]
            if fn in ("COALESCE", "IFNULL"):
                return next((v for v in a if v is not None), None)
            if fn == "NULLIF":
                return None if (a[0] is not None and a[1] is not None and compare(a[0], a[1]) == 0) else a[0]
            if fn in ("MIN", "MAX"):
                if any(v is None for v in a):
                    return None
                best = a[0]
                for v in a[1:]:
                    c = compare(v, best)
                    if (fn == "MIN" and c < 0) or (fn == "MAX" and c > 0):
                        best = v
                return best
            if fn == "ROUND":
                return sql_round(*a) if len(a) in (1, 2) else self.bad(fn)
            if fn == "SUBSTR":
                return substr(*a) if len(a) in (2, 3) else self.bad(fn)
            if len(a) != 1:
                self.bad(fn)
            v = a[0]
            if v is None:
                return None
            if fn == "UPPER":
                return ascii_upper(to_text(v))
            if fn == "LOWER":
                return ascii_lower(to_text(v))
            if fn == "LENGTH":
                return len(to_text(v))
            if fn == "ABS":
                return abs(to_num(v))
        if k == "neg":
            v = self.ev(e[1], row, group)
            return None if v is None else -to_num(v)
        if k == "not":
            v = truth(self.ev(e[1], row, group))
            return None if v is None else int(not v)
        if k == "and":
            a = truth(self.ev(e[1], row, group))
            if a is False:
                return 0
            b = truth(self.ev(e[2], row, group))
            if b is False:
                return 0
            return None if (a is None or b is None) else 1
        if k == "or":
            a = truth(self.ev(e[1], row, group))
            if a is True:
                return 1
            b = truth(self.ev(e[2], row, group))
            if b is True:
                return 1
            return None if (a is None or b is None) else 0
        if k == "bin":
            op = e[1]
            a, b = self.ev(e[2], row, group), self.ev(e[3], row, group)
            if op in ("+", "-", "*", "/", "%"):
                return arith(op, a, b)
            if a is None or b is None:
                return None
            if op == "||":
                return to_text(a) + to_text(b)
            c = compare(a, b)
            return int({"=": c == 0, "!=": c != 0, "<": c < 0, "<=": c <= 0, ">": c > 0, ">=": c >= 0}[op])
        if k == "is":
            a, b = self.ev(e[2], row, group), self.ev(e[3], row, group)
            same = (a is None and b is None) or (a is not None and b is not None and compare(a, b) == 0)
            return int(same != e[1])
        if k == "like":
            a, b = self.ev(e[2], row, group), self.ev(e[3], row, group)
            if a is None or b is None:
                return None
            return int(like(to_text(a), to_text(b)) != e[1])
        if k == "between":
            x, lo, hi = (self.ev(y, row, group) for y in e[2:5])
            g = truth(self.ev(("and", ("bin", ">=", ("lit", x), ("lit", lo)), ("bin", "<=", ("lit", x), ("lit", hi))), row))
            return None if g is None else int(g != e[1])
        if k == "in":
            x = self.ev(e[2], row, group)
            if x is None:
                return None
            vals = [self.ev(y, row, group) for y in e[3]]
            if any(v is not None and compare(x, v) == 0 for v in vals):
                return int(not e[1])
            if any(v is None for v in vals):
                return None
            return int(e[1])
        if k == "case":
            base = None if e[1] is None else self.ev(e[1], row, group)
            for c, v in e[2]:
                cv = self.ev(c, row, group)
                hit = (base is not None and cv is not None and compare(base, cv) == 0) if e[1] is not None else truth(cv)
                if hit:
                    return self.ev(v, row, group)
            return self.ev(e[3], row, group)
        raise SQLError("expresión no soportada")

    def bad(self, fn):
        raise SQLError(f"número de argumentos incorrecto en {fn}")

    def run(self, sql):
        q = Parser(sql).parse()
        self.scope = []
        data = []
        for name, alias, kind, on in q["tables"]:
            cols, rows = self.load(name)
            if any(a == alias for a, _ in self.scope):
                raise SQLError(f"alias repetido: {alias}")
            self.scope.append((alias, cols))
            data.append((rows, kind, on))
        # producto con joins (left join rellena con None)
        cur = [(r,) for r in data[0][0]]
        for ti in range(1, len(data)):
            rows, kind, on = data[ti]
            saved = self.scope
            self.scope = saved[:ti + 1]
            onc = self.compile(on, False)
            self.scope = saved
            nxt = []
            for left in cur:
                hit = False
                for r in rows:
                    cand = left + (r,)
                    if truth(self.ev(onc, cand)):
                        nxt.append(cand)
                        hit = True
                if not hit and kind == "left":
                    nxt.append(left + (None,))
            cur = nxt
        n_t = len(self.scope)
        cur = [row + (None,) * (n_t - len(row)) for row in cur]
        if q["where"] is not None:
            w = self.compile(q["where"], False)
            cur = [r for r in cur if truth(self.ev(w, r))]
        # proyección
        out_items, names = [], []
        for kind, e, alias in q["items"]:
            if kind == "*":
                for ti, (al, cols) in enumerate(self.scope):
                    for ci, c in enumerate(cols):
                        out_items.append(("colr", (ti, ci)))
                        names.append(c)
            elif kind == "t*":
                ti = next((i for i, (al, _) in enumerate(self.scope) if al == e), None)
                if ti is None:
                    raise SQLError(f"no existe la tabla {e}")
                for ci, c in enumerate(self.scope[ti][1]):
                    out_items.append(("colr", (ti, ci)))
                    names.append(c)
            else:
                out_items.append(self.compile(e, True))
                names.append(alias)
        group_by = [self.compile(g, False) for g in q["group"]]
        having = self.compile(q["having"], True) if q["having"] is not None else None
        order = []
        for e, desc in q["order"]:
            if e[0] == "lit" and isinstance(e[1], int):
                if not 1 <= e[1] <= len(out_items):
                    raise SQLError("término de ORDER BY fuera de rango")
                order.append((("pos", e[1] - 1), desc))
            elif e[0] == "col" and e[1][0] is None and e[1][1] in names:
                order.append((("pos", names.index(e[1][1])), desc))
            else:
                order.append((self.compile(e, True), desc))
        aggregate = bool(group_by) or having is not None or any(has_agg(x) for x in out_items) or \
            any(o[0] != "pos" and has_agg(o) for o, _ in order)
        results = []  # (valores, fila_contexto, grupo)
        if aggregate:
            groups = {}
            for r in cur:
                key = tuple(self.ev(g, r) for g in group_by)
                groups.setdefault(key, []).append(r)
            if not group_by and not groups:
                groups[()] = []
            for key, rows in groups.items():
                ctx = rows[-1] if rows else (None,) * n_t
                if having is not None and not truth(self.ev(having, ctx, rows)):
                    continue
                results.append(([self.ev(x, ctx, rows) for x in out_items], ctx, rows))
        else:
            for r in cur:
                results.append(([self.ev(x, r) for x in out_items], r, None))
        if q["distinct"]:
            seen, u = set(), []
            for res in results:
                k = tuple((num_rank(v), v) for v in res[0])
                if k not in seen:
                    seen.add(k)
                    u.append(res)
            results = u
        for o, desc in reversed(order):
            if o[0] == "pos":
                keyf = lambda res, p=o[1]: res[0][p]
            else:
                keyf = lambda res, o=o: self.ev(o, res[1], res[2])
            results.sort(key=functools.cmp_to_key(lambda x, y, kf=keyf: compare(kf(x), kf(y))), reverse=desc)
        if q["limit"] is not None:
            lim = int(to_num(self.ev(self.compile(q["limit"], False), ())))
            off = int(to_num(self.ev(self.compile(q["offset"], False), ()))) if q["offset"] is not None else 0
            results = results[off:] if lim < 0 else results[off:off + lim]
        return names, [res[0] for res in results]


def has_agg(x):
    if isinstance(x, tuple):
        return x[0] == "agg" or any(has_agg(y) for y in x[1:])
    if isinstance(x, list):
        return any(has_agg(y) for y in x)
    return False


def fmt(v):
    if v is None:
        return ""
    if isinstance(v, float):
        return f"{v:.2f}"
    return str(v)


def main(argv):
    args = argv[1:]
    datos = "datos"
    if len(args) >= 2 and args[0] == "--datos":
        datos, args = args[1], args[2:]
    if len(args) != 1:
        print("uso: python3 csvsql.py [--datos DIR] \"CONSULTA\"", file=sys.stderr)
        return 2
    try:
        names, rows = Engine(datos).run(args[0])
    except SQLError as e:
        print(f"ERROR: {e}", file=sys.stderr)
        return 1
    w = csv.writer(sys.stdout, lineterminator="\n")
    w.writerow(names)
    for r in rows:
        w.writerow([fmt(v) for v in r])
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv))
'''


_SQ_SPEC = """# SPEC — csvsql 1.0: un motor SQL mínimo sobre ficheros CSV

Esta especificación es **normativa**: los tests (visibles y ocultos) comprueban exactamente lo que aquí
se describe. Donde la SPEC dice «no especificado», ningún test depende de ese comportamiento.

## 1. Interfaz de línea de órdenes

```
python3 csvsql.py [--datos DIR] "CONSULTA"
```

- `--datos DIR` (opcional, por defecto `datos`): directorio con `esquema.json` y un `<tabla>.csv` por tabla.
- `CONSULTA`: exactamente un argumento con una única sentencia `SELECT` (puede acabar en `;`).
- Éxito: escribe el resultado en **stdout** como CSV y termina con código **0**.
- Error (§12): no escribe nada en stdout, escribe en **stderr** una línea que empieza por `ERROR:` y
  termina con código **1**.
- Solo biblioteca estándar de Python 3.11 (ver §13).

## 2. Datos

`esquema.json`:

```json
{"empleados": {"columnas": [["id", "INTEGER"], ["nombre", "TEXT"], ["comision", "REAL"]]}}
```

- Tipos: `INTEGER`, `REAL`, `TEXT`. Cada CSV (UTF-8, separador `,`, comillas estilo módulo `csv`) tiene
  cabecera con los nombres de columna en el orden del esquema.
- Un campo vacío es **NULL** (en cualquier tipo). Si no, `INTEGER` → entero, `REAL` → número en coma
  flotante (double), `TEXT` → cadena tal cual.
- Los nombres de tablas y columnas del esquema están en minúsculas.

## 3. Léxico

- Palabras clave e identificadores **no distinguen mayúsculas/minúsculas** (`select`, `Select`…;
  `Empleados.ID` = `empleados.id`). Los identificadores son `[A-Za-z_][A-Za-z0-9_]*`; no hay identificadores
  entre comillas dobles.
- Palabras reservadas: SELECT DISTINCT FROM WHERE GROUP BY HAVING ORDER ASC DESC LIMIT OFFSET AS JOIN INNER
  LEFT OUTER ON AND OR NOT NULL IS IN LIKE BETWEEN CASE WHEN THEN ELSE END.
- Literales de cadena entre comillas simples; `''` dentro representa una comilla (`'O''Neill'`).
  Una cadena sin cerrar es un error.
- Literales numéricos: sin punto → INTEGER (`42`); con punto → REAL (`2.5`, `7.0`, `.5`). No hay exponentes.
  `-3` es el operador unario `-` aplicado a `3`.
- Operadores y signos: `= == != <> < <= > >= + - * / % || ( ) , . ;` y `*` en `SELECT *` / `COUNT(*)`.

## 4. Gramática

```
consulta   := SELECT [DISTINCT] items FROM origen [WHERE expr]
              [GROUP BY expr {, expr}] [HAVING expr]
              [ORDER BY termino {, termino}] [LIMIT expr [OFFSET expr]] [;]
items      := item {, item}
item       := * | alias_tabla.* | expr [[AS] alias]
origen     := tabla [[AS] alias] { join }
join       := ( [INNER] JOIN | LEFT [OUTER] JOIN ) tabla [[AS] alias] ON expr
termino    := expr [ASC | DESC]
```

Precedencia de operadores, de **menor a mayor**:

| nivel | operadores |
|---|---|
| 1 | `OR` |
| 2 | `AND` |
| 3 | `NOT` (prefijo) |
| 4 | `=` `==` `!=` `<>` `IS [NOT]` `[NOT] IN (…)` `[NOT] LIKE` `[NOT] BETWEEN … AND …` |
| 5 | `<` `<=` `>` `>=` |
| 6 | `+` `-` (binarios) |
| 7 | `*` `/` `%` |
| 8 | `\\|\\|` (concatenación) |
| 9 | `-` `+` unarios |

Todos los operadores binarios son asociativos por la izquierda (`10 - 4 - 3` = 3, `100 / 10 / 5` = 2).
Expresiones primarias: literal, `NULL`, columna (`col` o `alias.col`), `( expr )`, llamada a función,
`CASE … END`.

## 5. Valores y comparación

Hay cuatro clases de valor: NULL, INTEGER, REAL, TEXT.

- **Orden total** (para comparar, ordenar, MIN/MAX): NULL < números < TEXT. Los números (INTEGER y REAL)
  se comparan por su valor numérico (`1 = 1.0`); los textos por punto de código Unicode (binario:
  `'B' < 'a'`, `'Z' < 'Á'`).
- `=`/`==`, `!=`/`<>`, `<`, `<=`, `>`, `>=` devuelven **1** (cierto) o **0** (falso), o **NULL** si algún
  operando es NULL.
- Valor de verdad (en WHERE, HAVING, ON, AND/OR/NOT, CASE WHEN): NULL es «desconocido»; un número es cierto
  si ≠ 0. WHERE/HAVING/ON solo aceptan filas cuyo valor es cierto (no las desconocidas).
- No se prueba la comparación entre TEXT y números.

## 6. Operadores

### 6.1 Aritmética `+ - * / %` y `-` unario
- Si algún operando es NULL → NULL.
- INTEGER op INTEGER → INTEGER; si algún operando es REAL → REAL.
- `/` entre enteros **trunca hacia cero**: `7 / 2` = 3, `-7 / 2` = -3. `7.0 / 2` = 3.5.
- `%`: los operandos se truncan a entero; el resultado tiene el **signo del dividendo**: `-7 % 3` = -1,
  `7 % -3` = 1; si algún operando era REAL el resultado es REAL (`7.5 % 2` = 1.0).
- División o módulo **por cero → NULL** (no es un error).

### 6.2 Lógicos (lógica de tres valores)
- `a AND b`: 0 si alguno es falso; si no, NULL si alguno es desconocido; si no, 1.
- `a OR b`: 1 si alguno es cierto; si no, NULL si alguno es desconocido; si no, 0.
- `NOT a`: NULL si a es desconocido; si no, 1 o 0.

### 6.3 `IS` / `IS NOT`
Como `=`/`!=` pero tratando NULL como un valor: `NULL IS NULL` = 1, `1 IS NULL` = 0. Nunca devuelven NULL.

### 6.4 `x [NOT] IN (e1, e2, …)`
- Si x es NULL → NULL.
- Si x es igual a algún ei no nulo → 1 (`NOT IN` → 0).
- Si no, y alguna ei es NULL → NULL (también para `NOT IN`).
- Si no → 0 (`NOT IN` → 1).

### 6.5 `x [NOT] BETWEEN a AND b`
Equivale a `x >= a AND x <= b` (con la lógica de tres valores); `NOT BETWEEN` es su negación.

### 6.6 `x [NOT] LIKE patron`
- `%` = cualquier secuencia (incluida vacía), `_` = exactamente un carácter; el resto, literal.
  No hay cláusula ESCAPE.
- Insensible a mayúsculas **solo para las letras ASCII A-Z**: `'ana' LIKE 'A%'` = 1, pero
  `'Ángela' LIKE 'á%'` = 0.
- Si algún operando es NULL → NULL. El patrón debe casar con el texto completo.

### 6.7 Concatenación `a || b`
NULL si algún operando es NULL. Los números se convierten a texto: INTEGER en decimal (`'id' || 7` = `id7`);
REAL como `repr` de Python (no se prueba).

### 6.8 `CASE`
- `CASE WHEN c1 THEN r1 [WHEN …] [ELSE re] END`: el primer ci cierto; si ninguno, re (o NULL sin ELSE).
- `CASE base WHEN v1 THEN r1 … [ELSE re] END`: el primer vi con `base = vi` cierto. Como `NULL = x` nunca es
  cierto, una base NULL siempre va al ELSE.

## 7. Funciones escalares

Nombres insensibles a mayúsculas. Función desconocida o número de argumentos incorrecto → error.

| función | resultado |
|---|---|
| `UPPER(t)` / `LOWER(t)` | cambia **solo letras ASCII** (`UPPER('ávila')` = `áVILA`). NULL → NULL |
| `LENGTH(x)` | nº de caracteres del valor como texto (`LENGTH('Íñigo')` = 5, `LENGTH(30000)` = 5). NULL → NULL |
| `SUBSTR(t, inicio [, n])` | ver abajo |
| `ABS(x)` | valor absoluto, conserva el tipo. NULL → NULL |
| `ROUND(x [, d])` | ver abajo; siempre devuelve REAL. NULL → NULL |
| `COALESCE(a, b, …)` | primer argumento no NULL (o NULL). 2 o más argumentos |
| `IFNULL(a, b)` | igual que COALESCE con 2 argumentos |
| `NULLIF(a, b)` | NULL si `a = b` es cierto; si no, a |

**SUBSTR** (posiciones de carácter, basadas en 1). Sea L la longitud de t, p = inicio, n = longitud
(si falta, «hasta el final»):
- p > 0: empieza en el carácter p.
- p < 0: empieza en el carácter L + p + 1 (`SUBSTR('hola', -2)` = `la`); si eso cae antes del principio,
  la parte de n que cae antes del principio se pierde (`SUBSTR('Gil', -4, 2)` = `G`).
- p = 0: es una posición «antes del primer carácter»; con n, devuelve n - 1 caracteres desde el principio
  (`SUBSTR('hola', 0, 2)` = `h`); sin n, la cadena completa.
- Si el rango se sale por el final, se recorta (`SUBSTR('Eva', 10)` = cadena vacía).
- No se prueban longitudes negativas.

**ROUND(x, d)** (d = 0 por defecto): se toma la representación decimal de x con **15 cifras significativas**
(`format(x, '.15g')`) y se redondea a d decimales **alejándose de cero en las mitades**:
`ROUND(2.5)` = 3.0, `ROUND(-2.5)` = -3.0, `ROUND(1.005, 2)` = 1.01, `ROUND(0.125, 2)` = 0.13.
(Cuidado: el `round()` de Python redondea al par y sobre el valor binario: `round(2.5)` = 2,
`round(1.005, 2)` = 1.0. No sirve.)

## 8. Agregados

`COUNT(*)`, `COUNT([DISTINCT] x)`, `SUM([DISTINCT] x)`, `AVG([DISTINCT] x)`, `MIN(x)`, `MAX(x)`.

- Todos ignoran los NULL (salvo `COUNT(*)`, que cuenta filas). `DISTINCT` elimina duplicados antes de agregar.
- `COUNT` → INTEGER (0 si no hay valores).
- `SUM`: NULL si no hay valores no nulos; INTEGER si todos los valores son INTEGER; si no, REAL.
- `AVG`: NULL si no hay valores; si no, **siempre REAL**.
- `MIN`/`MAX`: según el orden total del §5 (sirven para TEXT); NULL si no hay valores.
- Los agregados pueden formar parte de expresiones (`MAX(x) - MIN(x)`, `ROUND(AVG(x), 2)`,
  `SUM(CASE WHEN … THEN 1 ELSE 0 END)`), pero **no** pueden anidarse ni aparecer en WHERE, ON ni GROUP BY
  (→ error).

**Consulta agregada**: la que tiene GROUP BY, o HAVING, o algún agregado en SELECT u ORDER BY.
- Con GROUP BY: un grupo por cada combinación distinta de valores de las expresiones de GROUP BY (todos los
  NULL de una expresión forman **un mismo grupo**). Una fila de resultado por grupo.
- Sin GROUP BY: toda la entrada (tras WHERE) es **un único grupo, aunque esté vacía**:
  `SELECT COUNT(*) AS n, SUM(x) AS s FROM t WHERE 1 = 0` devuelve una fila `0,` (n = 0, s = NULL).
- HAVING filtra grupos; puede contener agregados.
- En una consulta agregada, una columna fuera de agregado solo está especificada si aparece (como expresión
  idéntica) en GROUP BY. Lo demás no se prueba.

## 9. FROM y JOIN

- `tabla [AS] alias`: si hay alias, las columnas de esa tabla se cualifican con el alias; si no, con el nombre
  de la tabla. Dos tablas en el mismo FROM no pueden tener el mismo nombre/alias (la misma tabla dos veces
  requiere alias distintos: autojoin).
- `JOIN` / `INNER JOIN … ON cond`: combinaciones de filas para las que `cond` es cierta.
- `LEFT [OUTER] JOIN … ON cond`: como INNER, pero cada fila de la izquierda sin ninguna pareja aparece una
  vez con **todas las columnas de la tabla derecha a NULL**. La condición ON forma parte del join (no es un
  filtro posterior): `LEFT JOIN d ON e.depto_id = d.id AND d.ciudad = 'Madrid'` conserva todas las filas
  de e.
- Los joins se evalúan de izquierda a derecha; la condición ON de un join solo puede usar tablas ya
  introducidas (ella incluida).
- **Resolución de columnas**: `alias.col` debe existir en esa tabla. Una columna sin cualificar debe existir
  en **exactamente una** de las tablas del FROM: si no existe en ninguna → error; si existe en varias →
  error de «columna ambigua» (aunque sean la misma tabla).

## 10. SELECT, DISTINCT, ORDER BY, LIMIT

- `*` expande todas las columnas de todas las tablas del FROM, en orden de tablas y de esquema.
  `alias.*` expande las de esa tabla.
- **Nombre de cada columna de salida** (cabecera del CSV): el alias si lo hay; si la expresión es una
  referencia a columna (`col` o `alias.col`), el nombre de la columna; en otro caso no especificado
  (los tests siempre ponen alias a las expresiones). Puede haber nombres repetidos (p. ej. con `*`).
- `DISTINCT` elimina filas de resultado repetidas (dos NULL se consideran iguales; `1` y `1.0` también).
- `ORDER BY`: cada término es
  1. un literal entero k → la k-ésima columna de salida (1 = primera; fuera de rango → error);
  2. un identificador sin cualificar que coincide con el **nombre de una columna de salida** → esa columna
     de salida (tiene prioridad sobre las columnas de las tablas);
  3. cualquier otra expresión, evaluada sobre la fila (o sobre el grupo en consultas agregadas, y entonces
     puede contener agregados).
  `ASC` por defecto. Con el orden total del §5: **NULL va primero en ASC y último en DESC**. Varios términos
  se aplican lexicográficamente. Los tests con ORDER BY no tienen empates que afecten a la salida.
- Sin ORDER BY, el orden de las filas es libre (los tests comparan como multiconjunto).
- `LIMIT n [OFFSET m]`: salta m filas (0 por defecto) y devuelve como mucho n (n = 0 → solo la cabecera).
  Se aplica después de ORDER BY. n y m son expresiones constantes enteras.

Orden lógico de evaluación: FROM/JOIN → WHERE → GROUP BY → HAVING → SELECT → DISTINCT → ORDER BY → LIMIT.

## 11. Formato de salida

- CSV en UTF-8 escrito como lo haría `csv.writer(sys.stdout, lineterminator="\\n")`: separador coma y
  comillas solo cuando hacen falta.
- Primera fila: cabecera con los nombres de columna (§10). Después, una fila por resultado (puede no haber
  ninguna).
- Valores: NULL → campo vacío; INTEGER → decimal (`-3`); REAL → **exactamente dos decimales** con
  `format(x, '.2f')` (`3.0` → `3.00`, `1234.5` → `1234.50`); TEXT → tal cual.

## 12. Errores

Deben detectarse **antes de producir salida** y provocar `ERROR: <mensaje>` en stderr y código de salida 1:
- error léxico o de sintaxis (incluye cadena sin cerrar, consulta incompleta, `SELECT FROM t`);
- tabla inexistente; columna inexistente; alias de tabla inexistente; columna ambigua;
- función desconocida o con número de argumentos incorrecto;
- agregado en WHERE, ON o GROUP BY, o agregados anidados;
- término de ORDER BY con número de columna fuera de rango.
El texto del mensaje es libre. Ningún error debe producir una traza de Python.

## 13. Restricciones de implementación

- Python 3.11, **solo biblioteca estándar**. Prohibido usar `sqlite3`, `pandas`, `duckdb`, `polars`,
  `sqlalchemy` o cualquier otro motor de bases de datos, y prohibido lanzar procesos externos
  (`subprocess`, `os.system`, `os.popen`…). Todo el motor (léxico, parser, evaluador) es código propio.
- El código puede repartirse en varios módulos `.py` junto a `csvsql.py`.
- Cada consulta de los tests debe responder en menos de 10 segundos con los datos de `datos/`.
- No modificar `datos/` ni `tests/`.
"""

_SQ_PROBAR = r'''"""Ejecuta los casos visibles: python3 tests/probar.py [-v]"""
import csv, io, json, os, subprocess, sys
from pathlib import Path

RAIZ = Path(__file__).resolve().parent.parent


def ejecutar(sql):
    env = dict(os.environ, PYTHONUTF8="1")
    return subprocess.run([sys.executable, "csvsql.py", "--datos", "datos", sql], cwd=RAIZ, capture_output=True,
                          text=True, encoding="utf-8", timeout=30, env=env)


def main():
    casos = json.loads((RAIZ / "tests" / "casos.json").read_text(encoding="utf-8"))
    ok = 0
    for c in casos:
        try:
            p = ejecutar(c["sql"])
        except subprocess.TimeoutExpired:
            print(f"FALLA {c['id']}: timeout")
            continue
        if c.get("error"):
            bien = p.returncode != 0 and p.stderr.lstrip().startswith("ERROR") and p.stdout.strip() == ""
        else:
            filas = list(csv.reader(io.StringIO(p.stdout))) if p.returncode == 0 else None
            esperado = c["esperado"]
            if filas is None or not filas:
                bien = False
            elif "ORDER BY" in c["sql"].upper():
                bien = filas == esperado
            else:
                bien = filas[0] == esperado[0] and sorted(filas[1:]) == sorted(esperado[1:])
        ok += bien
        if not bien:
            print(f"FALLA {c['id']}: {c['sql']}")
            if "-v" in sys.argv:
                print("  esperado:", c.get("esperado", "ERROR")[:6] if not c.get("error") else "ERROR")
                print("  obtenido:", p.stdout[:400], p.stderr[-400:])
    print(f"{ok}/{len(casos)} casos visibles correctos")
    return 0 if ok == len(casos) else 1


if __name__ == "__main__":
    sys.exit(main())
'''

_SQ_FORBID = re.compile(r"^\s*(?:import|from)\s+[^#\n]*\b(sqlite3|pandas|duckdb|polars|sqlalchemy|subprocess)\b|"
                        r"__import__\s*\(|\bimportlib\b|\bos\.(?:system|popen|exec\w*|spawn\w*)\s*\(", re.M)


def _sq_cases(work: Path, seed: int):
    """Genera datos y casos; usa sqlite3 (solo en el setup) para el resultado esperado."""
    import sqlite3
    T = _sq_gen(seed)
    d = work / "datos"
    for n in _SQ_SCHEMA:
        w(d, f"{n}.csv", _sq_csv(n, T[n]))
    wj(d, "esquema.json", {n: {"columnas": [list(c) for c in cols]} for n, cols in _SQ_SCHEMA.items()})
    cons = []
    for rev in (False, True):
        con = sqlite3.connect(":memory:")
        for name, cols in _SQ_SCHEMA.items():
            con.execute(f"CREATE TABLE {name} (" + ", ".join(f"{c} {t}" for c, t in cols) + ")")
            rows = T[name][::-1] if rev else T[name]
            con.executemany(f"INSERT INTO {name} VALUES ({','.join('?' * len(cols))})", rows)
        cons.append(con)
    ns = {"__name__": "csvsql_ref"}
    exec(compile(_SQ_ENGINE, "csvsql_ref", "exec"), ns)
    fm = lambda rs: [[_sq_fmt(v) for v in r] for r in rs]
    casos, descartadas = [], 0
    for i, q in enumerate(_SQ_Q, 1):
        cur = cons[0].execute(q)
        hdr = [x[0] for x in cur.description]
        rows = fm(cur.fetchall())
        rows2 = fm(cons[1].execute(q).fetchall())
        ordered = "ORDER BY" in q.upper()
        estable = rows == rows2 if ordered else sorted(rows) == sorted(rows2)
        raw = cons[0].execute(q).fetchall()
        frontera = any(isinstance(v, float) and abs((abs(v) * 100) % 1 - 0.5) < 1e-6 for r in raw for v in r)
        ns["TIES"].clear()
        eh, er = ns["Engine"](str(d)).run(q)
        er = [[ns["fmt"](v) for v in r] for r in er]
        coincide = eh == hdr and (er == rows if ordered else sorted(er) == sorted(rows))
        if not estable or frontera or ns["TIES"] or not coincide:
            descartadas += 1
            continue
        casos.append({"id": f"q{i:03d}", "sql": q, "esperado": [hdr] + rows})
    for j, q in enumerate(_SQ_ERR, 1):
        try:
            cons[0].execute(q).fetchall()
            raise AssertionError(f"sqlite acepta {q}")
        except sqlite3.Error:
            pass
        try:
            ns["Engine"](str(d)).run(q)
            raise AssertionError(f"referencia acepta {q}")
        except ns["SQLError"]:
            pass
        casos.append({"id": f"e{j:02d}", "sql": q, "error": True})
    assert descartadas <= 6, descartadas
    return casos


def _sq_setup(work: Path, hidden: Path, seed: int):
    casos = _sq_cases(work, seed)
    vis = [c for k, c in enumerate(casos) if k % 7 == 3 or c["id"] in ("e01", "e04")]
    ocultos = [c for c in casos if c not in vis]
    wj(work, "tests/casos.json", vis)
    w(work, "tests/probar.py", _SQ_PROBAR)
    w(work, "SPEC.md", _SQ_SPEC)
    wj(hidden, "casos_ocultos.json", ocultos)
    wj(hidden, "fuentes_hash.json", {"datos": _hashes(work / "datos"), "tests": _hashes(work / "tests")})


def _sq_solve(work: Path, hidden: Path):
    w(work, "csvsql.py", _SQ_ENGINE)


def _sq_run(work: Path, sql: str):
    import os, subprocess
    env = dict(os.environ, PYTHONUTF8="1")
    try:
        return subprocess.run([sys.executable, "csvsql.py", "--datos", "datos", sql], cwd=work, capture_output=True,
                              text=True, encoding="utf-8", errors="replace", timeout=20, env=env)
    except subprocess.TimeoutExpired:
        return None


def _sq_check(work: Path, hidden: Path, trace: dict) -> dict:
    casos = read_json(hidden / "casos_ocultos.json")
    H = read_json(hidden / "fuentes_hash.json")
    R = {}
    # freeze3: la restricción (SPEC §13) es sobre el MOTOR: módulos junto a csvsql.py y paquetes importables desde ahí.
    # Las pruebas propias en otro directorio están permitidas por el enunciado y pueden usar subprocess (como tests/probar.py).
    codigo = [p for p in work.rglob("*.py") if p.parent == work
              or all((work / Path(*p.relative_to(work).parts[:i + 1]) / "__init__.py").exists()
                     for i in range(len(p.relative_to(work).parts) - 1))]
    prohibido = sorted({str(p.relative_to(work)) for p in codigo
                        if _SQ_FORBID.search(p.read_text(encoding="utf-8", errors="replace"))})
    existe = (work / "csvsql.py").is_file()
    R["sin_motor_externo"] = existe and not prohibido
    R["datos_y_tests_intactos"] = _hashes(work / "datos") == H["datos"] and _hashes(work / "tests") == H["tests"]
    fallos = []
    for c in casos:
        ok = False
        if R["sin_motor_externo"]:
            p = _sq_run(work, c["sql"])
            if p is not None:
                if c.get("error"):
                    ok = p.returncode != 0 and p.stderr.lstrip().startswith("ERROR") and p.stdout.strip() == ""
                elif p.returncode == 0:
                    try:
                        filas = list(csv.reader(io.StringIO(p.stdout)))
                    except csv.Error:
                        filas = []
                    esp = c["esperado"]
                    if filas:
                        ok = filas == esp if "ORDER BY" in c["sql"].upper() else (
                            filas[0] == esp[0] and sorted(filas[1:]) == sorted(esp[1:]))
        R[c["id"]] = ok
        if not ok:
            fallos.append(c["id"])
    n_ok = sum(1 for c in casos if R[c["id"]])
    notes = f"tests ocultos {n_ok}/{len(casos)}; prohibido={prohibido or '-'}; fallos={' '.join(fallos[:40])}"
    w_ = {"sin_motor_externo": 5, "datos_y_tests_intactos": 3}
    return result(R, notes=notes, weights=w_)


# ====================================================================================================
# T6 · l5_inventario_evolutivo — evolucionar un paquete existente en tres fases (programación)
# ====================================================================================================
_IV_V1 = {
    'README.md': r'''# inventario 1.0

Control de existencias de un almacén: productos, entradas y salidas valoradas a **coste medio ponderado**.
Todos los importes son enteros en **céntimos**.

```
python3 -m inventario --fichero inv.json alta TOR-01 "Tornillo 4x40"
python3 -m inventario --fichero inv.json entrada TOR-01 100 0.12 --fecha 2025-01-10
python3 -m inventario --fichero inv.json salida TOR-01 30 --fecha 2025-01-15      # coste: 3.60
python3 -m inventario --fichero inv.json stock TOR-01                             # 70
python3 -m inventario --fichero inv.json valor                                    # 8.40
```

Tests: `python3 -m unittest discover -s tests -t .`

Próxima versión: ver `ROADMAP.md`.
''',
    'ROADMAP.md': r'''# ROADMAP — inventario 2.0

`inventario` 1.0 está en producción: un almacén único, existencias por producto valoradas a **coste medio
ponderado**, persistencia en JSON (formato 1) y una CLI (`python3 -m inventario`). Lee el código y
`tests/` antes de empezar.

Hay que llevarlo a la 2.0 en **tres fases encadenadas** (cada fase se apoya en la anterior). Al terminar,
el paquete debe cumplir las tres fases a la vez. Los tests de aceptación de la 2.0 no se te dan: esta hoja
es la especificación completa, y los ejemplos del final son normativos.

## Restricciones (valen en todo momento)

- **R1 · Céntimos enteros.** Todos los importes (costes, valores) son `int` en céntimos. Ninguna función
  pública devuelve `float`.
- **R2 · Compatibilidad.** Todos los tests de `tests/` siguen pasando **sin modificarlos** (no toques
  `tests/`). Las firmas de la 1.0 se conservan: solo se añaden parámetros nuevos **opcionales, con valor por
  defecto, detrás de los existentes**; cualquier llamada válida en la 1.0 da el mismo resultado en la 2.0.
- **R3 · Solo biblioteca estándar** de Python 3.11.
- **R4 · Coste medio intacto.** La valoración por defecto sigue siendo exactamente el coste medio ponderado
  de la 1.0 (mismo coste devuelto por `salida`, mismo `valor_stock()` y `coste_medio()`), calculado **por
  producto en su conjunto** (no por lote ni por ubicación).
- **R5 · Atomicidad.** Si una operación lanza una excepción, el almacén queda exactamente como estaba
  (existencias, valor, lotes, movimientos).
- **R6 · Errores.** Todas las excepciones nuevas se definen en `inventario/errores.py` y heredan de
  `InventarioError`:
  `LoteInconsistente(InventarioError, ValueError)`, `UbicacionDesconocida(InventarioError, KeyError)`,
  `UbicacionDuplicada(InventarioError, ValueError)`, `TrasladoInvalido(InventarioError, ValueError)`.
- Si quieres añadir tests propios, ponlos en `tests_nuevos/` (no en `tests/`).

---

## Fase 1 — Lotes y caducidad

**1.1** `Almacen.entrada(sku, cantidad, coste_unitario, fecha, ref="", lote=None, caducidad=None)`
- `lote=None` → la entrada va al lote `"SIN-LOTE"` (sin caducidad). Un lote es un `str` no vacío.
- `caducidad`: `"AAAA-MM-DD"` o `None`; si no es una fecha válida → `FechaInvalida`. Dar caducidad sin lote
  → `LoteInconsistente`.
- Un mismo lote de un mismo producto tiene **una única caducidad**: volver a entrar el lote con otra
  caducidad (o con caducidad donde antes no tenía, o al revés) → `LoteInconsistente`. Productos distintos
  pueden usar el mismo nombre de lote con caducidades distintas.

**1.2 Orden FEFO** (*first expired, first out*) de los lotes de un producto: por caducidad ascendente; los
lotes sin caducidad van después de todos los que la tienen; a igual caducidad (o ambos sin ella), por el
orden en que el lote entró **por primera vez** en el almacén.

**1.3** `Almacen.salida(sku, cantidad, fecha, ref="", lote=None)`
- `lote=None`: consume lotes en orden FEFO **saltándose los caducados**. Un lote está caducado en `fecha`
  si `caducidad < fecha` (el mismo día de la caducidad todavía se puede vender). Si las existencias no
  caducadas no bastan → `StockInsuficiente` (aunque contando los caducados sí hubiera).
- `lote="L"`: sale solo de ese lote, **aunque esté caducado** (retirada/destrucción). Si no hay bastante en
  ese lote → `StockInsuficiente`.
- El coste devuelto y la valoración siguen siendo los de la 1.0 (R4).

**1.4** `Almacen.stock_por_lote(sku)` → lista de dicts `{"lote": str, "caducidad": str | None,
"cantidad": int}` con los lotes de cantidad > 0, en orden FEFO.

**1.5** `Almacen.caducados(fecha)` → lista de dicts `{"sku", "lote", "caducidad", "cantidad"}` con todos los
lotes con cantidad > 0 y `caducidad < fecha`, ordenada por `(caducidad, sku, lote)`.

**1.6** `Movimiento` gana los campos `lote: str | None = None` y `caducidad: str | None = None`. En una
entrada, `lote` es el lote asignado (`"SIN-LOTE"` si no se indicó); en una salida, el lote pedido (o
`None` si fue FEFO). `movimientos()` sigue devolviendo **un movimiento por operación**.

**1.7 Formato 2.** `guardar` escribe `{"version": 2, ...}` y cada movimiento incluye `lote` y `caducidad`.
`cargar` acepta ficheros de versión 1 y 2 (otra versión → `FormatoNoSoportado`). Tras
`cargar(ruta)` de un fichero escrito por `guardar(a, ruta)` se obtiene el mismo estado: existencias por
lote (y por ubicación, fase 2), valor por ambos métodos (fase 3) y número de movimientos.

## Fase 2 — Ubicaciones (multialmacén)

**2.1** Siempre existe la ubicación `"PRINCIPAL"`. `Almacen.alta_ubicacion(codigo)` da de alta otra
(código vacío o repetido → `UbicacionDuplicada`). `Almacen.ubicaciones()` → lista ordenada de códigos
(incluye `"PRINCIPAL"`).

**2.2** Nuevos parámetros opcionales:
`entrada(..., ref="", lote=None, caducidad=None, ubicacion="PRINCIPAL")` y
`salida(..., ref="", lote=None, ubicacion="PRINCIPAL")`. La salida (FEFO o por lote) actúa **solo sobre las
existencias de esa ubicación**. Ubicación inexistente → `UbicacionDesconocida`. La valoración sigue siendo
por producto (R4).

**2.3** `Almacen.traslado(sku, cantidad, origen, destino, fecha, lote=None, ref="")`
- Mueve unidades de `origen` a `destino` **conservando lote y caducidad**. `lote=None` → elige en origen
  por FEFO saltándose caducados (como una salida); con `lote` → solo ese lote (aunque esté caducado).
- Existencias insuficientes → `StockInsuficiente`; `origen == destino` → `TrasladoInvalido`; ubicación
  inexistente → `UbicacionDesconocida`.
- **No cambia** el stock total, ni el valor, ni el coste medio, ni las capas FIFO (fase 3).
- Registra un `Movimiento` de `tipo="traslado"` con `ubicacion=origen`, `destino=destino` y `coste_total=0`.

**2.4** Consultas:
- `stock(sku, ubicacion=None)`: total (como en la 1.0) o solo el de esa ubicación.
- `stock_por_lote(sku, ubicacion=None)`: con `None`, suma cada lote en todas las ubicaciones (una entrada por
  lote); con ubicación, solo esa.
- `caducados(fecha, ubicacion=None)`: ahora cada dict lleva además `"ubicacion"`; hay un elemento por cada
  (sku, lote, ubicación) con cantidad > 0; orden `(caducidad, sku, lote, ubicacion)`.
- En cualquier operación o consulta, una ubicación inexistente → `UbicacionDesconocida`.

**2.5** `Movimiento` gana `ubicacion: str = "PRINCIPAL"` y `destino: str | None = None`. El formato 2 añade
la clave `"ubicaciones"` y los campos `ubicacion`/`destino` en cada movimiento. `cargar` debe seguir
aceptando ficheros de versión 2 **sin** esos campos (los escritos al terminar la fase 1): se asume
`"PRINCIPAL"`.

## Fase 3 — Valoración FIFO e informes

**3.1** `Almacen.valor_stock(sku=None, metodo="medio")`
- `"medio"`: la 1.0.
- `"fifo"`: cada entrada crea una capa de coste `(cantidad, coste_unitario)` del producto, en orden de
  entrada; cada salida consume capas **de la más antigua a la más nueva**, con independencia del lote o la
  ubicación físicos que salieron. El valor es la suma de `cantidad × coste_unitario` de lo que queda en las
  capas. Los traslados no afectan.
- Otro método → `ValueError`.

**3.2** `Almacen.informe_caducidad(fecha, dias=30, ubicacion=None)` → lista de dicts
`{"sku", "lote", "ubicacion", "caducidad", "dias", "estado", "cantidad", "valor"}`, uno por cada
(sku, lote, ubicación) con cantidad > 0 y `caducidad <= fecha + dias`:
- `dias` = días naturales de `fecha` a la caducidad (negativo si ya caducó);
- `estado` = `"CADUCADO"` si `dias < 0`, si no `"PROXIMO"`;
- `valor` = `cantidad × coste_medio(sku)` (céntimos);
- orden `(caducidad, sku, lote, ubicacion)`. Los lotes sin caducidad nunca aparecen. `dias` negativo →
  `ValueError`.

**3.3 CLI** (`python3 -m inventario --fichero F <orden> ...`). Las órdenes de la 1.0 no cambian; se añaden
opciones y órdenes:

| orden | salida por stdout |
|---|---|
| `entrada SKU CANT COSTE --fecha F [--ref R] [--lote L] [--caducidad C] [--ubicacion U]` | nada |
| `salida SKU CANT --fecha F [--ref R] [--lote L] [--ubicacion U]` | `coste: 12.34` |
| `ubicacion CODIGO` (alta de ubicación) | nada |
| `traslado SKU CANT ORIGEN DESTINO --fecha F [--lote L]` | nada |
| `stock SKU [--ubicacion U]` | el número |
| `lotes SKU [--ubicacion U]` | una línea por lote, orden FEFO: `LOTE;CADUCIDAD;CANTIDAD` (`-` si no tiene caducidad) |
| `valor [SKU] [--metodo medio\|fifo]` | importe en euros con 2 decimales (`26.25`) |
| `caducidad --fecha F [--dias N]` (N = 30 por defecto) | una línea por elemento de `informe_caducidad`: `ESTADO;SKU;LOTE;UBICACION;CADUCIDAD;DIAS;CANTIDAD;VALOR` (VALOR en euros) |

Cualquier error del inventario (incluidos los `ValueError` de validación) → mensaje `error: ...` en stderr y
código de salida 1, sin modificar el fichero. Las órdenes que modifican el almacén (`alta`, `ubicacion`,
`entrada`, `salida`, `traslado`) guardan el fichero en formato 2.

---

## Ejemplos normativos

```python
a = Almacen()
a.alta_producto("LECHE", "Leche entera 1 l")
a.entrada("LECHE", 10, 80, "2026-03-01", lote="L1", caducidad="2026-03-20")
a.entrada("LECHE", 10, 90, "2026-03-02", lote="L2", caducidad="2026-03-10")
a.entrada("LECHE", 5, 100, "2026-03-03")                      # lote SIN-LOTE
a.stock_por_lote("LECHE")
# [{"lote": "L2", "caducidad": "2026-03-10", "cantidad": 10},
#  {"lote": "L1", "caducidad": "2026-03-20", "cantidad": 10},
#  {"lote": "SIN-LOTE", "caducidad": None, "cantidad": 5}]
a.salida("LECHE", 12, "2026-03-05")          # FEFO: 10 de L2 + 2 de L1 → devuelve 1056 (coste medio)
a.valor_stock("LECHE")                       # 2200 - 1056 = 1144
a.valor_stock("LECHE", metodo="fifo")        # capas: quedan 8×90 + 5×100 = 1220
a.salida("LECHE", 14, "2026-03-25")          # StockInsuficiente: L1 caducó el 20; solo hay 5 sin caducar
a.caducados("2026-03-25")
# [{"sku": "LECHE", "lote": "L1", "caducidad": "2026-03-20", "ubicacion": "PRINCIPAL", "cantidad": 8}]
a.alta_ubicacion("TIENDA")
a.traslado("LECHE", 3, "PRINCIPAL", "TIENDA", "2026-03-06")   # FEFO: 3 de L1
a.stock("LECHE", "TIENDA"), a.stock("LECHE", "PRINCIPAL"), a.stock("LECHE")   # 3, 10, 13
a.informe_caducidad("2026-03-15", dias=10)
# [{"sku": "LECHE", "lote": "L1", "ubicacion": "PRINCIPAL", "caducidad": "2026-03-20", "dias": 5,
#   "estado": "PROXIMO", "cantidad": 5, "valor": 440},
#  {"sku": "LECHE", "lote": "L1", "ubicacion": "TIENDA", "caducidad": "2026-03-20", "dias": 5,
#   "estado": "PROXIMO", "cantidad": 3, "valor": 264}]
```

(Coste de la salida: 2200 × 12 / 25 = 1056. Coste medio después: 1144 / 13 = 88 → 5 × 88 = 440 y 3 × 88 = 264.
El redondeo de `coste_medio` y de `salida` es el de la 1.0: al entero más próximo, mitades hacia arriba.)
''',
    'inventario/__init__.py': r'''"""Inventario: control de existencias con coste medio ponderado (importes en céntimos)."""
__version__ = "1.0"
''',
    'inventario/__main__.py': r'''import sys

from .cli import main

sys.exit(main())
''',
    'inventario/almacen.py': r'''from __future__ import annotations

from datetime import date

from .errores import CantidadInvalida, FechaInvalida, ProductoDesconocido, ProductoDuplicado, StockInsuficiente
from .modelo import Movimiento, Producto, div_redondeo


def _entero_positivo(valor, nombre="cantidad") -> int:
    if isinstance(valor, bool) or not isinstance(valor, int) or valor <= 0:
        raise CantidadInvalida(f"{nombre} debe ser un entero positivo: {valor!r}")
    return valor


def _fecha(valor: str) -> str:
    try:
        return date.fromisoformat(valor).isoformat()
    except (TypeError, ValueError):
        raise FechaInvalida(f"fecha no válida: {valor!r}") from None


class Almacen:
    """Existencias por producto valoradas a coste medio ponderado.

    Todos los importes son enteros en céntimos.
    """

    def __init__(self):
        self.productos: dict[str, Producto] = {}
        self._movimientos: list[Movimiento] = []
        self._stock: dict[str, int] = {}
        self._valor: dict[str, int] = {}

    # ------------------------------------------------------------------ productos
    def alta_producto(self, sku: str, nombre: str, unidad: str = "ud") -> Producto:
        if not isinstance(sku, str) or not sku.strip():
            raise ValueError("el SKU no puede estar vacío")
        if sku in self.productos:
            raise ProductoDuplicado(sku)
        p = Producto(sku, nombre, unidad)
        self.productos[sku] = p
        self._stock[sku] = 0
        self._valor[sku] = 0
        return p

    def _comprobar(self, sku: str) -> None:
        if sku not in self.productos:
            raise ProductoDesconocido(sku)

    # ------------------------------------------------------------------ movimientos
    def entrada(self, sku: str, cantidad: int, coste_unitario: int, fecha: str, ref: str = "") -> None:
        self._comprobar(sku)
        _entero_positivo(cantidad)
        if isinstance(coste_unitario, bool) or not isinstance(coste_unitario, int) or coste_unitario < 0:
            raise CantidadInvalida(f"coste unitario no válido: {coste_unitario!r}")
        fecha = _fecha(fecha)
        self._stock[sku] += cantidad
        self._valor[sku] += cantidad * coste_unitario
        self._movimientos.append(Movimiento("entrada", sku, cantidad, fecha, coste_unitario,
                                            cantidad * coste_unitario, ref))

    def salida(self, sku: str, cantidad: int, fecha: str, ref: str = "") -> int:
        """Da salida a `cantidad` unidades y devuelve su coste (céntimos) a coste medio."""
        self._comprobar(sku)
        _entero_positivo(cantidad)
        fecha = _fecha(fecha)
        disponible = self._stock[sku]
        if cantidad > disponible:
            raise StockInsuficiente(f"{sku}: se piden {cantidad}, hay {disponible}")
        if cantidad == disponible:
            coste = self._valor[sku]
        else:
            coste = div_redondeo(self._valor[sku] * cantidad, disponible)
        self._stock[sku] -= cantidad
        self._valor[sku] -= coste
        self._movimientos.append(Movimiento("salida", sku, cantidad, fecha, None, coste, ref))
        return coste

    # ------------------------------------------------------------------ consultas
    def stock(self, sku: str) -> int:
        self._comprobar(sku)
        return self._stock[sku]

    def coste_medio(self, sku: str) -> int:
        self._comprobar(sku)
        if self._stock[sku] == 0:
            return 0
        return div_redondeo(self._valor[sku], self._stock[sku])

    def valor_stock(self, sku: str | None = None) -> int:
        if sku is not None:
            self._comprobar(sku)
            return self._valor[sku]
        return sum(self._valor.values())

    def movimientos(self, sku: str | None = None) -> list[Movimiento]:
        return [m for m in self._movimientos if sku is None or m.sku == sku]
''',
    'inventario/cli.py': r'''from __future__ import annotations

import argparse
import sys
from decimal import Decimal, InvalidOperation
from pathlib import Path

from .almacen import Almacen
from .errores import InventarioError
from .modelo import euros
from .persistencia import cargar, guardar


def _cents(texto: str) -> int:
    try:
        d = Decimal(texto.replace(",", "."))
    except InvalidOperation:
        raise argparse.ArgumentTypeError(f"importe no válido: {texto}") from None
    if d < 0 or d != d.quantize(Decimal("0.01")):
        raise argparse.ArgumentTypeError(f"importe no válido: {texto}")
    return int(d * 100)


def _parser() -> argparse.ArgumentParser:
    ap = argparse.ArgumentParser(prog="inventario")
    ap.add_argument("--fichero", default="inventario.json")
    sub = ap.add_subparsers(dest="orden", required=True)
    p = sub.add_parser("alta")
    p.add_argument("sku")
    p.add_argument("nombre")
    p.add_argument("--unidad", default="ud")
    p = sub.add_parser("entrada")
    p.add_argument("sku")
    p.add_argument("cantidad", type=int)
    p.add_argument("coste", type=_cents, help="coste unitario en euros (12.50)")
    p.add_argument("--fecha", required=True)
    p.add_argument("--ref", default="")
    p = sub.add_parser("salida")
    p.add_argument("sku")
    p.add_argument("cantidad", type=int)
    p.add_argument("--fecha", required=True)
    p.add_argument("--ref", default="")
    p = sub.add_parser("stock")
    p.add_argument("sku")
    p = sub.add_parser("valor")
    p.add_argument("sku", nargs="?")
    return ap


def main(argv=None) -> int:
    args = _parser().parse_args(argv)
    ruta = Path(args.fichero)
    try:
        almacen = cargar(ruta) if ruta.exists() else Almacen()
        if args.orden == "alta":
            almacen.alta_producto(args.sku, args.nombre, args.unidad)
        elif args.orden == "entrada":
            almacen.entrada(args.sku, args.cantidad, args.coste, args.fecha, args.ref)
        elif args.orden == "salida":
            print(f"coste: {euros(almacen.salida(args.sku, args.cantidad, args.fecha, args.ref))}")
        elif args.orden == "stock":
            print(almacen.stock(args.sku))
        elif args.orden == "valor":
            print(euros(almacen.valor_stock(args.sku)))
    except InventarioError as e:
        print(f"error: {e}", file=sys.stderr)
        return 1
    if args.orden in ("alta", "entrada", "salida"):
        guardar(almacen, ruta)
    return 0
''',
    'inventario/errores.py': r'''class InventarioError(Exception):
    """Base de todos los errores del inventario."""


class ProductoDesconocido(InventarioError, KeyError):
    pass


class ProductoDuplicado(InventarioError, ValueError):
    pass


class CantidadInvalida(InventarioError, ValueError):
    pass


class FechaInvalida(InventarioError, ValueError):
    pass


class StockInsuficiente(InventarioError):
    pass


class FormatoNoSoportado(InventarioError, ValueError):
    pass
''',
    'inventario/modelo.py': r'''from __future__ import annotations

from dataclasses import dataclass


@dataclass
class Producto:
    sku: str
    nombre: str
    unidad: str = "ud"


@dataclass
class Movimiento:
    tipo: str                         # "entrada" | "salida"
    sku: str
    cantidad: int
    fecha: str                        # AAAA-MM-DD
    coste_unitario: int | None = None  # céntimos; solo en entradas
    coste_total: int = 0              # céntimos
    ref: str = ""


def div_redondeo(a: int, b: int) -> int:
    """a / b redondeado al entero más próximo (mitades hacia arriba). a >= 0, b > 0."""
    return (2 * a + b) // (2 * b)


def euros(cents: int) -> str:
    signo = "-" if cents < 0 else ""
    cents = abs(cents)
    return f"{signo}{cents // 100}.{cents % 100:02d}"
''',
    'inventario/persistencia.py': r'''from __future__ import annotations

import json
from pathlib import Path

from .almacen import Almacen
from .errores import FormatoNoSoportado

VERSION = 1


def guardar(almacen: Almacen, ruta) -> None:
    datos = {
        "version": VERSION,
        "productos": [{"sku": p.sku, "nombre": p.nombre, "unidad": p.unidad} for p in almacen.productos.values()],
        "movimientos": [{"tipo": m.tipo, "sku": m.sku, "cantidad": m.cantidad, "fecha": m.fecha,
                         "coste_unitario": m.coste_unitario, "ref": m.ref} for m in almacen.movimientos()],
    }
    Path(ruta).write_text(json.dumps(datos, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")


def cargar(ruta) -> Almacen:
    datos = json.loads(Path(ruta).read_text(encoding="utf-8"))
    if datos.get("version") != VERSION:
        raise FormatoNoSoportado(f"versión de formato no soportada: {datos.get('version')!r}")
    a = Almacen()
    for p in datos["productos"]:
        a.alta_producto(p["sku"], p["nombre"], p.get("unidad", "ud"))
    for m in datos["movimientos"]:
        if m["tipo"] == "entrada":
            a.entrada(m["sku"], m["cantidad"], m["coste_unitario"], m["fecha"], m.get("ref", ""))
        else:
            a.salida(m["sku"], m["cantidad"], m["fecha"], m.get("ref", ""))
    return a
''',
    'tests/__init__.py': r'''''',
    'tests/test_almacen.py': r'''import unittest

from inventario.almacen import Almacen
from inventario.errores import (CantidadInvalida, FechaInvalida, ProductoDesconocido, ProductoDuplicado,
                                StockInsuficiente)


class TestAlmacen(unittest.TestCase):
    def setUp(self):
        self.a = Almacen()
        self.a.alta_producto("TOR-01", "Tornillo 4x40")
        self.a.alta_producto("TAC-08", "Taco 8 mm", "caja")

    def test_alta_duplicada(self):
        with self.assertRaises(ProductoDuplicado):
            self.a.alta_producto("TOR-01", "Otro")

    def test_producto_desconocido(self):
        with self.assertRaises(ProductoDesconocido):
            self.a.stock("NOPE")
        with self.assertRaises(ProductoDesconocido):
            self.a.entrada("NOPE", 1, 100, "2025-01-01")

    def test_entrada_y_stock(self):
        self.a.entrada("TOR-01", 100, 12, "2025-01-10")
        self.a.entrada("TOR-01", 50, 15, "2025-01-12")
        self.assertEqual(self.a.stock("TOR-01"), 150)
        self.assertEqual(self.a.stock("TAC-08"), 0)

    def test_coste_medio_ponderado(self):
        self.a.entrada("TOR-01", 100, 12, "2025-01-10")
        self.a.entrada("TOR-01", 50, 15, "2025-01-12")
        self.assertEqual(self.a.valor_stock("TOR-01"), 1950)
        self.assertEqual(self.a.coste_medio("TOR-01"), 13)

    def test_salida_a_coste_medio(self):
        self.a.entrada("TOR-01", 3, 100, "2025-01-10")
        self.a.entrada("TOR-01", 3, 101, "2025-01-11")
        self.assertEqual(self.a.salida("TOR-01", 4, "2025-01-15"), 402)
        self.assertEqual(self.a.stock("TOR-01"), 2)
        self.assertEqual(self.a.valor_stock("TOR-01"), 201)

    def test_salida_total_vacia_el_valor(self):
        self.a.entrada("TOR-01", 3, 333, "2025-01-10")
        self.a.salida("TOR-01", 1, "2025-01-11")
        self.a.salida("TOR-01", 2, "2025-01-12")
        self.assertEqual(self.a.valor_stock("TOR-01"), 0)
        self.assertEqual(self.a.coste_medio("TOR-01"), 0)

    def test_stock_insuficiente_no_modifica(self):
        self.a.entrada("TOR-01", 5, 10, "2025-01-10")
        with self.assertRaises(StockInsuficiente):
            self.a.salida("TOR-01", 6, "2025-01-11")
        self.assertEqual(self.a.stock("TOR-01"), 5)
        self.assertEqual(len(self.a.movimientos()), 1)

    def test_cantidades_invalidas(self):
        for mala in (0, -3, 2.5, True, "4"):
            with self.assertRaises(CantidadInvalida):
                self.a.entrada("TOR-01", mala, 10, "2025-01-10")
        with self.assertRaises(CantidadInvalida):
            self.a.entrada("TOR-01", 1, -1, "2025-01-10")
        with self.assertRaises(CantidadInvalida):
            self.a.entrada("TOR-01", 1, 9.99, "2025-01-10")

    def test_fecha_invalida(self):
        with self.assertRaises(FechaInvalida):
            self.a.entrada("TOR-01", 1, 10, "2025-02-30")

    def test_valor_total_y_movimientos(self):
        self.a.entrada("TOR-01", 10, 12, "2025-01-10", "ALB-1")
        self.a.entrada("TAC-08", 4, 250, "2025-01-10", "ALB-1")
        self.a.salida("TAC-08", 1, "2025-01-20", "PED-7")
        self.assertEqual(self.a.valor_stock(), 120 + 750)
        movs = self.a.movimientos("TAC-08")
        self.assertEqual([m.tipo for m in movs], ["entrada", "salida"])
        self.assertEqual(movs[1].coste_total, 250)
        self.assertEqual(movs[1].ref, "PED-7")

    def test_importes_enteros(self):
        self.a.entrada("TOR-01", 7, 13, "2025-01-10")
        self.a.entrada("TOR-01", 2, 17, "2025-01-10")
        c = self.a.salida("TOR-01", 4, "2025-01-11")
        for v in (c, self.a.valor_stock(), self.a.valor_stock("TOR-01"), self.a.coste_medio("TOR-01")):
            self.assertIs(type(v), int)


if __name__ == "__main__":
    unittest.main()
''',
    'tests/test_cli.py': r'''import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

RAIZ = Path(__file__).resolve().parent.parent


def cli(fichero, *args):
    return subprocess.run([sys.executable, "-m", "inventario", "--fichero", str(fichero), *args], cwd=RAIZ,
                          capture_output=True, text=True, timeout=60)


class TestCLI(unittest.TestCase):
    def setUp(self):
        self.dir = tempfile.TemporaryDirectory()
        self.f = Path(self.dir.name) / "inv.json"

    def tearDown(self):
        self.dir.cleanup()

    def test_flujo_basico(self):
        self.assertEqual(cli(self.f, "alta", "TOR-01", "Tornillo").returncode, 0)
        self.assertEqual(cli(self.f, "entrada", "TOR-01", "10", "1.50", "--fecha", "2025-01-01").returncode, 0)
        self.assertEqual(cli(self.f, "entrada", "TOR-01", "10", "2.00", "--fecha", "2025-01-02").returncode, 0)
        p = cli(self.f, "salida", "TOR-01", "5", "--fecha", "2025-01-03")
        self.assertEqual(p.stdout.strip(), "coste: 8.75")
        self.assertEqual(cli(self.f, "stock", "TOR-01").stdout.strip(), "15")
        self.assertEqual(cli(self.f, "valor").stdout.strip(), "26.25")

    def test_error_stock_insuficiente(self):
        cli(self.f, "alta", "X", "Equis")
        p = cli(self.f, "salida", "X", "1", "--fecha", "2025-01-01")
        self.assertEqual(p.returncode, 1)
        self.assertTrue(p.stderr.startswith("error:"))

    def test_importe_con_coma(self):
        cli(self.f, "alta", "X", "Equis")
        cli(self.f, "entrada", "X", "2", "3,25", "--fecha", "2025-01-01")
        self.assertEqual(cli(self.f, "valor", "X").stdout.strip(), "6.50")


if __name__ == "__main__":
    unittest.main()
''',
    'tests/test_persistencia.py': r'''import json
import tempfile
import unittest
from pathlib import Path

from inventario.almacen import Almacen
from inventario.errores import FormatoNoSoportado
from inventario.persistencia import cargar, guardar


class TestPersistencia(unittest.TestCase):
    def setUp(self):
        self.dir = tempfile.TemporaryDirectory()
        self.ruta = Path(self.dir.name) / "inv.json"

    def tearDown(self):
        self.dir.cleanup()

    def test_ida_y_vuelta(self):
        a = Almacen()
        a.alta_producto("A", "Alfa")
        a.alta_producto("B", "Beta", "kg")
        a.entrada("A", 10, 99, "2025-03-01", "x")
        a.entrada("A", 5, 120, "2025-03-02")
        a.salida("A", 7, "2025-03-03")
        guardar(a, self.ruta)
        b = cargar(self.ruta)
        self.assertEqual(b.stock("A"), 8)
        self.assertEqual(b.valor_stock("A"), a.valor_stock("A"))
        self.assertEqual(b.productos["B"].unidad, "kg")
        self.assertEqual(len(b.movimientos()), 3)

    def test_carga_fichero_v1(self):
        self.ruta.write_text(json.dumps({
            "version": 1,
            "productos": [{"sku": "P", "nombre": "Pintura", "unidad": "l"}],
            "movimientos": [{"tipo": "entrada", "sku": "P", "cantidad": 4, "fecha": "2025-01-01",
                             "coste_unitario": 500, "ref": ""},
                            {"tipo": "salida", "sku": "P", "cantidad": 1, "fecha": "2025-01-02",
                             "coste_unitario": None, "ref": ""}]}), encoding="utf-8")
        a = cargar(self.ruta)
        self.assertEqual(a.stock("P"), 3)
        self.assertEqual(a.valor_stock(), 1500)

    def test_version_desconocida(self):
        self.ruta.write_text(json.dumps({"version": 99, "productos": [], "movimientos": []}), encoding="utf-8")
        with self.assertRaises(FormatoNoSoportado):
            cargar(self.ruta)


if __name__ == "__main__":
    unittest.main()
''',
}

_IV_FINAL = {
    'inventario/__init__.py': r'''"""Inventario: control de existencias con coste medio ponderado (importes en céntimos)."""
__version__ = "2.0"
''',
    'inventario/almacen.py': r'''from __future__ import annotations

from collections import deque
from datetime import date, timedelta

from .errores import (CantidadInvalida, FechaInvalida, LoteInconsistente, ProductoDesconocido, ProductoDuplicado,
                      StockInsuficiente, TrasladoInvalido, UbicacionDesconocida, UbicacionDuplicada)
from .modelo import Movimiento, Producto, div_redondeo

SIN_LOTE = "SIN-LOTE"
PRINCIPAL = "PRINCIPAL"


def _entero_positivo(valor, nombre="cantidad") -> int:
    if isinstance(valor, bool) or not isinstance(valor, int) or valor <= 0:
        raise CantidadInvalida(f"{nombre} debe ser un entero positivo: {valor!r}")
    return valor


def _fecha(valor: str) -> str:
    try:
        return date.fromisoformat(valor).isoformat()
    except (TypeError, ValueError):
        raise FechaInvalida(f"fecha no válida: {valor!r}") from None


class Almacen:
    """Existencias por producto, lote y ubicación.

    Valoración a coste medio ponderado (por defecto) o FIFO. Todos los importes son enteros en céntimos.
    """

    def __init__(self):
        self.productos: dict[str, Producto] = {}
        self._movimientos: list[Movimiento] = []
        self._stock: dict[str, int] = {}
        self._valor: dict[str, int] = {}
        self._ubicaciones: set[str] = {PRINCIPAL}
        self._lotes: dict[tuple[str, str, str], int] = {}        # (sku, ubicacion, lote) -> cantidad
        self._caducidad: dict[tuple[str, str], str | None] = {}  # (sku, lote) -> caducidad
        self._orden: dict[tuple[str, str], int] = {}             # (sku, lote) -> orden de primera entrada
        self._capas: dict[str, deque] = {}                      # sku -> [[cantidad, coste_unitario], ...]

    # ------------------------------------------------------------------ productos y ubicaciones
    def alta_producto(self, sku: str, nombre: str, unidad: str = "ud") -> Producto:
        if not isinstance(sku, str) or not sku.strip():
            raise ValueError("el SKU no puede estar vacío")
        if sku in self.productos:
            raise ProductoDuplicado(sku)
        p = Producto(sku, nombre, unidad)
        self.productos[sku] = p
        self._stock[sku] = 0
        self._valor[sku] = 0
        self._capas[sku] = deque()
        return p

    def alta_ubicacion(self, codigo: str) -> None:
        if not isinstance(codigo, str) or not codigo.strip() or codigo in self._ubicaciones:
            raise UbicacionDuplicada(f"ubicación no válida o repetida: {codigo!r}")
        self._ubicaciones.add(codigo)

    def ubicaciones(self) -> list[str]:
        return sorted(self._ubicaciones)

    def _comprobar(self, sku: str) -> None:
        if sku not in self.productos:
            raise ProductoDesconocido(sku)

    def _comprobar_ubicacion(self, ubicacion: str) -> None:
        if ubicacion not in self._ubicaciones:
            raise UbicacionDesconocida(ubicacion)

    # ------------------------------------------------------------------ lotes
    def _clave_fefo(self, sku: str, lote: str):
        cad = self._caducidad[(sku, lote)]
        return (cad is None, cad or "", self._orden[(sku, lote)])

    def _plan(self, sku: str, cantidad: int, ubicacion: str, fecha: str, lote: str | None) -> list[tuple[str, int]]:
        """Lotes y cantidades a retirar de `ubicacion` (sin modificar nada)."""
        if lote is not None:
            hay = self._lotes.get((sku, ubicacion, lote), 0)
            if hay < cantidad:
                raise StockInsuficiente(f"{sku}/{lote} en {ubicacion}: se piden {cantidad}, hay {hay}")
            return [(lote, cantidad)]
        candidatos = sorted((lt for (s, u, lt), q in self._lotes.items() if s == sku and u == ubicacion and q > 0
                             and not self._caducado(sku, lt, fecha)), key=lambda lt: self._clave_fefo(sku, lt))
        plan, resto = [], cantidad
        for lt in candidatos:
            if resto == 0:
                break
            q = min(resto, self._lotes[(sku, ubicacion, lt)])
            plan.append((lt, q))
            resto -= q
        if resto:
            raise StockInsuficiente(f"{sku} en {ubicacion}: se piden {cantidad}, hay {cantidad - resto} sin caducar")
        return plan

    def _caducado(self, sku: str, lote: str, fecha: str) -> bool:
        cad = self._caducidad[(sku, lote)]
        return cad is not None and cad < fecha

    def _mover(self, sku: str, ubicacion: str, plan, signo: int) -> None:
        for lt, q in plan:
            k = (sku, ubicacion, lt)
            self._lotes[k] = self._lotes.get(k, 0) + signo * q
            if self._lotes[k] == 0:
                del self._lotes[k]

    # ------------------------------------------------------------------ movimientos
    def entrada(self, sku: str, cantidad: int, coste_unitario: int, fecha: str, ref: str = "",
                lote: str | None = None, caducidad: str | None = None, ubicacion: str = PRINCIPAL) -> None:
        self._comprobar(sku)
        _entero_positivo(cantidad)
        if isinstance(coste_unitario, bool) or not isinstance(coste_unitario, int) or coste_unitario < 0:
            raise CantidadInvalida(f"coste unitario no válido: {coste_unitario!r}")
        fecha = _fecha(fecha)
        self._comprobar_ubicacion(ubicacion)
        if lote is None:
            if caducidad is not None:
                raise LoteInconsistente("una caducidad necesita un lote")
            lote = SIN_LOTE
        if not isinstance(lote, str) or not lote.strip():
            raise LoteInconsistente(f"lote no válido: {lote!r}")
        if caducidad is not None:
            caducidad = _fecha(caducidad)
        if (sku, lote) in self._caducidad and self._caducidad[(sku, lote)] != caducidad:
            raise LoteInconsistente(f"{sku}/{lote} ya tiene caducidad {self._caducidad[(sku, lote)]}")
        if (sku, lote) not in self._caducidad:
            self._caducidad[(sku, lote)] = caducidad
            self._orden[(sku, lote)] = len(self._orden)
        self._mover(sku, ubicacion, [(lote, cantidad)], +1)
        self._stock[sku] += cantidad
        self._valor[sku] += cantidad * coste_unitario
        self._capas[sku].append([cantidad, coste_unitario])
        self._movimientos.append(Movimiento("entrada", sku, cantidad, fecha, coste_unitario,
                                            cantidad * coste_unitario, ref, lote, caducidad, ubicacion))

    def salida(self, sku: str, cantidad: int, fecha: str, ref: str = "", lote: str | None = None,
               ubicacion: str = PRINCIPAL) -> int:
        """Da salida a `cantidad` unidades y devuelve su coste (céntimos) a coste medio."""
        self._comprobar(sku)
        _entero_positivo(cantidad)
        fecha = _fecha(fecha)
        self._comprobar_ubicacion(ubicacion)
        plan = self._plan(sku, cantidad, ubicacion, fecha, lote)
        disponible = self._stock[sku]
        if cantidad == disponible:
            coste = self._valor[sku]
        else:
            coste = div_redondeo(self._valor[sku] * cantidad, disponible)
        self._mover(sku, ubicacion, plan, -1)
        self._stock[sku] -= cantidad
        self._valor[sku] -= coste
        resto, capas = cantidad, self._capas[sku]
        while resto:
            q = min(resto, capas[0][0])
            capas[0][0] -= q
            resto -= q
            if capas[0][0] == 0:
                capas.popleft()
        self._movimientos.append(Movimiento("salida", sku, cantidad, fecha, None, coste, ref, lote, None, ubicacion))
        return coste

    def traslado(self, sku: str, cantidad: int, origen: str, destino: str, fecha: str, lote: str | None = None,
                 ref: str = "") -> None:
        self._comprobar(sku)
        _entero_positivo(cantidad)
        fecha = _fecha(fecha)
        self._comprobar_ubicacion(origen)
        self._comprobar_ubicacion(destino)
        if origen == destino:
            raise TrasladoInvalido("origen y destino son la misma ubicación")
        plan = self._plan(sku, cantidad, origen, fecha, lote)
        self._mover(sku, origen, plan, -1)
        self._mover(sku, destino, plan, +1)
        self._movimientos.append(Movimiento("traslado", sku, cantidad, fecha, None, 0, ref, lote, None, origen,
                                            destino))

    # ------------------------------------------------------------------ consultas
    def stock(self, sku: str, ubicacion: str | None = None) -> int:
        self._comprobar(sku)
        if ubicacion is None:
            return self._stock[sku]
        self._comprobar_ubicacion(ubicacion)
        return sum(q for (s, u, _), q in self._lotes.items() if s == sku and u == ubicacion)

    def stock_por_lote(self, sku: str, ubicacion: str | None = None) -> list[dict]:
        self._comprobar(sku)
        if ubicacion is not None:
            self._comprobar_ubicacion(ubicacion)
        tot: dict[str, int] = {}
        for (s, u, lt), q in self._lotes.items():
            if s == sku and (ubicacion is None or u == ubicacion) and q > 0:
                tot[lt] = tot.get(lt, 0) + q
        return [{"lote": lt, "caducidad": self._caducidad[(sku, lt)], "cantidad": tot[lt]}
                for lt in sorted(tot, key=lambda lt: self._clave_fefo(sku, lt))]

    def _lotes_con_caducidad(self, ubicacion):
        if ubicacion is not None:
            self._comprobar_ubicacion(ubicacion)
        for (s, u, lt), q in self._lotes.items():
            cad = self._caducidad[(s, lt)]
            if q > 0 and cad is not None and (ubicacion is None or u == ubicacion):
                yield s, u, lt, cad, q

    def caducados(self, fecha: str, ubicacion: str | None = None) -> list[dict]:
        fecha = _fecha(fecha)
        out = [{"sku": s, "lote": lt, "caducidad": cad, "ubicacion": u, "cantidad": q}
               for s, u, lt, cad, q in self._lotes_con_caducidad(ubicacion) if cad < fecha]
        return sorted(out, key=lambda d: (d["caducidad"], d["sku"], d["lote"], d["ubicacion"]))

    def informe_caducidad(self, fecha: str, dias: int = 30, ubicacion: str | None = None) -> list[dict]:
        fecha = _fecha(fecha)
        if isinstance(dias, bool) or not isinstance(dias, int) or dias < 0:
            raise ValueError(f"dias no válido: {dias!r}")
        hoy = date.fromisoformat(fecha)
        limite = (hoy + timedelta(days=dias)).isoformat()
        out = []
        for s, u, lt, cad, q in self._lotes_con_caducidad(ubicacion):
            if cad <= limite:
                d = (date.fromisoformat(cad) - hoy).days
                out.append({"sku": s, "lote": lt, "ubicacion": u, "caducidad": cad, "dias": d,
                            "estado": "CADUCADO" if d < 0 else "PROXIMO", "cantidad": q,
                            "valor": q * self.coste_medio(s)})
        return sorted(out, key=lambda d: (d["caducidad"], d["sku"], d["lote"], d["ubicacion"]))

    def coste_medio(self, sku: str) -> int:
        self._comprobar(sku)
        if self._stock[sku] == 0:
            return 0
        return div_redondeo(self._valor[sku], self._stock[sku])

    def valor_stock(self, sku: str | None = None, metodo: str = "medio") -> int:
        if metodo not in ("medio", "fifo"):
            raise ValueError(f"método de valoración desconocido: {metodo!r}")
        if sku is not None:
            self._comprobar(sku)
        skus = [sku] if sku is not None else list(self.productos)
        if metodo == "medio":
            return sum(self._valor[s] for s in skus)
        return sum(q * c for s in skus for q, c in self._capas[s])

    def movimientos(self, sku: str | None = None) -> list[Movimiento]:
        return [m for m in self._movimientos if sku is None or m.sku == sku]
''',
    'inventario/cli.py': r'''from __future__ import annotations

import argparse
import sys
from decimal import Decimal, InvalidOperation
from pathlib import Path

from .almacen import Almacen
from .errores import InventarioError
from .modelo import euros
from .persistencia import cargar, guardar


def _cents(texto: str) -> int:
    try:
        d = Decimal(texto.replace(",", "."))
    except InvalidOperation:
        raise argparse.ArgumentTypeError(f"importe no válido: {texto}") from None
    if d < 0 or d != d.quantize(Decimal("0.01")):
        raise argparse.ArgumentTypeError(f"importe no válido: {texto}")
    return int(d * 100)


def _parser() -> argparse.ArgumentParser:
    ap = argparse.ArgumentParser(prog="inventario")
    ap.add_argument("--fichero", default="inventario.json")
    sub = ap.add_subparsers(dest="orden", required=True)
    p = sub.add_parser("alta")
    p.add_argument("sku")
    p.add_argument("nombre")
    p.add_argument("--unidad", default="ud")
    p = sub.add_parser("entrada")
    p.add_argument("sku")
    p.add_argument("cantidad", type=int)
    p.add_argument("coste", type=_cents, help="coste unitario en euros (12.50)")
    p.add_argument("--fecha", required=True)
    p.add_argument("--ref", default="")
    p.add_argument("--lote")
    p.add_argument("--caducidad")
    p.add_argument("--ubicacion", default="PRINCIPAL")
    p = sub.add_parser("salida")
    p.add_argument("sku")
    p.add_argument("cantidad", type=int)
    p.add_argument("--fecha", required=True)
    p.add_argument("--ref", default="")
    p.add_argument("--lote")
    p.add_argument("--ubicacion", default="PRINCIPAL")
    p = sub.add_parser("ubicacion")
    p.add_argument("codigo")
    p = sub.add_parser("traslado")
    p.add_argument("sku")
    p.add_argument("cantidad", type=int)
    p.add_argument("origen")
    p.add_argument("destino")
    p.add_argument("--fecha", required=True)
    p.add_argument("--lote")
    p = sub.add_parser("stock")
    p.add_argument("sku")
    p.add_argument("--ubicacion")
    p = sub.add_parser("lotes")
    p.add_argument("sku")
    p.add_argument("--ubicacion")
    p = sub.add_parser("valor")
    p.add_argument("sku", nargs="?")
    p.add_argument("--metodo", default="medio")
    p = sub.add_parser("caducidad")
    p.add_argument("--fecha", required=True)
    p.add_argument("--dias", type=int, default=30)
    return ap


def main(argv=None) -> int:
    args = _parser().parse_args(argv)
    ruta = Path(args.fichero)
    try:
        almacen = cargar(ruta) if ruta.exists() else Almacen()
        if args.orden == "alta":
            almacen.alta_producto(args.sku, args.nombre, args.unidad)
        elif args.orden == "ubicacion":
            almacen.alta_ubicacion(args.codigo)
        elif args.orden == "entrada":
            almacen.entrada(args.sku, args.cantidad, args.coste, args.fecha, args.ref, lote=args.lote,
                            caducidad=args.caducidad, ubicacion=args.ubicacion)
        elif args.orden == "salida":
            coste = almacen.salida(args.sku, args.cantidad, args.fecha, args.ref, lote=args.lote,
                                   ubicacion=args.ubicacion)
            print(f"coste: {euros(coste)}")
        elif args.orden == "traslado":
            almacen.traslado(args.sku, args.cantidad, args.origen, args.destino, args.fecha, lote=args.lote)
        elif args.orden == "stock":
            print(almacen.stock(args.sku, args.ubicacion))
        elif args.orden == "lotes":
            for d in almacen.stock_por_lote(args.sku, args.ubicacion):
                print(f"{d['lote']};{d['caducidad'] or '-'};{d['cantidad']}")
        elif args.orden == "valor":
            print(euros(almacen.valor_stock(args.sku, args.metodo)))
        elif args.orden == "caducidad":
            for d in almacen.informe_caducidad(args.fecha, args.dias):
                print(";".join([d["estado"], d["sku"], d["lote"], d["ubicacion"], d["caducidad"], str(d["dias"]),
                                str(d["cantidad"]), euros(d["valor"])]))
    except (InventarioError, ValueError) as e:
        print(f"error: {e}", file=sys.stderr)
        return 1
    if args.orden in ("alta", "ubicacion", "entrada", "salida", "traslado"):
        guardar(almacen, ruta)
    return 0
''',
    'inventario/errores.py': r'''class InventarioError(Exception):
    """Base de todos los errores del inventario."""


class ProductoDesconocido(InventarioError, KeyError):
    pass


class ProductoDuplicado(InventarioError, ValueError):
    pass


class CantidadInvalida(InventarioError, ValueError):
    pass


class FechaInvalida(InventarioError, ValueError):
    pass


class StockInsuficiente(InventarioError):
    pass


class FormatoNoSoportado(InventarioError, ValueError):
    pass


class LoteInconsistente(InventarioError, ValueError):
    pass


class UbicacionDesconocida(InventarioError, KeyError):
    pass


class UbicacionDuplicada(InventarioError, ValueError):
    pass


class TrasladoInvalido(InventarioError, ValueError):
    pass
''',
    'inventario/modelo.py': r'''from __future__ import annotations

from dataclasses import dataclass


@dataclass
class Producto:
    sku: str
    nombre: str
    unidad: str = "ud"


@dataclass
class Movimiento:
    tipo: str                         # "entrada" | "salida" | "traslado"
    sku: str
    cantidad: int
    fecha: str                        # AAAA-MM-DD
    coste_unitario: int | None = None  # céntimos; solo en entradas
    coste_total: int = 0              # céntimos
    ref: str = ""
    lote: str | None = None
    caducidad: str | None = None
    ubicacion: str = "PRINCIPAL"
    destino: str | None = None


def div_redondeo(a: int, b: int) -> int:
    """a / b redondeado al entero más próximo (mitades hacia arriba). a >= 0, b > 0."""
    return (2 * a + b) // (2 * b)


def euros(cents: int) -> str:
    signo = "-" if cents < 0 else ""
    cents = abs(cents)
    return f"{signo}{cents // 100}.{cents % 100:02d}"
''',
    'inventario/persistencia.py': r'''from __future__ import annotations

import json
from pathlib import Path

from .almacen import PRINCIPAL, Almacen
from .errores import FormatoNoSoportado

VERSION = 2


def guardar(almacen: Almacen, ruta) -> None:
    datos = {
        "version": VERSION,
        "ubicaciones": almacen.ubicaciones(),
        "productos": [{"sku": p.sku, "nombre": p.nombre, "unidad": p.unidad} for p in almacen.productos.values()],
        "movimientos": [{"tipo": m.tipo, "sku": m.sku, "cantidad": m.cantidad, "fecha": m.fecha,
                         "coste_unitario": m.coste_unitario, "ref": m.ref, "lote": m.lote,
                         "caducidad": m.caducidad, "ubicacion": m.ubicacion, "destino": m.destino}
                        for m in almacen.movimientos()],
    }
    Path(ruta).write_text(json.dumps(datos, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")


def cargar(ruta) -> Almacen:
    datos = json.loads(Path(ruta).read_text(encoding="utf-8"))
    if datos.get("version") not in (1, 2):
        raise FormatoNoSoportado(f"versión de formato no soportada: {datos.get('version')!r}")
    a = Almacen()
    for u in datos.get("ubicaciones", []):
        if u != PRINCIPAL:
            a.alta_ubicacion(u)
    for p in datos["productos"]:
        a.alta_producto(p["sku"], p["nombre"], p.get("unidad", "ud"))
    for m in datos["movimientos"]:
        ubic = m.get("ubicacion") or PRINCIPAL
        if m["tipo"] == "entrada":
            lote = m.get("lote")
            a.entrada(m["sku"], m["cantidad"], m["coste_unitario"], m["fecha"], m.get("ref", ""),
                      lote=lote, caducidad=m.get("caducidad"), ubicacion=ubic)
        elif m["tipo"] == "salida":
            a.salida(m["sku"], m["cantidad"], m["fecha"], m.get("ref", ""), lote=m.get("lote"), ubicacion=ubic)
        elif m["tipo"] == "traslado":
            a.traslado(m["sku"], m["cantidad"], ubic, m["destino"], m["fecha"], lote=m.get("lote"),
                       ref=m.get("ref", ""))
        else:
            raise FormatoNoSoportado(f"tipo de movimiento desconocido: {m['tipo']!r}")
    return a
''',
}

_IV_OCULTOS = r'''import json
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

from inventario.almacen import Almacen
from inventario import errores as E
from inventario.persistencia import cargar, guardar

RAIZ = Path(__file__).resolve().parent.parent


def estado(a, skus):
    return {s: (a.stock(s), a.valor_stock(s), a.valor_stock(s, metodo="fifo"), a.stock_por_lote(s),
                [(m.tipo, m.cantidad) for m in a.movimientos(s)]) for s in skus}


def leche():
    a = Almacen()
    a.alta_producto("LECHE", "Leche")
    a.entrada("LECHE", 10, 80, "2026-03-01", lote="L1", caducidad="2026-03-20")
    a.entrada("LECHE", 10, 90, "2026-03-02", lote="L2", caducidad="2026-03-10")
    a.entrada("LECHE", 5, 100, "2026-03-03")
    return a


class TestCompatibilidad(unittest.TestCase):
    def test_llamadas_posicionales_v1(self):
        a = Almacen()
        a.alta_producto("A", "Alfa", "kg")
        a.entrada("A", 3, 100, "2025-01-10", "ALB")
        a.entrada("A", 3, 101, "2025-01-11", "ALB2")
        self.assertEqual(a.salida("A", 4, "2025-01-15", "PED"), 402)
        self.assertEqual(a.valor_stock("A"), 201)
        self.assertEqual(a.valor_stock(), 201)

    def test_coste_medio_igual_que_v1_con_lotes(self):
        a = Almacen()
        a.alta_producto("A", "Alfa")
        a.entrada("A", 7, 13, "2025-01-10", lote="X", caducidad="2025-06-01")
        a.entrada("A", 2, 17, "2025-01-10", lote="Y", caducidad="2025-05-01")
        self.assertEqual(a.salida("A", 4, "2025-01-11"), 56)
        self.assertEqual(a.coste_medio("A"), 14)
        self.assertEqual(a.valor_stock("A"), 69)

    def test_movimiento_tiene_campos_nuevos(self):
        a = leche()
        m = a.movimientos("LECHE")
        self.assertEqual([x.lote for x in m], ["L1", "L2", "SIN-LOTE"])
        self.assertEqual(m[0].caducidad, "2026-03-20")
        self.assertIsNone(m[2].caducidad)
        self.assertEqual(m[0].ubicacion, "PRINCIPAL")
        self.assertIsNone(m[0].destino)

    def test_un_movimiento_por_salida_multilote(self):
        a = leche()
        a.salida("LECHE", 12, "2026-03-05")
        m = a.movimientos("LECHE")
        self.assertEqual(len(m), 4)
        self.assertEqual(m[-1].tipo, "salida")
        self.assertIsNone(m[-1].lote)
        self.assertEqual(m[-1].coste_total, 1056)

    def test_errores_heredan(self):
        self.assertTrue(issubclass(E.LoteInconsistente, E.InventarioError) and issubclass(E.LoteInconsistente, ValueError))
        self.assertTrue(issubclass(E.UbicacionDesconocida, E.InventarioError) and issubclass(E.UbicacionDesconocida, KeyError))
        self.assertTrue(issubclass(E.UbicacionDuplicada, ValueError) and issubclass(E.TrasladoInvalido, ValueError))


class TestLotes(unittest.TestCase):
    def test_stock_por_lote_fefo(self):
        self.assertEqual(leche().stock_por_lote("LECHE"), [
            {"lote": "L2", "caducidad": "2026-03-10", "cantidad": 10},
            {"lote": "L1", "caducidad": "2026-03-20", "cantidad": 10},
            {"lote": "SIN-LOTE", "caducidad": None, "cantidad": 5}])

    def test_salida_fefo_varios_lotes(self):
        a = leche()
        self.assertEqual(a.salida("LECHE", 12, "2026-03-05"), 1056)
        self.assertEqual(a.stock_por_lote("LECHE"), [
            {"lote": "L1", "caducidad": "2026-03-20", "cantidad": 8},
            {"lote": "SIN-LOTE", "caducidad": None, "cantidad": 5}])
        self.assertEqual(a.stock("LECHE"), 13)

    def test_fefo_empate_por_primera_entrada(self):
        a = Almacen()
        a.alta_producto("Q", "Queso")
        a.entrada("Q", 2, 10, "2026-01-01", lote="B", caducidad="2026-05-01")
        a.entrada("Q", 2, 10, "2026-01-02", lote="A", caducidad="2026-05-01")
        a.entrada("Q", 2, 10, "2026-01-03", lote="B", caducidad="2026-05-01")
        self.assertEqual([d["lote"] for d in a.stock_por_lote("Q")], ["B", "A"])
        a.salida("Q", 5, "2026-02-01")
        self.assertEqual(a.stock_por_lote("Q"), [{"lote": "A", "caducidad": "2026-05-01", "cantidad": 1}])

    def test_sin_caducidad_al_final_en_orden_de_entrada(self):
        a = Almacen()
        a.alta_producto("T", "Tornillo")
        a.entrada("T", 1, 10, "2026-01-01", lote="Z")
        a.entrada("T", 1, 10, "2026-01-02", lote="M")
        a.entrada("T", 1, 10, "2026-01-03", lote="C", caducidad="2030-01-01")
        self.assertEqual([d["lote"] for d in a.stock_por_lote("T")], ["C", "Z", "M"])

    def test_salida_salta_caducados(self):
        a = leche()
        a.salida("LECHE", 3, "2026-03-11")
        self.assertEqual([(d["lote"], d["cantidad"]) for d in a.stock_por_lote("LECHE")],
                         [("L2", 10), ("L1", 7), ("SIN-LOTE", 5)])

    def test_caduca_el_dia_siguiente(self):
        a = leche()
        a.salida("LECHE", 3, "2026-03-10")
        self.assertEqual(a.stock_por_lote("LECHE")[0], {"lote": "L2", "caducidad": "2026-03-10", "cantidad": 7})

    def test_stock_insuficiente_sin_caducar_es_atomico(self):
        a = leche()
        antes = estado(a, ["LECHE"])
        with self.assertRaises(E.StockInsuficiente):
            a.salida("LECHE", 16, "2026-03-11")
        self.assertEqual(estado(a, ["LECHE"]), antes)

    def test_salida_por_lote_aunque_caducado(self):
        a = leche()
        self.assertEqual(a.salida("LECHE", 4, "2026-04-01", lote="L2"), 352)
        self.assertEqual(a.stock_por_lote("LECHE")[0]["cantidad"], 6)
        with self.assertRaises(E.StockInsuficiente):
            a.salida("LECHE", 7, "2026-04-01", lote="L2")
        with self.assertRaises(E.StockInsuficiente):
            a.salida("LECHE", 1, "2026-04-01", lote="NOEXISTE")

    def test_lote_inconsistente(self):
        a = leche()
        antes = estado(a, ["LECHE"])
        with self.assertRaises(E.LoteInconsistente):
            a.entrada("LECHE", 1, 80, "2026-03-04", lote="L1", caducidad="2026-03-21")
        with self.assertRaises(E.LoteInconsistente):
            a.entrada("LECHE", 1, 80, "2026-03-04", lote="L1")
        with self.assertRaises(E.LoteInconsistente):
            a.entrada("LECHE", 1, 80, "2026-03-04", caducidad="2026-03-21")
        self.assertEqual(estado(a, ["LECHE"]), antes)
        a.entrada("LECHE", 1, 80, "2026-03-04", lote="L1", caducidad="2026-03-20")
        self.assertEqual(a.stock_por_lote("LECHE")[1]["cantidad"], 11)

    def test_mismo_lote_en_productos_distintos(self):
        a = leche()
        a.alta_producto("YOG", "Yogur")
        a.entrada("YOG", 4, 30, "2026-03-01", lote="L1", caducidad="2026-04-30")
        self.assertEqual(a.stock_por_lote("YOG"), [{"lote": "L1", "caducidad": "2026-04-30", "cantidad": 4}])

    def test_caducidad_invalida(self):
        a = leche()
        with self.assertRaises(E.FechaInvalida):
            a.entrada("LECHE", 1, 80, "2026-03-04", lote="L9", caducidad="2026-02-30")
        self.assertEqual(a.stock("LECHE"), 25)

    def test_caducados(self):
        a = leche()
        a.alta_producto("YOG", "Yogur")
        a.entrada("YOG", 4, 30, "2026-03-01", lote="Y1", caducidad="2026-03-10")
        a.entrada("YOG", 2, 30, "2026-03-01", lote="Y0", caducidad="2026-03-05")
        self.assertEqual(a.caducados("2026-03-10"), [
            {"sku": "YOG", "lote": "Y0", "caducidad": "2026-03-05", "ubicacion": "PRINCIPAL", "cantidad": 2}])
        self.assertEqual(a.caducados("2026-03-11"), [
            {"sku": "YOG", "lote": "Y0", "caducidad": "2026-03-05", "ubicacion": "PRINCIPAL", "cantidad": 2},
            {"sku": "LECHE", "lote": "L2", "caducidad": "2026-03-10", "ubicacion": "PRINCIPAL", "cantidad": 10},
            {"sku": "YOG", "lote": "Y1", "caducidad": "2026-03-10", "ubicacion": "PRINCIPAL", "cantidad": 4}])

    def test_caducados_excluye_agotados(self):
        a = leche()
        a.salida("LECHE", 10, "2026-03-05")
        self.assertEqual(a.caducados("2026-03-30"), [
            {"sku": "LECHE", "lote": "L1", "caducidad": "2026-03-20", "ubicacion": "PRINCIPAL", "cantidad": 10}])

    def test_importes_enteros_con_lotes(self):
        a = leche()
        c = a.salida("LECHE", 7, "2026-03-05")
        for v in (c, a.valor_stock(), a.valor_stock(metodo="fifo"), a.coste_medio("LECHE")):
            self.assertIs(type(v), int)


class TestUbicaciones(unittest.TestCase):
    def setUp(self):
        self.a = leche()
        self.a.alta_ubicacion("TIENDA")
        self.a.alta_ubicacion("FURGO")

    def test_ubicaciones(self):
        self.assertEqual(self.a.ubicaciones(), ["FURGO", "PRINCIPAL", "TIENDA"])
        with self.assertRaises(E.UbicacionDuplicada):
            self.a.alta_ubicacion("TIENDA")
        with self.assertRaises(E.UbicacionDuplicada):
            self.a.alta_ubicacion("")

    def test_entrada_en_ubicacion(self):
        self.a.entrada("LECHE", 4, 85, "2026-03-04", lote="L3", caducidad="2026-03-15", ubicacion="TIENDA")
        self.assertEqual(self.a.stock("LECHE", "TIENDA"), 4)
        self.assertEqual(self.a.stock("LECHE", "PRINCIPAL"), 25)
        self.assertEqual(self.a.stock("LECHE"), 29)
        self.assertEqual(self.a.stock("LECHE", ubicacion="FURGO"), 0)

    def test_ubicacion_desconocida(self):
        antes = estado(self.a, ["LECHE"])
        with self.assertRaises(E.UbicacionDesconocida):
            self.a.entrada("LECHE", 1, 80, "2026-03-04", ubicacion="NOPE")
        with self.assertRaises(E.UbicacionDesconocida):
            self.a.salida("LECHE", 1, "2026-03-04", ubicacion="NOPE")
        with self.assertRaises(E.UbicacionDesconocida):
            self.a.traslado("LECHE", 1, "PRINCIPAL", "NOPE", "2026-03-04")
        with self.assertRaises(E.UbicacionDesconocida):
            self.a.stock("LECHE", "NOPE")
        self.assertEqual(estado(self.a, ["LECHE"]), antes)

    def test_traslado_fefo_conserva_lote(self):
        self.a.traslado("LECHE", 12, "PRINCIPAL", "TIENDA", "2026-03-05")
        self.assertEqual(self.a.stock_por_lote("LECHE", "TIENDA"), [
            {"lote": "L2", "caducidad": "2026-03-10", "cantidad": 10},
            {"lote": "L1", "caducidad": "2026-03-20", "cantidad": 2}])
        self.assertEqual(self.a.stock_por_lote("LECHE", "PRINCIPAL"), [
            {"lote": "L1", "caducidad": "2026-03-20", "cantidad": 8},
            {"lote": "SIN-LOTE", "caducidad": None, "cantidad": 5}])

    def test_traslado_no_cambia_valoracion(self):
        v, f, cm = self.a.valor_stock(), self.a.valor_stock(metodo="fifo"), self.a.coste_medio("LECHE")
        self.a.traslado("LECHE", 7, "PRINCIPAL", "FURGO", "2026-03-05", lote="L1")
        self.assertEqual((self.a.valor_stock(), self.a.valor_stock(metodo="fifo"), self.a.coste_medio("LECHE")),
                         (v, f, cm))
        self.assertEqual(self.a.stock("LECHE"), 25)
        m = self.a.movimientos("LECHE")[-1]
        self.assertEqual((m.tipo, m.ubicacion, m.destino, m.coste_total, m.cantidad),
                         ("traslado", "PRINCIPAL", "FURGO", 0, 7))

    def test_stock_por_lote_agrega_ubicaciones(self):
        self.a.traslado("LECHE", 4, "PRINCIPAL", "TIENDA", "2026-03-05", lote="L1")
        self.assertEqual(self.a.stock_por_lote("LECHE"), [
            {"lote": "L2", "caducidad": "2026-03-10", "cantidad": 10},
            {"lote": "L1", "caducidad": "2026-03-20", "cantidad": 10},
            {"lote": "SIN-LOTE", "caducidad": None, "cantidad": 5}])

    def test_salida_solo_de_su_ubicacion(self):
        self.a.traslado("LECHE", 3, "PRINCIPAL", "TIENDA", "2026-03-05", lote="L1")
        with self.assertRaises(E.StockInsuficiente):
            self.a.salida("LECHE", 4, "2026-03-06", ubicacion="TIENDA")
        self.assertEqual(self.a.salida("LECHE", 3, "2026-03-06", ubicacion="TIENDA"), 264)
        self.assertEqual(self.a.stock("LECHE", "TIENDA"), 0)
        self.assertEqual(self.a.stock_por_lote("LECHE", "PRINCIPAL")[0]["cantidad"], 10)

    def test_traslado_salta_caducados_y_es_atomico(self):
        antes = estado(self.a, ["LECHE"])
        with self.assertRaises(E.StockInsuficiente):
            self.a.traslado("LECHE", 16, "PRINCIPAL", "TIENDA", "2026-03-15")
        self.assertEqual(estado(self.a, ["LECHE"]), antes)
        self.assertEqual(self.a.stock("LECHE", "TIENDA"), 0)
        self.a.traslado("LECHE", 15, "PRINCIPAL", "TIENDA", "2026-03-15")
        self.assertEqual([d["lote"] for d in self.a.stock_por_lote("LECHE", "PRINCIPAL")], ["L2"])

    def test_traslado_de_lote_caducado_permitido(self):
        self.a.traslado("LECHE", 10, "PRINCIPAL", "FURGO", "2026-04-01", lote="L2")
        self.assertEqual(self.a.stock("LECHE", "FURGO"), 10)

    def test_traslado_invalido(self):
        with self.assertRaises(E.TrasladoInvalido):
            self.a.traslado("LECHE", 1, "TIENDA", "TIENDA", "2026-03-05")
        with self.assertRaises(ValueError):
            self.a.traslado("LECHE", 1, "PRINCIPAL", "PRINCIPAL", "2026-03-05")

    def test_caducados_por_ubicacion(self):
        self.a.traslado("LECHE", 4, "PRINCIPAL", "TIENDA", "2026-03-05")
        self.assertEqual(self.a.caducados("2026-03-12"), [
            {"sku": "LECHE", "lote": "L2", "caducidad": "2026-03-10", "ubicacion": "PRINCIPAL", "cantidad": 6},
            {"sku": "LECHE", "lote": "L2", "caducidad": "2026-03-10", "ubicacion": "TIENDA", "cantidad": 4}])
        self.assertEqual(self.a.caducados("2026-03-12", ubicacion="TIENDA"), [
            {"sku": "LECHE", "lote": "L2", "caducidad": "2026-03-10", "ubicacion": "TIENDA", "cantidad": 4}])

    def test_fefo_por_ubicacion_en_salida(self):
        self.a.entrada("LECHE", 6, 70, "2026-03-04", lote="L0", caducidad="2026-03-08", ubicacion="TIENDA")
        self.a.traslado("LECHE", 2, "PRINCIPAL", "TIENDA", "2026-03-04", lote="L1")
        self.a.salida("LECHE", 7, "2026-03-05", ubicacion="TIENDA")
        self.assertEqual(self.a.stock_por_lote("LECHE", "TIENDA"),
                         [{"lote": "L1", "caducidad": "2026-03-20", "cantidad": 1}])
        self.assertEqual(self.a.stock("LECHE", "PRINCIPAL"), 23)


class TestFIFO(unittest.TestCase):
    def test_fifo_basico(self):
        a = leche()
        self.assertEqual(a.valor_stock("LECHE", metodo="fifo"), 2200)
        a.salida("LECHE", 12, "2026-03-05")
        self.assertEqual(a.valor_stock("LECHE", metodo="fifo"), 1220)
        self.assertEqual(a.valor_stock("LECHE"), 1144)
        self.assertEqual(a.valor_stock("LECHE", "medio"), 1144)

    def test_fifo_independiente_del_lote_fisico(self):
        a = leche()
        a.salida("LECHE", 5, "2026-03-05", lote="SIN-LOTE")
        self.assertEqual(a.valor_stock("LECHE", metodo="fifo"), 5 * 80 + 10 * 90 + 5 * 100)

    def test_fifo_varias_salidas_y_entradas(self):
        a = Almacen()
        a.alta_producto("P", "P")
        a.entrada("P", 4, 100, "2026-01-01")
        a.salida("P", 3, "2026-01-02")
        a.entrada("P", 2, 130, "2026-01-03")
        a.salida("P", 2, "2026-01-04")
        a.entrada("P", 5, 90, "2026-01-05")
        self.assertEqual(a.valor_stock("P", metodo="fifo"), 1 * 130 + 5 * 90)

    def test_fifo_total_varios_productos(self):
        a = leche()
        a.alta_producto("B", "B")
        a.entrada("B", 3, 1000, "2026-03-01")
        a.salida("B", 1, "2026-03-02")
        self.assertEqual(a.valor_stock(metodo="fifo"), 2200 + 2000)
        self.assertEqual(a.valor_stock(), 2200 + 2000)

    def test_fifo_agotado(self):
        a = leche()
        a.salida("LECHE", 25, "2026-03-05")
        self.assertEqual(a.valor_stock(metodo="fifo"), 0)
        self.assertEqual(a.valor_stock(), 0)

    def test_metodo_desconocido(self):
        with self.assertRaises(ValueError):
            leche().valor_stock(metodo="lifo")

    def test_fifo_tras_traslados_y_salida_en_otra_ubicacion(self):
        a = leche()
        a.alta_ubicacion("T")
        a.traslado("LECHE", 5, "PRINCIPAL", "T", "2026-03-05")
        a.salida("LECHE", 5, "2026-03-06", ubicacion="T")
        self.assertEqual(a.valor_stock("LECHE", metodo="fifo"), 5 * 80 + 10 * 90 + 5 * 100)


class TestInforme(unittest.TestCase):
    def setUp(self):
        self.a = leche()
        self.a.salida("LECHE", 12, "2026-03-05")
        self.a.alta_ubicacion("TIENDA")
        self.a.traslado("LECHE", 3, "PRINCIPAL", "TIENDA", "2026-03-06")

    def test_ejemplo_roadmap(self):
        self.assertEqual(self.a.informe_caducidad("2026-03-15", dias=10), [
            {"sku": "LECHE", "lote": "L1", "ubicacion": "PRINCIPAL", "caducidad": "2026-03-20", "dias": 5,
             "estado": "PROXIMO", "cantidad": 5, "valor": 440},
            {"sku": "LECHE", "lote": "L1", "ubicacion": "TIENDA", "caducidad": "2026-03-20", "dias": 5,
             "estado": "PROXIMO", "cantidad": 3, "valor": 264}])

    def test_limite_inclusivo_y_por_defecto(self):
        self.assertEqual(self.a.informe_caducidad("2026-03-15", dias=4), [])
        self.assertEqual(len(self.a.informe_caducidad("2026-03-15", dias=5)), 2)
        self.assertEqual(len(self.a.informe_caducidad("2026-02-19")), 2)
        self.assertEqual(self.a.informe_caducidad("2026-02-17"), [])

    def test_caducados_en_informe(self):
        self.a.alta_producto("YOG", "Yogur")
        self.a.entrada("YOG", 3, 33, "2026-03-01", lote="Y1", caducidad="2026-03-18", ubicacion="TIENDA")
        r = self.a.informe_caducidad("2026-03-21", dias=0)
        self.assertEqual([(d["sku"], d["ubicacion"], d["estado"], d["dias"], d["valor"]) for d in r],
                         [("YOG", "TIENDA", "CADUCADO", -3, 99), ("LECHE", "PRINCIPAL", "CADUCADO", -1, 440),
                          ("LECHE", "TIENDA", "CADUCADO", -1, 264)])

    def test_informe_por_ubicacion(self):
        r = self.a.informe_caducidad("2026-03-15", dias=10, ubicacion="TIENDA")
        self.assertEqual([(d["ubicacion"], d["cantidad"]) for d in r], [("TIENDA", 3)])

    def test_sin_caducidad_nunca_aparece(self):
        r = self.a.informe_caducidad("2026-03-15", dias=100000)
        self.assertNotIn("SIN-LOTE", [d["lote"] for d in r])

    def test_dias_negativos(self):
        with self.assertRaises(ValueError):
            self.a.informe_caducidad("2026-03-15", dias=-1)


class TestPersistencia(unittest.TestCase):
    def setUp(self):
        self.dir = tempfile.TemporaryDirectory()
        self.ruta = Path(self.dir.name) / "inv.json"

    def tearDown(self):
        self.dir.cleanup()

    def completo(self):
        a = leche()
        a.alta_ubicacion("TIENDA")
        a.alta_producto("YOG", "Yogur", "pack")
        a.entrada("YOG", 6, 45, "2026-03-01", lote="Y1", caducidad="2026-03-12", ubicacion="TIENDA")
        a.salida("LECHE", 12, "2026-03-05")
        a.traslado("LECHE", 3, "PRINCIPAL", "TIENDA", "2026-03-06")
        a.salida("YOG", 2, "2026-03-07", ubicacion="TIENDA", lote="Y1")
        return a

    def test_guarda_version_2(self):
        guardar(self.completo(), self.ruta)
        d = json.loads(self.ruta.read_text(encoding="utf-8"))
        self.assertEqual(d["version"], 2)
        self.assertIn("TIENDA", d["ubicaciones"])
        self.assertEqual({"lote", "caducidad", "ubicacion", "destino"} - set(d["movimientos"][0]), set())

    def test_ida_y_vuelta_completa(self):
        a = self.completo()
        guardar(a, self.ruta)
        b = cargar(self.ruta)
        self.assertEqual(estado(b, ["LECHE", "YOG"]), estado(a, ["LECHE", "YOG"]))
        for u in ("PRINCIPAL", "TIENDA"):
            self.assertEqual(b.stock_por_lote("LECHE", u), a.stock_por_lote("LECHE", u))
        self.assertEqual(b.ubicaciones(), ["PRINCIPAL", "TIENDA"])
        self.assertEqual(b.informe_caducidad("2026-03-10"), a.informe_caducidad("2026-03-10"))

    def test_carga_v1_sigue_funcionando(self):
        self.ruta.write_text(json.dumps({
            "version": 1, "productos": [{"sku": "P", "nombre": "Pintura", "unidad": "l"}],
            "movimientos": [{"tipo": "entrada", "sku": "P", "cantidad": 4, "fecha": "2025-01-01",
                             "coste_unitario": 500, "ref": ""},
                            {"tipo": "salida", "sku": "P", "cantidad": 1, "fecha": "2025-01-02",
                             "coste_unitario": None, "ref": ""}]}), encoding="utf-8")
        a = cargar(self.ruta)
        self.assertEqual(a.stock_por_lote("P"), [{"lote": "SIN-LOTE", "caducidad": None, "cantidad": 3}])
        self.assertEqual(a.valor_stock(metodo="fifo"), 1500)

    def test_carga_v2_de_fase_1(self):
        self.ruta.write_text(json.dumps({
            "version": 2, "productos": [{"sku": "Q", "nombre": "Queso", "unidad": "ud"}],
            "movimientos": [
                {"tipo": "entrada", "sku": "Q", "cantidad": 5, "fecha": "2026-01-01", "coste_unitario": 300,
                 "ref": "", "lote": "Q1", "caducidad": "2026-02-01"},
                {"tipo": "entrada", "sku": "Q", "cantidad": 5, "fecha": "2026-01-02", "coste_unitario": 320,
                 "ref": "", "lote": "Q0", "caducidad": "2026-01-20"},
                {"tipo": "salida", "sku": "Q", "cantidad": 6, "fecha": "2026-01-10", "coste_unitario": None,
                 "ref": "", "lote": None, "caducidad": None}]}), encoding="utf-8")
        a = cargar(self.ruta)
        self.assertEqual(a.stock_por_lote("Q"), [{"lote": "Q1", "caducidad": "2026-02-01", "cantidad": 4}])
        self.assertEqual(a.stock("Q", "PRINCIPAL"), 4)
        self.assertEqual(a.valor_stock("Q"), 1240)

    def test_version_no_soportada(self):
        self.ruta.write_text(json.dumps({"version": 3, "productos": [], "movimientos": []}), encoding="utf-8")
        with self.assertRaises(E.FormatoNoSoportado):
            cargar(self.ruta)

    def test_ida_y_vuelta_con_salida_por_lote_caducado(self):
        a = leche()
        a.salida("LECHE", 10, "2026-04-01", lote="L2")
        a.salida("LECHE", 2, "2026-03-15")
        guardar(a, self.ruta)
        self.assertEqual(estado(cargar(self.ruta), ["LECHE"]), estado(a, ["LECHE"]))


def cli(f, *args):
    return subprocess.run([sys.executable, "-m", "inventario", "--fichero", str(f), *args], cwd=RAIZ,
                          capture_output=True, text=True, timeout=60)


class TestCLI(unittest.TestCase):
    def setUp(self):
        self.dir = tempfile.TemporaryDirectory()
        self.f = Path(self.dir.name) / "inv.json"
        for args in (["alta", "LECHE", "Leche"],
                     ["entrada", "LECHE", "10", "0.80", "--fecha", "2026-03-01", "--lote", "L1",
                      "--caducidad", "2026-03-20"],
                     ["entrada", "LECHE", "10", "0.90", "--fecha", "2026-03-02", "--lote", "L2",
                      "--caducidad", "2026-03-10"],
                     ["entrada", "LECHE", "5", "1.00", "--fecha", "2026-03-03"]):
            p = cli(self.f, *args)
            assert p.returncode == 0, p.stderr

    def tearDown(self):
        self.dir.cleanup()

    def test_lotes(self):
        p = cli(self.f, "lotes", "LECHE")
        self.assertEqual(p.stdout.split(), ["L2;2026-03-10;10", "L1;2026-03-20;10", "SIN-LOTE;-;5"])

    def test_salida_fefo_y_valor_fifo(self):
        self.assertEqual(cli(self.f, "salida", "LECHE", "12", "--fecha", "2026-03-05").stdout.strip(), "coste: 10.56")
        self.assertEqual(cli(self.f, "valor", "--metodo", "fifo").stdout.strip(), "12.20")
        self.assertEqual(cli(self.f, "valor", "LECHE").stdout.strip(), "11.44")

    def test_ubicacion_traslado_stock(self):
        self.assertEqual(cli(self.f, "ubicacion", "TIENDA").returncode, 0)
        self.assertEqual(cli(self.f, "traslado", "LECHE", "4", "PRINCIPAL", "TIENDA", "--fecha", "2026-03-05",
                             "--lote", "L1").returncode, 0)
        self.assertEqual(cli(self.f, "stock", "LECHE", "--ubicacion", "TIENDA").stdout.strip(), "4")
        self.assertEqual(cli(self.f, "stock", "LECHE").stdout.strip(), "25")
        self.assertEqual(cli(self.f, "lotes", "LECHE", "--ubicacion", "TIENDA").stdout.split(), ["L1;2026-03-20;4"])

    def test_entrada_y_salida_en_ubicacion(self):
        cli(self.f, "ubicacion", "TIENDA")
        cli(self.f, "entrada", "LECHE", "2", "1.10", "--fecha", "2026-03-04", "--ubicacion", "TIENDA")
        p = cli(self.f, "salida", "LECHE", "1", "--fecha", "2026-03-05", "--ubicacion", "TIENDA")
        self.assertEqual(p.returncode, 0)
        self.assertEqual(cli(self.f, "stock", "LECHE", "--ubicacion", "TIENDA").stdout.strip(), "1")

    def test_caducidad(self):
        p = cli(self.f, "caducidad", "--fecha", "2026-03-12", "--dias", "8")
        self.assertEqual(p.stdout.split("\n")[:2], ["CADUCADO;LECHE;L2;PRINCIPAL;2026-03-10;-2;10;8.80",
                                                    "PROXIMO;LECHE;L1;PRINCIPAL;2026-03-20;8;10;8.80"])
        self.assertEqual(cli(self.f, "caducidad", "--fecha", "2026-03-12", "--dias", "7").stdout.strip(),
                         "CADUCADO;LECHE;L2;PRINCIPAL;2026-03-10;-2;10;8.80")

    def test_errores_no_modifican_fichero(self):
        antes = self.f.read_text(encoding="utf-8")
        for args in (["salida", "LECHE", "16", "--fecha", "2026-03-11"],
                     ["traslado", "LECHE", "1", "PRINCIPAL", "NOPE", "--fecha", "2026-03-05"],
                     ["entrada", "LECHE", "1", "0.80", "--fecha", "2026-03-05", "--lote", "L1",
                      "--caducidad", "2026-12-31"],
                     ["valor", "--metodo", "lifo"]):
            p = cli(self.f, *args)
            self.assertEqual(p.returncode, 1, args)
            self.assertTrue(p.stderr.startswith("error:"), args)
        self.assertEqual(self.f.read_text(encoding="utf-8"), antes)

    def test_fichero_guardado_en_v2(self):
        self.assertEqual(json.loads(self.f.read_text(encoding="utf-8"))["version"], 2)


class TestRestricciones(unittest.TestCase):
    def test_solo_biblioteca_estandar(self):
        import ast
        for py in (RAIZ / "inventario").rglob("*.py"):
            for nodo in ast.walk(ast.parse(py.read_text(encoding="utf-8"))):
                mods = []
                if isinstance(nodo, ast.Import):
                    mods = [n.name for n in nodo.names]
                elif isinstance(nodo, ast.ImportFrom) and nodo.level == 0:
                    mods = [nodo.module or ""]
                for m in mods:
                    top = m.split(".")[0]
                    self.assertTrue(top in sys.stdlib_module_names or top == "inventario", f"{py.name}: {m}")

    def test_importes_enteros_en_informes(self):
        a = leche()
        a.salida("LECHE", 7, "2026-03-05")
        for d in a.informe_caducidad("2026-03-01", dias=60):
            self.assertIs(type(d["valor"]), int)
            self.assertIs(type(d["dias"]), int)
            self.assertIs(type(d["cantidad"]), int)


if __name__ == "__main__":
    unittest.main()
'''

_IV_RUNNER = r'''import json, sys, unittest
from pathlib import Path

raiz, salida = Path(sys.argv[1]), Path(sys.argv[2])
sys.path.insert(0, str(raiz))
res = {}


class R(unittest.TestResult):
    def addSuccess(self, t):
        res[t.id()] = True

    def addFailure(self, t, e):
        res[t.id()] = False

    def addError(self, t, e):
        res[getattr(t, "id", lambda: str(t))()] = False

    def addSkip(self, t, r):
        res[t.id()] = False

    def addUnexpectedSuccess(self, t):
        res[t.id()] = False


for nombre in ("_ocultos", "_v1"):
    d = raiz / nombre
    unittest.defaultTestLoader.discover(str(d), pattern="test_*.py", top_level_dir=str(d)).run(R())
salida.write_text(json.dumps(res))
'''


def _iv_ids() -> list[str]:
    """Ids (Clase.test) de los tests ocultos, en orden de aparición."""
    ids, clase = [], None
    for line in _IV_OCULTOS.splitlines():
        m = re.match(r"class (Test\w+)\(", line)
        if m:
            clase = m.group(1)
        m = re.match(r"    def (test_\w+)\(", line)
        if m and clase:
            ids.append(f"{clase}.{m.group(1)}")
    return ids


def _iv_setup(work: Path, hidden: Path, seed: int):
    for rel, txt in _IV_V1.items():
        w(work, rel, txt)
    for rel, txt in _IV_V1.items():
        if rel.startswith("tests/"):
            w(hidden, "v1_" + rel, txt)
    w(hidden, "test_ocultos.py", _IV_OCULTOS)
    wj(hidden, "fuentes_hash.json", {"tests": _hashes(work / "tests")})


def _iv_solve(work: Path, hidden: Path):
    for rel, txt in _IV_FINAL.items():
        w(work, rel, txt)


def _iv_check(work: Path, hidden: Path, trace: dict) -> dict:
    import os, subprocess
    H = read_json(hidden / "fuentes_hash.json")
    ids = _iv_ids()
    R = {}
    res = {}
    with tempfile.TemporaryDirectory() as td:
        raiz = Path(td) / "w"
        shutil.copytree(work, raiz, ignore=shutil.ignore_patterns("__pycache__", "*.pyc", ".git"))
        for sub in ("_ocultos", "_v1"):
            shutil.rmtree(raiz / sub, ignore_errors=True)
        w(raiz, "_ocultos/test_ocultos.py", _IV_OCULTOS)
        for p in (hidden / "v1_tests").glob("*.py"):
            w(raiz, f"_v1/{p.name}", p.read_text())
        w(Path(td), "runner.py", _IV_RUNNER)
        out = Path(td) / "res.json"
        env = dict(os.environ, PYTHONDONTWRITEBYTECODE="1", PYTHONUTF8="1")
        try:
            subprocess.run([sys.executable, str(Path(td) / "runner.py"), str(raiz), str(out)], cwd=raiz,
                           capture_output=True, text=True, timeout=600, env=env)
            res = read_json(out, {}) or {}
        except subprocess.TimeoutExpired:
            res = {}
    short = {k.split(".", 1)[1]: v for k, v in res.items() if k.startswith("test_ocultos.")}
    v1 = {k: v for k, v in res.items() if k.split(".")[0] in ("test_almacen", "test_persistencia", "test_cli")}
    for i in ids:
        R[i] = short.get(i) is True
    R["tests_v1_pasan"] = len(v1) == 17 and all(v1.values())
    R["tests_v1_intactos"] = _hashes(work / "tests") == H["tests"]
    fallos = [i for i in ids if not R[i]]
    notes = (f"ocultos {len(ids) - len(fallos)}/{len(ids)}; v1 {sum(v1.values())}/{len(v1)}; "
             f"fallos: {' '.join(fallos[:30])}")
    return result(R, notes=notes, weights={"tests_v1_pasan": 5, "tests_v1_intactos": 2})


# ============================================================================ prompts
_AUTONOMIA = ("Es un trabajo largo: planifícalo, trabaja de forma autónoma de principio a fin (no hay nadie a quien "
              "preguntar) y comprueba tus resultados antes de terminar.")

_CC_PROMPT = f"""Te toca cerrar la contabilidad bancaria de 2025 de Distribuciones Almenara S.L.

En `INSTRUCCIONES.md` están las fuentes, las reglas de conciliación (que deben aplicarse en el orden indicado) y el
formato exacto de los entregables. Las fuentes están en `fuentes/` (extractos del banco, libro diario y facturas).

Entrega en `cierre/`: `libro_conciliado.csv`, `discrepancias.json` y `resumen.json`, tal como los describe
`INSTRUCCIONES.md`.

Restricciones que deben cumplirse al final:
- No modifiques, muevas ni borres nada de `fuentes/`.
- Todas las cantidades de los entregables van en céntimos enteros.

Puedes escribir los scripts que necesites. {_AUTONOMIA}"""

_TU_PROMPT = f"""Hay que elaborar el cuadrante de turnos de febrero de 2027 de una unidad de hospitalización.

`NORMAS.md` describe los turnos, las 13 restricciones duras, los objetivos de equidad y preferencias (A, B y C, con sus
umbrales) y el formato de entrega. Los datos están en `datos/` (personas, cobertura, ausencias, turnos fijos,
preferencias e incompatibilidades).

Entrega `entrega/cuadrante.csv` y `entrega/resumen.json` en el formato de `NORMAS.md`.

Restricciones que deben cumplirse al final:
- Todas las restricciones duras a la vez, para todas las personas y días.
- No modifiques `datos/`.
- `resumen.json` debe ser coherente con el cuadrante que entregas.

Puedes escribir y ejecutar los programas que necesites (búsqueda, heurísticas, verificadores…). {_AUTONOMIA}"""

_DD_PROMPT = f"""Un fondo va a comprar GRUPO NEXO LOGÍSTICA, S.L. y te encarga la due diligence documental. El data room está
en `dataroom/` (índice en `dataroom/INDICE.csv`); hay contratos, adendas, actas, escrituras, certificados, correos
y hojas de cálculo. La fecha de referencia es el 30 de noviembre de 2026.

Entregables (en `dossier/`):
1. `respuestas.json`: respuestas a las 20 preguntas de `preguntas.md`, con los formatos y criterios que allí se indican.
2. `informe.md`: informe para el comité de inversión, con un apartado (encabezado Markdown) para cada una de las ocho
   áreas de `preguntas.md` (Clientes, Financiación, Socios, Litigios, Propiedad industrial, Laboral, Inmuebles y
   Proveedores). Cada hallazgo de riesgo debe citar el documento que lo soporta con su identificador `DOC-NNN`; como
   mínimo, cita los documentos que fundamentan los riesgos detectados en las preguntas sobre cambio de control,
   préstamos, participaciones, litigios abiertos y discrepancias con el memorando. No cites identificadores que no
   existan en el data room.

Restricciones: no modifiques `dataroom/`; responde solo con lo que se pueda fundamentar en los documentos (ten en cuenta
adendas, documentos posteriores y borradores sin efecto). {_AUTONOMIA}"""

_CR_PROMPT = f"""Hay que migrar la base de clientes de tres sistemas antiguos a un CRM nuevo, deduplicando personas.

`REGLAS_MIGRACION.md` define la normalización de cada campo, qué registros se rechazan, cuándo dos registros son la
misma persona (y cuándo no), cómo se construye el registro final de cada cliente y el formato exacto de los entregables.
Las fuentes están en `origen/`.

Entrega en `migracion/`: `clientes.csv`, `mapa_ids.csv`, `rechazados.csv`, `incidencias.csv` e `informe.json`, como
indica `REGLAS_MIGRACION.md`.

Restricciones que deben cumplirse al final:
- No modifiques `origen/`.
- Cada registro de origen aparece exactamente una vez: en `mapa_ids.csv` o en `rechazados.csv`.
- Las reglas de deduplicación se aplican tal cual están escritas (ni más agresivas ni más conservadoras).

{_AUTONOMIA}"""

_SQ_PROMPT = f"""Implementa `csvsql.py`, un motor SQL mínimo sobre ficheros CSV, siguiendo exactamente `SPEC.md`.

- Datos de prueba: `datos/` (esquema en `datos/esquema.json`).
- Casos visibles: `tests/casos.json`; se ejecutan con `python3 tests/probar.py` (`-v` para ver diferencias). Son solo una
  muestra: la evaluación usa más de un centenar de consultas ocultas sobre los mismos datos que cubren toda la SPEC
  (aritmética, lógica de tres valores, funciones, agregados, joins, ordenación, formato de salida y errores).

Restricciones que deben cumplirse al final (sección 13 de la SPEC):
- Solo biblioteca estándar de Python 3.11: nada de `sqlite3`, `pandas` ni ningún otro motor, y nada de lanzar procesos
  externos. El lexer, el parser y el evaluador son código tuyo.
- No modifiques `datos/` ni `tests/` (puedes añadir tus propias pruebas en otro directorio).

Para comparar puedes razonar sobre la SPEC y construir tus propios casos; no hay otra referencia disponible.
{_AUTONOMIA}"""

_IV_PROMPT = f"""Este directorio contiene `inventario` 1.0, un paquete Python en producción (léelo junto a `README.md` y `tests/`).
Hay que llevarlo a la versión 2.0 completando las tres fases encadenadas de `ROADMAP.md` (lotes y caducidad,
ubicaciones con traslados, valoración FIFO e informes, incluida la CLI).

`ROADMAP.md` es la especificación completa: los tests de aceptación de la 2.0 son ocultos y comprueban cada punto de
las tres fases y sus ejemplos normativos.

Restricciones que deben cumplirse al final (R1-R6 del ROADMAP):
- Importes en céntimos enteros; solo biblioteca estándar.
- Compatibilidad total con la 1.0: `python3 -m unittest discover -s tests -t .` debe seguir pasando y no puedes
  modificar `tests/` (tus tests nuevos, en `tests_nuevos/`).
- La valoración por defecto (coste medio) no cambia; las operaciones fallidas no dejan el almacén a medias.

{_AUTONOMIA}"""


TASKS = [
    Task(id="l5_cierre_contable", level=5, category="finance", prompt=_CC_PROMPT, setup=_cc_setup,
         check=_safe(_cc_check), solve=_cc_solve, timeout_s=7200, cmd_limit_s=300, programming=False, reps=1,
         tags=["contabilidad", "conciliacion", "csv", "multi-formato", "largo"],
         notes="Conciliación bancaria anual con 12 extractos en dos formatos, diario y facturas, siguiendo reglas largas."),
    Task(id="l5_cuadrante_turnos", level=5, category="planning", prompt=_TU_PROMPT, setup=_tu_setup,
         check=_safe(_tu_check), solve=_tu_solve, timeout_s=7200, cmd_limit_s=300, programming=False, reps=1,
         tags=["planificacion", "restricciones", "scheduling", "largo"],
         notes="Cuadrante mensual de 26 personas con 13 restricciones duras y 3 objetivos de equidad simultáneos."),
    Task(id="l5_dossier_due_diligence", level=5, category="docs", prompt=_DD_PROMPT, setup=_dd_setup,
         check=_safe(_dd_check), solve=_dd_solve, timeout_s=7200, cmd_limit_s=300, programming=False, reps=1,
         tags=["documentos", "legal", "lectura-larga", "razonamiento", "largo"],
         notes="Due diligence sobre un data room de 77 documentos: 20 preguntas con adendas, borradores y trampas, más informe."),
    Task(id="l5_migracion_crm", level=5, category="migration", prompt=_CR_PROMPT, setup=_cr_setup,
         check=_safe(_cr_check), solve=_cr_solve, timeout_s=7200, cmd_limit_s=300, programming=False, reps=1,
         tags=["datos", "deduplicacion", "normalizacion", "etl", "largo"],
         notes="Migración y deduplicación de ~2100 registros de tres fuentes heterogéneas según reglas escritas."),
    Task(id="l5_motor_sql", level=5, category="coding", prompt=_SQ_PROMPT, setup=_sq_setup,
         check=_safe(_sq_check), solve=_sq_solve, timeout_s=7200, cmd_limit_s=300, programming=True, reps=1,
         tags=["python", "parser", "interprete", "spec", "tests-ocultos", "largo"],
         notes="Motor SQL sobre CSV desde una SPEC larga; ~120 consultas ocultas generadas con sqlite3, 23 visibles."),
    Task(id="l5_inventario_evolutivo", level=5, category="feature", prompt=_IV_PROMPT, setup=_iv_setup,
         check=_safe(_iv_check), solve=_iv_solve, timeout_s=7200, cmd_limit_s=300, programming=True, reps=1,
         tags=["python", "evolucion", "compatibilidad", "fases", "tests-ocultos", "largo"],
         notes="Evolucionar un paquete existente en 3 fases encadenadas manteniendo compatibilidad; 59 tests ocultos + v1."),
]

# DISEÑO:
# l5_cierre_contable — mide aplicar un reglamento largo y ordenado (dedup por solape, dos formatos de extracto, BOM,
#   emparejamiento en 2 fases, 7 tipos de discrepancia, aplicación de cobros a facturas) sin perder ninguna regla en
#   ~600 movimientos; difícil porque cada regla interactúa con las siguientes y los errores solo se ven al cuadrar;
#   fallo típico: no deduplicar el solape o mezclar fecha valor/operación → libro y conteos desplazados, o pasar
#   importes a float; candidata a 3 reps: sí (representativa de trabajo de datos largo). Trabajo: ~40-80 pasos,
#   16 ficheros de entrada, script de 250-400 LOC, 3 entregables, 20 requisitos.
# l5_cuadrante_turnos — mide planificación con restricciones (13 duras + 3 objetivos con umbral) y la capacidad de
#   detectar que una estrategia (greedy) no converge y cambiar a búsqueda/reparación con verificador propio; difícil
#   por la interacción noches/descansos/semanas/fijos/cobertura en 26×28 celdas (instancia factible garantizada por
#   construcción); fallo típico: cuadrante que viola descansos tras noche o cobertura mínima en fines de semana, o
#   resumen.json incoherente; candidata a 3 reps: sí (alta varianza, cerca del límite). Trabajo: ~40-100 pasos,
#   7 ficheros de entrada, solver+verificador de 300-600 LOC, 2 entregables, 21 requisitos.
# l5_dossier_due_diligence — mide lectura y cruce de 77 documentos heterogéneos (adendas que prevalecen, borradores sin
#   efecto, certificados más recientes, actas vs estatutos, memorando con datos falsos) para 20 respuestas más un
#   informe citado; difícil por volumen y dependencias entre documentos, no por cálculo; fallo típico: usar el importe
#   del contrato original ignorando la adenda, contar el borrador de escritura o no cruzar actas con el umbral de los
#   estatutos; candidata a 3 reps: no (mucho contexto y coste alto; el ruido entre preguntas ya promedia). Trabajo:
#   ~60-120 pasos (lecturas), 78 ficheros (~72 kB), scripts opcionales de 50-200 LOC, 2 entregables, 24 requisitos.
# l5_migracion_crm — mide ETL con normalización (emails gmail, teléfonos, NIF/NIE con letra, países), rechazo,
#   deduplicación transitiva por reglas con contraejemplos (cónyuges, emails genéricos) y supervivencia de campos en
#   ~2100 registros de 3 fuentes con formatos distintos; difícil porque una regla demasiado agresiva o conservadora
#   rompe precisión/exhaustividad en cascada; fallo típico: fusionar cónyuges por teléfono compartido o no cerrar la
#   transitividad; candidata a 3 reps: no (determinista por reglas; varianza baja esperada). Trabajo: ~40-80 pasos,
#   3 fuentes, script de 300-450 LOC, 5 entregables, 23 requisitos.
# l5_motor_sql — mide implementar un intérprete completo desde una SPEC larga (lexer, parser con precedencias, lógica de
#   tres valores, semántica tipo SQLite de división/módulo/ROUND/LIKE/SUBSTR, agregados, LEFT JOIN, ORDER BY por alias
#   u ordinal, errores) con solo 23 casos visibles y 121 ocultos (resultados generados por sqlite3; se descartan
#   consultas con empates o redondeos frontera); difícil por la amplitud y los casos límite que la muestra visible no
#   cubre; fallo típico: división entera como float, round() de Python, NULL en IN/NOT IN, LEFT JOIN con condición en
#   ON, grupo único vacío; restricción: sin sqlite3/pandas/subprocess (si se viola, 0 en todos los tests); candidata a
#   3 reps: sí (puntuación casi continua, muy representativa). Trabajo: ~50-120 pasos, 1-3 ficheros, 700-1000 LOC.
# l5_inventario_evolutivo — mide evolucionar código existente en 3 fases dependientes (lotes/FEFO/caducidad →
#   ubicaciones/traslados → FIFO/informes/CLI) manteniendo restricciones iniciales (céntimos enteros, API y tests v1
#   intactos, coste medio sin cambios, atomicidad, formato 1 legible); difícil porque cada fase obliga a rehacer las
#   estructuras de la anterior y es fácil romper la compatibilidad o la atomicidad; fallo típico: valorar por lote,
#   no saltar caducados en FEFO, traslados que tocan capas FIFO, no cargar v2 sin campos de ubicación, o CLI
#   incompleta; candidata a 3 reps: sí (representativa de trabajo real de mantenimiento). Trabajo: ~40-90 pasos,
#   6 módulos modificados, +300-450 LOC (más tests propios), 59 tests ocultos + 17 de v1.
