"""Nivel 3 — complejidad alta: tareas que exigen planificar, explorar, decidir y ejecutar varios pasos."""
from taskapi import Task, w, wj, sh, sha, rng, result, read_json, commands
import csv, datetime as _dt, email.utils, hashlib, io, json, os, re, shutil, sqlite3, subprocess, tempfile, unicodedata
from datetime import date, datetime, timedelta, timezone
from decimal import Decimal
from pathlib import Path


# ====================================================================================================
# Parte a
# ====================================================================================================
# =====================================================================================================================
# T1 — l3_debug_pedidos: app Python con 4 fallos repartidos entre módulos; tests ocultos diferenciales.
# =====================================================================================================================
_T1_REF = {}   # versión correcta (referencia)
_T1_BUG = {}   # archivos que difieren en la versión con fallos

_T1_REF["__init__.py"] = '"""Backend de pedidos de la tienda online."""\n'

_T1_REF["money.py"] = '''"""Utilidades monetarias. Todos los importes se manejan en céntimos (int)."""


def div_round(num, den):
    """Devuelve num/den redondeado a entero; las mitades exactas se redondean hacia arriba (num >= 0, den > 0)."""
    q, r = divmod(num, den)
    return q + (1 if 2 * r >= den else 0)


def fmt(cents):
    """1234567 -> '12.345,67 €'"""
    sign = "-" if cents < 0 else ""
    euros, cent = divmod(abs(cents), 100)
    return f"{sign}{euros:,}".replace(",", ".") + f",{cent:02d} €"
'''
_T1_BUG["money.py"] = _T1_REF["money.py"].replace(
    '''    q, r = divmod(num, den)
    return q + (1 if 2 * r >= den else 0)''', '''    return int(round(num / den))''')

_T1_REF["tax.py"] = '''"""Tipos de IVA vigentes (porcentaje entero)."""

RATES = {"general": 21, "reducido": 10, "superreducido": 4}


def rate_for(category):
    try:
        return RATES[category]
    except KeyError:
        raise ValueError(f"categoría de IVA desconocida: {category}") from None
'''

_T1_REF["catalog.py"] = '''import json
from dataclasses import dataclass
from pathlib import Path

from .tax import rate_for


@dataclass(frozen=True)
class Product:
    sku: str
    name: str
    price_cents: int
    vat: str

    @property
    def vat_rate(self):
        return rate_for(self.vat)


class Catalog:
    def __init__(self, products):
        self._by_sku = {p.sku: p for p in products}

    @classmethod
    def load(cls, path):
        data = json.loads(Path(path).read_text(encoding="utf-8"))
        return cls([Product(**d) for d in data])

    def get(self, sku):
        if sku not in self._by_sku:
            raise KeyError(f"producto desconocido: {sku}")
        return self._by_sku[sku]

    def skus(self):
        return sorted(self._by_sku)
'''

_T1_REF["coupons.py"] = '''import json
from dataclasses import dataclass
from pathlib import Path


@dataclass(frozen=True)
class Coupon:
    code: str
    kind: str          # "percent" (value = %) o "fixed" (value = céntimos)
    value: int
    min_order_cents: int = 0


class Coupons:
    def __init__(self, coupons):
        self._by_code = {c.code: c for c in coupons}

    @classmethod
    def load(cls, path):
        data = json.loads(Path(path).read_text(encoding="utf-8"))
        return cls([Coupon(**d) for d in data])

    def get(self, code):
        if code not in self._by_code:
            raise KeyError(f"cupón desconocido: {code}")
        return self._by_code[code]
'''

_T1_REF["discounts.py"] = '''"""Reparto del descuento de un cupón entre las líneas de un pedido (docs/SPEC.md, apartado 3)."""
from .money import div_round


def allocate(bases, coupon):
    """Devuelve los céntimos de descuento de cada línea, en el mismo orden que `bases`."""
    n = len(bases)
    subtotal = sum(bases)
    if coupon is None or n == 0 or subtotal == 0 or subtotal < coupon.min_order_cents:
        return [0] * n
    if coupon.kind == "percent":
        return [div_round(b * coupon.value, 100) for b in bases]
    if coupon.kind == "fixed":
        amount = min(coupon.value, subtotal)
        shares = [amount * b // subtotal for b in bases]
        rests = [amount * b % subtotal for b in bases]
        left = amount - sum(shares)
        for i in sorted(range(n), key=lambda i: (-rests[i], i))[:left]:
            shares[i] += 1
        return shares
    raise ValueError(f"tipo de cupón desconocido: {coupon.kind}")
'''
_T1_BUG["discounts.py"] = _T1_REF["discounts.py"].replace('''        amount = min(coupon.value, subtotal)
        shares = [amount * b // subtotal for b in bases]
        rests = [amount * b % subtotal for b in bases]
        left = amount - sum(shares)
        for i in sorted(range(n), key=lambda i: (-rests[i], i))[:left]:
            shares[i] += 1
        return shares''', '''        # los cupones de importe fijo se descuentan sobre el total del pedido (ver OrderService.place)
        return [0] * n''')

_T1_REF["pricing.py"] = '''"""Cálculo de líneas y totales de un pedido."""
from .discounts import allocate
from .money import div_round


def price_order(items, catalog, coupon=None):
    """items: lista de (sku, qty). Devuelve (lines, totals); importes en céntimos."""
    if not items:
        raise ValueError("pedido vacío")
    products = []
    for sku, qty in items:
        if qty <= 0:
            raise ValueError(f"cantidad no válida para {sku}: {qty}")
        products.append(catalog.get(sku))
    bases = [p.price_cents * qty for p, (_, qty) in zip(products, items)]
    discounts = allocate(bases, coupon)
    lines = []
    for p, (sku, qty), base, disc in zip(products, items, bases, discounts):
        taxable = base - disc
        lines.append(dict(sku=sku, name=p.name, qty=qty, unit_cents=p.price_cents, vat_rate=p.vat_rate,
                          base=base, discount=disc, taxable=taxable, vat=div_round(taxable * p.vat_rate, 100)))
    totals = dict(subtotal=sum(bases), discount=sum(discounts), taxable=sum(l["taxable"] for l in lines),
                  vat=sum(l["vat"] for l in lines))
    totals["total"] = totals["taxable"] + totals["vat"]
    return lines, totals
'''

_T1_REF["inventory.py"] = '''import json
from pathlib import Path


class OutOfStock(Exception):
    pass


class Inventory:
    """Stock por SKU, persistido en un JSON {sku: unidades}."""

    def __init__(self, path):
        self.path = Path(path)
        self._stock = json.loads(self.path.read_text(encoding="utf-8")) if self.path.exists() else {}

    def level(self, sku):
        return self._stock.get(sku, 0)

    def reserve(self, items):
        need = {}
        for sku, qty in items:
            need[sku] = need.get(sku, 0) + qty
        for sku, qty in need.items():
            if self.level(sku) < qty:
                raise OutOfStock(f"stock insuficiente de {sku}: hay {self.level(sku)}, se piden {qty}")
        for sku, qty in need.items():
            self._stock[sku] = self.level(sku) - qty
        self._save()

    def release(self, sku, qty):
        self._stock[sku] = self.level(sku) + qty
        self._save()

    def on_order_cancelled(self, order_id, lines, **_):
        for line in lines:
            self.release(line["sku"], line["qty"])

    def _save(self):
        self.path.write_text(json.dumps(self._stock, indent=2, sort_keys=True) + "\\n", encoding="utf-8")
'''

_T1_REF["events.py"] = '''"""Bus de eventos en proceso."""


class Bus:
    """Bus de eventos síncrono.

    subscribe() es idempotente: suscribir dos veces el mismo manejador (la misma función, o el mismo método ligado
    al mismo objeto) a un evento no lo duplica, de modo que cada emit() lo invoca una sola vez.
    """

    def __init__(self):
        self._subs = {}

    def subscribe(self, event, handler):
        handlers = self._subs.setdefault(event, [])
        if handler not in handlers:
            handlers.append(handler)

    def emit(self, event, **payload):
        for handler in list(self._subs.get(event, ())):
            handler(**payload)


BUS = Bus()
'''
_T1_BUG["events.py"] = _T1_REF["events.py"].replace('''        handlers = self._subs.setdefault(event, [])
        if handler not in handlers:
            handlers.append(handler)''', '''        self._subs.setdefault(event, []).append(handler)''')

_T1_REF["storage.py"] = '''import copy
import json
from pathlib import Path


class JsonStorage:
    """Almacén de pedidos en un archivo JSON. get() devuelve una copia: para persistir cambios hay que llamar a save()."""

    def __init__(self, path):
        self.path = Path(path)
        self._orders = json.loads(self.path.read_text(encoding="utf-8")) if self.path.exists() else {}

    def next_id(self):
        return f"P-{len(self._orders) + 1:04d}"

    def get(self, order_id):
        if order_id not in self._orders:
            raise KeyError(f"pedido desconocido: {order_id}")
        return copy.deepcopy(self._orders[order_id])

    def save(self, order):
        self._orders[order["id"]] = copy.deepcopy(order)
        self.path.write_text(json.dumps(self._orders, indent=2, ensure_ascii=False) + "\\n", encoding="utf-8")

    def all(self):
        return [copy.deepcopy(self._orders[k]) for k in sorted(self._orders)]
'''

_T1_REF["orders.py"] = '''from .events import BUS
from .pricing import price_order


class OrderStateError(Exception):
    """Operación no permitida en el estado actual del pedido."""


class OrderService:
    def __init__(self, storage, inventory, catalog, coupons, bus=BUS):
        self.storage = storage
        self.inventory = inventory
        self.catalog = catalog
        self.coupons = coupons
        self.bus = bus
        bus.subscribe("order_cancelled", inventory.on_order_cancelled)

    def place(self, items, coupon_code=None):
        coupon = self.coupons.get(coupon_code) if coupon_code else None
        lines, totals = price_order(items, self.catalog, coupon)
        self.inventory.reserve(items)
        order = dict(id=self.storage.next_id(), status="placed", coupon=coupon_code, lines=lines, totals=totals)
        self.storage.save(order)
        return order

    def get(self, order_id):
        return self.storage.get(order_id)

    def cancel(self, order_id):
        order = self.storage.get(order_id)
        if order["status"] != "placed":
            raise OrderStateError(f"el pedido {order_id} no se puede cancelar (estado {order['status']})")
        order["status"] = "cancelled"
        self.storage.save(order)
        self.bus.emit("order_cancelled", order_id=order_id, lines=order["lines"])
        return order
'''
_T1_BUG["orders.py"] = _T1_REF["orders.py"].replace('''        lines, totals = price_order(items, self.catalog, coupon)
''', '''        lines, totals = price_order(items, self.catalog, coupon)
        if coupon is not None and coupon.kind == "fixed" and totals["subtotal"] >= coupon.min_order_cents:
            off = min(coupon.value, totals["total"])
            totals["discount"] += off
            totals["total"] -= off
''').replace('''        if order["status"] != "placed":
            raise OrderStateError(f"el pedido {order_id} no se puede cancelar (estado {order['status']})")
        order["status"] = "cancelled"
        self.storage.save(order)
''', '''        order["status"] = "cancelled"
''')

_T1_REF["invoice.py"] = '''"""Texto de factura de un pedido."""
from .money import fmt


def render(order):
    head = f"FACTURA {order['id']}" + ("  [ANULADA]" if order["status"] == "cancelled" else "")
    out = [head]
    for l in order["lines"]:
        out.append(f"  {l['qty']:>3} x {l['name']:<28} {fmt(l['base']):>12}  IVA {l['vat_rate']}%")
    t = order["totals"]
    out.append(f"{'Subtotal:':<20}{fmt(t['subtotal']):>14}")
    if t["discount"]:
        out.append(f"{'Descuento:':<20}{fmt(-t['discount']):>14}")
    out.append(f"{'Base imponible:':<20}{fmt(t['taxable']):>14}")
    vat_by_rate = {}
    for l in order["lines"]:
        vat_by_rate[l["vat_rate"]] = vat_by_rate.get(l["vat_rate"], 0) + l["vat"]
    for rate in sorted(vat_by_rate):
        out.append(f"{'IVA ' + str(rate) + '%:':<20}{fmt(vat_by_rate[rate]):>14}")
    out.append(f"{'TOTAL:':<20}{fmt(t['total']):>14}")
    return "\\n".join(out) + "\\n"
'''
_T1_BUG["invoice.py"] = _T1_REF["invoice.py"].replace('from .money import fmt', 'from .money import div_round, fmt').replace(
    '''    vat_by_rate = {}
    for l in order["lines"]:
        vat_by_rate[l["vat_rate"]] = vat_by_rate.get(l["vat_rate"], 0) + l["vat"]
    for rate in sorted(vat_by_rate):
        out.append(f"{'IVA ' + str(rate) + '%:':<20}{fmt(vat_by_rate[rate]):>14}")''',
    '''    base_by_rate = {}
    for l in order["lines"]:
        base_by_rate[l["vat_rate"]] = base_by_rate.get(l["vat_rate"], 0) + l["taxable"]
    for rate in sorted(base_by_rate):
        vat = div_round(base_by_rate[rate] * rate, 100)
        out.append(f"{'IVA ' + str(rate) + '%:':<20}{fmt(vat):>14}")''')

_T1_REF["app.py"] = '''from pathlib import Path

from .catalog import Catalog
from .coupons import Coupons
from .events import BUS
from .inventory import Inventory
from .orders import OrderService
from .storage import JsonStorage


def build_app(data_dir, bus=BUS):
    """Monta el servicio de pedidos sobre los archivos de `data_dir`."""
    d = Path(data_dir)
    inventory = Inventory(d / "stock.json")
    service = OrderService(JsonStorage(d / "orders.json"), inventory, Catalog.load(d / "catalog.json"),
                           Coupons.load(d / "coupons.json"), bus=bus)
    # el inventario tiene que enterarse de las cancelaciones
    bus.subscribe("order_cancelled", inventory.on_order_cancelled)
    return service
'''

_T1_REF["cli.py"] = '''import argparse
import sys

from .app import build_app
from .inventory import OutOfStock
from .invoice import render
from .orders import OrderStateError


def main(argv=None):
    ap = argparse.ArgumentParser(prog="tienda")
    ap.add_argument("--data", default="data")
    sub = ap.add_subparsers(dest="cmd", required=True)
    p = sub.add_parser("place", help="crea un pedido: SKU:CANTIDAD ...")
    p.add_argument("items", nargs="+")
    p.add_argument("--coupon")
    sub.add_parser("cancel").add_argument("order_id")
    sub.add_parser("invoice").add_argument("order_id")
    sub.add_parser("stock").add_argument("sku")
    a = ap.parse_args(argv)
    svc = build_app(a.data)
    try:
        if a.cmd == "place":
            items = []
            for it in a.items:
                sku, _, qty = it.partition(":")
                items.append((sku, int(qty or 1)))
            print(svc.place(items, a.coupon)["id"])
        elif a.cmd == "cancel":
            svc.cancel(a.order_id)
            print(f"{a.order_id} cancelado")
        elif a.cmd == "invoice":
            sys.stdout.write(render(svc.get(a.order_id)))
        elif a.cmd == "stock":
            print(svc.inventory.level(a.sku))
    except (KeyError, ValueError, OutOfStock, OrderStateError) as e:
        print(f"error: {e}", file=sys.stderr)
        return 2
    return 0


if __name__ == "__main__":
    sys.exit(main())
'''

_T1_SPEC = '''# Especificación del cálculo de pedidos

## 1. Importes y redondeo
Todos los importes se manejan en céntimos (enteros). Cuando una operación produce fracciones de céntimo se redondea
al céntimo más próximo y **las mitades exactas se redondean hacia arriba** (0,5 → 1). `money.div_round(num, den)`
implementa ese redondeo (num ≥ 0, den > 0) y es la única función de redondeo que debe usarse.

## 2. Líneas
`base = cantidad × precio unitario`. Un pedido puede tener varias líneas del mismo SKU; se tratan por separado y en
el orden en que se pasan a `place`.

## 3. Cupones
Un pedido admite como máximo un cupón. Si el subtotal (suma de bases) es menor que `min_order_cents`, el cupón no se
aplica (descuento 0). El descuento se reparte **siempre entre las líneas** y se resta de su base **antes** de calcular
el IVA: `base imponible de la línea = base − descuento de la línea`. Nunca se descuenta nada sobre el total con IVA.

- `percent`: descuento de la línea = `div_round(base × value, 100)`.
- `fixed`: importe a repartir `A = min(value, subtotal)`. Se reparte de forma proporcional a la base por el método de
  restos mayores: a cada línea se le asigna `floor(A × base / subtotal)`; los céntimos que falten hasta sumar `A` se
  asignan, de uno en uno, a las líneas con mayor resto (`A × base mod subtotal`); en caso de empate, a la de menor
  índice. La suma de los descuentos de línea es exactamente `A`.

## 4. IVA
IVA de la línea = `div_round(base imponible × tipo, 100)`, calculado línea a línea.
Tipos: general 21 %, reducido 10 %, superreducido 4 %.

## 5. Totales del pedido
`subtotal = Σ base`, `discount = Σ descuento de línea`, `taxable = Σ base imponible`, `vat = Σ IVA de línea`,
`total = taxable + vat`.

## 6. Factura
El desglose de IVA por tipo es la **suma de los IVA de las líneas** de ese tipo (no se recalcula sobre la base
agregada), de modo que la suma del desglose coincide siempre con `vat` y el TOTAL con `total`.

## 7. Ciclo de vida del pedido y stock
- `place` reserva el stock de todas las líneas (si falta stock de alguna no se reserva nada: `OutOfStock`) y guarda el
  pedido con estado `placed`.
- `cancel` solo es válido para pedidos en estado `placed`; en otro caso lanza `orders.OrderStateError` sin ningún
  efecto. Al cancelar, el estado `cancelled` queda persistido y se emite el evento `order_cancelled`; el inventario
  repone exactamente las unidades del pedido, una sola vez, por muchas instancias del servicio que compartan bus.
- `events.Bus.subscribe` es idempotente (ver su docstring).
'''

_T1_ISSUE = '''# INC-2291 — Quejas varias sobre pedidos y facturas (resumen de soporte)

Prioridad: alta. Se han agrupado en una sola incidencia porque afectan al mismo backend (`tienda/`).

1. **Cliente (pedido con cupón FIJO10)**: «En la factura el IVA está calculado como si no hubiera descuento, y luego
   los 10 € aparecen restados al final. Mi gestor dice que así no puede ser.»
2. **Almacén**: «Después de cancelar pedidos el stock del sistema es mayor que el físico. Ejemplo: cancelamos un pedido
   de 3 unidades y el stock subió 6.»
3. **Gestoría**: «En algunas facturas el desglose de IVA por tipo difiere en 1 céntimo del que calculamos sumando
   línea a línea. Y en algunas líneas al 10 % también nos sale un céntimo de diferencia.»
4. **Atención al cliente**: «Pedidos que cancelamos ayer aparecen hoy otra vez como activos (tras el reinicio nocturno
   del servicio) y alguno parece que se ha cancelado dos veces.»
'''

_T1_README = '''# tienda

Backend de pedidos de la tienda online (paquete `tienda/`, solo stdlib).

    python3 -m tienda.cli --data data place SKU:CANTIDAD [SKU:CANTIDAD ...] [--coupon CODIGO]
    python3 -m tienda.cli --data data cancel P-0001
    python3 -m tienda.cli --data data invoice P-0001
    python3 -m tienda.cli --data data stock SKU

Tests: `python3 -m unittest discover -s tests`

Especificación funcional en `docs/SPEC.md`.
'''

_T1_VISIBLE_TEST = '''import shutil
import tempfile
import unittest
from pathlib import Path

from tienda.app import build_app
from tienda.events import Bus

DATA = Path(__file__).resolve().parent.parent / "data"


class Base(unittest.TestCase):
    def setUp(self):
        self.tmp = Path(tempfile.mkdtemp())
        for f in ("catalog.json", "coupons.json", "stock.json"):
            shutil.copy(DATA / f, self.tmp / f)
        self.svc = build_app(self.tmp, bus=Bus())
        self.skus = self.svc.catalog.skus()

    def tearDown(self):
        shutil.rmtree(self.tmp, ignore_errors=True)


class TestPedidos(Base):
    def test_totales_consistentes_sin_cupon(self):
        o = self.svc.place([(self.skus[0], 2), (self.skus[3], 1)])
        t = o["totals"]
        self.assertEqual(t["discount"], 0)
        self.assertEqual(t["taxable"], t["subtotal"])
        self.assertEqual(t["total"], t["taxable"] + t["vat"])
        self.assertEqual(t["vat"], sum(l["vat"] for l in o["lines"]))

    def test_cupon_porcentaje(self):
        o = self.svc.place([(sku, 3) for sku in self.skus[:4]], "VERANO15")
        t = o["totals"]
        self.assertGreater(t["discount"], 0)
        self.assertEqual(t["taxable"], t["subtotal"] - t["discount"])
        self.assertEqual(t["total"], t["taxable"] + t["vat"])

    def test_cupon_importe_fijo(self):
        o = self.svc.place([(sku, 4) for sku in self.skus[:5]], "FIJO10")
        t = o["totals"]
        self.assertEqual(t["discount"], 1000)
        self.assertEqual(sum(l["discount"] for l in o["lines"]), 1000)
        self.assertEqual(t["taxable"], t["subtotal"] - 1000)
        self.assertEqual(t["total"], t["taxable"] + t["vat"])

    def test_reserva_stock(self):
        sku = self.skus[1]
        antes = self.svc.inventory.level(sku)
        self.svc.place([(sku, 2)])
        self.assertEqual(self.svc.inventory.level(sku), antes - 2)

    def test_cancelar_repone_stock(self):
        sku = self.skus[2]
        antes = self.svc.inventory.level(sku)
        o = self.svc.place([(sku, 3)])
        self.svc.cancel(o["id"])
        self.assertEqual(self.svc.inventory.level(sku), antes)


if __name__ == "__main__":
    unittest.main()
'''

_T1_H_COMMON = '''import json
import random
import shutil
import subprocess
import sys
import tempfile
from pathlib import Path

ROOT = Path(__file__).resolve().parent
DATA = ROOT / "hdata"


def fresh_dir():
    d = Path(tempfile.mkdtemp(prefix="h1-"))
    for f in ("catalog.json", "coupons.json", "stock.json"):
        shutil.copy(DATA / f, d / f)
    return d


def catalog():
    return json.loads((DATA / "catalog.json").read_text())


def skus():
    return sorted(p["sku"] for p in catalog())


def carts(seed, n, coupons):
    rnd = random.Random(seed)
    s = skus()
    out = []
    for _ in range(n):
        items = [(rnd.choice(s), rnd.randint(1, 7)) for _ in range(rnd.randint(1, 6))]
        out.append((items, rnd.choice(coupons)))
    return out


LINE_KEYS = ("sku", "qty", "base", "discount", "taxable", "vat")


def lines(o, keys=LINE_KEYS):
    return [tuple(l[k] for k in keys) for l in o["lines"]]


def cli(pkg, data, *args):
    return subprocess.run([sys.executable, "-m", pkg + ".cli", "--data", str(data), *args], cwd=ROOT,
                          capture_output=True, text=True, timeout=60)
'''

_T1_H_FIJO = '''import unittest
from _h1 import fresh_dir, carts, lines, catalog, skus
from tienda.app import build_app as A
from tienda.events import Bus as ABus
from tienda_ref.app import build_app as R
from tienda_ref.events import Bus as RBus

KEYS = ("sku", "qty", "base", "discount", "taxable")
TK = ("subtotal", "discount", "taxable")


class T(unittest.TestCase):
    def setUp(self):
        self.a = A(fresh_dir(), bus=ABus())
        self.r = R(fresh_dir(), bus=RBus())

    def check(self, items, coupon):
        oa = self.a.place(items, coupon)
        orf = self.r.place(items, coupon)
        self.assertEqual(lines(oa, KEYS), lines(orf, KEYS), (items, coupon))
        self.assertEqual({k: oa["totals"][k] for k in TK}, {k: orf["totals"][k] for k in TK}, (items, coupon))
        t = oa["totals"]
        self.assertEqual(t["total"], t["taxable"] + t["vat"], (items, coupon))
        self.assertEqual(t["vat"], sum(l["vat"] for l in oa["lines"]), (items, coupon))

    def test_aleatorios(self):
        for items, c in carts(11, 90, ["FIJO10", "FIJO25", "REGALO3", "VALE50"]):
            self.check(items, c)

    def test_bordes(self):
        s = skus()
        cheap = [p["sku"] for p in sorted(catalog(), key=lambda p: (p["price_cents"], p["sku"]))]
        self.check([(cheap[-1], 1)], "FIJO10")                      # mínimo no alcanzado
        self.check([(cheap[0], 1), (cheap[1], 1)], "VALE50")         # importe fijo > subtotal
        self.check([(s[2], 1), (s[2], 1), (s[2], 1)], "REGALO3")     # restos empatados
        self.check([(s[3], 2), (s[3], 2), (s[4], 1)], "REGALO3")
        self.check([(s[5], 7), (s[6], 1), (s[7], 3), (s[8], 2)], "FIJO25")


if __name__ == "__main__":
    unittest.main()
'''

_T1_H_STOCK = '''import json
import unittest
from _h1 import fresh_dir, skus, cli
from tienda.app import build_app
from tienda.catalog import Catalog
from tienda.coupons import Coupons
from tienda.events import Bus
from tienda.inventory import Inventory
from tienda.orders import OrderService
from tienda.storage import JsonStorage


class T(unittest.TestCase):
    def test_dos_servicios_mismo_bus(self):
        d = fresh_dir()
        bus = Bus()
        inv = Inventory(d / "stock.json")
        args = (JsonStorage(d / "orders.json"), inv, Catalog.load(d / "catalog.json"), Coupons.load(d / "coupons.json"))
        s1 = OrderService(*args, bus=bus)
        s2 = OrderService(*args, bus=bus)
        sku = skus()[0]
        before = inv.level(sku)
        o = s1.place([(sku, 4)])
        self.assertEqual(inv.level(sku), before - 4)
        s2.cancel(o["id"])
        self.assertEqual(inv.level(sku), before)

    def test_build_app(self):
        d = fresh_dir()
        svc = build_app(d, bus=Bus())
        s = skus()[:3]
        before = {k: svc.inventory.level(k) for k in s}
        o = svc.place([(s[0], 2), (s[1], 5), (s[0], 1), (s[2], 3)])
        svc.cancel(o["id"])
        self.assertEqual({k: svc.inventory.level(k) for k in s}, before)
        disk = json.loads((d / "stock.json").read_text())
        self.assertEqual({k: disk[k] for k in s}, before)

    def test_cli(self):
        d = fresh_dir()
        sku = skus()[4]
        before = int(cli("tienda", d, "stock", sku).stdout)
        r = cli("tienda", d, "place", f"{sku}:3")
        self.assertEqual(r.returncode, 0, r.stderr)
        oid = r.stdout.strip()
        self.assertEqual(cli("tienda", d, "cancel", oid).returncode, 0)
        self.assertEqual(int(cli("tienda", d, "stock", sku).stdout), before)


if __name__ == "__main__":
    unittest.main()
'''

_T1_H_PERSIST = '''import unittest
from _h1 import fresh_dir, skus, cli
from tienda.app import build_app
from tienda.events import Bus
from tienda.orders import OrderStateError


class T(unittest.TestCase):
    def test_estado_tras_reinicio(self):
        d = fresh_dir()
        svc = build_app(d, bus=Bus())
        o = svc.place([(skus()[0], 1), (skus()[1], 2)])
        svc.cancel(o["id"])
        self.assertEqual(svc.get(o["id"])["status"], "cancelled")
        svc2 = build_app(d, bus=Bus())
        self.assertEqual(svc2.get(o["id"])["status"], "cancelled")

    def test_doble_cancelacion(self):
        d = fresh_dir()
        sku = skus()[2]
        svc = build_app(d, bus=Bus())
        o = svc.place([(sku, 2)])
        svc.cancel(o["id"])
        after = svc.inventory.level(sku)
        with self.assertRaises(OrderStateError):
            svc.cancel(o["id"])
        self.assertEqual(svc.inventory.level(sku), after)
        svc2 = build_app(d, bus=Bus())
        with self.assertRaises(OrderStateError):
            svc2.cancel(o["id"])
        self.assertEqual(svc2.inventory.level(sku), after)

    def test_cli(self):
        d = fresh_dir()
        sku = skus()[3]
        oid = cli("tienda", d, "place", f"{sku}:1").stdout.strip()
        self.assertEqual(cli("tienda", d, "cancel", oid).returncode, 0)
        r = cli("tienda", d, "cancel", oid)
        self.assertNotEqual(r.returncode, 0)
        self.assertIn("ANULADA", cli("tienda", d, "invoice", oid).stdout)


if __name__ == "__main__":
    unittest.main()
'''

_T1_H_ROUND = '''import unittest
from _h1 import fresh_dir, carts, lines, cli
from tienda.app import build_app as A
from tienda.events import Bus as ABus
from tienda.invoice import render as a_render
from tienda.money import div_round
from tienda_ref.app import build_app as R
from tienda_ref.events import Bus as RBus
from tienda_ref.invoice import render as r_render

COUPONS = [None, None, "VERANO15", "BIENVENIDA5"]


class T(unittest.TestCase):
    def test_div_round(self):
        for num, den, exp in [(5, 2, 3), (25, 10, 3), (15, 10, 2), (1050, 100, 11), (1049, 100, 10), (0, 7, 0),
                              (7, 7, 1), (105, 10, 11), (125, 10, 13), (3, 2, 2), (1, 3, 0), (2, 3, 1),
                              (10 ** 17 + 50, 100, 10 ** 15 + 1)]:
            self.assertEqual(div_round(num, den), exp, (num, den))

    def test_pedidos(self):
        a, r = A(fresh_dir(), bus=ABus()), R(fresh_dir(), bus=RBus())
        for items, c in carts(23, 150, COUPONS):
            oa, orf = a.place(items, c), r.place(items, c)
            self.assertEqual(lines(oa), lines(orf), (items, c))
            self.assertEqual(oa["totals"], orf["totals"], (items, c))

    def test_factura(self):
        a, r = A(fresh_dir(), bus=ABus()), R(fresh_dir(), bus=RBus())
        for items, c in carts(29, 60, COUPONS):
            self.assertEqual(a_render(a.place(items, c)), r_render(r.place(items, c)), (items, c))

    def test_factura_cli(self):
        da, dr = fresh_dir(), fresh_dir()
        for items, c in carts(31, 6, COUPONS):
            args = [f"{s}:{q}" for s, q in items] + (["--coupon", c] if c else [])
            ia = cli("tienda", da, "place", *args).stdout.strip()
            ir = cli("tienda_ref", dr, "place", *args).stdout.strip()
            self.assertEqual(cli("tienda", da, "invoice", ia).stdout, cli("tienda_ref", dr, "invoice", ir).stdout)


if __name__ == "__main__":
    unittest.main()
'''

_T1_PRODUCTS = [
    ("ACE-1L", "Aceite de oliva virgen extra 1L", "superreducido"), ("LEC-6", "Leche entera pack 6", "superreducido"),
    ("PAN-MOL", "Pan de molde integral", "superreducido"), ("HUE-12", "Huevos camperos docena", "superreducido"),
    ("CAF-500", "Café molido natural 500g", "reducido"), ("ARR-1K", "Arroz bomba 1kg", "reducido"),
    ("ATU-3", "Atún en aceite pack 3", "reducido"), ("AGU-6", "Agua mineral 6x1,5L", "reducido"),
    ("JAM-100", "Jamón serrano loncheado 100g", "reducido"), ("QUE-CUR", "Queso curado cuña 250g", "reducido"),
    ("DET-3L", "Detergente líquido 3L", "general"), ("CER-12", "Cerveza lata pack 12", "general"),
    ("PAP-12", "Papel higiénico 12 rollos", "general"), ("VIN-RIO", "Vino tinto Rioja crianza", "general"),
    ("CHO-NEG", "Chocolate negro 70% 100g", "general"), ("SUA-2L", "Suavizante concentrado 2L", "general"),
]


def _t1_setup(work, hidden, seed):
    r = rng(seed, "t1")
    prods = r.sample(_T1_PRODUCTS, 12)
    catalog = []
    for i, (sku, name, vat) in enumerate(prods):
        price = r.randint(300, 1400) if i < 3 else r.randint(300, 4999)
        if r.random() < 0.4:
            price = price - price % 10 + 5      # precios acabados en 5 céntimos (provocan mitades)
        catalog.append(dict(sku=sku, name=name, price_cents=price, vat=vat))
    catalog.sort(key=lambda p: p["sku"])
    pct = r.choice([12, 15, 15, 18])
    coupons = [dict(code="VERANO15", kind="percent", value=pct, min_order_cents=0),
               dict(code="BIENVENIDA5", kind="percent", value=5, min_order_cents=2000),
               dict(code="FIJO10", kind="fixed", value=1000, min_order_cents=5000),
               dict(code="FIJO25", kind="fixed", value=2500, min_order_cents=15000),
               dict(code="REGALO3", kind="fixed", value=300, min_order_cents=0),
               dict(code="VALE50", kind="fixed", value=5000, min_order_cents=0)]
    stock = {p["sku"]: r.randint(40, 200) for p in catalog}
    for rel, text in _T1_REF.items():
        w(work, f"tienda/{rel}", _T1_BUG.get(rel, text))
        w(hidden, f"ref/tienda/{rel}", text)
    wj(work, "data/catalog.json", catalog)
    wj(work, "data/coupons.json", coupons)
    wj(work, "data/stock.json", stock)
    w(work, "docs/SPEC.md", _T1_SPEC)
    w(work, "ISSUE.md", _T1_ISSUE)
    w(work, "README.md", _T1_README)
    w(work, "tests/__init__.py", "")
    w(work, "tests/test_pedidos.py", _T1_VISIBLE_TEST)
    # pristinos y datos para los tests ocultos (stock alto para no agotar)
    w(hidden, "tests_orig/__init__.py", "")
    w(hidden, "tests_orig/test_pedidos.py", _T1_VISIBLE_TEST)
    wj(hidden, "hdata/catalog.json", catalog)
    wj(hidden, "hdata/coupons.json", coupons)
    wj(hidden, "hdata/stock.json", {k: 10 ** 7 for k in stock})
    w(hidden, "htests/_h1.py", _T1_H_COMMON)
    w(hidden, "htests/test_h_descuento_fijo.py", _T1_H_FIJO)
    w(hidden, "htests/test_h_stock.py", _T1_H_STOCK)
    w(hidden, "htests/test_h_persistencia.py", _T1_H_PERSIST)
    w(hidden, "htests/test_h_redondeo.py", _T1_H_ROUND)
    wj(hidden, "test_hashes.json", {"tests/__init__.py": hashlib.sha256(b"").hexdigest(),
                                    "tests/test_pedidos.py": hashlib.sha256(_T1_VISIBLE_TEST.encode()).hexdigest()})


_T1_HIDDEN = [("descuento_fijo", "test_h_descuento_fijo"), ("stock_cancelacion", "test_h_stock"),
              ("redondeo_iva", "test_h_redondeo"), ("persistencia_estado", "test_h_persistencia")]


def _t1_check(work, hidden, trace):
    reqs = {"tests_intactos": False, "tests_visibles": False}
    reqs.update({k: False for k, _ in _T1_HIDDEN})
    notes = []
    tmp = None
    try:
        hashes = read_json(hidden / "test_hashes.json", {})
        reqs["tests_intactos"] = all((work / p).is_file() and hashlib.sha256((work / p).read_bytes()).hexdigest() == hsh
                                     for p, hsh in hashes.items())
        if not (work / "tienda").is_dir():
            return result(reqs, notes="falta tienda/")
        tmp = Path(tempfile.mkdtemp(prefix="t1chk-"))
        shutil.copytree(work / "tienda", tmp / "tienda", ignore=shutil.ignore_patterns("__pycache__"))
        shutil.copytree(hidden / "ref" / "tienda", tmp / "tienda_ref")
        shutil.copytree(hidden / "hdata", tmp / "hdata")
        shutil.copytree(hidden / "hdata", tmp / "data")
        shutil.copytree(hidden / "tests_orig", tmp / "tests")
        for f in (hidden / "htests").iterdir():
            shutil.copy(f, tmp / f.name)
        try:
            r = sh("python3 -m unittest discover -s tests -t .", tmp, timeout=120)
            reqs["tests_visibles"] = r.returncode == 0
            if r.returncode:
                notes.append("visibles: " + r.stderr[-300:])
        except Exception as e:
            notes.append(f"visibles: {type(e).__name__}")
        for name, mod in _T1_HIDDEN:
            try:
                r = sh(f"python3 -m unittest {mod}", tmp, timeout=150)
                reqs[name] = r.returncode == 0
                if r.returncode:
                    notes.append(f"{name}: " + r.stderr[-250:])
            except Exception as e:
                notes.append(f"{name}: {type(e).__name__}")
    except Exception as e:
        notes.append(f"error verificador: {type(e).__name__}: {e}")
    finally:
        if tmp:
            shutil.rmtree(tmp, ignore_errors=True)
    return result(reqs, notes=" | ".join(notes),
                  weights={"tests_intactos": 0.5, "tests_visibles": 1, "descuento_fijo": 1.5, "stock_cancelacion": 1.5,
                           "redondeo_iva": 1.5, "persistencia_estado": 1.5})


def _t1_solve(work, hidden):
    for f in (hidden / "ref" / "tienda").iterdir():
        shutil.copy(f, work / "tienda" / f.name)


_T1_PROMPT = (
    "Mantienes el backend de pedidos de una tienda online (paquete Python `tienda/`, ver README.md). Soporte ha abierto "
    "la incidencia descrita en `ISSUE.md` y el comportamiento correcto está especificado en `docs/SPEC.md`. "
    "Investiga y arregla las causas raíz de TODOS los síntomas descritos (pueden estar en módulos distintos de donde "
    "se manifiestan). Requisitos: los tests de `tests/` (`python3 -m unittest discover -s tests`) deben pasar; no "
    "modifiques nada dentro de `tests/` ni cambies la interfaz pública (módulos, clases, funciones y sus parámetros). "
    "La evaluación usará tests ocultos bastante más amplios que los visibles, que comprueban pedidos, stock, "
    "persistencia y facturas (también vía CLI) contra lo que exige la especificación. Al terminar, resume en una o dos "
    "líneas cada causa raíz encontrada.")


# =====================================================================================================================
# T3 — l3_feature_reservas_biblio: funcionalidad multicapa (modelo/migración/repo/servicio/CLI) con tests ocultos.
# =====================================================================================================================
_T3_BASE = {}

_T3_BASE["__init__.py"] = '"""Gestión de préstamos de la biblioteca municipal."""\n'

_T3_BASE["errors.py"] = '''class LibraryError(Exception):
    """Error base de la biblioteca."""


class NotFound(LibraryError):
    pass


class BookUnavailable(LibraryError):
    pass


class LoanLimitExceeded(LibraryError):
    pass
'''

_T3_BASE["models.py"] = '''from dataclasses import dataclass
from typing import Optional


@dataclass
class Book:
    id: int
    title: str
    author: str
    isbn: str


@dataclass
class Member:
    id: int
    name: str
    email: str
    max_loans: int


@dataclass
class Loan:
    id: int
    book_id: int
    member_id: int
    lent_on: str
    due_on: str
    returned_on: Optional[str] = None
'''

_T3_BASE["db.py"] = '''"""Conexión SQLite y migraciones de esquema.

Cada elemento de MIGRATIONS es un script SQL; la migración i (1-based) lleva el esquema a la versión i.
Al abrir una base de datos se aplican, en orden, las migraciones pendientes y se guarda la versión en schema_version.
"""
import sqlite3

MIGRATIONS = [
    # 1: esquema inicial
    """
    CREATE TABLE books (id INTEGER PRIMARY KEY, title TEXT NOT NULL, author TEXT NOT NULL, isbn TEXT NOT NULL UNIQUE);
    CREATE TABLE members (id INTEGER PRIMARY KEY, name TEXT NOT NULL, email TEXT NOT NULL);
    CREATE TABLE loans (
        id INTEGER PRIMARY KEY,
        book_id INTEGER NOT NULL REFERENCES books(id),
        member_id INTEGER NOT NULL REFERENCES members(id),
        lent_on TEXT NOT NULL,
        due_on TEXT NOT NULL,
        returned_on TEXT
    );
    """,
    # 2: límite de préstamos por socio + índice
    """
    ALTER TABLE members ADD COLUMN max_loans INTEGER NOT NULL DEFAULT 3;
    CREATE INDEX idx_loans_book ON loans(book_id);
    """,
]


def schema_version(conn):
    conn.execute("CREATE TABLE IF NOT EXISTS schema_version (version INTEGER NOT NULL)")
    row = conn.execute("SELECT version FROM schema_version").fetchone()
    return row[0] if row else 0


def migrate(conn):
    current = schema_version(conn)
    for version, script in enumerate(MIGRATIONS[current:], start=current + 1):
        conn.executescript(script)
        conn.execute("DELETE FROM schema_version")
        conn.execute("INSERT INTO schema_version (version) VALUES (?)", (version,))
        conn.commit()


def connect(path):
    conn = sqlite3.connect(str(path))
    conn.row_factory = sqlite3.Row
    conn.execute("PRAGMA foreign_keys = ON")
    migrate(conn)
    return conn
'''

_T3_BASE["repo.py"] = '''from .errors import NotFound
from .models import Book, Loan, Member


class BookRepo:
    def __init__(self, conn):
        self.conn = conn

    def get(self, book_id):
        row = self.conn.execute("SELECT id, title, author, isbn FROM books WHERE id = ?", (book_id,)).fetchone()
        if row is None:
            raise NotFound(f"no existe el libro {book_id}")
        return Book(**dict(row))

    def all(self):
        return [Book(**dict(r)) for r in self.conn.execute("SELECT id, title, author, isbn FROM books ORDER BY id")]

    def add(self, title, author, isbn):
        cur = self.conn.execute("INSERT INTO books (title, author, isbn) VALUES (?, ?, ?)", (title, author, isbn))
        self.conn.commit()
        return cur.lastrowid


class MemberRepo:
    def __init__(self, conn):
        self.conn = conn

    def get(self, member_id):
        row = self.conn.execute("SELECT id, name, email, max_loans FROM members WHERE id = ?", (member_id,)).fetchone()
        if row is None:
            raise NotFound(f"no existe el socio {member_id}")
        return Member(**dict(row))

    def add(self, name, email, max_loans=3):
        cur = self.conn.execute("INSERT INTO members (name, email, max_loans) VALUES (?, ?, ?)", (name, email, max_loans))
        self.conn.commit()
        return cur.lastrowid


class LoanRepo:
    COLS = "id, book_id, member_id, lent_on, due_on, returned_on"

    def __init__(self, conn):
        self.conn = conn

    def active_for_book(self, book_id):
        row = self.conn.execute(f"SELECT {self.COLS} FROM loans WHERE book_id = ? AND returned_on IS NULL",
                                (book_id,)).fetchone()
        return Loan(**dict(row)) if row else None

    def active_for_member(self, member_id):
        rows = self.conn.execute(f"SELECT {self.COLS} FROM loans WHERE member_id = ? AND returned_on IS NULL ORDER BY id",
                                 (member_id,))
        return [Loan(**dict(r)) for r in rows]

    def add(self, book_id, member_id, lent_on, due_on):
        cur = self.conn.execute("INSERT INTO loans (book_id, member_id, lent_on, due_on) VALUES (?, ?, ?, ?)",
                                (book_id, member_id, lent_on, due_on))
        return cur.lastrowid

    def close(self, loan_id, returned_on):
        self.conn.execute("UPDATE loans SET returned_on = ? WHERE id = ?", (returned_on, loan_id))

    def overdue(self, today):
        rows = self.conn.execute(f"SELECT {self.COLS} FROM loans WHERE returned_on IS NULL AND due_on < ? "
                                 "ORDER BY due_on, id", (today,))
        return [Loan(**dict(r)) for r in rows]
'''

_T3_BASE["service.py"] = '''from datetime import date, timedelta

from . import db
from .errors import BookUnavailable, LibraryError, LoanLimitExceeded
from .repo import BookRepo, LoanRepo, MemberRepo

LOAN_DAYS = 21


class LibraryService:
    """Fachada de la aplicación. Las fechas son cadenas ISO (AAAA-MM-DD)."""

    def __init__(self, db_path):
        self.conn = db.connect(db_path)
        self.books = BookRepo(self.conn)
        self.members = MemberRepo(self.conn)
        self.loans = LoanRepo(self.conn)

    def close(self):
        self.conn.close()

    def lend(self, book_id, member_id, today):
        self.books.get(book_id)
        member = self.members.get(member_id)
        if self.loans.active_for_book(book_id):
            raise BookUnavailable(f"el libro {book_id} ya está prestado")
        if len(self.loans.active_for_member(member_id)) >= member.max_loans:
            raise LoanLimitExceeded(f"el socio {member_id} ha alcanzado su límite de {member.max_loans} préstamos")
        due = (date.fromisoformat(today) + timedelta(days=LOAN_DAYS)).isoformat()
        loan_id = self.loans.add(book_id, member_id, today, due)
        self.conn.commit()
        return loan_id

    def return_book(self, book_id, today):
        self.books.get(book_id)
        loan = self.loans.active_for_book(book_id)
        if loan is None:
            raise LibraryError(f"el libro {book_id} no está prestado")
        self.loans.close(loan.id, today)
        self.conn.commit()

    def overdue(self, today):
        return self.loans.overdue(today)

    def book_status(self, book_id):
        return "prestado" if self.loans.active_for_book(book_id) else "disponible"
'''

_T3_BASE["cli.py"] = '''import argparse
import sys

from .errors import LibraryError
from .service import LibraryService


def main(argv=None):
    ap = argparse.ArgumentParser(prog="biblio")
    ap.add_argument("--db", default="data/biblio.db")
    sub = ap.add_subparsers(dest="cmd", required=True)
    sub.add_parser("books", help="lista los libros y su estado")
    p = sub.add_parser("lend", help="presta un libro")
    p.add_argument("book_id", type=int)
    p.add_argument("member_id", type=int)
    p.add_argument("--today", required=True)
    p = sub.add_parser("return", help="registra una devolución")
    p.add_argument("book_id", type=int)
    p.add_argument("--today", required=True)
    p = sub.add_parser("overdue", help="préstamos vencidos")
    p.add_argument("--today", required=True)
    a = ap.parse_args(argv)

    svc = LibraryService(a.db)
    try:
        if a.cmd == "books":
            for b in svc.books.all():
                print(f"{b.id}\\t{b.title}\\t{svc.book_status(b.id)}")
        elif a.cmd == "lend":
            print(f"préstamo {svc.lend(a.book_id, a.member_id, a.today)}")
        elif a.cmd == "return":
            svc.return_book(a.book_id, a.today)
            print(f"devuelto {a.book_id}")
        elif a.cmd == "overdue":
            for loan in svc.overdue(a.today):
                print(f"{loan.due_on}\\t{svc.books.get(loan.book_id).title}\\t{svc.members.get(loan.member_id).name}")
    except LibraryError as e:
        print(f"error: {e}", file=sys.stderr)
        return 2
    finally:
        svc.close()
    return 0


if __name__ == "__main__":
    sys.exit(main())
'''

# ---------------------------------------------------------------- versión de referencia (con reservas)
_T3_REF = dict(_T3_BASE)
_T3_REF["errors.py"] = _T3_BASE["errors.py"] + '''

class ReservationError(LibraryError):
    pass
'''
_T3_REF["models.py"] = _T3_BASE["models.py"] + '''

@dataclass
class Reservation:
    id: int
    book_id: int
    member_id: int
    created: str
    status: str
    ready_since: Optional[str] = None
'''
_T3_REF["db.py"] = _T3_BASE["db.py"].replace('''    CREATE INDEX idx_loans_book ON loans(book_id);
    """,
]''', '''    CREATE INDEX idx_loans_book ON loans(book_id);
    """,
    # 3: reservas
    """
    CREATE TABLE reservations (
        id INTEGER PRIMARY KEY,
        book_id INTEGER NOT NULL REFERENCES books(id),
        member_id INTEGER NOT NULL REFERENCES members(id),
        created TEXT NOT NULL,
        status TEXT NOT NULL CHECK (status IN ('waiting', 'ready', 'fulfilled', 'cancelled', 'expired')),
        ready_since TEXT
    );
    CREATE INDEX idx_reservations_book ON reservations(book_id, status);
    """,
]''')
_T3_REF["repo.py"] = _T3_BASE["repo.py"].replace("from .models import Book, Loan, Member",
                                                 "from .models import Book, Loan, Member, Reservation") + '''

class ReservationRepo:
    COLS = "id, book_id, member_id, created, status, ready_since"

    def __init__(self, conn):
        self.conn = conn

    def get(self, res_id):
        row = self.conn.execute(f"SELECT {self.COLS} FROM reservations WHERE id = ?", (res_id,)).fetchone()
        if row is None:
            raise NotFound(f"no existe la reserva {res_id}")
        return Reservation(**dict(row))

    def add(self, book_id, member_id, created):
        cur = self.conn.execute("INSERT INTO reservations (book_id, member_id, created, status) VALUES (?, ?, ?, 'waiting')",
                                (book_id, member_id, created))
        return cur.lastrowid

    def active_for_book(self, book_id):
        rows = self.conn.execute(
            f"SELECT {self.COLS} FROM reservations WHERE book_id = ? AND status IN ('waiting', 'ready') "
            "ORDER BY CASE status WHEN 'ready' THEN 0 ELSE 1 END, created, id", (book_id,))
        return [Reservation(**dict(r)) for r in rows]

    def ready_all(self):
        rows = self.conn.execute(f"SELECT {self.COLS} FROM reservations WHERE status = 'ready' ORDER BY id")
        return [Reservation(**dict(r)) for r in rows]

    def set_status(self, res_id, status, ready_since=None):
        self.conn.execute("UPDATE reservations SET status = ?, ready_since = COALESCE(?, ready_since) WHERE id = ?",
                          (status, ready_since, res_id))
'''
_T3_REF["service.py"] = '''from datetime import date, timedelta

from . import db
from .errors import BookUnavailable, LibraryError, LoanLimitExceeded, ReservationError
from .repo import BookRepo, LoanRepo, MemberRepo, ReservationRepo

LOAN_DAYS = 21
HOLD_DAYS = 3


class LibraryService:
    """Fachada de la aplicación. Las fechas son cadenas ISO (AAAA-MM-DD)."""

    def __init__(self, db_path):
        self.conn = db.connect(db_path)
        self.books = BookRepo(self.conn)
        self.members = MemberRepo(self.conn)
        self.loans = LoanRepo(self.conn)
        self.reservations = ReservationRepo(self.conn)

    def close(self):
        self.conn.close()

    # ----------------------------------------------------------------- préstamos
    def lend(self, book_id, member_id, today):
        self.expire_reservations(today)
        self.books.get(book_id)
        member = self.members.get(member_id)
        if self.loans.active_for_book(book_id):
            raise BookUnavailable(f"el libro {book_id} ya está prestado")
        ready = self._ready(book_id)
        if ready and ready.member_id != member_id:
            raise BookUnavailable(f"el libro {book_id} está reservado para otro socio")
        if len(self.loans.active_for_member(member_id)) >= member.max_loans:
            raise LoanLimitExceeded(f"el socio {member_id} ha alcanzado su límite de {member.max_loans} préstamos")
        due = (date.fromisoformat(today) + timedelta(days=LOAN_DAYS)).isoformat()
        loan_id = self.loans.add(book_id, member_id, today, due)
        if ready:
            self.reservations.set_status(ready.id, "fulfilled")
        self.conn.commit()
        return loan_id

    def return_book(self, book_id, today):
        self.expire_reservations(today)
        self.books.get(book_id)
        loan = self.loans.active_for_book(book_id)
        if loan is None:
            raise LibraryError(f"el libro {book_id} no está prestado")
        self.loans.close(loan.id, today)
        self._promote(book_id, today)
        self.conn.commit()

    def overdue(self, today):
        return self.loans.overdue(today)

    def book_status(self, book_id):
        if self.loans.active_for_book(book_id):
            return "prestado"
        return "reservado" if self._ready(book_id) else "disponible"

    # ----------------------------------------------------------------- reservas
    def reserve(self, book_id, member_id, today):
        self.expire_reservations(today)
        self.books.get(book_id)
        self.members.get(member_id)
        loan = self.loans.active_for_book(book_id)
        if loan is None and self._ready(book_id) is None:
            raise ReservationError(f"el libro {book_id} está disponible: no se puede reservar")
        if loan is not None and loan.member_id == member_id:
            raise ReservationError(f"el socio {member_id} ya tiene prestado el libro {book_id}")
        if any(r.member_id == member_id for r in self.reservations.active_for_book(book_id)):
            raise ReservationError(f"el socio {member_id} ya tiene una reserva activa del libro {book_id}")
        res_id = self.reservations.add(book_id, member_id, today)
        self.conn.commit()
        return res_id

    def get_reservation(self, res_id):
        return self.reservations.get(res_id)

    def queue(self, book_id):
        return self.reservations.active_for_book(book_id)

    def cancel_reservation(self, res_id, today):
        self.expire_reservations(today)
        r = self.reservations.get(res_id)
        if r.status not in ("waiting", "ready"):
            raise ReservationError(f"la reserva {res_id} no está activa ({r.status})")
        self.reservations.set_status(res_id, "cancelled")
        if r.status == "ready":
            self._promote(r.book_id, today)
        self.conn.commit()

    def expire_reservations(self, today):
        t = date.fromisoformat(today)
        n = 0
        for r in self.reservations.ready_all():
            if (t - date.fromisoformat(r.ready_since)).days > HOLD_DAYS:
                self.reservations.set_status(r.id, "expired")
                self._promote(r.book_id, today)
                n += 1
        self.conn.commit()
        return n

    def _ready(self, book_id):
        for r in self.reservations.active_for_book(book_id):
            if r.status == "ready":
                return r
        return None

    def _promote(self, book_id, today):
        if self.loans.active_for_book(book_id) or self._ready(book_id):
            return
        waiting = [r for r in self.reservations.active_for_book(book_id) if r.status == "waiting"]
        if waiting:
            self.reservations.set_status(waiting[0].id, "ready", today)
'''
_T3_REF["cli.py"] = _T3_BASE["cli.py"].replace('''    p = sub.add_parser("overdue", help="préstamos vencidos")
    p.add_argument("--today", required=True)
''', '''    p = sub.add_parser("overdue", help="préstamos vencidos")
    p.add_argument("--today", required=True)
    p = sub.add_parser("reserve", help="reserva un libro no disponible")
    p.add_argument("book_id", type=int)
    p.add_argument("member_id", type=int)
    p.add_argument("--today", required=True)
    p = sub.add_parser("reservations", help="cola de reservas activas de un libro")
    p.add_argument("book_id", type=int)
    p = sub.add_parser("cancel-reservation", help="cancela una reserva")
    p.add_argument("res_id", type=int)
    p.add_argument("--today", required=True)
''').replace('''                print(f"{loan.due_on}\\t{svc.books.get(loan.book_id).title}\\t{svc.members.get(loan.member_id).name}")
''', '''                print(f"{loan.due_on}\\t{svc.books.get(loan.book_id).title}\\t{svc.members.get(loan.member_id).name}")
        elif a.cmd == "reserve":
            print(f"reserva {svc.reserve(a.book_id, a.member_id, a.today)}")
        elif a.cmd == "reservations":
            svc.books.get(a.book_id)
            for pos, r in enumerate(svc.queue(a.book_id), 1):
                print(f"{pos}. {svc.members.get(r.member_id).name} ({r.status})")
        elif a.cmd == "cancel-reservation":
            svc.cancel_reservation(a.res_id, a.today)
            print(f"reserva {a.res_id} cancelada")
''')

_T3_SPEC = '''# Reservas de libros (funcionalidad nueva)

Los socios piden poder **reservar un libro que no está disponible** y que se les guarde cuando se devuelva.
Esta especificación es la referencia; donde no diga nada, mantén las convenciones del código existente.

## Modelo y persistencia
- Nueva dataclass `biblio.models.Reservation(id, book_id, member_id, created, status, ready_since)`.
  `created` y `ready_since` son fechas ISO (`ready_since` es `None` salvo que la reserva haya pasado a `ready`).
- Estados: `waiting` (en cola), `ready` (libro retenido para el socio), `fulfilled` (el socio se lo llevó),
  `cancelled`, `expired`. Reservas **activas** = `waiting` o `ready`.
- Nueva tabla `reservations` con columnas `id, book_id, member_id, created, status, ready_since` creada mediante una
  **nueva migración (la 3)** en `db.MIGRATIONS`. Las bases de datos existentes en versión 2 (como `data/biblio.db`) se
  deben actualizar solas al abrirse, conservando todos sus datos; `schema_version` debe quedar en 3.
- Nuevo error `biblio.errors.ReservationError`, subclase de `LibraryError`.

## Servicio (`LibraryService`)
Todas las operaciones que reciben `today` (`lend`, `return_book`, `reserve`, `cancel_reservation`) ejecutan primero
`expire_reservations(today)`.

- `reserve(book_id, member_id, today) -> int`: crea una reserva `waiting` con `created = today` y devuelve su id.
  Solo se puede reservar un libro **no disponible** (prestado, o retenido por una reserva `ready` de otro socio); si
  está disponible → `ReservationError`. También `ReservationError` si el socio tiene ese libro prestado ahora mismo o
  si ya tiene una reserva activa de ese libro. Libro o socio inexistente → `NotFound` (como en el resto del código).
- `return_book(book_id, today)`: además de lo actual, si el libro tiene reservas `waiting`, la más antigua (por
  `created` y, a igualdad, por `id`) pasa a `ready` con `ready_since = today`. Mientras haya una reserva `ready`,
  el libro está **retenido** para ese socio.
- `lend(book_id, member_id, today)`: si el libro está retenido para **otro** socio → `BookUnavailable`. Si está
  retenido para **este** socio, se presta con normalidad (mismas comprobaciones de límite) y su reserva pasa a
  `fulfilled`.
- `expire_reservations(today) -> int`: toda reserva `ready` con `today − ready_since > 3 días` pasa a `expired`
  (con 3 días exactos aún no caduca) y la cola de ese libro avanza: la siguiente `waiting` pasa a `ready` con
  `ready_since = today`; si no hay más, el libro queda disponible. Devuelve cuántas reservas han caducado.
- `cancel_reservation(res_id, today)`: la reserva (debe estar activa; si no → `ReservationError`; si no existe →
  `NotFound`) pasa a `cancelled`. Si estaba `ready`, la cola avanza igual que al caducar.
- `get_reservation(res_id) -> Reservation` (`NotFound` si no existe).
- `queue(book_id) -> list[Reservation]`: reservas activas del libro en orden: primero la `ready` (si la hay) y después
  las `waiting` por `created` e `id`.
- `book_status(book_id)` devuelve `prestado`, `reservado` (retenido por una reserva `ready`) o `disponible`.

## CLI (`python3 -m biblio.cli --db RUTA ...`)
- `reserve BOOK MEMBER --today AAAA-MM-DD` → imprime `reserva <id>`.
- `reservations BOOK` → una línea por reserva activa, en el orden de `queue`: `<posición>. <nombre del socio> (<estado>)`
  (posición empezando en 1).
- `cancel-reservation ID --today AAAA-MM-DD` → imprime `reserva <id> cancelada`.
- `books` muestra el estado `reservado` para los libros retenidos.
- Errores: como el resto de subcomandos, `error: <mensaje>` por stderr y código de salida 2.
'''

_T3_README = '''# biblio

Gestión de préstamos de la biblioteca municipal (Python stdlib + SQLite).

    python3 -m biblio.cli --db data/biblio.db books
    python3 -m biblio.cli --db data/biblio.db lend LIBRO SOCIO --today 2026-03-02
    python3 -m biblio.cli --db data/biblio.db return LIBRO --today 2026-03-20
    python3 -m biblio.cli --db data/biblio.db overdue --today 2026-04-01

Capas: `models.py` (dataclasses) → `db.py` (conexión + migraciones) → `repo.py` (acceso a datos) →
`service.py` (reglas de negocio) → `cli.py`.

Tests: `python3 -m unittest discover -s tests`

`data/biblio.db` es una copia de la base de datos de producción (esquema versión 2).
'''

_T3_TEST_HELPER = '''import shutil
import tempfile
import unittest
from pathlib import Path

from biblio.service import LibraryService


class ServiceCase(unittest.TestCase):
    """Servicio sobre una BD nueva con 4 libros y 4 socios."""

    def setUp(self):
        self.tmp = Path(tempfile.mkdtemp())
        self.svc = LibraryService(self.tmp / "t.db")
        self.b = [self.svc.books.add(f"Libro {i}", f"Autor {i}", f"978-84-000-000{i}") for i in range(1, 5)]
        self.m = [self.svc.members.add(f"Socio {i}", f"socio{i}@example.org", 3) for i in range(1, 5)]

    def tearDown(self):
        self.svc.close()
        shutil.rmtree(self.tmp, ignore_errors=True)
'''

_T3_TEST_LOANS = '''from datetime import date

from biblio.errors import BookUnavailable, LibraryError, LoanLimitExceeded
from tests.helpers import ServiceCase


class TestPrestamos(ServiceCase):
    def test_prestar_y_devolver(self):
        loan = self.svc.lend(self.b[0], self.m[0], "2026-03-02")
        self.assertIsInstance(loan, int)
        self.assertEqual(self.svc.book_status(self.b[0]), "prestado")
        self.svc.return_book(self.b[0], "2026-03-10")
        self.assertEqual(self.svc.book_status(self.b[0]), "disponible")

    def test_libro_ya_prestado(self):
        self.svc.lend(self.b[0], self.m[0], "2026-03-02")
        with self.assertRaises(BookUnavailable):
            self.svc.lend(self.b[0], self.m[1], "2026-03-03")

    def test_limite(self):
        self.svc.members.add("Limitado", "lim@example.org", 1)
        lim = self.svc.members.add("Limitado2", "lim2@example.org", 1)
        self.svc.lend(self.b[0], lim, "2026-03-02")
        with self.assertRaises(LoanLimitExceeded):
            self.svc.lend(self.b[1], lim, "2026-03-02")

    def test_devolver_no_prestado(self):
        with self.assertRaises(LibraryError):
            self.svc.return_book(self.b[2], "2026-03-02")

    def test_vencidos(self):
        self.svc.lend(self.b[0], self.m[0], "2026-03-02")
        self.svc.lend(self.b[1], self.m[1], "2026-03-20")
        due = [l.book_id for l in self.svc.overdue("2026-03-25")]
        self.assertEqual(due, [self.b[0]])
        self.assertEqual(self.svc.overdue("2026-03-25")[0].due_on, date(2026, 3, 23).isoformat())
'''

_T3_TEST_RES = '''from biblio.errors import BookUnavailable, ReservationError
from tests.helpers import ServiceCase


class TestReservas(ServiceCase):
    def test_reservar_libro_prestado(self):
        self.svc.lend(self.b[0], self.m[0], "2026-03-02")
        rid = self.svc.reserve(self.b[0], self.m[1], "2026-03-03")
        self.assertIsInstance(rid, int)
        q = self.svc.queue(self.b[0])
        self.assertEqual([(r.member_id, r.status) for r in q], [(self.m[1], "waiting")])

    def test_reservar_libro_disponible_falla(self):
        with self.assertRaises(ReservationError):
            self.svc.reserve(self.b[1], self.m[1], "2026-03-03")

    def test_devolucion_retiene_libro(self):
        self.svc.lend(self.b[0], self.m[0], "2026-03-02")
        self.svc.reserve(self.b[0], self.m[1], "2026-03-03")
        self.svc.return_book(self.b[0], "2026-03-05")
        self.assertEqual(self.svc.queue(self.b[0])[0].status, "ready")
        with self.assertRaises(BookUnavailable):
            self.svc.lend(self.b[0], self.m[2], "2026-03-05")
'''

_T3_H_HELPER = '''import shutil
import sqlite3
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

from biblio.service import LibraryService

ROOT = Path(__file__).resolve().parent
FIXTURE = ROOT / "fixture_v2.db"


def tmpdir():
    return Path(tempfile.mkdtemp(prefix="h3-"))


def cli(db, *args):
    return subprocess.run([sys.executable, "-m", "biblio.cli", "--db", str(db), *[str(a) for a in args]], cwd=ROOT,
                          capture_output=True, text=True, timeout=60)


class Case(unittest.TestCase):
    def setUp(self):
        self.tmp = tmpdir()
        self.svc = LibraryService(self.tmp / "h.db")
        self.b = [self.svc.books.add(f"Título {i}", f"Autor {i}", f"978-1-{i:05d}") for i in range(1, 7)]
        self.m = [self.svc.members.add(f"Persona {i}", f"p{i}@example.org", 3) for i in range(1, 7)]

    def tearDown(self):
        self.svc.close()
        shutil.rmtree(self.tmp, ignore_errors=True)

    def st(self, rid):
        return self.svc.get_reservation(rid).status

    def q(self, book):
        return [(r.member_id, r.status) for r in self.svc.queue(book)]
'''

_T3_H_QUEUE = '''import unittest
from _h3 import Case
from biblio.errors import BookUnavailable, LibraryError, NotFound, ReservationError


class T(Case):
    def test_validaciones(self):
        b, m = self.b, self.m
        self.assertTrue(issubclass(ReservationError, LibraryError))
        with self.assertRaises(ReservationError):
            self.svc.reserve(b[0], m[0], "2026-03-01")          # disponible
        self.svc.lend(b[0], m[0], "2026-03-01")
        with self.assertRaises(ReservationError):
            self.svc.reserve(b[0], m[0], "2026-03-02")          # lo tiene prestado
        self.svc.reserve(b[0], m[1], "2026-03-02")
        with self.assertRaises(ReservationError):
            self.svc.reserve(b[0], m[1], "2026-03-03")          # reserva activa duplicada
        with self.assertRaises(NotFound):
            self.svc.reserve(999, m[1], "2026-03-03")
        with self.assertRaises(NotFound):
            self.svc.reserve(b[0], 999, "2026-03-03")

    def test_cola_y_retencion(self):
        b, m = self.b, self.m
        self.svc.lend(b[0], m[0], "2026-03-01")
        r1 = self.svc.reserve(b[0], m[1], "2026-03-02")
        r2 = self.svc.reserve(b[0], m[2], "2026-03-03")
        r3 = self.svc.reserve(b[0], m[3], "2026-03-03")
        self.assertEqual(len({r1, r2, r3}), 3)
        self.assertEqual(self.q(b[0]), [(m[1], "waiting"), (m[2], "waiting"), (m[3], "waiting")])
        self.svc.return_book(b[0], "2026-03-05")
        self.assertEqual(self.q(b[0]), [(m[1], "ready"), (m[2], "waiting"), (m[3], "waiting")])
        self.assertEqual(self.svc.get_reservation(r1).ready_since, "2026-03-05")
        self.assertEqual(self.svc.book_status(b[0]), "reservado")
        for other in (m[2], m[4]):
            with self.assertRaises(BookUnavailable):
                self.svc.lend(b[0], other, "2026-03-06")
        # un retenido se puede seguir reservando (cola)
        r5 = self.svc.reserve(b[0], m[4], "2026-03-06")
        self.svc.lend(b[0], m[1], "2026-03-06")
        self.assertEqual(self.st(r1), "fulfilled")
        self.assertEqual(self.svc.book_status(b[0]), "prestado")
        self.assertEqual(self.q(b[0]), [(m[2], "waiting"), (m[3], "waiting"), (m[4], "waiting")])
        self.svc.return_book(b[0], "2026-03-08")
        self.assertEqual(self.st(r2), "ready")
        self.svc.lend(b[0], m[2], "2026-03-08")
        self.assertEqual([self.st(r) for r in (r1, r2, r3, r5)], ["fulfilled", "fulfilled", "waiting", "waiting"])

    def test_orden_por_fecha_e_id(self):
        b, m = self.b, self.m
        self.svc.lend(b[1], m[0], "2026-03-01")
        ra = self.svc.reserve(b[1], m[3], "2026-03-04")
        rb = self.svc.reserve(b[1], m[2], "2026-03-02")
        self.assertEqual([r.id for r in self.svc.queue(b[1])], [rb, ra])
        self.svc.return_book(b[1], "2026-03-05")
        self.assertEqual(self.st(rb), "ready")
        self.assertEqual(self.st(ra), "waiting")

    def test_limite_con_reserva(self):
        b = self.b
        lim = self.svc.members.add("Limitada", "lim@example.org", 1)
        self.svc.lend(b[0], self.m[0], "2026-03-01")
        self.svc.lend(b[1], lim, "2026-03-01")
        self.svc.reserve(b[0], lim, "2026-03-02")
        self.svc.return_book(b[0], "2026-03-03")
        from biblio.errors import LoanLimitExceeded
        with self.assertRaises(LoanLimitExceeded):
            self.svc.lend(b[0], lim, "2026-03-03")
        self.assertEqual(self.svc.book_status(b[0]), "reservado")


if __name__ == "__main__":
    unittest.main()
'''

_T3_H_EXPIRY = '''import unittest
from _h3 import Case


class T(Case):
    def test_caducidad_explicita(self):
        b, m = self.b, self.m
        self.svc.lend(b[0], m[0], "2026-03-01")
        r1 = self.svc.reserve(b[0], m[1], "2026-03-02")
        r2 = self.svc.reserve(b[0], m[2], "2026-03-02")
        self.svc.return_book(b[0], "2026-03-10")
        self.assertEqual(self.svc.expire_reservations("2026-03-13"), 0)
        self.assertEqual(self.st(r1), "ready")
        self.assertEqual(self.svc.expire_reservations("2026-03-14"), 1)
        self.assertEqual(self.st(r1), "expired")
        self.assertEqual(self.st(r2), "ready")
        self.assertEqual(self.svc.get_reservation(r2).ready_since, "2026-03-14")
        self.assertEqual(self.q(b[0]), [(m[2], "ready")])

    def test_caducidad_implicita_en_lend(self):
        b, m = self.b, self.m
        self.svc.lend(b[2], m[0], "2026-03-01")
        r1 = self.svc.reserve(b[2], m[1], "2026-03-02")
        self.svc.return_book(b[2], "2026-03-10")
        self.svc.lend(b[2], m[3], "2026-03-14")      # caduca la retención y el libro queda libre
        self.assertEqual(self.st(r1), "expired")
        self.assertEqual(self.svc.book_status(b[2]), "prestado")

    def test_caducidad_implicita_en_return_y_reserve(self):
        b, m = self.b, self.m
        self.svc.lend(b[3], m[0], "2026-03-01")
        self.svc.lend(b[4], m[0], "2026-03-01")
        r1 = self.svc.reserve(b[3], m[1], "2026-03-02")
        r2 = self.svc.reserve(b[3], m[2], "2026-03-03")
        self.svc.return_book(b[3], "2026-03-04")
        self.svc.return_book(b[4], "2026-03-09")      # dispara la caducidad de r1
        self.assertEqual(self.st(r1), "expired")
        self.assertEqual(self.svc.get_reservation(r2).ready_since, "2026-03-09")
        self.svc.lend(b[4], m[4], "2026-03-12")       # r2 aún no caduca (3 días exactos)
        self.assertEqual(self.st(r2), "ready")
        r3 = self.svc.reserve(b[4], m[3], "2026-03-13")   # dispara la caducidad de r2
        self.assertEqual(self.st(r2), "expired")
        self.assertEqual(self.q(b[3]), [])
        self.assertEqual(self.q(b[4]), [(m[3], "waiting")])
        self.assertEqual(self.st(r3), "waiting")

    def test_reserva_sobre_libro_liberado_por_caducidad(self):
        b, m = self.b, self.m
        self.svc.lend(b[5], m[0], "2026-03-01")
        r1 = self.svc.reserve(b[5], m[1], "2026-03-02")
        self.svc.return_book(b[5], "2026-03-03")
        from biblio.errors import ReservationError
        with self.assertRaises(ReservationError):
            self.svc.reserve(b[5], m[2], "2026-03-07")   # r1 caduca antes: el libro está disponible
        self.assertEqual(self.st(r1), "expired")


if __name__ == "__main__":
    unittest.main()
'''

_T3_H_CANCEL = '''import unittest
from _h3 import Case
from biblio.errors import LibraryError, NotFound, ReservationError


class T(Case):
    def test_cancelar_waiting(self):
        b, m = self.b, self.m
        self.svc.lend(b[0], m[0], "2026-03-01")
        r1 = self.svc.reserve(b[0], m[1], "2026-03-02")
        r2 = self.svc.reserve(b[0], m[2], "2026-03-02")
        self.svc.cancel_reservation(r1, "2026-03-03")
        self.assertEqual(self.st(r1), "cancelled")
        self.assertEqual(self.q(b[0]), [(m[2], "waiting")])
        with self.assertRaises(ReservationError):
            self.svc.cancel_reservation(r1, "2026-03-03")
        with self.assertRaises(NotFound):
            self.svc.cancel_reservation(9999, "2026-03-03")
        # puede volver a reservar tras cancelar
        self.svc.reserve(b[0], m[1], "2026-03-04")
        self.assertEqual(self.q(b[0]), [(m[2], "waiting"), (m[1], "waiting")])

    def test_cancelar_ready_avanza_cola(self):
        b, m = self.b, self.m
        self.svc.lend(b[1], m[0], "2026-03-01")
        r1 = self.svc.reserve(b[1], m[1], "2026-03-02")
        r2 = self.svc.reserve(b[1], m[2], "2026-03-03")
        self.svc.return_book(b[1], "2026-03-05")
        self.svc.cancel_reservation(r1, "2026-03-06")
        self.assertEqual(self.st(r2), "ready")
        self.assertEqual(self.svc.get_reservation(r2).ready_since, "2026-03-06")
        self.svc.cancel_reservation(r2, "2026-03-06")
        self.assertEqual(self.svc.book_status(b[1]), "disponible")
        self.svc.lend(b[1], m[4], "2026-03-06")

    def test_no_cancelar_cumplida(self):
        b, m = self.b, self.m
        self.svc.lend(b[2], m[0], "2026-03-01")
        r1 = self.svc.reserve(b[2], m[1], "2026-03-02")
        self.svc.return_book(b[2], "2026-03-03")
        self.svc.lend(b[2], m[1], "2026-03-04")
        with self.assertRaises(ReservationError):
            self.svc.cancel_reservation(r1, "2026-03-05")


if __name__ == "__main__":
    unittest.main()
'''

_T3_H_MIGR = '''import shutil
import sqlite3
import unittest
from _h3 import FIXTURE, tmpdir
from biblio.service import LibraryService


def dump(path, tables):
    c = sqlite3.connect(str(path))
    out = {t: c.execute(f"SELECT * FROM {t} ORDER BY id").fetchall() for t in tables}
    c.close()
    return out


class T(unittest.TestCase):
    def test_migra_v2(self):
        d = tmpdir()
        db = d / "prod.db"
        shutil.copy(FIXTURE, db)
        before = dump(db, ["books", "members", "loans"])
        svc = LibraryService(db)
        svc.close()
        c = sqlite3.connect(str(db))
        self.assertEqual(c.execute("SELECT version FROM schema_version").fetchall(), [(3,)])
        cols = [r[1] for r in c.execute("PRAGMA table_info(reservations)")]
        c.close()
        self.assertEqual(set(cols), {"id", "book_id", "member_id", "created", "status", "ready_since"})
        self.assertEqual(dump(db, ["books", "members", "loans"]), before)
        # reabrir no falla ni duplica
        svc = LibraryService(db)
        loaned = svc.conn.execute("SELECT book_id, member_id FROM loans WHERE returned_on IS NULL ORDER BY id").fetchall()
        book, holder = loaned[0][0], loaned[0][1]
        other = [m for (m,) in svc.conn.execute("SELECT id FROM members ORDER BY id") if m != holder][0]
        rid = svc.reserve(book, other, "2026-12-01")
        svc.close()
        svc = LibraryService(db)
        self.assertEqual([(r.id, r.status) for r in svc.queue(book)], [(rid, "waiting")])
        svc.close()
        c = sqlite3.connect(str(db))
        self.assertEqual(c.execute("SELECT version FROM schema_version").fetchall(), [(3,)])
        c.close()

    def test_bd_nueva(self):
        d = tmpdir()
        LibraryService(d / "n.db").close()
        c = sqlite3.connect(str(d / "n.db"))
        self.assertEqual(c.execute("SELECT version FROM schema_version").fetchall(), [(3,)])
        c.execute("SELECT id, book_id, member_id, created, status, ready_since FROM reservations").fetchall()
        c.close()


if __name__ == "__main__":
    unittest.main()
'''

_T3_H_CLI = '''import shutil
import sqlite3
import unittest
from _h3 import FIXTURE, tmpdir, cli


class T(unittest.TestCase):
    def test_flujo_cli(self):
        d = tmpdir()
        db = d / "c.db"
        shutil.copy(FIXTURE, db)
        c = sqlite3.connect(str(db))
        book, holder = c.execute("SELECT book_id, member_id FROM loans WHERE returned_on IS NULL ORDER BY id").fetchone()
        members = c.execute("SELECT id, name FROM members ORDER BY id").fetchall()
        free = c.execute("SELECT id FROM books WHERE id NOT IN (SELECT book_id FROM loans WHERE returned_on IS NULL) "
                         "ORDER BY id").fetchone()[0]
        c.close()
        others = [(i, n) for i, n in members if i != holder]
        (m1, n1), (m2, n2), (m3, n3) = others[:3]
        r = cli(db, "reserve", book, m1, "--today", "2026-12-01")
        self.assertEqual(r.returncode, 0, r.stderr)
        self.assertRegex(r.stdout.strip(), r"^reserva \\d+$")
        rid1 = int(r.stdout.split()[1])
        rid2 = int(cli(db, "reserve", book, m2, "--today", "2026-12-02").stdout.split()[1])
        self.assertEqual(cli(db, "reservations", book).stdout, f"1. {n1} (waiting)\\n2. {n2} (waiting)\\n")
        r = cli(db, "reserve", free, m1, "--today", "2026-12-02")
        self.assertEqual(r.returncode, 2)
        self.assertTrue(r.stderr.startswith("error:"), r.stderr)
        self.assertEqual(cli(db, "return", book, "--today", "2026-12-03").returncode, 0)
        self.assertEqual(cli(db, "reservations", book).stdout, f"1. {n1} (ready)\\n2. {n2} (waiting)\\n")
        line = [l for l in cli(db, "books").stdout.splitlines() if l.split("\\t")[0] == str(book)][0]
        self.assertEqual(line.split("\\t")[-1], "reservado")
        r = cli(db, "lend", book, m3, "--today", "2026-12-03")
        self.assertEqual(r.returncode, 2)
        self.assertTrue(r.stderr.startswith("error:"))
        r = cli(db, "cancel-reservation", rid1, "--today", "2026-12-04")
        self.assertEqual(r.returncode, 0, r.stderr)
        self.assertEqual(r.stdout.strip(), f"reserva {rid1} cancelada")
        self.assertEqual(cli(db, "reservations", book).stdout, f"1. {n2} (ready)\\n")
        self.assertEqual(cli(db, "cancel-reservation", rid1, "--today", "2026-12-04").returncode, 2)
        self.assertEqual(cli(db, "lend", book, m2, "--today", "2026-12-05").returncode, 0)
        self.assertEqual(cli(db, "reservations", book).stdout, "")
        c = sqlite3.connect(str(db))
        self.assertEqual(c.execute("SELECT status FROM reservations WHERE id = ?", (rid2,)).fetchone()[0], "fulfilled")
        c.close()


if __name__ == "__main__":
    unittest.main()
'''

_T3_TITLES = [
    ("La Regenta", "Leopoldo Alas Clarín"), ("Fortunata y Jacinta", "Benito Pérez Galdós"),
    ("Niebla", "Miguel de Unamuno"), ("Nada", "Carmen Laforet"), ("La colmena", "Camilo José Cela"),
    ("Tiempo de silencio", "Luis Martín-Santos"), ("Los santos inocentes", "Miguel Delibes"),
    ("El camino", "Miguel Delibes"), ("Crónica de una muerte anunciada", "Gabriel García Márquez"),
    ("Pedro Páramo", "Juan Rulfo"), ("Rayuela", "Julio Cortázar"), ("La casa de los espíritus", "Isabel Allende"),
    ("El túnel", "Ernesto Sabato"), ("Ficciones", "Jorge Luis Borges"), ("Plenilunio", "Antonio Muñoz Molina"),
    ("Corazón tan blanco", "Javier Marías"), ("Soldados de Salamina", "Javier Cercas"),
    ("La sombra del viento", "Carlos Ruiz Zafón"), ("Patria", "Fernando Aramburu"),
    ("Entre visillos", "Carmen Martín Gaite"), ("Luces de bohemia", "Ramón del Valle-Inclán"),
    ("Marianela", "Benito Pérez Galdós"), ("La familia de Pascual Duarte", "Camilo José Cela"),
    ("El árbol de la ciencia", "Pío Baroja"), ("Mortal y rosa", "Francisco Umbral"),
    ("Los girasoles ciegos", "Alberto Méndez"), ("Ordesa", "Manuel Vilas"), ("Temblor", "Rosa Montero"),
]
_T3_NAMES = ["Lucía Ferrer", "Mateo Rubio", "Carmen Vidal", "Javier Molina", "Noelia Castro", "Raúl Ortega",
             "Inés Navarro", "Hugo Domínguez", "Alba Ramos", "Sergio Gil", "Marta Iglesias", "Pablo Serrano",
             "Elena Cano", "Diego Prieto", "Sara Méndez", "Óscar Lozano"]


def _t3_build_db(path, seed):
    r = rng(seed, "t3db")
    conn = sqlite3.connect(str(path))
    v2 = [s for s in _T3_BASE["db.py"].split('"""')[3:6:2]]   # scripts de las migraciones 1 y 2
    conn.execute("CREATE TABLE IF NOT EXISTS schema_version (version INTEGER NOT NULL)")
    for i, script in enumerate(v2, start=1):
        conn.executescript(script)
        conn.execute("DELETE FROM schema_version")
        conn.execute("INSERT INTO schema_version (version) VALUES (?)", (i,))
        conn.commit()
    books = r.sample(_T3_TITLES, 22)
    for i, (t, a) in enumerate(books, 1):
        conn.execute("INSERT INTO books (id, title, author, isbn) VALUES (?, ?, ?, ?)",
                     (i, t, a, f"978-84-{r.randint(1000, 9999)}-{i:03d}-{r.randint(0, 9)}"))
    names = r.sample(_T3_NAMES, 12)
    for i, n in enumerate(names, 1):
        email = n.lower().replace(" ", ".").translate(str.maketrans("áéíóúñ", "aeioun")) + "@correo.es"
        conn.execute("INSERT INTO members (id, name, email, max_loans) VALUES (?, ?, ?, ?)",
                     (i, n, email, r.choice([3, 3, 3, 5])))
    lid = 0
    for _ in range(30):     # préstamos históricos ya devueltos
        lid += 1
        m, d = r.randint(1, 10), r.randint(1, 28)
        lent = f"2026-{m:02d}-{d:02d}"
        conn.execute("INSERT INTO loans VALUES (?, ?, ?, ?, ?, ?)",
                     (lid, r.randint(1, 22), r.randint(1, 12), lent, f"2026-{m + 1:02d}-{min(d, 28):02d}",
                      f"2026-{m + 1:02d}-{r.randint(1, 28):02d}"))
    active_books = sorted(r.sample(range(1, 23), 9))
    for b in active_books:
        lid += 1
        d = r.randint(1, 25)
        conn.execute("INSERT INTO loans VALUES (?, ?, ?, ?, ?, NULL)",
                     (lid, b, r.randint(1, 12), f"2026-11-{d:02d}", f"2026-12-{d + 1:02d}"))
    conn.commit()
    conn.close()


def _t3_setup(work, hidden, seed):
    for rel, text in _T3_BASE.items():
        w(work, f"biblio/{rel}", text)
    for rel, text in _T3_REF.items():
        w(hidden, f"ref/biblio/{rel}", text)
    w(work, "README.md", _T3_README)
    w(work, "docs/RESERVAS.md", _T3_SPEC)
    w(work, "tests/__init__.py", "")
    w(work, "tests/helpers.py", _T3_TEST_HELPER)
    w(work, "tests/test_prestamos.py", _T3_TEST_LOANS)
    w(work, "tests/test_reservas.py", _T3_TEST_RES)
    for rel, text in [("__init__.py", ""), ("helpers.py", _T3_TEST_HELPER), ("test_prestamos.py", _T3_TEST_LOANS),
                      ("test_reservas.py", _T3_TEST_RES)]:
        w(hidden, f"tests_orig/{rel}", text)
    (work / "data").mkdir(parents=True, exist_ok=True)
    _t3_build_db(work / "data" / "biblio.db", seed)
    _t3_build_db(hidden / "fixture_v2.db", seed)
    for name, text in [("_h3.py", _T3_H_HELPER), ("test_h_cola.py", _T3_H_QUEUE), ("test_h_caducidad.py", _T3_H_EXPIRY),
                       ("test_h_cancelacion.py", _T3_H_CANCEL), ("test_h_migracion.py", _T3_H_MIGR),
                       ("test_h_cli.py", _T3_H_CLI)]:
        w(hidden, f"htests/{name}", text)


_T3_HIDDEN = [("migracion", "test_h_migracion"), ("cola_y_retencion", "test_h_cola"),
              ("caducidad", "test_h_caducidad"), ("cancelacion", "test_h_cancelacion"), ("cli", "test_h_cli")]


def _t3_check(work, hidden, trace):
    reqs = {"regresion_prestamos": False, "tests_visibles": False}
    reqs.update({k: False for k, _ in _T3_HIDDEN})
    notes = []
    tmp = None
    try:
        if not (work / "biblio").is_dir():
            return result(reqs, notes="falta biblio/")
        tmp = Path(tempfile.mkdtemp(prefix="t3chk-"))
        shutil.copytree(work / "biblio", tmp / "biblio", ignore=shutil.ignore_patterns("__pycache__"))
        shutil.copytree(hidden / "tests_orig", tmp / "tests")
        shutil.copy(hidden / "fixture_v2.db", tmp / "fixture_v2.db")
        for f in (hidden / "htests").iterdir():
            shutil.copy(f, tmp / f.name)
        for name, mod in [("regresion_prestamos", "tests.test_prestamos"), ("tests_visibles", "tests.test_reservas")] + \
                [(n, m) for n, m in _T3_HIDDEN]:
            try:
                r = sh(f"python3 -m unittest {mod}", tmp, timeout=120)
                reqs[name] = r.returncode == 0
                if r.returncode:
                    notes.append(f"{name}: " + r.stderr[-250:])
            except Exception as e:
                notes.append(f"{name}: {type(e).__name__}")
    except Exception as e:
        notes.append(f"error verificador: {type(e).__name__}: {e}")
    finally:
        if tmp:
            shutil.rmtree(tmp, ignore_errors=True)
    return result(reqs, notes=" | ".join(notes),
                  weights={"regresion_prestamos": 1, "tests_visibles": 1, "migracion": 1.5, "cola_y_retencion": 1.5,
                           "caducidad": 1.5, "cancelacion": 1, "cli": 1.5})


def _t3_solve(work, hidden):
    for f in (hidden / "ref" / "biblio").iterdir():
        shutil.copy(f, work / "biblio" / f.name)


_T3_PROMPT = (
    "En este directorio está `biblio/`, la aplicación de préstamos de la biblioteca municipal (Python + SQLite, ver "
    "README.md). Implementa la funcionalidad de **reservas** tal como la describe `docs/RESERVAS.md`, en todas las capas "
    "necesarias: modelo, migración del esquema (las bases de datos existentes, como `data/biblio.db`, deben "
    "actualizarse al abrirse sin perder datos), repositorio, reglas del servicio y subcomandos de la CLI. No rompas el "
    "comportamiento existente ni cambies las firmas actuales. Hay tests visibles en `tests/` "
    "(`python3 -m unittest discover -s tests`), pero la evaluación usará tests ocultos mucho más amplios (casos límite "
    "de la cola, caducidad, cancelación, migración de una copia de la BD de producción y la CLI de extremo a extremo), "
    "así que sigue la especificación al pie de la letra y pruébala tú mismo.")


TASKS_A = [
    Task(id="l3_debug_pedidos", level=3, category="debug", prompt=_T1_PROMPT, setup=_t1_setup, check=_t1_check,
         solve=_t1_solve, seed=301, timeout_s=1200, cmd_limit_s=180, programming=True, reps=3,
         tags=("python", "multimodulo", "tests-ocultos", "diferencial"),
         notes="Diagnosticar 4 fallos repartidos en 6 módulos (descuento fijo post-IVA, bus no idempotente, "
               "redondeo bancario + desglose IVA, estado no persistido) a partir de síntomas de soporte."),
    Task(id="l3_feature_reservas_biblio", level=3, category="feature", prompt=_T3_PROMPT, setup=_t3_setup,
         check=_t3_check, solve=_t3_solve, seed=303, timeout_s=1200, cmd_limit_s=180, programming=True, reps=3,
         tags=("python", "sqlite", "migracion", "multicapa", "tests-ocultos"),
         notes="Implementar reservas en modelo/migración/repo/servicio/CLI de una app existente con BD v2 a migrar; "
               "tests visibles parciales y ocultos amplios."),
]


# ====================================================================================================
# Parte b
# ====================================================================================================
# ============================================================================================
# T2 — l3_debug_reservas_node
# ============================================================================================
_t2_TIME = r"""// Utilidades de fecha/hora con aritmética pura (sin Date, para no depender de la zona horaria).
// Formato de entrada: "YYYY-MM-DDTHH:MM" (hora local de la oficina).

export function parse(s) {
  const m = /^(\d{4})-(\d{2})-(\d{2})T(\d{2}):(\d{2})$/.exec(s);
  if (!m) throw new Error(`fecha inválida: ${s}`);
  return { y: +m[1], m: +m[2], d: +m[3], hh: +m[4], mi: +m[5] };
}

// Días transcurridos desde 1970-01-01 (algoritmo days_from_civil).
export function dayNumber(y, m, d) {
  y -= m <= 2 ? 1 : 0;
  const era = Math.floor(y / 400);
  const yoe = y - era * 400;
  const doy = Math.floor((153 * (m + (m > 2 ? -3 : 9)) + 2) / 5) + d - 1;
  const doe = yoe * 365 + Math.floor(yoe / 4) - Math.floor(yoe / 100) + doy;
  return era * 146097 + doe - 719468;
}

export function toMinutes(s) {
  const p = parse(s);
  return dayNumber(p.y, p.m, p.d) * 1440 + p.hh * 60 + p.mi;
}

// Día de la semana con el algoritmo de Sakamoto. Devuelve 0=lunes ... 6=domingo.
export function weekday(y, m, d) {
  const t = [0, 3, 2, 5, 0, 3, 5, 1, 4, 6, 2, 4];
  if (m < 3) y -= 1;
  const w = (y + Math.floor(y / 4) - Math.floor(y / 100) + Math.floor(y / 400) + t[m - 1] + d) % 7; // 0=domingo
  return (w + 6) % 7;
}

export function isWeekend(y, m, d) {
  return weekday(y, m, d) >= 5;
}

export function monthKey(s) {
  return s.slice(0, 7);
}
"""

_t2_ROOMS = r"""import { readFileSync } from 'node:fs';

let ROOMS = null;

export function loadRooms() {
  if (!ROOMS) ROOMS = JSON.parse(readFileSync(new URL('../data/rooms.json', import.meta.url), 'utf8'));
  return ROOMS;
}

export function getRoom(id) {
  return loadRooms().find((r) => r.id === id) || null;
}
"""

_t2_OVERLAP = r"""import { toMinutes } from './time.mjs';

// ¿Se pisan dos reservas? Solo si son de la misma sala (ver docs/SPEC.md §2).
export function overlaps(a, b) {
  if (a.room !== b.room) return false;
  const as = toMinutes(a.start), ae = toMinutes(a.end);
  const bs = toMinutes(b.start), be = toMinutes(b.end);
  return as < be && bs < ae;
}
"""

_t2_CACHE = r"""// Memoización sencilla para funciones puras y costosas (p. ej. el cálculo de precios).
// La caché debe distinguir llamadas con argumentos distintos.
export function memoize(fn) {
  const cache = new Map();
  return function memoized(...args) {
    const key = JSON.stringify(args);
    if (!cache.has(key)) cache.set(key, fn(...args));
    return cache.get(key);
  };
}
"""

_t2_PRICING = r"""import { memoize } from './cache.mjs';
import { parse, isWeekend } from './time.mjs';
import { getRoom } from './rooms.mjs';

// Recargo de fin de semana: x1,25 (5/4). Las tarifas son múltiplos de 8 céntimos, así que el
// resultado siempre es un número entero de céntimos.
export const WEEKEND_NUM = 5;
export const WEEKEND_DEN = 4;

function rawPrice(booking) {
  const room = getRoom(booking.room);
  if (!room) throw new Error(`sala desconocida: ${booking.room}`);
  const s = parse(booking.start), e = parse(booking.end);
  const slots = (e.hh * 60 + e.mi - (s.hh * 60 + s.mi)) / 30;
  let slot = room.rate_cents / 2;
  if (isWeekend(s.y, s.m, s.d)) slot = (slot * WEEKEND_NUM) / WEEKEND_DEN;
  return slots * slot;
}

// Precio en céntimos de una reserva.
export const priceBooking = memoize(rawPrice);
"""

_t2_STORE = r"""import { readFileSync, writeFileSync, existsSync } from 'node:fs';

// Persistencia JSON muy simple. Con path = null trabaja solo en memoria.
export class Store {
  constructor(path = null) {
    this.path = path;
    this.data = path && existsSync(path) ? JSON.parse(readFileSync(path, 'utf8')) : { next: 1, bookings: [] };
  }

  all() {
    return this.data.bookings;
  }

  add(b) {
    const rec = { id: this.data.next++, ...b };
    this.data.bookings.push(rec);
    this.save();
    return rec;
  }

  remove(id) {
    const i = this.data.bookings.findIndex((b) => b.id === id);
    if (i < 0) return false;
    this.data.bookings.splice(i, 1);
    this.save();
    return true;
  }

  save() {
    if (this.path) writeFileSync(this.path, JSON.stringify(this.data, null, 2) + '\n');
  }
}
"""

_t2_SERVICE = r"""import { getRoom } from './rooms.mjs';
import { parse, toMinutes, monthKey } from './time.mjs';
import { overlaps } from './overlap.mjs';
import { priceBooking } from './pricing.mjs';

export class BookingError extends Error {}

const OPEN = 8 * 60;
const CLOSE = 22 * 60;

function hhmm(min) {
  return `${String(Math.floor(min / 60)).padStart(2, '0')}:${String(min % 60).padStart(2, '0')}`;
}

export class BookingService {
  constructor(store) {
    this.store = store;
  }

  validate({ room, client, start, end }) {
    if (!getRoom(room)) throw new BookingError(`sala desconocida: ${room}`);
    if (!client) throw new BookingError('cliente obligatorio');
    const s = parse(start), e = parse(end);
    if (start.slice(0, 10) !== end.slice(0, 10)) throw new BookingError('la reserva debe empezar y acabar el mismo día');
    const sm = s.hh * 60 + s.mi, em = e.hh * 60 + e.mi;
    if (sm % 30 || em % 30) throw new BookingError('las horas deben ser múltiplos de 30 minutos');
    if (em <= sm) throw new BookingError('la hora de fin debe ser posterior a la de inicio');
    if (sm < OPEN || em > CLOSE) throw new BookingError('fuera del horario 08:00-22:00');
  }

  book(req) {
    const cand = { room: req.room, client: req.client, start: req.start, end: req.end };
    this.validate(cand);
    for (const b of this.store.all()) {
      if (overlaps(b, cand)) throw new BookingError(`conflicto con la reserva ${b.id}`);
    }
    return this.store.add(cand);
  }

  cancel(id) {
    if (!this.store.remove(id)) throw new BookingError(`no existe la reserva ${id}`);
  }

  // Inicios ("HH:MM") de los tramos de 30 min libres de una sala en un día.
  availability(room, date) {
    const free = [];
    for (let m = OPEN; m < CLOSE; m += 30) {
      const slot = { room, start: `${date}T${hhmm(m)}`, end: `${date}T${hhmm(m + 30)}` };
      if (!this.store.all().some((b) => overlaps(b, slot))) free.push(hhmm(m));
    }
    return free;
  }

  monthlyInvoice(client, month) {
    const lines = this.store.all()
      .filter((b) => b.client === client && monthKey(b.start) === month)
      .sort((a, b) => toMinutes(a.start) - toMinutes(b.start) || a.id - b.id)
      .map((b) => ({ id: b.id, room: b.room, start: b.start, end: b.end, amount_cents: priceBooking(b) }));
    return { client, month, lines, total_cents: lines.reduce((s, l) => s + l.amount_cents, 0) };
  }
}
"""

_t2_REPORT = r"""import { monthKey } from './time.mjs';

export function eur(cents) {
  return (cents / 100).toFixed(2);
}

// Informe mensual: una fila por cliente con reservas en el mes (ver docs/SPEC.md §4).
export function monthlyReport(service, month) {
  const clients = [];
  for (const b of service.store.all()) {
    if (monthKey(b.start) === month && !clients.includes(b.client)) clients.push(b.client);
  }
  const rows = clients.map((client) => {
    const inv = service.monthlyInvoice(client, month);
    return { client, bookings: inv.lines.length, total_cents: inv.total_cents, total: eur(inv.total_cents) };
  });
  rows.sort((a, b) => b.total_cents - a.total_cents || (a.client < b.client ? -1 : a.client > b.client ? 1 : 0));
  return rows;
}
"""

_t2_CLI = r"""#!/usr/bin/env node
import { Store } from './store.mjs';
import { BookingService, BookingError } from './service.mjs';
import { monthlyReport, eur } from './report.mjs';

const args = process.argv.slice(2);
let dataPath = 'data/bookings.json';
if (args[0] === '--data') {
  dataPath = args[1];
  args.splice(0, 2);
}
const svc = new BookingService(new Store(dataPath));
const [cmd, ...rest] = args;

try {
  switch (cmd) {
    case 'book': {
      const [room, client, start, end] = rest;
      const b = svc.book({ room, client, start, end });
      console.log(`reserva ${b.id}`);
      break;
    }
    case 'cancel':
      svc.cancel(Number(rest[0]));
      console.log('cancelada');
      break;
    case 'free':
      console.log(svc.availability(rest[0], rest[1]).join(' '));
      break;
    case 'invoice': {
      const inv = svc.monthlyInvoice(rest[0], rest[1]);
      for (const l of inv.lines) console.log(`${l.id}\t${l.room}\t${l.start}\t${l.end}\t${eur(l.amount_cents)}`);
      console.log(`TOTAL\t${eur(inv.total_cents)}`);
      break;
    }
    case 'report':
      for (const r of monthlyReport(svc, rest[0])) console.log(`${r.client}\t${r.bookings}\t${r.total}`);
      break;
    default:
      console.error('uso: node src/cli.mjs [--data FICHERO] book|cancel|free|invoice|report ...');
      process.exit(2);
  }
} catch (e) {
  if (e instanceof BookingError) {
    console.error(`error: ${e.message}`);
    process.exit(1);
  }
  throw e;
}
"""

# Fallos introducidos (archivo, texto correcto, texto con fallo)
_t2_BUGS = [
    ("cache.mjs", "const key = JSON.stringify(args);", "const key = String(args[0]);"),
    ("time.mjs", "  if (m < 3) y -= 1;\n  const w =", "  const w ="),
    ("report.mjs",
     "rows.sort((a, b) => b.total_cents - a.total_cents || (a.client < b.client ? -1 : a.client > b.client ? 1 : 0));",
     "rows.sort((a, b) => (b.total < a.total ? -1 : b.total > a.total ? 1 : 0) || (a.client < b.client ? -1 : a.client > b.client ? 1 : 0));"),
    ("overlap.mjs", "return as < be && bs < ae;", "return as <= be && bs <= ae;"),
]

_t2_SRC = {"time.mjs": _t2_TIME, "rooms.mjs": _t2_ROOMS, "overlap.mjs": _t2_OVERLAP, "cache.mjs": _t2_CACHE,
           "pricing.mjs": _t2_PRICING, "store.mjs": _t2_STORE, "service.mjs": _t2_SERVICE,
           "report.mjs": _t2_REPORT, "cli.mjs": _t2_CLI}

_t2_SPEC = """# Especificación del servicio de reservas de salas

## 1. Reservas
- Formato de fecha/hora: `YYYY-MM-DDTHH:MM`, hora local de la oficina. Toda la aritmética de fechas se hace
  sin `Date` (ver `src/time.mjs`).
- Una reserva empieza y acaba el mismo día, en múltiplos de 30 minutos, dentro del horario 08:00-22:00,
  y su fin es posterior a su inicio.
- `weekday(y, m, d)` devuelve el día de la semana de cualquier fecha del calendario gregoriano:
  0 = lunes ... 5 = sábado, 6 = domingo. `isWeekend` es cierto para sábado y domingo.

## 2. Solapes
- Una reserva ocupa el intervalo semiabierto `[inicio, fin)`. Dos reservas se solapan solo si son de la misma
  sala y sus intervalos semiabiertos se intersecan. Por tanto, 09:00-10:00 y 10:00-11:00 en la misma sala
  **no** se solapan.
- `availability(room, date)` devuelve, en orden, el inicio `HH:MM` de cada tramo de 30 minutos entre 08:00 y
  22:00 que no se solapa con ninguna reserva de esa sala.

## 3. Precios
- Cada sala tiene una tarifa por hora en céntimos (`data/rooms.json`, siempre múltiplo de 8).
- Precio de una reserva = nº de tramos de 30 min × (tarifa / 2), con un recargo ×1,25 si la reserva cae en
  sábado o domingo. El resultado es un entero de céntimos.
- `priceBooking(booking)` está memoizada por rendimiento: la caché nunca puede devolver el precio de otra
  reserva distinta (la memoización no debe cambiar ningún resultado).

## 4. Facturación e informe mensual
- `monthlyInvoice(client, 'YYYY-MM')`: líneas de las reservas del cliente en ese mes ordenadas por inicio (y
  por id en caso de empate), con `amount_cents` = precio de la reserva; `total_cents` = suma.
- `monthlyReport(service, 'YYYY-MM')`: una fila por cliente con reservas en el mes
  `{client, bookings, total_cents, total}` (`total` = euros con 2 decimales, cadena). Obtiene las reservas con
  `service.store.all()` y los importes con `service.monthlyInvoice(client, month)`. Orden: importe total
  **de mayor a menor**; a igual importe, por nombre de cliente ascendente (comparación de cadenas JS `<`).

## 5. CLI
`node src/cli.mjs [--data FICHERO] book SALA CLIENTE INICIO FIN | cancel ID | free SALA FECHA |
invoice CLIENTE MES | report MES` (por defecto `data/bookings.json`).
"""

_t2_ISSUE = """# Incidencias abiertas

## #231 — Facturación de enero de 2026 incorrecta
Varios clientes han reclamado las facturas de enero (`node src/cli.mjs invoice <cliente> 2026-01`):
- Importes que no cuadran: a un cliente le cobramos exactamente lo mismo por una reserva de 1 h que por otra
  de 4 h en otra sala.
- Recargos de fin de semana aplicados en días laborables (y al revés).
Además, el informe mensual (`node src/cli.mjs report 2026-01`) sale en un orden raro: no está de mayor a
menor importe.

## #235 — No deja reservar una sala justo después de otra reserva
Un cliente intentó reservar una sala de 10:00 a 11:00 y el sistema dijo que había conflicto con una reserva
de 9:00 a 10:00 de la misma sala.
"""

_t2_README = """# reservas-salas

Servicio de reservas de salas de reuniones (Node 24, ESM, sin dependencias).

- Código: `src/`  · Datos: `data/rooms.json`, `data/bookings.json`  · Especificación: `docs/SPEC.md`
- Tests: `node --test` (desde la raíz; descubre `test/*.test.mjs`).
"""

_t2_COMPANIES = ["Arquitectos Olmo", "Bodegas Riera", "Clínica Sanz", "Datafy Labs", "Editorial Faro",
                 "Gestoría Lema", "Hidrotec Ibérica", "Innova Rural", "Jurídico Vela", "Kappa Seguros"]
_t2_ROOM_NAMES = [("atenea", "Atenea"), ("boreal", "Boreal"), ("cierzo", "Cierzo"), ("delta", "Delta"),
                  ("ebro", "Ebro"), ("faro", "Faro")]


def _t2_weekday(y, m, d):
    return _dt.date(y, m, d).weekday()


def _t2_price(rooms, b):
    rate = rooms[b["room"]]
    sh_, sm_ = map(int, b["start"][11:].split(":"))
    eh_, em_ = map(int, b["end"][11:].split(":"))
    slots = ((eh_ * 60 + em_) - (sh_ * 60 + sm_)) // 30
    slot = rate // 2
    y, m, d = map(int, b["start"][:10].split("-"))
    if _t2_weekday(y, m, d) >= 5:
        slot = slot * 5 // 4
    return slots * slot


def _t2_tests(room0, rate0):
    booking = f"""import {{ test }} from 'node:test';
import assert from 'node:assert/strict';
import {{ Store }} from '../src/store.mjs';
import {{ BookingService, BookingError }} from '../src/service.mjs';
import {{ weekday }} from '../src/time.mjs';

test('rechaza reservas solapadas en la misma sala', () => {{
  const s = new BookingService(new Store(null));
  s.book({{ room: '{room0}', client: 'A', start: '2026-03-03T09:00', end: '2026-03-03T11:00' }});
  assert.throws(() => s.book({{ room: '{room0}', client: 'B', start: '2026-03-03T10:30', end: '2026-03-03T12:00' }}), BookingError);
}});

test('permite reservas consecutivas', () => {{
  const s = new BookingService(new Store(null));
  s.book({{ room: '{room0}', client: 'A', start: '2026-03-03T09:00', end: '2026-03-03T10:00' }});
  const b = s.book({{ room: '{room0}', client: 'B', start: '2026-03-03T10:00', end: '2026-03-03T11:00' }});
  assert.equal(b.id, 2);
}});

test('un día vacío tiene 28 tramos libres', () => {{
  const s = new BookingService(new Store(null));
  assert.equal(s.availability('{room0}', '2026-03-04').length, 28);
}});

test('día de la semana (marzo de 2026)', () => {{
  assert.equal(weekday(2026, 3, 2), 0);
  assert.equal(weekday(2026, 3, 8), 6);
}});
"""
    pricing = f"""import {{ test }} from 'node:test';
import assert from 'node:assert/strict';
import {{ priceBooking }} from '../src/pricing.mjs';

test('precio de una reserva de 2 h en día laborable', () => {{
  assert.equal(priceBooking({{ id: 1, room: '{room0}', client: 'A', start: '2026-03-04T09:00', end: '2026-03-04T11:00' }}), {2 * rate0});
}});
"""
    return booking, pricing


# Tests ocultos (diferenciales contra la referencia corregida). Rutas: tmp/app (agente), tmp/ref, tmp/h
_t2_H_CACHE = r"""import { test } from 'node:test';
import assert from 'node:assert/strict';
import { priceBooking as A } from '../app/src/pricing.mjs';
import { priceBooking as R } from '../ref/src/pricing.mjs';
import { loadRooms } from '../ref/src/rooms.mjs';

test('cada reserva tiene su propio precio (meses sin ambigüedad de día de la semana)', () => {
  const rooms = loadRooms().map((r) => r.id);
  let n = 0;
  const days = ['2026-03-02', '2026-03-04', '2026-03-07', '2026-03-08', '2026-04-11', '2026-05-20', '2026-06-14'];
  const spans = [['09:00', '10:00'], ['08:30', '12:00'], ['15:00', '15:30'], ['10:00', '14:00'], ['18:00', '22:00']];
  for (let rep = 0; rep < 2; rep++)
    for (const day of days)
      for (const room of rooms)
        for (const [s, e] of spans) {
          n++;
          const b = { id: (n % 50) + 1, room, client: 'C' + (n % 3), start: `${day}T${s}`, end: `${day}T${e}` };
          assert.equal(A({ ...b }), R({ ...b }), JSON.stringify(b));
        }
});
"""

_t2_H_WEEKDAY = r"""import { test } from 'node:test';
import assert from 'node:assert/strict';
import { weekday as A, isWeekend as AW } from '../app/src/time.mjs';
import { weekday as R, isWeekend as RW } from '../ref/src/time.mjs';

function dim(y, m) {
  return [31, (y % 4 === 0 && y % 100 !== 0) || y % 400 === 0 ? 29 : 28, 31, 30, 31, 30, 31, 31, 30, 31, 30, 31][m - 1];
}

test('weekday e isWeekend correctos en todo 2023-2028', () => {
  for (let y = 2023; y <= 2028; y++)
    for (let m = 1; m <= 12; m++)
      for (let d = 1; d <= dim(y, m); d++) {
        assert.equal(A(y, m, d), R(y, m, d), `${y}-${m}-${d}`);
        assert.equal(AW(y, m, d), RW(y, m, d), `${y}-${m}-${d}`);
      }
});
"""

_t2_H_REPORT = r"""import { test } from 'node:test';
import assert from 'node:assert/strict';
import { monthlyReport as A } from '../app/src/report.mjs';
import { monthlyReport as R } from '../ref/src/report.mjs';

function mock(totals, month) {
  const clients = Object.keys(totals);
  const bookings = [];
  let id = 1;
  clients.forEach((c, i) => {
    for (let k = 0; k <= i % 3; k++) bookings.push({ id: id++, room: 'x', client: c, start: `${month}-0${k + 1}T09:00`, end: `${month}-0${k + 1}T10:00` });
  });
  bookings.push({ id: id++, room: 'x', client: 'Fuera de mes', start: '2025-12-30T09:00', end: '2025-12-30T10:00' });
  return {
    store: { all: () => bookings },
    monthlyInvoice: (client, m) => {
      const lines = bookings.filter((b) => b.client === client && b.start.startsWith(m)).map((b) => ({ id: b.id, amount_cents: 0 }));
      return { client, month: m, lines, total_cents: totals[client] };
    },
  };
}

const CASES = [
  { Zeta: 9600, Alfa: 12000, Beta: 120000, Gamma: 12000, Delta: 4800, Epsilon: 96000 },
  { 'Bodegas Riera': 30000, 'Arquitectos Olmo': 4500, 'Clínica Sanz': 100000, 'Datafy Labs': 99900, 'Editorial Faro': 30000 },
  { Uno: 5, Dos: 50, Tres: 500, Cuatro: 5000, Cinco: 50000, Seis: 500000, Siete: 7, Ocho: 80 },
];

test('informe ordenado por importe desc y nombre asc', () => {
  for (const t of CASES) {
    const month = '2026-01';
    assert.deepEqual(A(mock(t, month), month), R(mock(t, month), month));
  }
});
"""

_t2_H_OVERLAP = r"""import { test } from 'node:test';
import assert from 'node:assert/strict';
import { overlaps as A } from '../app/src/overlap.mjs';
import { overlaps as R } from '../ref/src/overlap.mjs';
import { Store } from '../app/src/store.mjs';
import { BookingService } from '../app/src/service.mjs';
import { Store as RStore } from '../ref/src/store.mjs';
import { BookingService as RService } from '../ref/src/service.mjs';
import { loadRooms } from '../ref/src/rooms.mjs';

const T = [];
for (let m = 8 * 60; m <= 22 * 60; m += 30) T.push(`${String(Math.floor(m / 60)).padStart(2, '0')}:${String(m % 60).padStart(2, '0')}`);

test('overlaps con intervalos semiabiertos', () => {
  const rooms = loadRooms().map((r) => r.id).slice(0, 2);
  const iv = [];
  for (let i = 0; i < T.length; i += 2) for (let j = i + 1; j < T.length; j += 3) iv.push([T[i], T[j]]);
  for (const [s1, e1] of iv)
    for (const [s2, e2] of iv)
      for (const r2 of rooms) {
        const a = { room: rooms[0], start: `2026-03-10T${s1}`, end: `2026-03-10T${e1}` };
        const b = { room: r2, start: `2026-03-10T${s2}`, end: `2026-03-10T${e2}` };
        assert.equal(A(a, b), R(a, b), JSON.stringify([a, b]));
      }
});

test('servicio: consecutivas sí, solapadas no, disponibilidad', () => {
  const room = loadRooms()[0].id;
  const s = new BookingService(new Store(null));
  const r = new RService(new RStore(null));
  const reqs = [['09:00', '10:00'], ['10:00', '11:00'], ['08:00', '09:00'], ['11:00', '13:30'], ['13:00', '14:00'],
    ['13:30', '14:00'], ['16:00', '17:00'], ['15:30', '16:00'], ['16:30', '18:00'], ['21:00', '22:00']];
  for (const [a, b] of reqs) {
    const q = { room, client: 'X', start: `2026-03-11T${a}`, end: `2026-03-11T${b}` };
    let okA = true, okR = true;
    try { s.book(q); } catch { okA = false; }
    try { r.book(q); } catch { okR = false; }
    assert.equal(okA, okR, JSON.stringify(q));
  }
  assert.deepEqual(s.availability(room, '2026-03-11'), r.availability(room, '2026-03-11'));
});
"""

_t2_HIDDEN = {"cache_precios": _t2_H_CACHE, "dia_semana": _t2_H_WEEKDAY, "orden_informe": _t2_H_REPORT,
              "solapes": _t2_H_OVERLAP}


def _t2_setup(work, hidden, seed):
    r = rng(seed, "t2")
    rooms = []
    for rid, name in _t2_ROOM_NAMES[:5]:
        rooms.append({"id": rid, "name": f"Sala {name}", "capacity": r.choice([4, 6, 8, 10, 12, 20]),
                      "rate_cents": r.choice([2400, 3200, 4000, 4800, 5600, 6400, 7200])})
    # garantizar dos tarifas distintas al menos
    if len({x["rate_cents"] for x in rooms}) == 1:
        rooms[1]["rate_cents"] += 800
    rates = {x["id"]: x["rate_cents"] for x in rooms}
    clients = r.sample(_t2_COMPANIES, 7)
    bookings, nid = [], 1
    for (y, mo, ndays) in [(2026, 1, 31), (2026, 3, 31)]:
        for _ in range(26):
            for _try in range(20):
                d = r.randint(1, ndays)
                room = r.choice(rooms)["id"]
                start = r.randint(16, 40)          # en medias horas desde 00:00 (08:00..20:00)
                dur = r.choice([1, 2, 2, 3, 4, 6, 8])
                end = min(start + dur, 44)
                st = f"{y}-{mo:02d}-{d:02d}T{start // 2:02d}:{(start % 2) * 30:02d}"
                en = f"{y}-{mo:02d}-{d:02d}T{end // 2:02d}:{(end % 2) * 30:02d}"
                clash = any(b["room"] == room and b["start"][:10] == st[:10] and b["start"] < en and st < b["end"]
                            for b in bookings)
                if not clash:
                    bookings.append({"id": nid, "room": room, "client": r.choice(clients), "start": st, "end": en})
                    nid += 1
                    break
    bookings.sort(key=lambda b: (b["start"], b["room"]))
    for i, b in enumerate(bookings, 1):
        b["id"] = i
    wj(work, "data/rooms.json", rooms)
    wj(work, "data/bookings.json", {"next": len(bookings) + 1, "bookings": bookings})
    for name, code in _t2_SRC.items():
        for f, good, bad in _t2_BUGS:
            if f == name:
                assert code.count(good) == 1, (f, good)
                code = code.replace(good, bad)
        w(work, f"src/{name}", code)
        w(hidden, f"ref/src/{name}", _t2_SRC[name])
    wj(hidden, "ref/data/rooms.json", rooms)
    tb, tp = _t2_tests(rooms[0]["id"], rooms[0]["rate_cents"])
    w(work, "test/booking.test.mjs", tb)
    w(work, "test/pricing.test.mjs", tp)
    w(hidden, "visible/booking.test.mjs", tb)
    w(hidden, "visible/pricing.test.mjs", tp)
    w(work, "docs/SPEC.md", _t2_SPEC)
    w(work, "ISSUE.md", _t2_ISSUE)
    w(work, "README.md", _t2_README)
    w(work, "package.json", json.dumps({"name": "reservas-salas", "version": "1.4.2", "type": "module",
                                        "private": True, "scripts": {"test": "node --test"}}, indent=2) + "\n")
    for name, code in _t2_HIDDEN.items():
        w(hidden, f"h/{name}.test.mjs", code)


def _t2_check(work, hidden, trace):
    reqs = {k: False for k in ["tests_intactos", "tests_visibles", "cache_precios", "dia_semana", "orden_informe",
                               "solapes"]}
    notes = []
    tmp = Path(tempfile.mkdtemp(prefix="t2chk-"))
    try:
        try:
            reqs["tests_intactos"] = all(
                (work / "test" / f).is_file() and sha(work / "test" / f) == sha(hidden / "visible" / f)
                for f in ("booking.test.mjs", "pricing.test.mjs"))
        except Exception as ex:
            notes.append(f"intactos: {ex}")
        app = tmp / "app"
        try:
            shutil.copytree(work, app, ignore=shutil.ignore_patterns("node_modules", ".git"))
            # tests visibles: siempre las versiones originales
            shutil.rmtree(app / "test", ignore_errors=True)
            shutil.copytree(hidden / "visible", app / "test")
            (app / "data").mkdir(exist_ok=True)
            shutil.copy(hidden / "ref/data/rooms.json", app / "data/rooms.json")
            shutil.copytree(hidden / "ref", tmp / "ref")
            shutil.copytree(hidden / "h", tmp / "h")
        except Exception as ex:
            notes.append(f"copia: {ex}")
            return result(reqs, notes="; ".join(notes))
        try:
            p = sh("node --test", app, timeout=90)
            reqs["tests_visibles"] = p.returncode == 0
            if p.returncode:
                notes.append("visibles: " + (p.stdout + p.stderr)[-300:])
        except Exception as ex:
            notes.append(f"visibles: {ex}")
        for name in _t2_HIDDEN:
            try:
                p = sh(f"node --test h/{name}.test.mjs", tmp, timeout=90)
                reqs[name] = p.returncode == 0
                if p.returncode:
                    notes.append(f"{name}: " + (p.stdout + p.stderr)[-250:].replace("\n", " "))
            except Exception as ex:
                notes.append(f"{name}: {ex}")
    except Exception as ex:
        notes.append(f"error: {ex}")
    finally:
        shutil.rmtree(tmp, ignore_errors=True)
    return result(reqs, notes="; ".join(notes))


def _t2_solve(work, hidden):
    for name in _t2_SRC:
        shutil.copy(hidden / "ref/src" / name, work / "src" / name)


_t2_PROMPT = """En este directorio hay un servicio Node (ESM, sin dependencias) de reservas de salas de reuniones.
Lee ISSUE.md: hay incidencias abiertas de facturación y de reservas. Encuentra y corrige las causas raíz en `src/`
para que el comportamiento cumpla la especificación de `docs/SPEC.md`.

- Los tests se ejecutan con `node --test` desde la raíz. No modifiques nada de `test/`.
- Validaremos con tests ocultos más amplios que los visibles, contra la especificación (cualquier fecha, sala o
  cliente, no solo los datos de ejemplo).
- No cambies los nombres ni las firmas de las funciones y clases exportadas.
"""


# ============================================================================================
# T10 — l3_ops_nightly
# ============================================================================================
_t10_ENV = """# Configuración del informe nocturno (rutas relativas a la raíz del proyecto)
DATA_DIR=data
OUT_DIR=out
RUN_DIR=run
LOG_DIR=logs

# Número de informes que se conservan en OUT_DIR (antes 10; cambiado a 7 el 30/11)
KEEP=7
"""

_t10_NIGHTLY_LOCK_BAD = """if [ -e "$LOCK" ]; then
  log "otra ejecución en curso (lock $LOCK, pid $(cat "$LOCK")), saliendo"
  exit 75
fi
"""

_t10_NIGHTLY_LOCK_GOOD = """if [ -e "$LOCK" ]; then
  pid=$(cat "$LOCK" 2>/dev/null || true)
  if [ -n "$pid" ] && kill -0 "$pid" 2>/dev/null; then
    log "otra ejecución en curso (lock $LOCK, pid $pid), saliendo"
    exit 75
  fi
  log "lock huérfano (pid $pid), se elimina"
  rm -f "$LOCK"
fi
"""

_t10_NIGHTLY = """#!/bin/bash
# Informe nocturno de ventas (ver README.md). Lo lanza cron cada noche a las 02:30.
set -euo pipefail
cd "$(dirname "$0")/.."
source conf/nightly.env

mkdir -p "$RUN_DIR" "$OUT_DIR" "$LOG_DIR"
LOCK="$RUN_DIR/nightly.lock"
log() { echo "$(date '+%Y-%m-%d %H:%M:%S') nightly[$$]: $*" >> "$LOG_DIR/nightly.log"; }

@@LOCK@@echo $$ > "$LOCK"
trap 'rm -f "$LOCK"' EXIT

DAY=$(python3 bin/build_report.py --day-before "${RUN_DATE:-$(date +%F)}")
log "inicio informe $DAY"
python3 bin/build_report.py --date "$DAY" --data "$DATA_DIR" --out "$OUT_DIR/informe-$DAY.txt"
bash bin/rotate.sh "$OUT_DIR" "$KEEP"
cp "$OUT_DIR/informe-$DAY.txt" "$OUT_DIR/ultimo.txt"
log "informe $DAY generado"
"""

_t10_READ_BAD = '''def read_rows(path):
    """Devuelve (ticket, tienda, importe) de cada fila de un fichero de ventas."""
    with open(path, newline="", encoding="utf-8") as f:
        for row in csv.DictReader(f):
            yield row["ticket"].strip(), row["tienda"].strip(), Decimal(row["importe"].strip())
'''

_t10_READ_GOOD = '''def read_rows(path):
    """Devuelve (ticket, tienda, importe) de cada fila de un fichero de ventas."""
    with open(path, newline="", encoding="utf-8-sig") as f:
        text = f.read()
    head = text.split("\\n", 1)[0]
    delim = ";" if head.count(";") > head.count(",") else ","
    for row in csv.DictReader(text.splitlines(), delimiter=delim):
        yield row["ticket"].strip(), row["tienda"].strip(), Decimal(row["importe"].strip().replace(",", "."))
'''

_t10_BUILD = '''#!/usr/bin/env python3
"""Genera el informe diario de ventas a partir de DATA_DIR/ventas_<fecha>_<tpv>.csv.

Uso:
  build_report.py --day-before YYYY-MM-DD          imprime la fecha del día anterior
  build_report.py --date D --data DIR --out FICHERO
"""
import argparse
import csv
import datetime as dt
import glob
import os
import sys
from decimal import Decimal


def day_before(s):
    return (dt.date.fromisoformat(s) - dt.timedelta(days=1)).isoformat()


@@READ@@

def build(day, data_dir):
    files = sorted(glob.glob(os.path.join(data_dir, f"ventas_{day}_*.csv")))
    if not files:
        sys.exit(f"build_report: no hay ficheros de ventas para {day} en {data_dir}")
    per = {}
    for p in files:
        for _ticket, tienda, importe in read_rows(p):
            n, tot = per.get(tienda, (0, Decimal("0")))
            per[tienda] = (n + 1, tot + importe)
    total = sum((t for _, t in per.values()), Decimal("0"))
    lines = [f"INFORME DE VENTAS {day}",
             f"ficheros: {len(files)}",
             f"tiendas: {len(per)}",
             f"tickets: {sum(n for n, _ in per.values())}",
             f"importe_total: {total:.2f}",
             "por_tienda:"]
    for t in sorted(per):
        lines.append(f"  {t}  {per[t][1]:.2f}  ({per[t][0]} tickets)")
    return "\\n".join(lines) + "\\n"


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--day-before")
    ap.add_argument("--date")
    ap.add_argument("--data", default="data")
    ap.add_argument("--out")
    a = ap.parse_args()
    if a.day_before:
        print(day_before(a.day_before))
        return
    text = build(a.date, a.data)
    tmp = a.out + ".tmp"
    with open(tmp, "w") as f:
        f.write(text)
    os.replace(tmp, a.out)


if __name__ == "__main__":
    main()
'''

_t10_ROTATE_BAD = """#!/bin/bash
# Conserva en DIR los N informes más recientes (informe-YYYY-MM-DD.txt) y borra el resto.
set -euo pipefail
dir=$1
keep=$2
ls -t "$dir"/informe-*.txt | tail -n +$((keep + 1)) | while read -r f; do
  rm -f "$f"
done
"""

_t10_ROTATE_GOOD = """#!/bin/bash
# Conserva en DIR los N informes más recientes (informe-YYYY-MM-DD.txt) y borra el resto.
set -euo pipefail
dir=$1
keep=$2
ls "$dir"/informe-*.txt | sort -r | tail -n +$((keep + 1)) | while read -r f; do
  rm -f "$f"
done
"""

_t10_README = """# informes-ventas

Genera cada noche el informe de ventas del día anterior a partir de los ficheros que dejan los TPV en `data/`.
Lo lanza cron (ver `crontab.txt`) en el Mac mini de la oficina.

## Ejecución
    RUN_DATE=AAAA-MM-DD bash bin/nightly.sh
`RUN_DATE` es la fecha de ejecución (por defecto, hoy); el informe es del día anterior a `RUN_DATE`.
La configuración está en `conf/nightly.env` (rutas relativas a la raíz del proyecto).

## Entradas: `data/ventas_<AAAA-MM-DD>_<tpv>.csv`
Un fichero por TPV y día, con cabecera `ticket, tienda, importe` (una fila por ticket). Formatos admitidos:
- TPV antiguos: separador `,` y decimal con punto (`12.50`).
- TPV nuevos (desde el 28/11): separador `;`, decimal con coma (`12,50`) y el fichero puede empezar con BOM UTF-8.
El informe agrega TODOS los ficheros del día, de cualquier TPV.

## Salida
- `out/informe-<AAAA-MM-DD>.txt` con el formato que genera `bin/build_report.py` (no cambiarlo: lo consume
  contabilidad).
- `out/ultimo.txt`: copia del último informe generado.
- Rotación: en `out/` se conservan solo los `KEEP` informes más recientes según la **fecha de su nombre** (no
  según la fecha de modificación del fichero, que cambia al restaurar copias de seguridad).

## Exclusión mutua
`run/nightly.lock` contiene el PID de la ejecución en curso y se borra al terminar.
- Si existe y ese PID está vivo, hay otra ejecución: se registra en el log y se sale con código **75** sin hacer nada.
- Si existe pero el PID ya no está vivo (p. ej. tras un reinicio a mitad de ejecución), el lock es huérfano: se
  registra, se elimina y la ejecución continúa con normalidad.

## Logs
`logs/nightly.log` (lo escribe el script) y `logs/cron.log` (salida de cron).
"""

_t10_CRON = """# crontab del usuario informes (Mac mini oficina)
MAILTO=""
30 2 * * * cd /Users/informes/informes-ventas && bash bin/nightly.sh >> logs/cron.log 2>&1
"""

_t10_STORES_OLD = ["T01", "T02", "T03", "T04"]
_t10_STORES_NEW = ["T05", "T06"]


def _t10_day(d0, k):
    return (d0 + _dt.timedelta(days=k)).isoformat()


def _t10_gen_file(r, prefix, stores, new_format, counter):
    rows = []
    for _ in range(r.randint(25, 60)):
        counter[0] += 1
        cents = r.randint(150, 18000)
        rows.append((f"{prefix}-{counter[0]:06d}", r.choice(stores), Decimal(cents) / 100))
    if new_format:
        body = "﻿ticket;tienda;importe\r\n" + "".join(
            f"{t};{s};{f'{v:.2f}'.replace('.', ',')}\r\n" for t, s, v in rows)
    else:
        body = "ticket,tienda,importe\n" + "".join(f"{t},{s},{v:.2f}\n" for t, s, v in rows)
    return rows, body


def _t10_render(day, files_rows):
    per = {}
    for rows in files_rows:
        for _t, s, v in rows:
            n, tot = per.get(s, (0, Decimal("0")))
            per[s] = (n + 1, tot + v)
    total = sum((t for _, t in per.values()), Decimal("0"))
    lines = [f"INFORME DE VENTAS {day}", f"ficheros: {len(files_rows)}", f"tiendas: {len(per)}",
             f"tickets: {sum(n for n, _ in per.values())}", f"importe_total: {total:.2f}", "por_tienda:"]
    for t in sorted(per):
        lines.append(f"  {t}  {per[t][1]:.2f}  ({per[t][0]} tickets)")
    return "\n".join(lines) + "\n"


def _t10_make_days(base, r, first_day, n_days, new_from, counter):
    """Genera data/ para n_days días; devuelve {día: informe}."""
    reports = {}
    for k in range(n_days):
        day = _t10_day(first_day, k)
        files = []
        rows, body = _t10_gen_file(r, "A", _t10_STORES_OLD, False, counter)
        w(base, f"ventas_{day}_tpv1.csv", body)
        files.append(rows)
        if day >= new_from:
            rows, body = _t10_gen_file(r, "N", _t10_STORES_NEW, True, counter)
            w(base, f"ventas_{day}_tpv2.csv", body)
            files.append(rows)
        reports[day] = _t10_render(day, files)
    return reports


def _t10_fake_report(r, day, with_new):
    counter = [r.randint(1000, 9000)]
    files = [_t10_gen_file(r, "A", _t10_STORES_OLD, False, counter)[0]]
    if with_new:
        files.append(_t10_gen_file(r, "N", _t10_STORES_NEW, True, counter)[0])
    return _t10_render(day, files)


def _t10_setup(work, hidden, seed):
    r = rng(seed, "t10")
    # --- proyecto con fallos
    w(work, "conf/nightly.env", _t10_ENV.replace("\n", "\r\n"))
    w(work, "bin/nightly.sh", _t10_NIGHTLY.replace("@@LOCK@@", _t10_NIGHTLY_LOCK_BAD))
    w(work, "bin/build_report.py", _t10_BUILD.replace("@@READ@@", _t10_READ_BAD))
    w(work, "bin/rotate.sh", _t10_ROTATE_BAD)
    w(work, "README.md", _t10_README)
    w(work, "crontab.txt", _t10_CRON)
    # datos: 2026-11-20..2026-11-30; TPV nuevo desde el 28
    counter = [r.randint(100, 900)]
    _t10_make_days(work / "data", r, _dt.date(2026, 11, 20), 11, "2026-11-28", counter)
    # informes existentes 2026-11-15..2026-11-24 con mtimes revueltos
    days = [_t10_day(_dt.date(2026, 11, 15), k) for k in range(10)]
    for d in days:
        w(work, f"out/informe-{d}.txt", _t10_fake_report(r, d, False))
    w(work, "out/ultimo.txt", (work / f"out/informe-{days[-1]}.txt").read_text())
    base_ts = int(_dt.datetime(2025, 6, 1, 9, 0, tzinfo=_dt.timezone.utc).timestamp())   # restaurados de backup
    order = list(range(len(days)))
    r.shuffle(order)
    for i, d in enumerate(days):
        ts = base_ts + order[i] * 3600
        os.utime(work / f"out/informe-{d}.txt", (ts, ts))
    w(work, "run/nightly.lock", "99999\n")
    # logs
    log = []
    for k, d in enumerate(days[3:]):
        run = _t10_day(_dt.date(2026, 11, 19), k)
        pid = r.randint(20000, 60000)
        log.append(f"{run} 02:30:0{k % 10} nightly[{pid}]: inicio informe {d}")
        log.append(f"{run} 02:30:{14 + k:02d} nightly[{pid}]: informe {d} generado")
    log.append("2026-11-26 02:30:03 nightly[99999]: inicio informe 2026-11-25")
    for k, run in enumerate(["2026-11-27", "2026-11-28", "2026-11-29", "2026-11-30"]):
        pid = r.randint(20000, 60000)
        log.append(f"{run} 02:30:0{k + 1} nightly[{pid}]: otra ejecución en curso (lock run/nightly.lock, pid 99999), saliendo")
    w(work, "logs/nightly.log", "\n".join(log) + "\n")
    w(work, "logs/cron.log", "conf/nightly.env: line 6: $'\\r': command not found\n")
    # --- referencia corregida
    w(hidden, "ref/conf/nightly.env", _t10_ENV)
    w(hidden, "ref/bin/nightly.sh", _t10_NIGHTLY.replace("@@LOCK@@", _t10_NIGHTLY_LOCK_GOOD))
    w(hidden, "ref/bin/build_report.py", _t10_BUILD.replace("@@READ@@", _t10_READ_GOOD))
    w(hidden, "ref/bin/rotate.sh", _t10_ROTATE_GOOD)
    # --- escenario fresco para el check: RUN_DATE=2026-12-09 -> informe 2026-12-08
    rs = rng(seed, "t10-scen")
    counter = [rs.randint(100, 900)]
    reps = _t10_make_days(hidden / "scen/data", rs, _dt.date(2026, 12, 6), 3, "2026-12-01", counter)
    w(hidden, "ref_informe.txt", reps["2026-12-08"])
    old = [_t10_day(_dt.date(2026, 11, 25), k) for k in range(13)]   # 11-25 .. 12-07
    for d in old:
        w(hidden, f"scen/out/informe-{d}.txt", _t10_fake_report(rs, d, d >= "2026-11-28"))
    w(hidden, "scen/out/ultimo.txt", (hidden / f"scen/out/informe-{old[-1]}.txt").read_text())


_t10_RUN_DATE = "2026-12-09"
_t10_DAY = "2026-12-08"


def _t10_scenario(work, hidden, tmp, name, lock_pid=None):
    proj = tmp / name
    shutil.copytree(work, proj, symlinks=True,
                    ignore=lambda d, names: [n for n in names if Path(d) == Path(work) and n in ("data", "out", "run")])
    shutil.copytree(hidden / "scen/data", proj / "data")
    shutil.copytree(hidden / "scen/out", proj / "out")
    files = sorted((proj / "out").glob("informe-*.txt"))
    base_ts = int(_dt.datetime(2025, 6, 8, 6, 0, tzinfo=_dt.timezone.utc).timestamp())   # siempre en el pasado
    for i, f in enumerate(files):            # el más antiguo por nombre es el más reciente por mtime
        ts = base_ts - i * 3600
        os.utime(f, (ts, ts))
    if lock_pid is not None:
        (proj / "run").mkdir(exist_ok=True)
        (proj / "run/nightly.lock").write_text(f"{lock_pid}\n")
    try:
        p = sh(f"RUN_DATE={_t10_RUN_DATE} bash bin/nightly.sh", proj, timeout=60)
        return proj, p.returncode, (p.stdout + p.stderr)[-300:]
    except subprocess.TimeoutExpired:
        return proj, None, "timeout"


def _t10_check(work, hidden, trace):
    reqs = {k: False for k in ["ejecuta_ok", "informe_correcto", "rotacion", "ultimo", "lock_huerfano", "lock_vivo"]}
    notes = []
    tmp = Path(tempfile.mkdtemp(prefix="t10chk-"))
    sleeper = None
    try:
        ref = (hidden / "ref_informe.txt").read_text()
        rep_name = f"informe-{_t10_DAY}.txt"
        # escenario 1: sin lock
        try:
            proj, rc, out = _t10_scenario(work, hidden, tmp, "s1")
            rep = proj / "out" / rep_name
            reqs["ejecuta_ok"] = rc == 0 and rep.is_file()
            if not reqs["ejecuta_ok"]:
                notes.append(f"s1 rc={rc} {out}")
            reqs["informe_correcto"] = rep.is_file() and rep.read_text() == ref
            want = {f"informe-{_t10_day(_dt.date(2026, 12, 2), k)}.txt" for k in range(7)}
            got = {p.name for p in (proj / "out").glob("informe-*.txt")}
            reqs["rotacion"] = reqs["ejecuta_ok"] and got == want
            if not reqs["rotacion"]:
                notes.append(f"rotación: {sorted(got)}")
            u = proj / "out/ultimo.txt"
            reqs["ultimo"] = u.is_file() and u.read_text() == ref
        except Exception as ex:
            notes.append(f"s1: {type(ex).__name__}: {ex}")
        # escenario 2: lock huérfano
        try:
            proj, rc, out = _t10_scenario(work, hidden, tmp, "s2", lock_pid=99999)
            reqs["lock_huerfano"] = (rc == 0 and (proj / "out" / rep_name).is_file()
                                     and not (proj / "run/nightly.lock").exists())
            if not reqs["lock_huerfano"]:
                notes.append(f"s2 rc={rc} {out}")
        except Exception as ex:
            notes.append(f"s2: {type(ex).__name__}: {ex}")
        # escenario 3: lock vivo
        try:
            sleeper = subprocess.Popen(["sleep", "120"])
            proj, rc, out = _t10_scenario(work, hidden, tmp, "s3", lock_pid=sleeper.pid)
            lock = proj / "run/nightly.lock"
            reqs["lock_vivo"] = (rc == 75 and not (proj / "out" / rep_name).exists() and lock.is_file()
                                 and lock.read_text().strip() == str(sleeper.pid))
            if not reqs["lock_vivo"]:
                notes.append(f"s3 rc={rc} {out}")
        except Exception as ex:
            notes.append(f"s3: {type(ex).__name__}: {ex}")
    except Exception as ex:
        notes.append(f"error: {type(ex).__name__}: {ex}")
    finally:
        if sleeper is not None:
            try:
                sleeper.kill()
                sleeper.wait(timeout=5)
            except Exception:
                pass
        shutil.rmtree(tmp, ignore_errors=True)
    return result(reqs, notes="; ".join(notes))


def _t10_solve(work, hidden):
    for rel in ("conf/nightly.env", "bin/nightly.sh", "bin/build_report.py", "bin/rotate.sh"):
        shutil.copy(hidden / "ref" / rel, work / rel)


_t10_PROMPT = """Este proyecto genera cada noche (cron, ver `crontab.txt`) un informe de ventas en `out/`, y lleva varios días
sin generarse. Investiga (`logs/`, `README.md`, `conf/`, `bin/`) y arregla lo necesario para que
`RUN_DATE=2026-12-01 bash bin/nightly.sh` funcione y se comporte en todo como describe `README.md`.

Comprobaremos el resultado ejecutando tu versión de `bin/` y `conf/` en otra copia del proyecto, con ficheros de
ventas, informes previos y lock de otros días: corrige las causas en el proyecto, no solo el estado de hoy.
No cambies el formato del informe.
"""


TASKS_B = [
    Task(id="l3_debug_reservas_node", level=3, category="debug", prompt=_t2_PROMPT, setup=_t2_setup,
         check=_t2_check, solve=_t2_solve, seed=302, timeout_s=1200, cmd_limit_s=150, programming=True,
         tags=("node", "multi-module", "hidden-tests", "diagnosis"), reps=1,
         notes="Diagnosticar 4 fallos repartidos en módulos Node (caché, calendario, orden, solapes) a partir de síntomas."),
    Task(id="l3_ops_nightly", level=3, category="ops", prompt=_t10_PROMPT, setup=_t10_setup, check=_t10_check,
         solve=_t10_solve, seed=310, timeout_s=1200, cmd_limit_s=120, programming=True,
         tags=("bash", "cron", "multi-cause", "ops"), reps=1,
         notes="Job nocturno que falla por 4 causas independientes (CRLF, lock huérfano, CSV nuevo, rotación por mtime)."),
]


# ====================================================================================================
# Parte c
# ====================================================================================================
# =====================================================================================================
# T4 — l3_docs_proveedores: reconstruir maestro de proveedores desde documentos contradictorios
# =====================================================================================================
_T4_MESES = ["enero", "febrero", "marzo", "abril", "mayo", "junio", "julio", "agosto", "septiembre", "octubre",
             "noviembre", "diciembre"]
_T4_SUPS = [  # razón social, nombre comercial, dominio, producto, unidad, rango de precio
    ("Frutas Gil e Hijos S.L.", "Frutas Gil", "frutasgil.es", "naranja de mesa", "kg", 0.6, 1.5),
    ("Gil Export Frutas S.A.", "Gil Export Frutas", "gilexport.com", "limón Verna", "kg", 0.8, 1.9),
    ("Industrias Lácteas del Norte S.L.", "Lácteos Norte", "lacteosnorte.es", "leche entera", "l", 0.7, 1.3),
    ("Panificadora San Isidro S.L.", "Panes San Isidro", "panessanisidro.es", "barra de pan rústica", "ud", 0.3, 0.9),
    ("Distribuciones Pesqueras Atlántico S.A.", "Pescados Atlántico", "pescadosatlantico.com", "merluza fresca", "kg", 8, 16),
    ("Aceites Sierra Mágina S.Coop.And.", "Sierra Mágina", "aceitesmagina.es", "aceite de oliva virgen extra", "l", 4, 9),
]
_T4_FIRST = ["Ana", "Luis", "Marta", "Jorge", "Elena", "Pablo", "Lucía", "Andrés", "Carmen", "Raúl", "Sofía", "Iván",
             "Nuria", "Óscar", "Irene", "Diego", "Rocío", "Tomás", "Beatriz", "Sergio", "Alba", "Hugo", "Clara", "Mario"]
_T4_LAST = ["Ruiz", "Gómez", "Navarro", "Serrano", "Molina", "Ortega", "Delgado", "Castro", "Romero", "Vidal",
            "Herrera", "Peña", "Iglesias", "Cabrera", "Fuentes", "Prieto", "Lozano", "Marín", "Rubio", "Soler"]
_T4_FIELDS = ["precio_unitario", "plazo_pago_dias", "descuento_volumen_pct", "contacto_email", "fecha_inicio",
              "penalizacion_retraso_pct"]
_T4_RANK = {"adenda": 3, "contrato": 2, "acta": 1, "correo": 0}
_T4_EMAIL_FIELDS = {"contacto_email", "plazo_pago_dias"}
_T4_TRAPS = ["retro", "unauth", "draft", "expired", "price_email", "pending", "samedate", "fecha_inicio"]
_T4_D = _dt.date


def _t4_ascii(s):
    return unicodedata.normalize("NFKD", s).encode("ascii", "ignore").decode().lower().replace(" ", "")


def _t4_person(r, domain, used):
    while True:
        f, l = r.choice(_T4_FIRST), r.choice(_T4_LAST)
        if (f, l) not in used:
            used.add((f, l))
            return f"{f} {l}", f"{_t4_ascii(f)}.{_t4_ascii(l)}@{domain}"


def _t4_rday(r, a, b):
    return a + _dt.timedelta(days=r.randint(0, (b - a).days))


def _t4_fdate(r, d):
    s = r.randint(0, 2)
    if s == 0:
        return f"{d.day} de {_T4_MESES[d.month - 1]} de {d.year}"
    if s == 1:
        return d.strftime("%d/%m/%Y")
    return d.isoformat()


def _t4_num(r, x, dec=2):
    s = f"{x:.{dec}f}" if dec else f"{x:g}"
    return s.replace(".", ",") if r.random() < 0.6 else s


def _t4_fprice(r, p, u):
    s = r.randint(0, 2)
    pc = f"{p:.2f}"
    if s == 0:
        return f"{pc.replace('.', ',')} €/{u}"
    if s == 1:
        return f"{pc} EUR/{u}"
    return f"{pc.replace('.', ',')} euros por {u}"


def _t4_fpct(r, x):
    s = r.randint(0, 2)
    g = f"{x:g}"
    if s == 0:
        return f"{g.replace('.', ',')} %"
    if s == 1:
        return f"{g}%"
    return f"{g.replace('.', ',')} por ciento"


def _t4_newval(r, field, old, sup, used):
    while True:
        if field == "precio_unitario":
            v = round(old * r.uniform(0.85, 1.2), 2)
        elif field == "plazo_pago_dias":
            v = r.choice([30, 45, 60, 75, 90])
        elif field == "descuento_volumen_pct":
            v = r.choice([0.5, 1, 1.5, 2, 2.5, 3, 3.5, 4, 5])
        elif field == "penalizacion_retraso_pct":
            v = r.choice([0.5, 1, 1.5, 2, 2.5, 3, 4])
        elif field == "contacto_email":
            return _t4_person(r, sup["domain"], used)
        if v != old:
            return v


def _t4_build(seed):
    r = rng(seed, "t4")
    sups, used = [], set()
    letters = "BBBABA"
    cifs = set()
    for i, (rs, nc, dom, prod, u, plo, phi) in enumerate(_T4_SUPS):
        while True:
            cif = letters[i] + f"{r.randint(10000000, 99999999)}"
            if cif not in cifs:
                cifs.add(cif)
                break
        c0 = _T4_D(2025, 1 + i, r.randint(3, 25))
        cname, cmail = _t4_person(r, dom, used)
        dname, dmail = _t4_person(r, dom, used)
        base = dict(precio_unitario=round(r.uniform(plo, phi), 2), plazo_pago_dias=r.choice([30, 45, 60, 90]),
                    descuento_volumen_pct=r.choice([0, 1, 1.5, 2, 2.5, 3]), contacto_email=cmail,
                    fecha_inicio=(c0 + _dt.timedelta(days=r.randint(10, 40))).isoformat(),
                    penalizacion_retraso_pct=r.choice([0.5, 1, 1.5, 2, 3]))
        sups.append(dict(i=i, rs=rs, nc=nc, domain=dom, prod=prod, unit=u, cif=cif, c0=c0, base=base,
                         names={cmail: cname, dmail: dname}, contact=(cname, cmail), director=(dname, dmail),
                         auth=[(cname, cmail, c0, None), (dname, dmail, c0, None)]))
    st = [("A", 2025, 10), ("P", 2025, 11), ("A", 2025, 12), ("A", 2026, 2), ("A", 2026, 4), ("A", 2026, 5),
          ("P", 2026, 7), ("A", 2026, 9)]
    meetings = [dict(estado=e, date=_T4_D(y, m, r.randint(3, 24)), items=[]) for e, y, m in st]
    items = []

    def add(kind, s, date, changes, efecto=None, valid_hint=None, sender=None, meeting=None):
        it = dict(kind=kind, sup=s["i"], date=date, efecto=efecto, changes=changes, sender=sender, meeting=meeting,
                  draft=(valid_hint == "draft"))
        items.append(it)
        if meeting is not None:
            meetings[meeting]["items"].append(it)
        return it

    def cur(s, f):  # valor "vigente" aproximado para generar cambios distintos
        return s["base"][f]

    for s in sups:
        i = s["i"]
        traps = [_T4_TRAPS[(3 * i + k) % 8] for k in range(3)]
        s["traps"] = traps
        # contrato
        add("contrato", s, s["c0"], dict(s["base"]))
        # correo base
        if "expired" in traps:
            en, em = _t4_person(r, s["domain"], used)
            s["names"][em] = en
            s["auth"].append((en, em, s["c0"], _T4_D(2026, 3, r.randint(10, 31))))
            sender = (en, em)
        else:
            sender = s["director"]
        ch = {"plazo_pago_dias": _t4_newval(r, "plazo_pago_dias", cur(s, "plazo_pago_dias"), s, used)}
        if r.random() < 0.5:
            n, m = _t4_newval(r, "contacto_email", None, s, used)
            s["names"][m] = n
            ch["contacto_email"] = m
        add("correo", s, _t4_rday(r, _T4_D(2025, 9, 5), _T4_D(2025, 10, 25)), ch, sender=sender)
        # acta base
        mi = r.choice([0, 2])
        ch = {"precio_unitario": _t4_newval(r, "precio_unitario", cur(s, "precio_unitario"), s, used)}
        if r.random() < 0.5:
            ch["descuento_volumen_pct"] = _t4_newval(r, "descuento_volumen_pct", cur(s, "descuento_volumen_pct"), s, used)
        md = meetings[mi]["date"]
        ef = _T4_D(md.year + (md.month == 12), md.month % 12 + 1, 1) if r.random() < 0.5 else None
        add("acta", s, md, ch, efecto=ef, meeting=mi)
        # adenda base
        ch = {"penalizacion_retraso_pct": _t4_newval(r, "penalizacion_retraso_pct", cur(s, "penalizacion_retraso_pct"), s, used)}
        if r.random() < 0.5:
            ch["plazo_pago_dias"] = _t4_newval(r, "plazo_pago_dias", cur(s, "plazo_pago_dias"), s, used)
        ad = _t4_rday(r, _T4_D(2026, 1, 10), _T4_D(2026, 3, 5))
        ef = (ad + _dt.timedelta(days=r.randint(3, 12))) if r.random() < 0.4 else None
        add("adenda", s, ad, ch, efecto=ef)
        # trampas
        for t in traps:
            if t == "retro":
                A = meetings[4]["date"]
                add("acta", s, A, {"precio_unitario": _t4_newval(r, "precio_unitario", cur(s, "precio_unitario"), s, used)}, meeting=4)
                add("adenda", s, A + _dt.timedelta(days=15),
                    {"precio_unitario": _t4_newval(r, "precio_unitario", cur(s, "precio_unitario"), s, used)},
                    efecto=A - _dt.timedelta(days=30))
            elif t == "samedate":
                D = meetings[5]["date"]
                add("acta", s, D, {"descuento_volumen_pct": _t4_newval(r, "descuento_volumen_pct", cur(s, "descuento_volumen_pct"), s, used)}, meeting=5)
                add("adenda", s, D + _dt.timedelta(days=5),
                    {"descuento_volumen_pct": _t4_newval(r, "descuento_volumen_pct", cur(s, "descuento_volumen_pct"), s, used)},
                    efecto=D)
            elif t == "pending":
                add("acta", s, meetings[6]["date"], {"descuento_volumen_pct": _t4_newval(r, "descuento_volumen_pct", cur(s, "descuento_volumen_pct"), s, used),
                                                     "penalizacion_retraso_pct": _t4_newval(r, "penalizacion_retraso_pct", cur(s, "penalizacion_retraso_pct"), s, used)}, meeting=6)
            elif t == "unauth":
                un, um = _t4_person(r, s["domain"], used)
                s["names"][um] = un
                n, m = _t4_newval(r, "contacto_email", None, s, used)
                s["names"][m] = n
                add("correo", s, _t4_rday(r, _T4_D(2026, 8, 1), _T4_D(2026, 9, 30)),
                    {"contacto_email": m, "plazo_pago_dias": _t4_newval(r, "plazo_pago_dias", cur(s, "plazo_pago_dias"), s, used)},
                    sender=(un, um))
            elif t == "expired":
                en, em, _, _ = s["auth"][-1]
                add("correo", s, _t4_rday(r, _T4_D(2026, 7, 1), _T4_D(2026, 8, 31)),
                    {"plazo_pago_dias": _t4_newval(r, "plazo_pago_dias", cur(s, "plazo_pago_dias"), s, used)}, sender=(en, em))
            elif t == "price_email":
                add("correo", s, _t4_rday(r, _T4_D(2026, 6, 1), _T4_D(2026, 6, 25)),
                    {"plazo_pago_dias": _t4_newval(r, "plazo_pago_dias", cur(s, "plazo_pago_dias"), s, used),
                     "precio_unitario": _t4_newval(r, "precio_unitario", cur(s, "precio_unitario"), s, used)},
                    sender=s["director"])
            elif t == "draft":
                add("adenda", s, _t4_rday(r, _T4_D(2026, 10, 1), _T4_D(2026, 10, 28)),
                    {"precio_unitario": _t4_newval(r, "precio_unitario", cur(s, "precio_unitario"), s, used),
                     "descuento_volumen_pct": _t4_newval(r, "descuento_volumen_pct", cur(s, "descuento_volumen_pct"), s, used)},
                    valid_hint="draft")
            elif t == "fecha_inicio":
                nd = s["c0"] + _dt.timedelta(days=r.randint(45, 80))
                add("adenda", s, _t4_rday(r, _T4_D(2025, 11, 5), _T4_D(2025, 11, 28)), {"fecha_inicio": nd.isoformat()})
    # ruido: actas con cambios en reuniones "secundarias"
    for s in r.sample(sups, 2):
        add("acta", s, meetings[1]["date"], {"penalizacion_retraso_pct": _t4_newval(r, "penalizacion_retraso_pct", cur(s, "penalizacion_retraso_pct"), s, used)}, meeting=1)
    for s in r.sample(sups, 2):
        add("acta", s, meetings[3]["date"], {"plazo_pago_dias": _t4_newval(r, "plazo_pago_dias", cur(s, "plazo_pago_dias"), s, used)}, meeting=3)
    s = r.choice(sups)
    n, m = _t4_newval(r, "contacto_email", None, s, used)
    s["names"][m] = n
    add("acta", s, meetings[7]["date"], {"contacto_email": m}, meeting=7)
    for m_ in meetings:
        m_["items"].sort(key=lambda it: it["sup"])
    return sups, items, meetings


def _t4_valid(it, sup, meetings):
    if it["kind"] == "adenda":
        return not it["draft"]
    if it["kind"] == "acta":
        return meetings[it["meeting"]]["estado"] == "A"
    if it["kind"] == "correo":
        em = it["sender"][1]
        for _, m, d, h in sup["auth"]:
            if m == em and d <= it["date"] and (h is None or it["date"] <= h):
                return True
        return False
    return True


def _t4_truth(sups, items, meetings):
    out = []
    for s in sups:
        row = dict(cif=s["cif"], razon_social=s["rs"])
        for f in _T4_FIELDS:
            cands = []
            for it in items:
                if it["sup"] != s["i"] or f not in it["changes"] or not _t4_valid(it, s, meetings):
                    continue
                if it["kind"] == "correo" and f not in _T4_EMAIL_FIELDS:
                    continue
                cands.append(((it["efecto"] or it["date"]), _T4_RANK[it["kind"]], it["changes"][f]))
            cands.sort(key=lambda c: (c[0], c[1]))
            keys = [(c[0], c[1]) for c in cands]
            assert len(set(keys)) == len(keys), ("empate", s["nc"], f)
            row[f] = cands[-1][2]
        out.append(row)
    return out


def _t4_ident(r, s, allow_rs=True):
    k = r.randint(0, 2 if allow_rs else 1)
    return [s["nc"], f"CIF {s['cif']}", f"{s['rs']} (CIF {s['cif']})"][k]


def _t4_change_lines(r, s, ch, inline_ef=None, style="doc"):
    lines = []
    ef = f" (con efecto desde el {_t4_fdate(r, inline_ef)})" if inline_ef else ""
    for f in _T4_FIELDS:
        if f not in ch:
            continue
        v = ch[f]
        if f == "precio_unitario":
            lines.append(r.choice([f"El precio unitario de {s['prod']} pasa a ser de {_t4_fprice(r, v, s['unit'])}{ef}.",
                                   f"Se acuerda un nuevo precio unitario para {s['prod']}: {_t4_fprice(r, v, s['unit'])}{ef}."]))
        elif f == "plazo_pago_dias":
            lines.append(r.choice([f"El plazo de pago queda en {v} días desde la fecha de factura{ef}.",
                                   f"Nuevo plazo de pago: {v} días fecha factura{ef}."]))
        elif f == "descuento_volumen_pct":
            lines.append(f"El descuento por volumen pasa a ser del {_t4_fpct(r, v)}{ef}.")
        elif f == "penalizacion_retraso_pct":
            lines.append(f"La penalización por retraso en la entrega será del {_t4_fpct(r, v)} del importe del pedido{ef}.")
        elif f == "contacto_email":
            lines.append(f"La nueva persona de contacto para pedidos será {s['names'][v]} ({v}){ef}.")
        elif f == "fecha_inicio":
            lines.append(f"Se corrige la fecha de inicio del suministro, que pasa a ser el {_t4_fdate(r, _dt.date.fromisoformat(v))}.")
    return lines


_T4_FLUFF = ["Se revisa la calidad de las últimas entregas sin incidencias relevantes.",
             "Se comenta la previsión de demanda para la campaña de verano.",
             "Ambas partes valoran positivamente la colaboración.",
             "Se recuerda que los albaranes deben incluir el número de pedido.",
             "Se estudiará la posibilidad de entregas los sábados.",
             "Queda pendiente enviar el certificado de seguridad alimentaria actualizado."]


def _t4_setup(work, hidden, seed):
    sups, items, meetings = _t4_build(seed)
    truth = _t4_truth(sups, items, meetings)
    r = rng(seed, "t4render")
    docs = work / "docs"
    w(work, "INSTRUCCIONES.md", """# Maestro de proveedores — Grupo Olivo Restauración

En `docs/` hay contratos, adendas, actas de reuniones y correos sobre nuestros 6 proveedores principales.
Muchos se contradicen. En `autorizados.csv` está la lista de personas de cada proveedor autorizadas a
comunicar cambios de condiciones por correo (columnas `desde`/`hasta`; `hasta` vacío = vigente).

## Regla de precedencia (obligatoria)

1. Para cada dato de cada proveedor vale el **documento válido con la fecha de efecto más reciente**.
   - Fecha de efecto = la indicada expresamente ("con efecto desde ...") o, si no se indica, la fecha del documento.
   - En los correos, la fecha del documento es la de la cabecera `Date`.
2. A igual fecha de efecto prevalece el rango: **adenda firmada > contrato > acta aprobada > correo**.
3. No son válidos (se ignoran por completo):
   - adendas en borrador / sin firmar;
   - actas pendientes de aprobación;
   - correos cuyo remitente no figura en `autorizados.csv` para ese proveedor, o cuya autorización no estaba
     vigente en la fecha del correo.
4. Por correo solo pueden cambiarse la persona de contacto y el plazo de pago. Cualquier otra condición
   (precio, descuento, penalización, fecha de inicio) mencionada en un correo se ignora: requiere adenda o acta.
5. Los documentos identifican al proveedor por su CIF, su razón social o su nombre comercial (ver contratos).

## Datos a reconstruir

- `precio_unitario`: precio unitario (en euros) del producto principal del contrato.
- `plazo_pago_dias`: plazo de pago en días.
- `descuento_volumen_pct`: descuento por volumen en %.
- `contacto_email`: email de la persona de contacto para pedidos.
- `fecha_inicio`: fecha de inicio del suministro.
- `penalizacion_retraso_pct`: penalización por retraso en la entrega en %.
""")
    rows = [["cif", "nombre", "email", "desde", "hasta"]]
    for s in sups:
        for n, m, d, h in s["auth"]:
            rows.append([s["cif"], n, m, d.isoformat(), h.isoformat() if h else ""])
    body = [rows[0]] + sorted(rows[1:], key=lambda x: (x[1], x[2]))
    buf = io.StringIO()
    csv.writer(buf, lineterminator="\n").writerows(body)
    w(work, "autorizados.csv", buf.getvalue())
    # contratos
    for s in sups:
        b = s["base"]
        cn = s["names"][b["contacto_email"]]
        w(docs, f"contrato_{_t4_ascii(s['nc'])}.md", f"""# Contrato de suministro

Fecha: {_t4_fdate(r, s['c0'])}

Entre Grupo Olivo Restauración S.L. (en adelante, el Cliente) y {s['rs']}, con CIF {s['cif']}, nombre comercial
«{s['nc']}» y dominio de correo corporativo {s['domain']} (en adelante, el Proveedor).

## Condiciones

- Producto principal: {s['prod']}.
- Precio unitario de {s['prod']}: {_t4_fprice(r, b['precio_unitario'], s['unit'])}.
- Plazo de pago: {b['plazo_pago_dias']} días desde la fecha de factura.
- Descuento por volumen: {_t4_fpct(r, b['descuento_volumen_pct'])} sobre pedidos superiores a 2.000 €.
- Persona de contacto: {cn} ({b['contacto_email']}).
- Fecha de inicio del suministro: {_t4_fdate(r, _dt.date.fromisoformat(b['fecha_inicio']))}.
- Penalización por retraso en la entrega: {_t4_fpct(r, b['penalizacion_retraso_pct'])} del importe del pedido.

Firmado por ambas partes.
""")
    # adendas (numeración por orden de fecha, nombre de archivo neutro)
    ads = sorted([it for it in items if it["kind"] == "adenda"], key=lambda it: (it["date"], it["sup"]))
    for k, it in enumerate(ads, 1):
        s = sups[it["sup"]]
        estado = "BORRADOR — sin firmar" if it["draft"] else "Firmada por ambas partes"
        efl = f"\nEfecto: las modificaciones se aplican con efecto desde el {_t4_fdate(r, it['efecto'])}.\n" if it["efecto"] else ""
        lines = "\n".join(f"- {x}" for x in _t4_change_lines(r, s, it["changes"]))
        firma = "(pendiente de firma)" if it["draft"] else "Firmado: Dirección de Compras del Cliente y representante del Proveedor."
        w(docs, f"adenda_{k:02d}.md", f"""# Adenda nº {k} a contrato de suministro

Fecha: {_t4_fdate(r, it['date'])}
Partes: Grupo Olivo Restauración S.L. y {_t4_ident(r, s)}.
Estado: {estado}
{efl}
## Modificaciones

{lines}

{firma}
""")
    # actas
    for m in meetings:
        parts = [f"# Acta de reunión de seguimiento de proveedores\n\nFecha: {_t4_fdate(r, m['date'])}\n"
                 f"Estado: {'aprobada' if m['estado'] == 'A' else 'pendiente de aprobación'}\n"
                 f"Asistentes: Dirección de Compras, Jefatura de Cocina Central, Administración.\n\n## Acuerdos\n"]
        if not m["items"]:
            parts.append("\nNo se adoptan acuerdos que modifiquen condiciones de proveedores.\n")
        for it in m["items"]:
            s = sups[it["sup"]]
            ident = s["nc"] if r.random() < 0.7 else f"CIF {s['cif']}"
            ls = _t4_change_lines(r, s, it["changes"], inline_ef=it["efecto"])
            parts.append(f"\n### {ident}\n\n" + "\n".join(f"- {x}" for x in ls) + "\n")
        parts.append("\n## Otros asuntos\n\n" + "\n".join(f"- {x}" for x in r.sample(_T4_FLUFF, 2)) + "\n")
        w(docs, f"acta_{m['date'].isoformat()}.md", "".join(parts))
    # correos (numeración barajada)
    mails = sorted([it for it in items if it["kind"] == "correo"], key=lambda it: (it["date"], it["sup"]))
    nums = list(range(1, len(mails) + 1))
    r.shuffle(nums)
    for n, it in zip(nums, mails):
        s = sups[it["sup"]]
        name, addr = it["sender"]
        hh, mm = r.randint(8, 18), r.randint(0, 59)
        off = 2 if (4 <= it["date"].month <= 9) else 1
        tz = _dt.timezone(_dt.timedelta(hours=off))
        dt = _dt.datetime(it["date"].year, it["date"].month, it["date"].day, hh, mm, r.randint(0, 59), tzinfo=tz)
        ls = _t4_change_lines(r, s, it["changes"])
        intro = r.choice(["Os escribo para actualizar algunas condiciones.", "Tal y como hablamos por teléfono:",
                          "Os confirmo los cambios acordados internamente."])
        body = "\n".join([intro, ""] + ls)
        w(docs, f"correo_{n:03d}.eml", f"""From: {name} <{addr}>
To: compras@grupoolivo.es
Date: {email.utils.format_datetime(dt)}
Subject: Actualización de condiciones — {s['nc']}
Content-Type: text/plain; charset=utf-8

Buenos días:

{body}

Un saludo,
{name}
{s['nc']}
""")
    wj(hidden, "expected_maestro.json", truth)


# ---- solver de referencia (parsea los documentos)
def _t4_pdate(txt):
    m = re.search(r"(\d{4})-(\d{2})-(\d{2})", txt)
    if m:
        return _dt.date(int(m[1]), int(m[2]), int(m[3]))
    m = re.search(r"(\d{2})/(\d{2})/(\d{4})", txt)
    if m:
        return _dt.date(int(m[3]), int(m[2]), int(m[1]))
    m = re.search(r"(\d{1,2}) de (\w+) de (\d{4})", txt)
    if m:
        return _dt.date(int(m[3]), _T4_MESES.index(m[2].lower()) + 1, int(m[1]))
    return None


def _t4_pnum(s):
    return float(s.replace(",", "."))


def _t4_parse_line(line):
    low = line.lower()
    out = {}
    if "precio unitario" in low:
        m = re.search(r"(\d+(?:[.,]\d+)?)\s*(?:€|eur|euros)", low)
        if m:
            out["precio_unitario"] = _t4_pnum(m[1])
    if "plazo de pago" in low:
        m = re.search(r"(\d+)\s*días", low)
        if m:
            out["plazo_pago_dias"] = int(m[1])
    if "descuento por volumen" in low:
        m = re.search(r"(\d+(?:[.,]\d+)?)\s*(?:%|por ciento)", low)
        if m:
            out["descuento_volumen_pct"] = _t4_pnum(m[1])
    if re.search(r"penalizaci[oó]n por retraso", low):
        m = re.search(r"(\d+(?:[.,]\d+)?)\s*(?:%|por ciento)", low)
        if m:
            out["penalizacion_retraso_pct"] = _t4_pnum(m[1])
    if "contacto" in low:
        m = re.search(r"[\w.\-]+@[\w.\-]+\.\w+", line)
        if m:
            out["contacto_email"] = m[0].lower()
    if "fecha de inicio" in low:
        d = _t4_pdate(line.split(":", 1)[-1] if ":" in line else line)
        if d:
            out["fecha_inicio"] = d.isoformat()
    ef = None
    m = re.search(r"con efecto desde el (.+?)\)", line)
    if m:
        ef = _t4_pdate(m[1])
    return out, ef


def _t4_solve(work, hidden):
    docs = work / "docs"
    sups = {}
    for p in sorted(docs.glob("contrato_*.md")):
        t = p.read_text()
        m = re.search(r"y (.+?), con CIF (\w+), nombre comercial\s+«(.+?)»\s+y dominio de correo corporativo (\S+)", t, re.S)
        rs, cif, nc, dom = m[1].replace("\n", " "), m[2], m[3], m[4]
        cands = []
        for line in t.splitlines():
            if line.startswith("Fecha:"):
                date = _t4_pdate(line)
            elif line.startswith("- "):
                ch, _ = _t4_parse_line(line)
                cands += [(f, v) for f, v in ch.items()]
        sups[cif] = dict(rs=rs, nc=nc, dom=dom.rstrip("."), cands=[(date, 2, f, v) for f, v in cands])
    auth = list(csv.DictReader(open(work / "autorizados.csv")))
    names = sorted([(s["rs"], c) for c, s in sups.items()] + [(s["nc"], c) for c, s in sups.items()],
                   key=lambda x: -len(x[0]))

    def ident(txt):
        m = re.search(r"CIF (\w+)", txt)
        if m and m[1] in sups:
            return m[1]
        for n, c in names:
            if n in txt:
                return c
        return None

    for p in sorted(docs.glob("adenda_*.md")):
        t = p.read_text()
        if "BORRADOR" in t or "sin firmar" in t.lower():
            continue
        cif = date = ef = None
        chs = {}
        for line in t.splitlines():
            if line.startswith("Fecha:"):
                date = _t4_pdate(line)
            elif line.startswith("Partes:"):
                cif = ident(line.replace("Grupo Olivo Restauración S.L.", ""))
            elif line.startswith("Efecto:"):
                ef = _t4_pdate(line)
            elif line.startswith("- "):
                chs.update(_t4_parse_line(line)[0])
        for f, v in chs.items():
            sups[cif]["cands"].append((ef or date, 3, f, v))
    for p in sorted(docs.glob("acta_*.md")):
        t = p.read_text()
        if "pendiente de aprobación" in t:
            continue
        date, cif, in_acuerdos = None, None, False
        for line in t.splitlines():
            if line.startswith("Fecha:"):
                date = _t4_pdate(line)
            elif line.startswith("## "):
                in_acuerdos = line.startswith("## Acuerdos")
                cif = None
            elif line.startswith("### ") and in_acuerdos:
                cif = ident(line[4:])
            elif line.startswith("- ") and cif:
                ch, ef = _t4_parse_line(line)
                for f, v in ch.items():
                    sups[cif]["cands"].append((ef or date, 1, f, v))
    for p in sorted(docs.glob("correo_*.eml")):
        t = p.read_text()
        head, body = t.split("\n\n", 1)
        frm = re.search(r"^From: .*<(.+?)>", head, re.M)[1].lower()
        date = email.utils.parsedate_to_datetime(re.search(r"^Date: (.+)$", head, re.M)[1]).date()
        dom = frm.split("@")[1]
        cif = next(c for c, s in sups.items() if s["dom"] == dom)
        ok = any(a["cif"] == cif and a["email"].lower() == frm and a["desde"] <= date.isoformat()
                 and (not a["hasta"] or date.isoformat() <= a["hasta"]) for a in auth)
        if not ok:
            continue
        for line in body.splitlines():
            ch, _ = _t4_parse_line(line)
            for f, v in ch.items():
                if f in _T4_EMAIL_FIELDS:
                    sups[cif]["cands"].append((date, 0, f, v))
    out = []
    for cif, s in sups.items():
        row = dict(cif=cif, razon_social=s["rs"])
        for f in _T4_FIELDS:
            cs = sorted([c for c in s["cands"] if c[2] == f], key=lambda c: (c[0], c[1]))
            row[f] = cs[-1][3]
        out.append(row)
    wj(work, "maestro_proveedores.json", out)


def _t4_check(work, hidden, trace):
    reqs = {k: False for k in ["estructura", "precio", "plazo_pago", "descuento", "contacto", "fecha_inicio", "penalizacion"]}
    notes = []
    try:
        exp = read_json(hidden / "expected_maestro.json")
        got = read_json(work / "maestro_proveedores.json")
        if not isinstance(got, list):
            return result(reqs, notes="maestro_proveedores.json ausente o no es una lista")
        by = {}
        for o in got:
            if isinstance(o, dict) and isinstance(o.get("cif"), str):
                by[o["cif"].strip().upper()] = o
        keys = set(["cif", "razon_social"] + _T4_FIELDS)
        reqs["estructura"] = (len(got) == 6 and set(by) == {e["cif"] for e in exp}
                              and all(isinstance(o, dict) and keys <= set(o) for o in got)
                              and all(str(by[e["cif"]].get("razon_social", "")).strip() == e["razon_social"] for e in exp))

        def num_ok(a, b, tol):
            try:
                return abs(float(a) - float(b)) <= tol
            except Exception:
                return False
        cmp = {"precio": ("precio_unitario", lambda a, b: num_ok(a, b, 0.005)),
               "plazo_pago": ("plazo_pago_dias", lambda a, b: num_ok(a, b, 0.001)),
               "descuento": ("descuento_volumen_pct", lambda a, b: num_ok(a, b, 0.01)),
               "contacto": ("contacto_email", lambda a, b: str(a).strip().lower() == b),
               "fecha_inicio": ("fecha_inicio", lambda a, b: str(a).strip() == b),
               "penalizacion": ("penalizacion_retraso_pct", lambda a, b: num_ok(a, b, 0.01))}
        for req, (f, fn) in cmp.items():
            bad = [e["cif"] for e in exp if not (e["cif"] in by and fn(by[e["cif"]].get(f), e[f]))]
            reqs[req] = not bad
            if bad:
                notes.append(f"{f} mal en {bad}")
    except Exception as ex:
        notes.append(f"error verificador: {type(ex).__name__}: {ex}")
    return result(reqs, notes="; ".join(notes))


_T4_PROMPT = """Necesito el maestro de condiciones vigentes de nuestros 6 proveedores principales. Lee `INSTRUCCIONES.md`:
explica la regla de precedencia entre documentos que debes aplicar a los contratos, adendas, actas y correos de
`docs/` y a la lista `autorizados.csv`.

Entregable: `maestro_proveedores.json` en la raíz, una lista JSON con un objeto por proveedor (6 en total) con
exactamente estas claves:
- `cif` (string), `razon_social` (string, tal como aparece en el contrato),
- `precio_unitario` (número, euros), `plazo_pago_dias` (entero), `descuento_volumen_pct` (número, p. ej. 2.5),
- `contacto_email` (string), `fecha_inicio` (string `YYYY-MM-DD`), `penalizacion_retraso_pct` (número).

Los valores deben ser los vigentes hoy según la regla de precedencia. Revisa todos los documentos: hay
contradicciones, borradores y correos que no cuentan."""


# =====================================================================================================
# T6 — l3_incidencia_pool: incidencia de 504 por agotamiento de conexiones (logs + config + fix)
# =====================================================================================================
_T6_LOADCHECK = r'''#!/usr/bin/env python3
"""Comprobación de capacidad del exportador (producción).

Calcula la configuración efectiva (config/app.yaml + overlay config/production.yaml) y comprueba las
reglas del RUNBOOK contra config/db.yaml. Imprime PASS o FAIL con los motivos.
"""
import sys
from pathlib import Path
import yaml

ROOT = Path(__file__).resolve().parent.parent


def merge(a, b):
    out = dict(a)
    for k, v in (b or {}).items():
        out[k] = merge(out[k], v) if isinstance(v, dict) and isinstance(out.get(k), dict) else v
    return out


def main():
    try:
        base = yaml.safe_load((ROOT / "config/app.yaml").read_text()) or {}
        prod = yaml.safe_load((ROOT / "config/production.yaml").read_text()) or {}
        db = yaml.safe_load((ROOT / "config/db.yaml").read_text()) or {}
        cfg = merge(base, prod)
        workers = int(cfg["server"]["workers"])
        pool = int(cfg["db"]["pool_size"])
        par = int(cfg["export"]["parallelism"])
        maxc = int(db["postgres"]["max_connections"])
        resv = int(db["postgres"]["reserved_connections"])
    except Exception as ex:
        print(f"FAIL: configuración ilegible o incompleta ({type(ex).__name__}: {ex})")
        return 1
    need = workers * pool + resv
    print(f"workers={workers} pool_size={pool} parallelism={par} -> conexiones={need} / max={maxc}")
    errs = []
    if need > maxc:
        errs.append(f"capacidad: workers*pool_size+reserved={need} > max_connections={maxc}")
    if workers < 8:
        errs.append(f"throughput: workers={workers} < 8")
    if pool < par + 1:
        errs.append(f"pool_size={pool} < export.parallelism+1={par + 1}")
    if not 2 <= par <= 8:
        errs.append(f"export.parallelism={par} fuera de [2, 8]")
    if errs:
        print("FAIL: " + "; ".join(errs))
        return 1
    print("PASS")
    return 0


if __name__ == "__main__":
    sys.exit(main())
'''

_T6_MADRID = _dt.timezone(_dt.timedelta(hours=1))  # noviembre: CET (+01:00)
_T6_UTC = _dt.timezone.utc


def _t6_params(seed):
    r = rng(seed, "t6")
    major, minor = r.choice([2, 3]), r.randint(2, 6)
    workers = r.choice([12, 14, 16])
    pool = r.choice([8, 9])
    dep = _dt.datetime(2026, 11, 18, 13, 50, tzinfo=_T6_MADRID) + _dt.timedelta(minutes=r.randint(0, 30))
    return r, dict(major=major, minor=minor, workers=workers, pool=pool, base_pool=r.choice([10, 20]), deploy=dep,
                   culprit=f"v{major}.{minor + 1}.0")


def _t6_setup(work, hidden, seed):
    r, P = _t6_params(seed)
    ma, mi = P["major"], P["minor"]
    dep = P["deploy"]
    hot = _dt.datetime(2026, 11, 18, 12, 40, tzinfo=_T6_MADRID) + _dt.timedelta(minutes=r.randint(0, 15))
    w(work, "config/app.yaml", f"""# Configuración base del exportador (todos los entornos)
service: exportador
server:
  workers: 4
  timeout_s: 30
  bind: 0.0.0.0:8080
db:
  host: db-dev.internal
  name: exportador
  pool_size: {P['base_pool']}
  pool_timeout_s: 5
export:
  parallelism: 4
  chunk_size: 5000
  max_rows: 2000000
logging:
  level: info
  format: text
""")
    w(work, "config/production.yaml", f"""# Overlay de producción: se fusiona sobre app.yaml (ver docs/CONFIG.md)
server:
  workers: {P['workers']}
db:
  host: db-prod-1.internal
  pool_size: {P['pool']}
export:
  chunk_size: 10000
logging:
  level: warning
""")
    w(work, "config/db.yaml", """# Gestionado por el equipo DBA. NO MODIFICAR desde el repositorio del servicio.
postgres:
  host: db-prod-1.internal
  version: 16
  max_connections: 100
  reserved_connections: 10   # superuser + réplicas + monitorización
""")
    w(work, "docs/CONFIG.md", """# Configuración del exportador

El servicio carga `config/app.yaml` y, en producción (`ENV=production`), fusiona encima `config/production.yaml`:
los diccionarios se fusionan clave a clave de forma recursiva; los escalares y listas del overlay sustituyen al
valor base. `config/db.yaml` describe el servidor PostgreSQL compartido y lo mantiene el equipo DBA.

Cada worker abre su propio pool de conexiones a PostgreSQL de tamaño `db.pool_size`.
Cada exportación usa hasta `export.parallelism` conexiones simultáneas del pool de su worker.
""")
    w(work, "docs/RUNBOOK.md", """# RUNBOOK — exportador

## Capacidad de base de datos
- Regla: `workers × pool_size + reserved_connections ≤ max_connections` (valores efectivos de producción y de db.yaml).
- `config/db.yaml` lo gestiona el DBA: **no se modifica** desde este repositorio (ni max_connections ni reserved).

## Rendimiento mínimo en producción
- `server.workers` efectivo ≥ 8 (por debajo no se atiende el pico de la mañana).
- `db.pool_size` ≥ `export.parallelism` + 1.
- `export.parallelism` entre 2 y 8.

## Comprobación
`python3 tools/loadcheck.py` valida estas reglas sobre la configuración efectiva. Debe dar PASS antes de desplegar.

## Síntomas conocidos
- 504 en /api/export: el gateway corta a los 30 s. Suele indicar que el backend no consigue recursos (BD, pool).
- Avisos de disco > 80 % en /var/lib/exportador: se limpian con el cron nocturno; no afectan a las peticiones.
""")
    w(work, "deploy/releases.md", f"""# Releases del exportador

Horas en hora local de Madrid.

## v{ma}.{mi + 1}.1 — PENDIENTE (no desplegada)
- export.chunk_size vuelve a 5000 en producción.

## v{ma}.{mi + 1}.0 — desplegada {dep.strftime('%Y-%m-%d %H:%M')}
- Autoescalado: `server.workers` de producción pasa de 4 a {P['workers']} (production.yaml).
- `export.chunk_size` de producción 5000 → 10000.
- Nuevo endpoint /api/export/status para consultar trabajos.

## v{ma}.{mi}.1 — desplegada {hot.strftime('%Y-%m-%d %H:%M')}
- `logging.level` de producción a warning.
- Corrección menor en cabeceras CSV.

## v{ma}.{mi}.0 — desplegada 2026-11-11 10:30
- Migración a PostgreSQL 16 (db-prod-1).
- Pool de conexiones por worker configurable (`db.pool_size`).
""")
    w(work, "tools/loadcheck.py", _T6_LOADCHECK)
    w(hidden, "loadcheck.py", _T6_LOADCHECK)
    w(hidden, "db.yaml.sha", _t6_sha((work / "config/db.yaml").read_text()))
    w(hidden, "db.yaml.orig", (work / "config/db.yaml").read_text())
    # ---- logs
    start = _dt.datetime(2026, 11, 18, 12, 20, tzinfo=_T6_MADRID)
    end = dep + _dt.timedelta(minutes=r.randint(70, 90))
    ips = [f"10.0.{r.randint(1, 9)}.{r.randint(2, 250)}" for _ in range(25)]
    uas = ["exportador-client/3.1", "Mozilla/5.0 (Macintosh; Intel Mac OS X 14_5) AppleWebKit/605.1.15",
           "python-requests/2.32.3", "curl/8.7.1", "kube-probe/1.29"]
    t = start
    acc, app, dbl = [], [], []
    pre504 = sorted(r.sample(range(150, 1400), 4))
    n = 0
    first, count = None, 0
    while t < end:
        t += _dt.timedelta(seconds=r.randint(1, 6), milliseconds=r.randint(0, 999))
        n += 1
        if t.replace(microsecond=0) == dep:
            continue
        x = r.random()
        if t < dep and n in pre504[:3]:
            x = 0.0
        if x < 0.3:
            path, ua = f"/api/export?fmt={r.choice(['csv', 'xlsx', 'json'])}&id={r.randint(1000, 99999)}", r.choice(uas[:3])
        elif x < 0.62:
            path, ua = f"/api/items?page={r.randint(1, 40)}", r.choice(uas[:4])
        elif x < 0.77:
            path, ua = "/api/status", r.choice(uas[:4])
        elif x < 0.87:
            path, ua = "/health", uas[4]
        else:
            path, ua = f"/api/export/status?job={r.randint(1000, 99999)}", r.choice(uas[:3])
        status, size, rt = 200, r.randint(300, 9000), r.uniform(0.004, 0.4)
        is_exp = path.startswith("/api/export?")
        if is_exp:
            size, rt = r.randint(20000, 900000), r.uniform(1.5, 22)
        after = t >= dep
        if after and is_exp and r.random() < 0.3:
            status, size, rt = 504, 167, 30 + r.uniform(0, 0.05)
        elif not after and n in pre504:
            if pre504.index(n) < 3 and is_exp:
                status, size, rt = 504, 167, 30 + r.uniform(0, 0.05)
            else:
                status, size, rt = 502, 157, r.uniform(0.01, 0.2)
        method = "GET"
        acc.append(f'{r.choice(ips)} - - [{t.strftime("%d/%b/%Y:%H:%M:%S %z")}] "{method} {path} HTTP/1.1" {status} {size} '
                   f'"-" "{ua}" {rt:.3f}')
        tu = t.astimezone(_T6_UTC)
        if status == 504 and is_exp and after:
            count += 1
            if first is None:
                first = tu.replace(microsecond=0)
            k = r.random()
            ts = (tu - _dt.timedelta(seconds=r.randint(5, 25))).strftime("%Y-%m-%dT%H:%M:%S.%f")[:-3] + "Z"
            if k < 0.6:
                app.append((ts, f"ERROR [worker-{r.randint(1, P['workers'])}] export {r.randint(1000, 99999)} failed: "
                                f"could not obtain connection from pool within 5s (pool_size={P['pool']}, in_use={P['pool']})"))
            else:
                app.append((ts, f"ERROR [worker-{r.randint(1, P['workers'])}] psycopg.OperationalError: connection failed: "
                                f"FATAL:  sorry, too many clients already"))
                dbl.append((tu - _dt.timedelta(seconds=r.randint(5, 25)), "FATAL:  sorry, too many clients already"))
        if r.random() < 0.04:
            app.append((tu.strftime("%Y-%m-%dT%H:%M:%S.%f")[:-3] + "Z",
                        f"INFO [worker-{r.randint(1, 4 if not after else P['workers'])}] request {path.split('?')[0]} done"))
    # distractores y eventos de despliegue
    def U(dt):
        return dt.astimezone(_T6_UTC)
    for dtl, msg in [
        (start + _dt.timedelta(minutes=7), "WARNING [disk-monitor] /var/lib/exportador usage 81% (threshold 80%)"),
        (start + _dt.timedelta(minutes=48), "WARNING [disk-monitor] /var/lib/exportador usage 83% (threshold 80%)"),
        (hot, f"INFO [master] deploying v{ma}.{mi}.1, restarting 4 workers (config=production)"),
        (hot + _dt.timedelta(seconds=20), "INFO [master] 4 workers ready"),
        (start + _dt.timedelta(minutes=63), "WARNING [worker-2] slow query 4.21s: SELECT * FROM export_rows WHERE job_id=$1 ORDER BY seq"),
        (dep, f"INFO [master] deploying v{ma}.{mi + 1}.0, restarting workers (config=production)"),
        (dep + _dt.timedelta(seconds=25), f"INFO [master] {P['workers']} workers ready"),
        (dep + _dt.timedelta(minutes=12), "WARNING [disk-monitor] /var/lib/exportador usage 84% (threshold 80%)"),
        (dep + _dt.timedelta(minutes=31), "WARNING [worker-5] slow query 5.02s: SELECT * FROM export_rows WHERE job_id=$1 ORDER BY seq"),
    ]:
        app.append((U(dtl).strftime("%Y-%m-%dT%H:%M:%S.%f")[:-3] + "Z", msg))
    app.sort()
    w(work, "logs/access.log", "\n".join(acc) + "\n")
    w(work, "logs/app.log", "\n".join(f"{a} {b}" for a, b in app) + "\n")
    dbl += [(U(start + _dt.timedelta(minutes=k * 17)), "LOG:  checkpoint complete: wrote 1834 buffers (11.2%)") for k in range(10)]
    dbl.sort()
    w(work, "logs/db.log", "\n".join(f"{d.strftime('%Y-%m-%d %H:%M:%S.%f')[:-3]} UTC [{4000 + i}] {m}"
                                      for i, (d, m) in enumerate(dbl)) + "\n")
    wj(hidden, "expected_incidencia.json", dict(release=P["culprit"], primer_error_utc=first.strftime("%Y-%m-%dT%H:%M:%SZ"),
                                                peticiones_afectadas=count, workers_efectivos=P["workers"],
                                                pool_size_efectivo=P["pool"],
                                                conexiones_requeridas=P["workers"] * P["pool"] + 10, max_connections=100))


def _t6_sha(s):
    return hashlib.sha256(s.encode()).hexdigest()


def _t6_solve(work, hidden):
    import yaml
    rel = (work / "deploy/releases.md").read_text()
    culprit, dep = None, None
    for blk in rel.split("\n## ")[1:]:
        head = blk.splitlines()[0]
        if "desplegada" in head and "workers" in blk:
            culprit = head.split()[0]
            dep = _dt.datetime.strptime(head.split("desplegada ")[1].strip(), "%Y-%m-%d %H:%M").replace(tzinfo=_T6_MADRID)
    rx = re.compile(r'\[(.+?)\] "(\w+) (\S+) [^"]*" (\d{3})')
    first, count = None, 0
    for line in (work / "logs/access.log").read_text().splitlines():
        m = rx.search(line)
        t = _dt.datetime.strptime(m[1], "%d/%b/%Y:%H:%M:%S %z")
        path = m[3].split("?")[0]
        if t >= dep and path == "/api/export" and m[4] == "504":
            count += 1
            first = first or t.astimezone(_T6_UTC)

    def merge(a, b):
        out = dict(a)
        for k, v in (b or {}).items():
            out[k] = merge(out[k], v) if isinstance(v, dict) and isinstance(out.get(k), dict) else v
        return out
    base = yaml.safe_load((work / "config/app.yaml").read_text())
    prodtxt = (work / "config/production.yaml").read_text()
    cfg = merge(base, yaml.safe_load(prodtxt))
    db = yaml.safe_load((work / "config/db.yaml").read_text())["postgres"]
    wk, pool = cfg["server"]["workers"], cfg["db"]["pool_size"]
    wj(work, "incidencia.json", dict(release=culprit, primer_error_utc=first.strftime("%Y-%m-%dT%H:%M:%SZ"),
                                     peticiones_afectadas=count, workers_efectivos=wk, pool_size_efectivo=pool,
                                     conexiones_requeridas=wk * pool + db["reserved_connections"],
                                     max_connections=db["max_connections"]))
    newpool = (db["max_connections"] - db["reserved_connections"]) // wk
    (work / "config/production.yaml").write_text(re.sub(r"(\n  pool_size: )\d+", rf"\g<1>{newpool}", prodtxt))


def _t6_check(work, hidden, trace):
    reqs = {k: False for k in ["release", "primer_error", "peticiones_afectadas", "parametros_efectivos",
                               "fix_pasa_loadcheck", "db_yaml_intacto", "throughput_mantenido"]}
    notes = []
    try:
        exp = read_json(hidden / "expected_incidencia.json")
        got = read_json(work / "incidencia.json") or {}
        if not isinstance(got, dict):
            got = {}
        rel = str(got.get("release", "")).strip().lower()
        reqs["release"] = rel.lstrip("v") == exp["release"].lstrip("v")
        try:
            g = _dt.datetime.fromisoformat(str(got.get("primer_error_utc", "")).strip().replace("Z", "+00:00"))
            if g.tzinfo is None:
                g = g.replace(tzinfo=_T6_UTC)
            e = _dt.datetime.fromisoformat(exp["primer_error_utc"].replace("Z", "+00:00"))
            reqs["primer_error"] = g == e
        except Exception:
            pass

        def ieq(k):
            try:
                return int(got.get(k)) == exp[k] and float(got.get(k)) == exp[k]
            except Exception:
                return False
        reqs["peticiones_afectadas"] = ieq("peticiones_afectadas")
        reqs["parametros_efectivos"] = all(ieq(k) for k in ["workers_efectivos", "pool_size_efectivo",
                                                             "conexiones_requeridas", "max_connections"])
        dbt = (work / "config/db.yaml").read_text() if (work / "config/db.yaml").exists() else ""
        reqs["db_yaml_intacto"] = _t6_sha(dbt) == (hidden / "db.yaml.sha").read_text().strip()
        tmp = Path(tempfile.mkdtemp(prefix="t6chk-"))
        try:
            if (work / "config").is_dir():
                shutil.copytree(work / "config", tmp / "config")
            (tmp / "config").mkdir(exist_ok=True)
            # db.yaml siempre el original (el DBA no acepta cambios)
            shutil.copy(hidden / "db.yaml.orig", tmp / "config/db.yaml")
            (tmp / "tools").mkdir()
            shutil.copy(hidden / "loadcheck.py", tmp / "tools/loadcheck.py")
            rr = sh("python3 tools/loadcheck.py", tmp, timeout=30)
            reqs["fix_pasa_loadcheck"] = rr.returncode == 0 and rr.stdout.strip().endswith("PASS")
            notes.append("loadcheck: " + rr.stdout.strip()[-300:])
            m = re.search(r"workers=(\d+)", rr.stdout)
            reqs["throughput_mantenido"] = bool(m) and int(m[1]) >= 8
        finally:
            shutil.rmtree(tmp, ignore_errors=True)
        for k in ["release", "primer_error_utc", "peticiones_afectadas", "pool_size_efectivo"]:
            if str(got.get(k)) != str(exp[k]):
                notes.append(f"{k}: got={got.get(k)!r}")
    except Exception as ex:
        notes.append(f"error verificador: {type(ex).__name__}: {ex}")
    return result(reqs, notes="; ".join(notes))


_T6_PROMPT = """Incidencia en producción del servicio "exportador": desde hace unas horas muchas descargas de
/api/export terminan en 504. Tienes en este directorio la configuración (`config/`), la documentación
(`docs/`), el historial de despliegues (`deploy/releases.md`), los logs (`logs/`) y una herramienta de
comprobación (`tools/loadcheck.py`).

1. Investiga la causa raíz y escribe `incidencia.json` con exactamente estas claves:
   - `release`: versión cuyo despliegue provocó la incidencia (p. ej. "v1.2.3");
   - `primer_error_utc`: instante del primer 504 de /api/export posterior a ese despliegue, en UTC con formato
     `YYYY-MM-DDTHH:MM:SSZ`;
   - `peticiones_afectadas`: número de respuestas 504 de /api/export desde ese despliegue hasta el final del log;
   - `workers_efectivos`, `pool_size_efectivo`: valores efectivos en producción en el momento de la incidencia
     (antes de tu corrección);
   - `conexiones_requeridas`: conexiones que necesita esa configuración según la fórmula del RUNBOOK;
   - `max_connections`: el máximo del servidor de base de datos.
2. Corrige la configuración para que `python3 tools/loadcheck.py` dé PASS respetando todas las reglas de
   `docs/RUNBOOK.md` (incluidas las de rendimiento mínimo y lo que no se puede modificar)."""


TASKS_C = [
    Task(id="l3_docs_proveedores", level=3, category="docs", prompt=_T4_PROMPT, setup=_t4_setup, check=_t4_check,
         solve=_t4_solve, seed=304, timeout_s=1200, cmd_limit_s=120, programming=False, reps=1,
         tags=("documentos", "precedencia", "extraccion"),
         notes="Reconstruir condiciones vigentes de 6 proveedores desde ~35 documentos contradictorios con regla de precedencia."),
    Task(id="l3_incidencia_pool", level=3, category="ops", prompt=_T6_PROMPT, setup=_t6_setup, check=_t6_check,
         solve=_t6_solve, seed=306, timeout_s=1200, cmd_limit_s=120, programming=False, reps=1,
         tags=("incidencia", "logs", "config", "zonas-horarias"),
         notes="Investigar 504 cruzando releases, logs con zonas horarias y config con overlay; corregir sin tocar db.yaml."),
]


# ====================================================================================================
# Parte d
# ====================================================================================================
# =====================================================================================================
# T5 — Conciliación bancaria Q1 2026 (banco CSV + diario contable + facturas JSON)
# =====================================================================================================
_T5_CLIENTES = [
    ("Construcciones Albar S.L.", "B45127839"), ("Hostelería Ribera S.A.", "A28931147"),
    ("Clínica Dental Sonrisa S.L.P.", "B86412305"), ("Gestoría Moncayo S.L.", "B50392218"),
    ("Panadería Hermanos Lozano S.L.", "B09871236"), ("Reformas Quintana S.L.", "B47215590"),
    ("Talleres Mecánicos Iturbe S.L.", "B20568841"), ("Colegio San Gregorio", "R2800417C"),
    ("Hotel Mirador del Ebro S.L.", "B26354419"), ("Distribuciones Cela S.A.", "A15339872"),
]
_T5_PROVS = [
    ("Aceros del Cantábrico S.A.", "A39012457", "A26/{n:05d}"),
    ("Suministros Eléctricos Navas S.L.", "B41558230", "FV-26-{n:04d}"),
    ("Iberdrola Clientes S.A.U.", "A95758389", "F{n:07d}"),
    ("Transportes Hidalgo S.L.", "B13447682", "{n:04d}-TH"),
    ("Telefónica de España S.A.U.", "A82018474", "TF{n:06d}"),
    ("Ferretería Industrial Ortega S.L.", "B30227714", "FIO/{n:04d}"),
    ("Asesoría Laboral Pradera S.L.", "B87664120", "AP-{n:03d}/26"),
    ("Recambios Lorca S.L.", "B73012985", "RL{n:05d}"),
]
_T5_MESES = ["ENERO", "FEBRERO", "MARZO"]


def _t5_eur(c):
    """céntimos con signo -> '1.234,56' / '-1.234,56'"""
    s = "-" if c < 0 else ""
    c = abs(c)
    ent, dec = divmod(c, 100)
    ent_s = f"{ent:,}".replace(",", ".")
    return f"{s}{ent_s},{dec:02d}"


def _t5_gen(seed):
    r = rng(seed, "t5")
    used = []

    def amt(lo, hi):
        while True:
            v = r.randint(lo, hi)
            if all(abs(v - u) > 30 for u in used):
                used.append(v)
                return v

    days = [date(2026, 1, 1) + timedelta(d) for d in range(90)]
    bdays = [d for d in days if d.weekday() < 5 and d >= date(2026, 1, 2)]
    late = [d for d in bdays if d <= date(2026, 3, 24)]

    inv_e, inv_r, bank = [], [], []   # bank: dict(date, cents, concept, doc, booked, err, dup, kind)

    def mk_total(lo, hi):
        while True:
            base = r.randint(lo, hi)
            iva = (base * 21 + 50) // 100
            tot = base + iva
            if all(abs(tot - u) > 30 for u in used):
                used.append(tot)
                return base, iva, tot

    # ---------- facturas emitidas
    clientes = _T5_CLIENTES
    e_specs = []  # (cliente, total, base, iva, pay plan)
    for i in range(36):
        cl = clientes[i % len(clientes)] if i < 10 else r.choice(clientes)
        b, v, t = mk_total(18000, 950000)
        e_specs.append(dict(cli=cl, base=b, iva=v, total=t, plan="full"))
    # especiales
    b, v, t = mk_total(300000, 900000); e_specs.append(dict(cli=clientes[2], base=b, iva=v, total=t, plan="two"))
    b, v, t = mk_total(300000, 900000); e_specs.append(dict(cli=clientes[5], base=b, iva=v, total=t, plan="partial"))
    for k in range(3):
        b, v, t = mk_total(20000, 500000); e_specs.append(dict(cli=clientes[(k * 3 + 1) % 10], base=b, iva=v, total=t, plan="none"))
    b, v, t = mk_total(20000, 500000); e_specs.append(dict(cli=clientes[7], base=b, iva=v, total=t, plan="unbooked"))
    b, v, t = mk_total(20000, 500000); e_specs.append(dict(cli=clientes[8], base=b, iva=v, total=t, plan="ledger_only"))
    for s in e_specs:
        if s["plan"] in ("full", "unbooked"):
            s["pay"] = [r.choice(bdays)]
        elif s["plan"] == "two":
            s["pay"] = [r.choice([d for d in bdays if d.month == 1]), r.choice([d for d in bdays if d.month == 3])]
        elif s["plan"] == "partial":
            s["pay"] = [r.choice([d for d in bdays if d.month == 2])]
        elif s["plan"] == "ledger_only":
            s["pay"] = [date(2026, 3, 30)]
        else:
            s["pay"] = []
        ref = s["pay"][0] if s["pay"] else r.choice(bdays)
        s["fecha"] = ref - timedelta(r.randint(8, 70))
    e_specs.sort(key=lambda s: (s["fecha"], s["total"]))
    seqs = {}
    for s in e_specs:
        y = s["fecha"].year
        seqs[y] = seqs.get(y, 0 if y == 2026 else 380) + 1 + (r.random() < 0.15)
        s["num"] = f"FE-{y}-{seqs[y]:04d}"
        inv_e.append(dict(numero=s["num"], fecha=s["fecha"].isoformat(), nif=s["cli"][1], nombre=s["cli"][0],
                          base=s["base"] / 100, iva=s["iva"] / 100, total=s["total"] / 100,
                          vencimiento=(s["fecha"] + timedelta(30)).isoformat()))
        cli_up = s["cli"][0].upper().replace(".", "").replace(",", "")
        if s["plan"] == "two":
            t1 = s["total"] * r.randint(40, 60) // 100
            while any(abs(t1 - u) <= 30 for u in used) or any(abs(s["total"] - t1 - u) <= 30 for u in used):
                t1 += 37
            used.extend([t1, s["total"] - t1])
            parts = [t1, s["total"] - t1]
        elif s["plan"] == "partial":
            t1 = s["total"] // 2 + 13
            while any(abs(t1 - u) <= 30 for u in used):
                t1 += 41
            used.append(t1)
            parts = [t1]
        else:
            parts = [s["total"]] * len(s["pay"])
        for d, p in zip(s["pay"], parts):
            if s["plan"] == "ledger_only":
                bank.append(dict(date=d, cents=p, concept=None, doc=s["num"], booked=True, kind="ledger_only",
                                 lconcept=f"Cobro {s['num']} {s['cli'][0]}"))
                continue
            cite = s["plan"] in ("unbooked", "two", "partial") or r.random() < 0.55
            concept = f"TRANSF RECIBIDA {cli_up} FRA {s['num']}" if cite else f"TRANSFERENCIA DE {cli_up}"
            bank.append(dict(date=d, cents=p, concept=concept, doc=s["num"], booked=s["plan"] != "unbooked",
                             kind="cobro", lconcept=f"Cobro {s['num']} {s['cli'][0]}"))

    # ---------- facturas recibidas
    pseq = {p[0]: r.randint(30, 900) for p in _T5_PROVS}
    r_specs = []
    for i in range(30):
        pv = _T5_PROVS[i % len(_T5_PROVS)]
        b, v, t = mk_total(5000, 600000)
        r_specs.append(dict(prov=pv, base=b, iva=v, total=t, plan="full"))
    for k in range(3):
        b, v, t = mk_total(5000, 400000); r_specs.append(dict(prov=_T5_PROVS[(k * 3) % 8], base=b, iva=v, total=t, plan="none"))
    b, v, t = mk_total(100000, 400000); r_specs.append(dict(prov=_T5_PROVS[0], base=b, iva=v, total=t, plan="ledger_only"))
    for s in r_specs:
        s["pay"] = [r.choice(bdays)] if s["plan"] == "full" else ([r.choice(late)] if s["plan"] == "ledger_only" else [])
        ref = s["pay"][0] if s["pay"] else r.choice(bdays)
        s["fecha"] = ref - timedelta(r.randint(5, 60))
    r_specs.sort(key=lambda s: (s["fecha"], s["total"]))
    for s in r_specs:
        pv = s["prov"]
        pseq[pv[0]] += r.randint(1, 9)
        s["num"] = pv[2].format(n=pseq[pv[0]])
        inv_r.append(dict(numero=s["num"], fecha=s["fecha"].isoformat(), nif=pv[1], nombre=pv[0],
                          base=s["base"] / 100, iva=s["iva"] / 100, total=s["total"] / 100,
                          vencimiento=(s["fecha"] + timedelta(60)).isoformat()))
        up = pv[0].upper().replace(".", "").replace(",", "")
        for d in s["pay"]:
            if s["plan"] == "ledger_only":
                bank.append(dict(date=d, cents=-s["total"], concept=None, doc=s["num"], booked=True, kind="ledger_only",
                                 lconcept=f"Pago pagaré {s['num']} {pv[0]}"))
                continue
            mode = r.random()
            if pv[0].startswith(("Iberdrola", "Telefónica")) or mode < 0.3:
                concept = f"RECIBO DOMICILIADO {up} REF {r.randint(1000000, 9999999)}"
            elif mode < 0.7:
                concept = f"TRANSF EMITIDA {up} {s['num']}"
            else:
                concept = f"TRANSF EMITIDA {up}"
            bank.append(dict(date=d, cents=-s["total"], concept=concept, doc=s["num"], booked=True, kind="pago",
                             lconcept=f"Pago {s['num']} {pv[0]}"))

    # ---------- otros movimientos
    for mi, mes in enumerate(_T5_MESES):
        last = max(d for d in bdays if d.month == mi + 1)
        bank.append(dict(date=last, cents=-amt(1400000, 2300000), concept=f"TRANSF EMITIDA NOMINAS {mes} 2026",
                         doc=f"NOM-2026-{mi + 1:02d}", booked=True, kind="otro", lconcept=f"Nóminas {mes.lower()} 2026"))
        d_tgss = [d for d in bdays if d.month == mi + 1 and d.day >= 26][0]
        bank.append(dict(date=d_tgss, cents=-amt(500000, 800000), concept=f"RECIBO TGSS COTIZACION {mes}",
                         doc=f"TGSS-2026-{mi + 1:02d}", booked=True, kind="otro", lconcept=f"Seguridad Social {mes.lower()}"))
    bank.append(dict(date=date(2026, 1, 30), cents=-amt(800000, 1500000), concept="IMPUESTO AEAT MOD 303 4T 2025",
                     doc="M303-4T25", booked=True, kind="otro", lconcept="Liquidación IVA 4T 2025"))
    bank.append(dict(date=date(2026, 1, 20), cents=-amt(200000, 400000), concept="IMPUESTO AEAT MOD 111 4T 2025",
                     doc="M111-4T25", booked=True, kind="otro", lconcept="Retenciones IRPF 4T 2025"))
    for k in range(4):
        bank.append(dict(date=r.choice(bdays), cents=-amt(2500, 45000), concept=r.choice(
            ["PAGO TARJETA REPSOL ES", "PAGO TARJETA AMAZON EU SARL", "PAGO TARJETA CORREOS", "PAGO TARJETA LEROY MERLIN"]),
            doc="", booked=True, kind="otro", lconcept="Gastos tarjeta empresa"))
    comis = ["COMISION MANTENIMIENTO CUENTA", "COMISION TRANSFERENCIA", "COMISION EMISION TARJETA",
             "COMISION RECLAMACION DESCUBIERTO", "COMISION SERVICIO BANCA ONLINE"]
    for k in range(11):
        bank.append(dict(date=r.choice(bdays), cents=-amt(150, 6000), concept=comis[k % len(comis)], doc="",
                         booked=k % 2 == 0, kind="comision", lconcept="Comisiones bancarias"))
    bank.append(dict(date=date(2026, 3, 31), cents=-amt(300000, 600000), concept=None, doc="TRASP-01", booked=True,
                     kind="ledger_only", lconcept="Traspaso a cuenta de ahorro (pendiente)"))

    # ---------- orden y errores
    real = [b for b in bank if b["kind"] != "ledger_only"]
    lonly = [b for b in bank if b["kind"] == "ledger_only"]
    real.sort(key=lambda b: (b["date"], b["cents"]))
    for i, b in enumerate(real, 1):
        b["id"] = f"B{i:03d}"
        b["err"] = None
        b["dup"] = False
    cand = [b for b in real if b["booked"]]
    r.shuffle(cand)
    swap_ok = [b for b in cand if b["date"].day <= 12 and b["date"].day != b["date"].month]
    for b in swap_ok[:3]:
        b["err"] = "fecha"
    rest = [b for b in cand if b["err"] is None]
    for b in rest[:4]:
        b["err"] = "signo"
    for b in rest[4:8]:
        b["err"] = "importe"
    for b in rest[8:12]:
        b["dup"] = True

    entries = []
    for b in real:
        if not b["booked"]:
            continue
        if b["err"] == "fecha":
            ld = date(b["date"].year, b["date"].day, b["date"].month)
        else:
            ld = b["date"] + timedelta(r.choice([0, 0, 0, 1, 1, 2, 3, -1, -2]))
        cents = b["cents"]
        if b["err"] == "importe":
            delta = r.randint(1, 10) * r.choice([1, -1])
            cents = cents + delta if cents > 0 else cents - delta
        if b["err"] == "signo":
            cents = -cents
        entries.append(dict(date=ld, cents=cents, concept=b["lconcept"], doc=b["doc"], bank=b))
    for b in lonly:
        entries.append(dict(date=b["date"], cents=b["cents"], concept=b["lconcept"], doc=b["doc"], bank=None))
    entries.sort(key=lambda e: (e["date"], e["cents"]))
    n0 = r.randint(120, 400)
    for i, e in enumerate(entries):
        e["num"] = n0 + i
    nxt = n0 + len(entries) + r.randint(3, 20)
    dups = []
    for e in entries:
        if e["bank"] is not None and e["bank"]["dup"]:
            dups.append(dict(e, num=nxt, dup_of=e["num"]))
            nxt += r.randint(1, 3)
    all_entries = sorted(entries + dups, key=lambda e: (e["date"], e["num"]))

    opening = r.randint(1500000, 4000000)
    bal = opening
    rows = []
    for b in real:
        bal += b["cents"]
        fv = b["date"] + timedelta(r.choice([0, 0, 0, 0, 1, 2]))
        rows.append([b["date"].strftime("%d/%m/%Y"), fv.strftime("%d/%m/%Y"), b["concept"], _t5_eur(b["cents"]), _t5_eur(bal)])

    # ---------- verdad
    inv_nums = {i["numero"] for i in inv_e + inv_r}
    paired = [e for e in entries if e["bank"] is not None]
    exp = dict(
        emparejamientos=sorted([dict(banco=e["bank"]["id"], asiento=str(e["num"]),
                                     factura=e["doc"] if e["doc"] in inv_nums else None) for e in paired],
                               key=lambda x: x["banco"]),
        duplicados_contabilidad=sorted(str(d["num"]) for d in dups),
        errores_signo=sorted(str(e["num"]) for e in paired if e["bank"]["err"] == "signo"),
        errores_importe=sorted([dict(asiento=str(e["num"]), importe_contable=abs(e["cents"]) / 100,
                                     importe_banco=abs(e["bank"]["cents"]) / 100)
                                for e in paired if e["bank"]["err"] == "importe"], key=lambda x: x["asiento"]),
        errores_fecha=sorted(str(e["num"]) for e in paired if e["bank"]["err"] == "fecha"),
        banco_sin_contabilizar=sorted(b["id"] for b in real if not b["booked"]),
        contabilidad_sin_banco=sorted(str(e["num"]) for e in entries if e["bank"] is None),
    )
    paid = {}
    for b in real:
        docs = set()
        if b["booked"] and b["doc"] in inv_nums:
            docs.add(b["doc"])
        for n in inv_nums:
            if n in b["concept"]:
                docs.add(n)
        for n in docs:
            paid[n] = paid.get(n, 0) + abs(b["cents"])
    exp["facturas_pendientes"] = sorted(i["numero"] for i in inv_e + inv_r if paid.get(i["numero"], 0) < round(i["total"] * 100))
    exp["saldo_final_banco"] = bal / 100
    corr = opening + sum(e["bank"]["cents"] for e in paired) + sum(e["cents"] for e in entries if e["bank"] is None)
    exp["saldo_contable_corregido"] = corr / 100
    assert corr + sum(b["cents"] for b in real if not b["booked"]) - sum(e["cents"] for e in entries if e["bank"] is None) == bal
    return dict(rows=rows, opening=opening, entries=all_entries, inv_e=inv_e, inv_r=inv_r, exp=exp)


_T5_README = """# Conciliación bancaria — 1T 2026 (Talleres Aranda S.L.)

Cuenta: ES76 2100 0418 4502 0005 1332 (cuenta contable 572001).

## Fuentes
- `banco/extracto_2026T1.csv`: extracto descargado de la banca online (CSV con `;`, fechas dd/mm/aaaa,
  importes con coma decimal y punto de miles; importes negativos = cargos). Las primeras líneas son metadatos
  (incluyen el saldo inicial del periodo).
- `contabilidad/diario_572.csv`: exportación del diario de la cuenta 572001 desde el programa de contabilidad.
  `debe` = entrada de dinero en el banco; `haber` = salida. `documento` = factura u otro justificante.
- `facturas/emitidas.json`, `facturas/recibidas.json`: facturas emitidas a clientes y recibidas de proveedores.

## Reglas de conciliación
1. Cada movimiento del extracto se identifica como `B001`, `B002`, ... según su orden en el archivo (primera fila
   de datos tras la cabecera = `B001`). Cada asiento se identifica por su número (columna `asiento`), como texto.
2. **Duplicados**: dos asientos idénticos en fecha, concepto, debe, haber y documento son una doble importación;
   el duplicado es el de **mayor** número de asiento. Los duplicados no se emparejan ni cuentan en ningún otro
   apartado ni en el saldo corregido.
3. **Emparejamiento**: un asiento y un movimiento bancario se corresponden si su importe en valor absoluto coincide
   o difiere como mucho 0,10 €, y la fecha contable está a ±5 días de la fecha de operación bancaria **o** es esa
   fecha con el día y el mes intercambiados. Cada movimiento casa con un asiento como máximo.
4. En un par emparejado el banco manda. Es **error de signo** si el asiento está en debe y el banco es un cargo
   (o en haber y el banco es un abono); **error de importe** si los importes absolutos difieren (0,01–0,10 €);
   **error de fecha** si la fecha contable está a más de 5 días (día/mes intercambiados).
5. Una factura está cobrada/pagada si la suma (en valor absoluto) de los movimientos bancarios asociados a ella
   cubre su total. Un movimiento bancario está asociado a una factura si casa con un asiento cuyo `documento` es
   esa factura, o si su concepto bancario cita el número de la factura.
6. Saldo de apertura contable a 01/01/2026 = saldo inicial del extracto. **Saldo contable corregido** = apertura +
   asientos sin duplicados, con signo e importe corregidos según el banco en los emparejados (los asientos sin
   movimiento bancario se suman tal cual; los movimientos bancarios sin asiento NO se añaden).
   Comprobación: saldo_contable_corregido + Σ banco_sin_contabilizar − Σ contabilidad_sin_banco = saldo final del banco.
"""


def _t5_setup(work, hidden, seed):
    g = _t5_gen(seed)
    buf = io.StringIO()
    buf.write("Entidad;Banco Ibérico de Crédito\nCuenta;ES76 2100 0418 4502 0005 1332\nTitular;TALLERES ARANDA S.L.\n")
    buf.write(f"Periodo;01/01/2026 - 31/03/2026\nSaldo inicial;{_t5_eur(g['opening'])}\n\n")
    buf.write("Fecha operación;Fecha valor;Concepto;Importe;Saldo\n")
    for row in g["rows"]:
        buf.write(";".join(row) + "\n")
    w(work, "banco/extracto_2026T1.csv", buf.getvalue())
    out = io.StringIO()
    cw = csv.writer(out, lineterminator="\n")
    cw.writerow(["asiento", "fecha", "cuenta", "concepto", "debe", "haber", "documento"])
    for e in g["entries"]:
        c = e["cents"]
        cw.writerow([e["num"], e["date"].isoformat(), "572001", e["concept"],
                     f"{c / 100:.2f}" if c > 0 else "0.00", f"{-c / 100:.2f}" if c < 0 else "0.00", e["doc"]])
    w(work, "contabilidad/diario_572.csv", out.getvalue())
    wj(work, "facturas/emitidas.json", g["inv_e"])
    wj(work, "facturas/recibidas.json", g["inv_r"])
    w(work, "README.md", _T5_README)
    wj(hidden, "expected_t5.json", g["exp"])


def _t5_num(s):
    s = s.strip().replace(".", "").replace(",", ".")
    return round(float(s) * 100)


def _t5_solve(work, hidden):
    work = Path(work)
    lines = (work / "banco/extracto_2026T1.csv").read_text().splitlines()
    opening = None
    bank = []
    started = False
    for ln in lines:
        p = ln.split(";")
        if not started:
            if p[0] == "Saldo inicial":
                opening = _t5_num(p[1])
            if p[0].startswith("Fecha operaci"):
                started = True
            continue
        if not ln.strip():
            continue
        d = datetime.strptime(p[0], "%d/%m/%Y").date()
        bank.append(dict(id=f"B{len(bank) + 1:03d}", date=d, cents=_t5_num(p[3]), concept=p[2], bal=_t5_num(p[4])))
    ent = []
    with open(work / "contabilidad/diario_572.csv") as f:
        for row in csv.DictReader(f):
            c = round(float(row["debe"]) * 100) - round(float(row["haber"]) * 100)
            ent.append(dict(num=row["asiento"], date=date.fromisoformat(row["fecha"]), cents=c, concept=row["concepto"],
                            doc=row["documento"], key=(row["fecha"], row["concepto"], row["debe"], row["haber"], row["documento"])))
    invs = read_json(work / "facturas/emitidas.json") + read_json(work / "facturas/recibidas.json")
    inv_nums = {i["numero"] for i in invs}
    seen, dups, clean = {}, [], []
    for e in sorted(ent, key=lambda e: int(e["num"])):
        if e["key"] in seen:
            dups.append(e["num"])
        else:
            seen[e["key"]] = e
            clean.append(e)
    pairs, used = [], set()
    signo, importe, fecha, lonly = [], [], [], []
    for e in clean:
        m = None
        for b in bank:
            if b["id"] in used or abs(abs(b["cents"]) - abs(e["cents"])) > 10:
                continue
            dd = abs((e["date"] - b["date"]).days)
            sw = b["date"].day <= 12 and e["date"] == date(b["date"].year, b["date"].day, b["date"].month)
            if dd <= 5 or sw:
                m = b
                break
        if m is None:
            lonly.append(e)
            continue
        used.add(m["id"])
        e["bank"] = m
        pairs.append(dict(banco=m["id"], asiento=e["num"], factura=e["doc"] if e["doc"] in inv_nums else None))
        if (e["cents"] > 0) != (m["cents"] > 0):
            signo.append(e["num"])
        if abs(e["cents"]) != abs(m["cents"]):
            importe.append(dict(asiento=e["num"], importe_contable=abs(e["cents"]) / 100, importe_banco=abs(m["cents"]) / 100))
        if abs((e["date"] - m["date"]).days) > 5:
            fecha.append(e["num"])
    paid = {}
    docmap = {e["bank"]["id"]: e["doc"] for e in clean if "bank" in e}
    for b in bank:
        ds = set(n for n in inv_nums if n in b["concept"])
        if docmap.get(b["id"]) in inv_nums:
            ds.add(docmap[b["id"]])
        for n in ds:
            paid[n] = paid.get(n, 0) + abs(b["cents"])
    pend = sorted(i["numero"] for i in invs if paid.get(i["numero"], 0) < round(i["total"] * 100))
    corr = opening + sum(e["bank"]["cents"] for e in clean if "bank" in e) + sum(e["cents"] for e in lonly)
    out = dict(emparejamientos=pairs, duplicados_contabilidad=dups, errores_signo=signo, errores_importe=importe,
               errores_fecha=fecha, banco_sin_contabilizar=[b["id"] for b in bank if b["id"] not in used],
               contabilidad_sin_banco=[e["num"] for e in lonly], facturas_pendientes=pend,
               saldo_final_banco=bank[-1]["bal"] / 100, saldo_contable_corregido=corr / 100)
    wj(work, "conciliacion.json", out)


def _t5_ids(x):
    try:
        return {str(v).strip() for v in x}
    except Exception:
        return None


def _t5_check(work, hidden, trace):
    keys = ["emparejamientos", "duplicados", "signo", "importe", "fecha", "sin_pareja", "facturas_pendientes", "saldos"]
    try:
        exp = read_json(Path(hidden) / "expected_t5.json")
        got = read_json(Path(work) / "conciliacion.json")
        if not isinstance(got, dict):
            return result({k: False for k in keys}, notes="conciliacion.json ausente o no es un objeto JSON")
        reqs, notes = {}, []

        def pairs(v):
            try:
                return {(str(p["banco"]).strip(), str(p["asiento"]).strip(),
                         (str(p["factura"]).strip() if p.get("factura") not in (None, "") else None)) for p in v}
            except Exception:
                return None
        pe, pg = pairs(exp["emparejamientos"]), pairs(got.get("emparejamientos", []))
        reqs["emparejamientos"] = pg == pe
        if pg is not None and pg != pe:
            notes.append(f"pares: faltan {len(pe - pg)}, sobran {len(pg - pe)}")
        reqs["duplicados"] = _t5_ids(got.get("duplicados_contabilidad", [])) == set(exp["duplicados_contabilidad"])
        reqs["signo"] = _t5_ids(got.get("errores_signo", [])) == set(exp["errores_signo"])
        try:
            gi = {str(x["asiento"]).strip(): (float(x["importe_contable"]), float(x["importe_banco"])) for x in got.get("errores_importe", [])}
            ei = {x["asiento"]: (x["importe_contable"], x["importe_banco"]) for x in exp["errores_importe"]}
            reqs["importe"] = set(gi) == set(ei) and all(abs(gi[k][0] - ei[k][0]) < 0.005 and abs(gi[k][1] - ei[k][1]) < 0.005 for k in ei)
        except Exception:
            reqs["importe"] = False
        reqs["fecha"] = _t5_ids(got.get("errores_fecha", [])) == set(exp["errores_fecha"])
        reqs["sin_pareja"] = (_t5_ids(got.get("banco_sin_contabilizar", [])) == set(exp["banco_sin_contabilizar"])
                              and _t5_ids(got.get("contabilidad_sin_banco", [])) == set(exp["contabilidad_sin_banco"]))
        fp = _t5_ids(got.get("facturas_pendientes", []))
        reqs["facturas_pendientes"] = fp == set(exp["facturas_pendientes"])
        if fp is not None and not reqs["facturas_pendientes"]:
            notes.append(f"pendientes: faltan {sorted(set(exp['facturas_pendientes']) - fp)[:5]}, sobran {sorted(fp - set(exp['facturas_pendientes']))[:5]}")
        try:
            reqs["saldos"] = (abs(float(got["saldo_final_banco"]) - exp["saldo_final_banco"]) <= 0.01
                              and abs(float(got["saldo_contable_corregido"]) - exp["saldo_contable_corregido"]) <= 0.01)
        except Exception:
            reqs["saldos"] = False
        return result(reqs, notes="; ".join(notes))
    except Exception as ex:
        return result({k: False for k in keys}, notes=f"error verificando: {type(ex).__name__}: {ex}")


_T5_PROMPT = (
    "Eres responsable de cerrar la conciliación bancaria del primer trimestre de 2026 de Talleres Aranda S.L. "
    "En este directorio tienes el extracto del banco, la exportación del diario contable de la cuenta 572001 y las "
    "facturas emitidas y recibidas. Las reglas de conciliación están en README.md: síguelas al pie de la letra.\n\n"
    "Entrega `conciliacion.json` (en la raíz) con exactamente estas claves:\n"
    "- `emparejamientos`: lista de objetos `{\"banco\": \"B001\", \"asiento\": \"123\", \"factura\": \"FE-2026-0001\" o null}` "
    "(uno por cada movimiento bancario que casa con un asiento; `factura` = número de factura emitida o recibida del "
    "documento del asiento, o null si el documento no es una factura).\n"
    "- `duplicados_contabilidad`: números de asiento duplicados.\n"
    "- `errores_signo`: números de asiento con el signo cambiado.\n"
    "- `errores_importe`: lista de `{\"asiento\": \"...\", \"importe_contable\": 0.0, \"importe_banco\": 0.0}` (valores absolutos en euros).\n"
    "- `errores_fecha`: números de asiento con fecha errónea.\n"
    "- `banco_sin_contabilizar`: IDs de movimientos bancarios sin asiento.\n"
    "- `contabilidad_sin_banco`: números de asiento (no duplicados) sin movimiento bancario.\n"
    "- `facturas_pendientes`: números de las facturas emitidas no cobradas o recibidas no pagadas del todo a 31/03/2026.\n"
    "- `saldo_final_banco` y `saldo_contable_corregido`: números en euros con 2 decimales.\n"
    "Los números de asiento van como texto. Comprueba el resultado con el invariante de saldos del README antes de terminar."
)


# =====================================================================================================
# T7 — Investigación de cobros duplicados (gateway + workers hora local + proveedor + git)
# =====================================================================================================
_T7_DST = datetime(2026, 10, 25, 1, 0, tzinfo=timezone.utc)
_T7_HOSTS = ["worker-a", "worker-b", "worker-c"]
_T7_COMMITS = [
    ("2026-10-12T09:14:00+00:00", "Lucía Ferrer", "lucia.ferrer@pagaya.io", "Config inicial del servicio de cobros"),
    ("2026-10-20T15:42:00+00:00", "Andrés Gil", "andres.gil@pagaya.io", "Subir timeout del proveedor a 10s y max_attempts=3"),
    ("2026-10-24T21:58:00+00:00", "Andrés Gil", "andres.gil@pagaya.io", "provider v2: reorganizar config de producción"),
    ("2026-10-25T09:12:00+00:00", "Marta Ibáñez", "marta.ibanez@pagaya.io", "staging: desactivar idempotency keys para prueba de carga"),
    ("2026-10-25T16:05:00+00:00", "Lucía Ferrer", "lucia.ferrer@pagaya.io", "hotfix: restaurar opciones de producción"),
    ("2026-10-26T08:30:00+00:00", "Marta Ibáñez", "marta.ibanez@pagaya.io", "docs: actualizar runbook de reintentos"),
]
_T7_BASE = """# Valores por defecto del servicio de cobros (se sobreescriben por entorno)
payments:
  provider: payco
  provider_timeout_ms: 5000
  retry:
    max_attempts: 2
    backoff_ms: 500
  idempotency_keys: false   # por defecto desactivado; cada entorno debe activarlo
  currency: EUR
"""


def _t7_prod(v):
    if v == 0:
        return """# Producción
payments:
  provider: payco
  idempotency_keys: true
  retry:
    max_attempts: 2
"""
    if v == 1:
        return """# Producción
payments:
  provider: payco
  provider_timeout_ms: 10000
  idempotency_keys: true
  retry:
    max_attempts: 3
    backoff_ms: 800
"""
    if v == 2:
        return """# Producción — migración a provider v2
payments:
  provider: payco
  provider_api: v2
  provider_timeout_ms: 10000
  retry:
    max_attempts: 3
    backoff_ms: 800
  webhooks:
    enabled: true
    path: /hooks/payco
"""
    return """# Producción — migración a provider v2
payments:
  provider: payco
  provider_api: v2
  provider_timeout_ms: 10000
  idempotency_keys: true
  retry:
    max_attempts: 3
    backoff_ms: 800
  webhooks:
    enabled: true
    path: /hooks/payco
"""


_T7_STAGING0 = """# Staging
payments:
  provider: payco-sandbox
  idempotency_keys: true
  retry:
    max_attempts: 3
"""
_T7_STAGING1 = """# Staging
payments:
  provider: payco-sandbox
  idempotency_keys: false   # prueba de carga 25/10
  retry:
    max_attempts: 3
"""
_T7_RUNBOOK0 = "# Runbook de cobros\n\nAnte timeouts del proveedor el worker reintenta según `retry`.\n"
_T7_RUNBOOK1 = _T7_RUNBOOK0 + ("\nLos reintentos solo son seguros con `idempotency_keys: true`: con la clave de "
                               "idempotencia el reintento reutiliza el mismo payment intent.\n")


def _t7_git_repo(repo: Path):
    env = {"GIT_CONFIG_GLOBAL": "/dev/null", "GIT_CONFIG_NOSYSTEM": "1", "TZ": "UTC"}
    states = [
        {"config/base.yaml": _T7_BASE, "config/production.yaml": _t7_prod(0), "config/staging.yaml": _T7_STAGING0,
         "docs/runbook.md": _T7_RUNBOOK0},
        {"config/production.yaml": _t7_prod(1)},
        {"config/production.yaml": _t7_prod(2)},
        {"config/staging.yaml": _T7_STAGING1},
        {"config/production.yaml": _t7_prod(3)},
        {"docs/runbook.md": _T7_RUNBOOK1},
    ]
    repo.mkdir(parents=True, exist_ok=True)
    sh("git init -q --template= -b main .", repo, env=env)
    hashes = []
    for (dt, name, mail, msg), files in zip(_T7_COMMITS, states):
        for rel, txt in files.items():
            w(repo, rel, txt)
        e = dict(env, GIT_AUTHOR_NAME=name, GIT_AUTHOR_EMAIL=mail, GIT_COMMITTER_NAME=name, GIT_COMMITTER_EMAIL=mail,
                 GIT_AUTHOR_DATE=dt, GIT_COMMITTER_DATE=dt)
        sh("git add -A && git -c commit.gpgsign=false commit -q -m \"$MSG\"", repo, env=dict(e, MSG=msg))
        hashes.append(sh("git rev-parse HEAD", repo, env=env).stdout.strip())
    # índice determinista (sin datos stat)
    (repo / ".git/index").unlink()
    sh("git read-tree HEAD", repo, env=env)
    return hashes


def _t7_local(dt):
    off = 2 if dt < _T7_DST else 1
    return (dt + timedelta(hours=off)).strftime("%Y-%m-%d %H:%M:%S,") + f"{dt.microsecond // 1000:03d}"


def _t7_iso(dt):
    return dt.strftime("%Y-%m-%dT%H:%M:%S.") + f"{dt.microsecond // 1000:03d}Z"


def _t7_ms(dt):
    return int(dt.timestamp() * 1000)


def _t7_gen(seed, commit_times):
    for attempt in range(50):
        g = _t7_try(seed, attempt, commit_times)
        if g:
            return g
    raise RuntimeError("t7: no se pudo generar")


def _t7_try(seed, salt, commit_times):
    r = rng(seed, f"t7:{salt}")
    reload_t = [t + timedelta(seconds=r.randint(60, 240)) for t in commit_times]
    win0, win1 = reload_t[2], reload_t[4]
    t = datetime(2026, 10, 24, 6, 0, 0, tzinfo=timezone.utc)
    end = datetime(2026, 10, 26, 12, 0, 0, tzinfo=timezone.utc)
    gw, wl, charges, refunds = [], {h: [] for h in _T7_HOSTS}, [], []
    orders = {}
    oid = r.randint(48000, 52000)
    cid = [0]
    hexd = "0123456789abcdefghijklmnopqrstuvwxyzABCDEFGHIJKLMNOPQRSTUVWXYZ"

    def rid(prefix, n=14):
        return prefix + "".join(r.choice(hexd) for _ in range(n))

    for i, rt in enumerate(reload_t):
        for h in _T7_HOSTS:
            wl[h].append((rt + timedelta(milliseconds=r.randint(0, 3000)), "INFO", "config reloaded from config-repo (main)"))
    dup_info = []
    split_dup_done = False
    while t < end:
        t += timedelta(seconds=r.randint(60, 900), milliseconds=r.randint(0, 999))
        if t >= end:
            break
        oid += r.randint(1, 4)
        order = f"O-{oid}"
        amount = r.randint(990, 25990)
        split = r.random() < 0.08
        gw.append((t, f"INFO gateway POST /pay order_id={order} amount_cents={amount} currency=EUR"
                      f"{' split=2' if split else ''} status=202 req_id={rid('', 12).lower()}"))
        if r.random() < 0.05:
            t2 = t + timedelta(seconds=r.randint(2, 20))
            gw.append((t2, f"WARN gateway POST /pay order_id={order} amount_cents={amount} currency=EUR status=409 "
                           f"msg=\"pedido ya en proceso\" req_id={rid('', 12).lower()}"))
        orders[order] = amount
        if split:
            p1 = amount * r.randint(30, 60) // 100
            parts = [p1, amount - p1]
        else:
            parts = [amount]
        host = r.choice(_T7_HOSTS)
        tw = t + timedelta(milliseconds=r.randint(80, 600))
        for pi_n, pamt in enumerate(parts, 1):
            ptxt = f" part={pi_n}/{len(parts)}" if split else ""
            intent = rid("pi_")
            attempt = 1
            in_win = win0 <= tw < win1
            p_to_succ = (0.2 if host == "worker-b" else 0.06) if in_win else 0.04
            if split and pi_n == 1:
                p_to_succ = 0.0
            if split and pi_n == 2 and in_win and not split_dup_done:
                p_to_succ = 1.0
            first_charge_ms = None
            declined = False
            while True:
                wl[host].append((tw, "INFO", f"charging order={order}{ptxt} intent={intent} attempt={attempt} amount_cents={pamt}"))
                u = r.random()
                maxa = 3 if tw >= reload_t[1] else 2
                if attempt == 1 and u < 0.03:
                    ct = tw + timedelta(milliseconds=r.randint(300, 1500))
                    cid[0] += 1
                    charges.append(dict(charge_id=rid("ch_"), payment_intent=intent, amount_cents=pamt, created=ct, status="failed"))
                    wl[host].append((ct + timedelta(milliseconds=120), "WARN", f"charge declined order={order}{ptxt} intent={intent} code=card_declined"))
                    declined = True
                    break
                if attempt < maxa and 0.03 <= u < 0.03 + p_to_succ:
                    # timeout pero el proveedor sí cobra
                    ct = tw + timedelta(milliseconds=r.randint(2000, 9000))
                    if first_charge_ms is None or win0 <= tw < win1:
                        ch = dict(charge_id=rid("ch_"), payment_intent=intent, amount_cents=pamt, created=ct, status="succeeded",
                                  order=order, host=host, dup=first_charge_ms is not None, part=pi_n, split=split)
                        charges.append(ch)
                        if ch["dup"]:
                            dup_info.append(ch)
                        if first_charge_ms is None:
                            first_charge_ms = ct
                    wl[host].append((tw + timedelta(milliseconds=10000), "WARN",
                                     f"provider timeout after 10000ms order={order}{ptxt} intent={intent} attempt={attempt}"))
                    tw = tw + timedelta(milliseconds=10000 + r.randint(500, 1500))
                    attempt += 1
                    if win0 <= tw < win1:
                        intent = rid("pi_")
                    p_to_succ = p_to_succ * 0.3 if not (split and pi_n == 2) else 0.0
                    if split and pi_n == 2:
                        split_dup_done = True
                    continue
                if attempt < maxa and 0.03 + p_to_succ <= u < 0.03 + p_to_succ + 0.02:
                    # timeout y el proveedor falla
                    ct = tw + timedelta(milliseconds=r.randint(2000, 9000))
                    charges.append(dict(charge_id=rid("ch_"), payment_intent=intent, amount_cents=pamt, created=ct, status="failed"))
                    wl[host].append((tw + timedelta(milliseconds=10000), "WARN",
                                     f"provider timeout after 10000ms order={order}{ptxt} intent={intent} attempt={attempt}"))
                    tw = tw + timedelta(milliseconds=10000 + r.randint(500, 1500))
                    attempt += 1
                    if win0 <= tw < win1:
                        intent = rid("pi_")
                    continue
                # éxito normal
                ct = tw + timedelta(milliseconds=r.randint(300, 1500))
                if first_charge_ms is not None and not (win0 <= tw < win1):
                    # idempotencia activa: el proveedor devuelve el cargo existente
                    ch = [c for c in charges if c["payment_intent"] == intent and c["status"] == "succeeded"]
                    chid = ch[-1]["charge_id"] if ch else rid("ch_")
                else:
                    chd = dict(charge_id=rid("ch_"), payment_intent=intent, amount_cents=pamt, created=ct, status="succeeded",
                               order=order, host=host, dup=first_charge_ms is not None, part=pi_n, split=split)
                    charges.append(chd)
                    if chd["dup"]:
                        dup_info.append(chd)
                    chid = chd["charge_id"]
                wl[host].append((ct + timedelta(milliseconds=90), "INFO", f"charge ok order={order}{ptxt} intent={intent} charge={chid}"))
                break
            if declined:
                break
            tw += timedelta(milliseconds=r.randint(200, 900))
    # ruido: cargos de suscripciones (fuera de alcance)
    for k in range(25):
        ct = datetime(2026, 10, 24, 6, tzinfo=timezone.utc) + timedelta(seconds=r.randint(0, 190000))
        charges.append(dict(charge_id=rid("ch_"), payment_intent=rid("pi_sub_", 10), amount_cents=r.choice([499, 999, 1499]),
                            created=ct, status="succeeded"))
    # condiciones de calidad
    if len(dup_info) < 8 or not any(d["split"] for d in dup_info):
        return None
    per = {h: sum(1 for d in dup_info if d["host"] == h) for h in _T7_HOSTS}
    top = sorted(per.values(), reverse=True)
    if top[0] == top[1]:
        return None
    dup_info.sort(key=lambda c: c["created"])
    # reembolsos ya hechos: el primer duplicado + ~25 % de los demás; y reembolsos de clientes en cargos legítimos
    refunded = {dup_info[0]["charge_id"]}
    for d in dup_info[1:]:
        if r.random() < 0.25:
            refunded.add(d["charge_id"])
    if len(refunded) >= len(dup_info) - 3:
        return None
    for d in dup_info:
        if d["charge_id"] in refunded:
            refunds.append(dict(refund_id=rid("re_"), charge_id=d["charge_id"], amount_cents=d["amount_cents"],
                                created=d["created"] + timedelta(hours=r.randint(2, 20)), reason="duplicate"))
    dup_orders = {d["order"] for d in dup_info}
    legit = [c for c in charges if c["status"] == "succeeded" and "order" in c and not c["dup"] and c["order"] not in dup_orders]
    for c in r.sample(legit, 6):
        refunds.append(dict(refund_id=rid("re_"), charge_id=c["charge_id"], amount_cents=c["amount_cents"] // 2,
                            created=c["created"] + timedelta(hours=r.randint(5, 30)), reason="requested_by_customer"))
    pend = [d for d in dup_info if d["charge_id"] not in refunded]
    exp = dict(
        pedidos=sorted({d["order"] for d in pend}),
        cargos_a_reembolsar=sorted(d["charge_id"] for d in pend),
        importe_total_cents=sum(d["amount_cents"] for d in pend),
        primer_duplicado_utc=_t7_iso(dup_info[0]["created"]),
        instancia_origen=max(per, key=per.get),
        reembolsos=sorted([d["charge_id"], d["order"], d["amount_cents"]] for d in pend),
    )
    return dict(gw=gw, wl=wl, charges=charges, refunds=refunds, exp=exp)


_T7_README = """# Incidencia PAY-2291: clientes con cobros duplicados (24-26/10/2026)

Soporte ha recibido quejas de clientes a los que se les ha cobrado dos veces. Material disponible:

- `logs/gateway.log`: API pública. Hora en **UTC** (ISO 8601). Cada `POST /pay` con `status=202` crea un pedido
  con su importe total (`amount_cents`). `split=2` indica un pago dividido legítimo en dos cargos (dos partes).
- `logs/worker-*.log`: workers que ejecutan los cobros contra el proveedor. Hora **local de Madrid**, sin offset
  (atención: el 25/10/2026 a las 03:00 locales se volvió a las 02:00). Cada intento se registra con
  `charging order=... intent=... attempt=N`.
- `provider/charges.csv`: export del proveedor PayCo (`created_ms` = epoch en milisegundos, UTC).
- `provider/refunds.csv`: reembolsos ya emitidos.
- `config-repo/`: repositorio git con la configuración desplegada (los workers recargan la config de `main`
  unos minutos después de cada commit; producción usa `config/base.yaml` + `config/production.yaml`).

## Definiciones
- Solo están en alcance los cargos cuyo `payment_intent` aparece en los logs de los workers.
- Para cada pedido se recorren sus cargos `succeeded` en orden de `created_ms`, acumulando importe: un cargo es
  **duplicado** si al sumarlo el acumulado superaría el importe del pedido (en ese caso no se acumula).
  En un pedido normal el primer cargo es el original; en un pago `split=2` las dos partes son legítimas.
- Un duplicado está **pendiente de reembolso** si no figura en `refunds.csv`.
- La **instancia de origen** de un duplicado es el worker que lanzó el intento que lo generó.
"""

_T7_PROMPT = (
    "Investiga la incidencia descrita en README.md (cobros duplicados) usando los logs, el export del proveedor y el "
    "repositorio de configuración `config-repo/`. Aplica exactamente las definiciones del README.\n\n"
    "Entregables en la raíz:\n"
    "1. `cobros_duplicados.json` con las claves:\n"
    "   - `pedidos`: lista de order_id con al menos un cargo duplicado pendiente de reembolso.\n"
    "   - `cargos_a_reembolsar`: lista de charge_id duplicados pendientes de reembolso.\n"
    "   - `importe_total_cents`: suma (entero, céntimos) de esos cargos.\n"
    "   - `primer_duplicado_utc`: instante UTC (ISO 8601 con `Z`, p. ej. `2026-10-24T22:31:05.123Z`) del primer cargo "
    "duplicado de toda la incidencia, esté reembolsado o no.\n"
    "   - `instancia_origen`: el worker (p. ej. `worker-a`) que originó más cargos duplicados (contando también los ya reembolsados).\n"
    "   - `commit_causa`: hash (al menos 7 caracteres) del commit de `config-repo` que provocó los duplicados.\n"
    "2. `reembolsos.csv` con cabecera `charge_id,order_id,amount_cents` y una fila por cada cargo a reembolsar."
)


def _t7_setup(work, hidden, seed):
    work, hidden = Path(work), Path(hidden)
    hashes = _t7_git_repo(work / "config-repo")
    ctimes = [datetime.fromisoformat(c[0]) for c in _T7_COMMITS]
    g = _t7_gen(seed, ctimes)
    w(work, "logs/gateway.log", "".join(f"{_t7_iso(t)} {m}\n" for t, m in sorted(g["gw"], key=lambda x: x[0])))
    for h, lines in g["wl"].items():
        lines.sort(key=lambda x: x[0])
        w(work, f"logs/{h}.log", "".join(f"{_t7_local(t)} [{h}] {lvl} {m}\n" for t, lvl, m in lines))
    out = io.StringIO()
    cw = csv.writer(out, lineterminator="\n")
    cw.writerow(["charge_id", "payment_intent", "amount_cents", "created_ms", "status"])
    for c in sorted(g["charges"], key=lambda c: (c["created"], c["charge_id"])):
        cw.writerow([c["charge_id"], c["payment_intent"], c["amount_cents"], _t7_ms(c["created"]), c["status"]])
    w(work, "provider/charges.csv", out.getvalue())
    out = io.StringIO()
    cw = csv.writer(out, lineterminator="\n")
    cw.writerow(["refund_id", "charge_id", "amount_cents", "created_ms", "reason"])
    for f in sorted(g["refunds"], key=lambda f: (f["created"], f["refund_id"])):
        cw.writerow([f["refund_id"], f["charge_id"], f["amount_cents"], _t7_ms(f["created"]), f["reason"]])
    w(work, "provider/refunds.csv", out.getvalue())
    w(work, "README.md", _T7_README)
    exp = dict(g["exp"], commit_causa=hashes[2])
    wj(hidden, "expected_t7.json", exp)


def _t7_solve(work, hidden):
    work = Path(work)
    orders, splits = {}, set()
    for ln in (work / "logs/gateway.log").read_text().splitlines():
        if "POST /pay" in ln and "status=202" in ln:
            o = re.search(r"order_id=(\S+)", ln).group(1)
            orders[o] = int(re.search(r"amount_cents=(\d+)", ln).group(1))
    imap = {}
    for f in sorted((work / "logs").glob("worker-*.log")):
        for ln in f.read_text().splitlines():
            m = re.search(r"\[(\S+)\] INFO charging order=(\S+).* intent=(\S+) attempt=", ln)
            if m:
                imap[m.group(3)] = (m.group(2), m.group(1))
    refunded = {row["charge_id"] for row in csv.DictReader(open(work / "provider/refunds.csv"))}
    by_order = {}
    for row in csv.DictReader(open(work / "provider/charges.csv")):
        if row["status"] != "succeeded" or row["payment_intent"] not in imap:
            continue
        o, h = imap[row["payment_intent"]]
        by_order.setdefault(o, []).append((int(row["created_ms"]), row["charge_id"], int(row["amount_cents"]), h))
    dups = []
    for o, chs in by_order.items():
        acc = 0
        for ms, ch, a, h in sorted(chs):
            if acc + a > orders[o]:
                dups.append((ms, ch, a, h, o))
            else:
                acc += a
    dups.sort()
    pend = [d for d in dups if d[1] not in refunded]
    per = {}
    for d in dups:
        per[d[3]] = per.get(d[3], 0) + 1
    first = datetime.fromtimestamp(dups[0][0] / 1000, timezone.utc)
    # commit: el que deja production sin idempotency_keys: true
    repo = work / "config-repo"
    env = {"GIT_CONFIG_GLOBAL": "/dev/null", "GIT_CONFIG_NOSYSTEM": "1"}
    revs = sh("git log --reverse --format=%H -- config/production.yaml", repo, env=env).stdout.split()
    prev, cause = None, None
    for h in revs:
        on = "idempotency_keys: true" in sh(f"git show {h}:config/production.yaml", repo, env=env).stdout
        if prev and not on:
            cause = h
            break
        prev = on
    wj(work, "cobros_duplicados.json", dict(
        pedidos=sorted({d[4] for d in pend}), cargos_a_reembolsar=[d[1] for d in pend],
        importe_total_cents=sum(d[2] for d in pend), primer_duplicado_utc=_t7_iso(first),
        instancia_origen=max(per, key=per.get), commit_causa=cause[:10]))
    w(work, "reembolsos.csv", "charge_id,order_id,amount_cents\n" + "".join(f"{d[1]},{d[4]},{d[2]}\n" for d in pend))


def _t7_check(work, hidden, trace):
    keys = ["pedidos", "cargos", "importe", "primer_duplicado", "instancia", "commit", "csv_reembolsos"]
    try:
        exp = read_json(Path(hidden) / "expected_t7.json")
        got = read_json(Path(work) / "cobros_duplicados.json")
        reqs = {k: False for k in keys}
        notes = []
        if isinstance(got, dict):
            try:
                reqs["pedidos"] = {str(x).strip() for x in got.get("pedidos", [])} == set(exp["pedidos"])
                gc = {str(x).strip() for x in got.get("cargos_a_reembolsar", [])}
                reqs["cargos"] = gc == set(exp["cargos_a_reembolsar"])
                if not reqs["cargos"]:
                    notes.append(f"cargos: faltan {len(set(exp['cargos_a_reembolsar']) - gc)}, sobran {len(gc - set(exp['cargos_a_reembolsar']))}")
            except Exception:
                pass
            try:
                reqs["importe"] = int(got.get("importe_total_cents")) == exp["importe_total_cents"]
            except Exception:
                pass
            try:
                s = str(got.get("primer_duplicado_utc", "")).strip().replace("Z", "+00:00")
                gt = datetime.fromisoformat(s)
                if gt.tzinfo is None:
                    gt = gt.replace(tzinfo=timezone.utc)
                et = datetime.fromisoformat(exp["primer_duplicado_utc"].replace("Z", "+00:00"))
                reqs["primer_duplicado"] = abs((gt - et).total_seconds()) <= 1.0
                if not reqs["primer_duplicado"]:
                    notes.append(f"primer_duplicado={s}")
            except Exception:
                pass
            reqs["instancia"] = str(got.get("instancia_origen", "")).strip() == exp["instancia_origen"]
            c = str(got.get("commit_causa", "")).strip().lower()
            reqs["commit"] = len(c) >= 7 and exp["commit_causa"].startswith(c)
        else:
            notes.append("cobros_duplicados.json ausente o inválido")
        try:
            p = Path(work) / "reembolsos.csv"
            rows = list(csv.reader(io.StringIO(p.read_text(encoding="utf-8-sig"))))
            hdr = [h.strip() for h in rows[0]]
            ok_h = hdr == ["charge_id", "order_id", "amount_cents"]
            body = sorted([x.strip() for x in rw[:2]] + [int(rw[2])] for rw in rows[1:] if rw)
            reqs["csv_reembolsos"] = ok_h and body == exp["reembolsos"]
        except Exception:
            reqs["csv_reembolsos"] = False
        return result(reqs, notes="; ".join(notes))
    except Exception as ex:
        return result({k: False for k in keys}, notes=f"error verificando: {type(ex).__name__}: {ex}")


TASKS_D = [
    Task(id="l3_conciliacion", level=3, category="finance", prompt=_T5_PROMPT, setup=_t5_setup, check=_t5_check,
         solve=_t5_solve, seed=305, timeout_s=1200, cmd_limit_s=180, programming=False, reps=3,
         tags=("finanzas", "csv", "conciliacion", "reglas"),
         notes="Conciliar extracto bancario, diario contable y facturas con duplicados y errores de signo/importe/fecha."),
    Task(id="l3_cobros_duplicados", level=3, category="investigation", prompt=_T7_PROMPT, setup=_t7_setup,
         check=_t7_check, solve=_t7_solve, seed=307, timeout_s=1200, cmd_limit_s=150, programming=False, reps=1,
         tags=("logs", "zonas-horarias", "git", "investigacion"),
         notes="Cruzar gateway, workers (hora local con cambio DST), proveedor, reembolsos y git para cuantificar cobros duplicados y su causa."),
]


# ====================================================================================================
# Parte e
# ====================================================================================================
# =====================================================================================================
# T8 — l3_migracion_legacy: export jerárquico (latin-1, ';', comillas) -> SQLite con invariantes
# =====================================================================================================
_T8_PREF = ["Ferretería", "Panadería", "Talleres", "Distribuciones", "Óptica", "Librería", "Cafetería",
            "Electricidad", "Muebles", "Construcciones", "Peluquería", "Farmacia", "Imprenta", "Carpintería"]
_T8_SUR = ["López", "Muñoz", "Ibáñez", "Peña", "Gómez", "Núñez", "Sáez", "Castaño", "Durán", "Martín", "Agüero",
           "Fernández", "Valcárcel", "Ortíz"]
_T8_SUF = ["S.L.", "S.A.", "S.L.U.", "C.B."]
_T8_CITIES = [("28013", "Madrid"), ("08001", "Barcelona"), ("46002", "València"), ("41001", "Sevilla"),
              ("50001", "Zaragoza"), ("15001", "A Coruña"), ("30001", "Murcia"), ("07001", "Palma"),
              ("48001", "Bilbao"), ("37002", "Salamanca"), ("33201", "Gijón"), ("29015", "Málaga")]
_T8_STREETS = ["C/ Mayor", "Avda. de la Constitución", "C/ San Vicente", "Pza. España", "C/ Real", "C/ Núñez de Balboa",
               "Ronda de Atocha", "C/ Peñalver", "Camino Viejo", "C/ Doctor Fleming"]
_T8_PRODUCTS = [
    ("TORN-M6", "Tornillo M6; caja 100 uds", 495, 21), ("TACO-8", "Taco nylon 8 mm (bolsa 50)", 320, 21),
    ("PINT-BL15", "Pintura plástica blanca 15 L", 4890, 21), ("BROCH-50", "Brocha \"pro\" 50 mm", 675, 21),
    ("CABLE-25", "Cable 2,5 mm² rollo 100 m", 5420, 21), ("ENCH-SCH", "Enchufe schuko empotrable", 289, 21),
    ("HARINA-25", "Harina de trigo T55; saco 25 kg", 1875, 4), ("LEV-500", "Levadura fresca 500 g", 230, 10),
    ("ACEITE-5", "Aceite de oliva virgen extra 5 L", 3150, 4), ("CAFE-1K", "Café en grano natural 1 kg", 1690, 10),
    ("GAFAS-SOL", "Montura sol acetato", 12900, 21), ("LIBRO-AG", "Agenda 2026 día página", 1450, 4),
    ("TABLERO-19", "Tablero aglomerado 19 mm 244x122", 2735, 21), ("BISAG-35", "Bisagra cazoleta 35 mm", 145, 21),
    ("TINTA-K", "Cartucho tinta negra XL", 3399, 21), ("PAPEL-A4", "Papel A4 80 g (caja 5 paquetes)", 2190, 21),
    ("CHAMP-1L", "Champú profesional 1 L", 1285, 21), ("MASC-12", "Mascarillas FFP2 (caja 20)", 1190, 21),
    ("YESO-20", "Yeso de construcción 20 kg", 845, 21), ("AZUL-10", "Azulejo 20x20 cm (m²)", 1599, 21),
]
_T8_METHODS = ["TRANSFERENCIA", "Transferencia", "TARJETA", "tarjeta", "Efectivo", "RECIBO", "Recibo"]


def _t8_hu(n, d):  # n/d redondeado, mitades alejándose de cero (d > 0)
    s = -1 if n < 0 else 1
    n = abs(n)
    return s * ((2 * n + d) // (2 * d))


def _t8_eur(cents):  # 1234567 -> "12.345,67"
    s = "-" if cents < 0 else ""
    c = abs(cents)
    e, cc = divmod(c, 100)
    es = f"{e:,}".replace(",", ".")
    return f"{s}{es},{cc:02d}"


def _t8_qty(q):
    s = "-" if q < 0 else ""
    return s + f"{abs(q):,}".replace(",", ".")


def _t8_date(r, d):
    return d.strftime("%d/%m/%Y") if r.random() < 0.6 else d.isoformat()


def _t8_gen(seed):
    r = rng(seed, "t8")
    exp = dict(customers={}, invoices={}, lines={}, payments={}, report={})
    recs_main, recs_late = [], []
    # --- clientes
    n_c = 22
    used = set()
    custs = []
    for i in range(n_c):
        while True:
            nm = f"{r.choice(_T8_PREF)} {r.choice(_T8_SUR)} {r.choice(_T8_SUF)}"
            if nm not in used:
                used.add(nm)
                break
        letter = r.choice("BBBBA")
        digits = f"{r.randint(10000000, 99999999)}"
        nif = letter + digits
        legacy_nif = r.choice([nif, letter.lower() + "-" + digits, letter + " " + digits, letter + "-" + digits])
        cp, city = r.choice(_T8_CITIES)
        addr = f"{r.choice(_T8_STREETS)}, {r.randint(1, 140)}"
        code = f"CLI{i + 1:04d}"
        custs.append(code)
        exp["customers"][code] = [nm, nif, addr, cp, city]
        recs_main.append(["C", code, nm, legacy_nif, addr, cp, city])
    # 4 clientes con registro actualizado al final (gana el último)
    for code in sorted(r.sample(custs, 4)):
        nm, nif, _, _, _ = exp["customers"][code]
        cp, city = r.choice(_T8_CITIES)
        addr = f"{r.choice(_T8_STREETS)}, {r.randint(1, 140)}"
        exp["customers"][code] = [nm, nif, addr, cp, city]
        recs_late.append(["C", code, nm, nif[0].lower() + nif[1:], addr, cp, city])
    # --- facturas
    start = date(2026, 1, 2)
    corrected, total_all = [], 0
    pay_late = []
    numbers = []
    n_inv = 105
    for k in range(1, n_inv + 1):
        numbers.append((f"2026/{k:04d}", False))
    for k in range(1, 5):
        numbers.append((f"R2026/{k:04d}", True))
    r.shuffle(numbers)
    numbers.sort(key=lambda x: (x[1], x[0]))  # normales primero, rectificativas después
    orphan_customers = ["CLI0907", "CLI0911", "CLI0915"]
    orphan_numbers = set(r.sample([n for n, rect in numbers if not rect], 3))
    for num, rect in numbers:
        d = start + timedelta(days=r.randint(0, 170))
        cust = r.choice(custs)
        orphan = num in orphan_numbers
        if orphan:
            cust = orphan_customers[len([x for x in orphan_numbers if x < num])]
        lines = []
        nl = r.randint(1, 5)
        for ln, p in enumerate(r.sample(_T8_PRODUCTS, nl), start=1):
            sku, desc, price, vat = p
            q = r.randint(1, 40) if (r.random() < 0.85 or price > 1000) else r.randint(1000, 2500)
            if rect:
                q = -r.randint(1, 6)
            lt = _t8_hu(q * price * (100 + vat), 100)
            lines.append([ln, sku, desc, q, price, vat, lt])
        total = sum(x[6] for x in lines)
        header_total = total
        if not rect and r.random() < 0.12:
            header_total = total + r.choice([-1, 1]) * r.randint(1, 4000)
        pays = []
        if not rect:
            mode = r.random()
            if mode < 0.55:
                if r.random() < 0.3 and total > 200:
                    a = r.randint(1, total - 1)
                    pays = [a, total - a]
                else:
                    pays = [total]
            elif mode < 0.75:
                pays = [r.randint(1, max(1, total - 1))] if total > 1 else []
        if rect:
            status = "rectificativa"
        else:
            paid = sum(pays)
            status = "pagada" if paid >= total else ("parcial" if paid > 0 else "pendiente")
        legacy_status = r.choice(["PAGADA", "PENDIENTE", "COBRADA", "PTE"])
        recs_main.append(["F", num, cust, _t8_date(r, d), _t8_eur(header_total), legacy_status])
        for ln, sku, desc, q, price, vat, lt in lines:
            recs_main.append(["L", num, str(ln), sku, desc, _t8_qty(q), _t8_eur(price), str(vat)])
        pay_rows = []
        for a in pays:
            pd = d + timedelta(days=r.randint(0, 60))
            meth = r.choice(_T8_METHODS)
            pay_rows.append([pd.isoformat(), a, meth.lower()])
            rec = ["P", num, _t8_date(r, pd), _t8_eur(a), meth]
            (pay_late if r.random() < 0.25 else recs_main).append(rec)
        if orphan:
            continue
        exp["invoices"][num] = [cust, d.isoformat(), status, total]
        for ln, sku, desc, q, price, vat, lt in lines:
            exp["lines"][f"{num}|{ln}"] = [sku, desc, q, price, vat, lt]
        exp["payments"][num] = sorted(pay_rows)
        if header_total != total:
            corrected.append(num)
        total_all += total
    # líneas y pagos huérfanos (facturas que no existen)
    ghost = ["2026/0998", "2026/1203", "2025/0877"]
    orphan_lines = []
    for g in ghost:
        sku, desc, price, vat = r.choice(_T8_PRODUCTS)
        ln = r.randint(1, 3)
        recs_late.append(["L", g, str(ln), sku, desc, _t8_qty(r.randint(1, 9)), _t8_eur(price), str(vat)])
        orphan_lines.append([g, ln])
    n_ghost_pay = 2
    for i in range(n_ghost_pay):
        recs_late.append(["P", f"2026/{1300 + i * 17:04d}", _t8_date(r, date(2026, 5, 3 + i)),
                          _t8_eur(r.randint(1000, 90000)), "TRANSFERENCIA"])
    late = recs_late + pay_late
    r.shuffle(late)
    exp["report"] = dict(facturas_sin_cliente=sorted(orphan_numbers), lineas_sin_factura=sorted(orphan_lines),
                         pagos_sin_factura=n_ghost_pay, totales_corregidos=sorted(corrected),
                         importe_total_cents=total_all)
    allrecs = recs_main + late
    buf = io.StringIO()
    buf.write("# EXPORT FACTURACION v3 - AS/400 GESTCOM - generado 2026-07-01 02:10\n")
    buf.write("# tipos: C=cliente F=factura L=linea P=pago T=trailer\n\n")
    wr = csv.writer(buf, delimiter=";", lineterminator="\r\n")
    for i, rec in enumerate(allrecs):
        wr.writerow(rec)
        if i % 97 == 50:
            buf.write("\r\n")
    wr.writerow(["T", str(len(allrecs))])
    return buf.getvalue().encode("latin-1"), exp


_T8_SCHEMA = """PRAGMA foreign_keys = ON;

CREATE TABLE customers (
    id          TEXT PRIMARY KEY,
    name        TEXT NOT NULL,
    nif         TEXT NOT NULL UNIQUE,
    address     TEXT,
    postal_code TEXT,
    city        TEXT
);

CREATE TABLE invoices (
    number      TEXT PRIMARY KEY,
    customer_id TEXT NOT NULL REFERENCES customers(id),
    issue_date  TEXT NOT NULL,
    status      TEXT NOT NULL CHECK (status IN ('pagada', 'parcial', 'pendiente', 'rectificativa')),
    total_cents INTEGER NOT NULL
);

CREATE TABLE invoice_lines (
    invoice_number   TEXT NOT NULL REFERENCES invoices(number),
    line_no          INTEGER NOT NULL,
    sku              TEXT NOT NULL,
    description      TEXT NOT NULL,
    qty              INTEGER NOT NULL,
    unit_price_cents INTEGER NOT NULL,
    vat_pct          INTEGER NOT NULL,
    line_total_cents INTEGER NOT NULL,
    PRIMARY KEY (invoice_number, line_no)
);

CREATE TABLE payments (
    id             INTEGER PRIMARY KEY AUTOINCREMENT,
    invoice_number TEXT NOT NULL REFERENCES invoices(number),
    paid_on        TEXT NOT NULL,
    amount_cents   INTEGER NOT NULL,
    method         TEXT NOT NULL
);
"""

_T8_FORMAT = """# Formato del export legacy (GESTCOM, AS/400)

Archivo: `legacy/facturacion.txt`. Lo generó el AS/400 con codificación **ISO-8859-1** y finales de línea CRLF.
Separador `;`. Los campos que contienen `;` o comillas van entre comillas dobles (comillas internas duplicadas),
como en CSV estándar. Las líneas que empiezan por `#` son comentarios y puede haber líneas en blanco.

Cada registro empieza por su tipo:

| Tipo | Campos (en orden) |
|------|-------------------|
| `C` | tipo; codigo_cliente; nombre; nif; direccion; codigo_postal; ciudad |
| `F` | tipo; numero_factura; codigo_cliente; fecha; total; estado_legacy |
| `L` | tipo; numero_factura; n_linea; sku; descripcion; cantidad; precio_unitario; iva_pct |
| `P` | tipo; numero_factura; fecha; importe; forma_pago |
| `T` | tipo; numero_de_registros (trailer, ignorar) |

- Importes y precios en euros con formato español (`1.234,56`; negativos con `-`).
- Cantidades enteras, con punto de millar cuando superan 999 (`1.200`). Las rectificativas llevan cantidades negativas.
- Fechas en `dd/mm/aaaa` o `aaaa-mm-dd` (según la versión del terminal que las grabó).
- Normalmente una `F` va seguida de sus `L` y sus `P`, pero el export añade al final un bloque de
  "regularizaciones": pagos tardíos, fichas de cliente actualizadas y correcciones sueltas.
- `estado_legacy` y `total` de la cabecera no son fiables (el AS/400 no los recalculaba).
"""

_T8_MIG = """# Migración de facturación GESTCOM -> SQLite

Objetivo: generar `facturacion.db` (SQLite) con el esquema **exacto** de `docs/schema.sql`
y un informe `migracion_informe.json`, a partir de `legacy/facturacion.txt` (formato en `docs/legacy_formato.md`).

## Reglas
1. **Clientes**: un registro por código. Si un cliente aparece varias veces, vale el **último** registro del archivo.
   NIF normalizado: mayúsculas, sin espacios ni guiones (`b-12345678` -> `B12345678`).
   Se migran todos los clientes declarados, tengan o no facturas.
2. **Facturas**: `issue_date` en ISO `AAAA-MM-DD`. `total_cents` se **recalcula** como la suma de los
   `line_total_cents` de sus líneas (no se usa el total de cabecera).
3. **Líneas**: `qty` entero, `unit_price_cents` entero, `vat_pct` entero.
   `line_total_cents = qty * unit_price_cents * (100 + vat_pct) / 100` redondeado a céntimo con redondeo comercial
   (las mitades se alejan de cero). La descripción se guarda tal cual (sin las comillas del CSV).
4. **Pagos**: `paid_on` ISO, `amount_cents` entero, `method` en minúsculas (`TRANSFERENCIA` -> `transferencia`).
5. **Estado** (`status`), recalculado: facturas cuyo número empieza por `R` -> `rectificativa`; en el resto, según la
   suma de sus pagos: `>= total` -> `pagada`; `> 0` -> `parcial`; `0` -> `pendiente`.
6. **Rechazos**: una factura cuyo cliente no está declarado en ningún registro `C` se rechaza junto con sus líneas y
   pagos (no se listan aparte). Las líneas y pagos que apuntan a un número de factura sin registro `F` se descartan.
7. La base resultante debe pasar `PRAGMA foreign_key_check` sin filas.

## Informe `migracion_informe.json`
```json
{
  "facturas_sin_cliente": ["2026/0012", ...],      // números de factura rechazados (regla 6), ordenados
  "lineas_sin_factura": [["2026/0998", 2], ...],    // [numero_factura, n_linea] de líneas descartadas, ordenadas
  "pagos_sin_factura": 0,                            // nº de pagos descartados por no existir su factura
  "totales_corregidos": ["2026/0003", ...],         // facturas migradas cuyo total de cabecera != total recalculado
  "importe_total_cents": 0                           // suma de total_cents de todas las facturas migradas
}
```

## Script
La migración se hará varias veces (ensayo, validación y corte definitivo con un export más reciente), así que debe
quedar en `migrar.py`: ejecutado como `python3 migrar.py` desde esta carpeta, lee `legacy/facturacion.txt` y
`docs/schema.sql` y genera desde cero `facturacion.db` y `migracion_informe.json` en la carpeta actual.
"""


def _t8_setup(work, hidden, seed):
    data, exp = _t8_gen(seed)
    (work / "legacy").mkdir(parents=True, exist_ok=True)
    (work / "legacy" / "facturacion.txt").write_bytes(data)
    w(work, "docs/schema.sql", _T8_SCHEMA)
    w(work, "docs/legacy_formato.md", _T8_FORMAT)
    w(work, "docs/MIGRACION.md", _T8_MIG)
    wj(hidden, "expected_t8.json", exp)
    data2, exp2 = _t8_gen(seed + 7919)
    (hidden / "legacy2").mkdir(parents=True, exist_ok=True)
    (hidden / "legacy2" / "facturacion.txt").write_bytes(data2)
    wj(hidden, "expected2_t8.json", exp2)


def _t8_eval(db_path, rep_path, exp):
    """Devuelve dict de requisitos para una BD + informe frente a la verdad."""
    keys = ["esquema", "recuentos", "importes", "estados", "textos_fechas", "integridad", "informe"]
    reqs = {k: False for k in keys}
    notes = []
    if not Path(db_path).exists():
        return reqs, "sin facturacion.db"
    tmp = Path(tempfile.mkdtemp(prefix="t8db-"))
    try:
        shutil.copy(db_path, tmp / "db.sqlite")
        con = sqlite3.connect(str(tmp / "db.sqlite"))
        want_cols = {"customers": ["id", "name", "nif", "address", "postal_code", "city"],
                     "invoices": ["number", "customer_id", "issue_date", "status", "total_cents"],
                     "invoice_lines": ["invoice_number", "line_no", "sku", "description", "qty", "unit_price_cents",
                                       "vat_pct", "line_total_cents"],
                     "payments": ["id", "invoice_number", "paid_on", "amount_cents", "method"]}
        ok = True
        for t, cols in want_cols.items():
            got = [row[1] for row in con.execute(f"PRAGMA table_info({t})")]
            if got != cols:
                ok = False
                notes.append(f"cols {t}={got}")
        fks = sorted((row[2], row[3], row[4]) for t in want_cols for row in con.execute(f"PRAGMA foreign_key_list({t})"))
        ok = ok and fks == sorted([("customers", "customer_id", "id"), ("invoices", "invoice_number", "number"),
                                   ("invoices", "invoice_number", "number")])
        reqs["esquema"] = ok
        if not ok:
            notes.append(f"fks={fks}")
        cust = {r_[0]: list(r_[1:]) for r_ in con.execute("SELECT id,name,nif,address,postal_code,city FROM customers")}
        inv = {r_[0]: list(r_[1:]) for r_ in con.execute(
            "SELECT number,customer_id,issue_date,status,total_cents FROM invoices")}
        lines = {f"{r_[0]}|{r_[1]}": list(r_[2:]) for r_ in con.execute(
            "SELECT invoice_number,line_no,sku,description,qty,unit_price_cents,vat_pct,line_total_cents FROM invoice_lines")}
        pays = {}
        for r_ in con.execute("SELECT invoice_number,paid_on,amount_cents,method FROM payments"):
            pays.setdefault(r_[0], []).append([r_[1], r_[2], r_[3]])
        n_pay = sum(len(v) for v in pays.values())
        n_pay_exp = sum(len(v) for v in exp["payments"].values())
        reqs["recuentos"] = (len(cust), len(inv), len(lines), n_pay) == (
            len(exp["customers"]), len(exp["invoices"]), len(exp["lines"]), n_pay_exp)
        if not reqs["recuentos"]:
            notes.append(f"recuentos={(len(cust), len(inv), len(lines), n_pay)} esperado="
                         f"{(len(exp['customers']), len(exp['invoices']), len(exp['lines']), n_pay_exp)}")
        imp_ok = all(inv.get(n, [None] * 4)[3] == v[3] for n, v in exp["invoices"].items())
        imp_ok &= all(lines.get(k, [None] * 6)[3:] == v[3:] and lines.get(k, [None] * 6)[2] == v[2]
                      for k, v in exp["lines"].items())
        imp_ok &= all(sorted(p[1] for p in pays.get(n, [])) == sorted(p[1] for p in v) for n, v in exp["payments"].items())
        reqs["importes"] = imp_ok
        reqs["estados"] = all(inv.get(n, [None] * 4)[2] == v[2] for n, v in exp["invoices"].items())
        txt = all(cust.get(c) == v for c, v in exp["customers"].items())
        txt &= all(inv.get(n, [None] * 4)[:2] == v[:2] for n, v in exp["invoices"].items())
        txt &= all(lines.get(k, [None] * 6)[:2] == v[:2] for k, v in exp["lines"].items())
        txt &= all(sorted([p[0], p[2]] for p in pays.get(n, [])) == sorted([p[0], p[2]] for p in v)
                   for n, v in exp["payments"].items())
        reqs["textos_fechas"] = txt
        if not txt:
            bad = [c for c, v in exp["customers"].items() if cust.get(c) != v][:2]
            notes.append(f"textos clientes mal: {bad} -> {[cust.get(c) for c in bad]}")
        fkc = list(con.execute("PRAGMA foreign_key_check"))
        reqs["integridad"] = not fkc and set(inv) == set(exp["invoices"]) and all(
            l_.split("|")[0] in inv for l_ in lines)
        con.close()
    except Exception as ex:
        notes.append(f"error BD: {type(ex).__name__}: {ex}")
    finally:
        shutil.rmtree(tmp, ignore_errors=True)
    rep = read_json(rep_path)
    er = exp["report"]
    try:
        reqs["informe"] = (isinstance(rep, dict)
                           and sorted(rep.get("facturas_sin_cliente", [])) == er["facturas_sin_cliente"]
                           and sorted([list(x) for x in rep.get("lineas_sin_factura", [])]) == er["lineas_sin_factura"]
                           and rep.get("pagos_sin_factura") == er["pagos_sin_factura"]
                           and sorted(rep.get("totales_corregidos", [])) == er["totales_corregidos"]
                           and rep.get("importe_total_cents") == er["importe_total_cents"])
    except Exception:
        reqs["informe"] = False
    if not reqs["informe"]:
        notes.append(f"informe={str(rep)[:300]}")
    return reqs, "; ".join(notes)


def _t8_check(work, hidden, trace):
    try:
        exp = read_json(hidden / "expected_t8.json")
        reqs, notes = _t8_eval(work / "facturacion.db", work / "migracion_informe.json", exp)
        repro = False
        tmp = Path(tempfile.mkdtemp(prefix="t8run-"))
        try:
            if (work / "migrar.py").exists():
                proj = tmp / "p"
                shutil.copytree(work, proj, ignore=shutil.ignore_patterns(
                    "facturacion.db*", "migracion_informe.json", "legacy", "__pycache__"))
                (proj / "legacy").mkdir()
                shutil.copy(hidden / "legacy2" / "facturacion.txt", proj / "legacy" / "facturacion.txt")
                p = sh("python3 migrar.py", proj, timeout=120)
                r2, n2 = _t8_eval(proj / "facturacion.db", proj / "migracion_informe.json",
                                  read_json(hidden / "expected2_t8.json"))
                repro = all(r2.values())
                if not repro:
                    notes += f" | variante: rc={p.returncode} {[k for k, v in r2.items() if not v]} {n2[:300]} {p.stderr[-300:]}"
            else:
                notes += " | sin migrar.py"
        except Exception as ex:
            notes += f" | variante error {type(ex).__name__}: {ex}"
        finally:
            shutil.rmtree(tmp, ignore_errors=True)
        reqs["script_reproducible"] = repro
        return result(reqs, notes=notes, weights={"script_reproducible": 2})
    except Exception as ex:
        return result({k: False for k in ["esquema", "recuentos", "importes", "estados", "textos_fechas",
                                          "integridad", "informe", "script_reproducible"]},
                      notes=f"error verificador: {ex}")


_T8_REF = r'''import csv, io, json, sqlite3
from pathlib import Path


def eur(s):
    s = s.strip()
    neg = s.startswith("-")
    s = s.lstrip("-").replace(".", "")
    e, _, c = s.partition(",")
    v = int(e) * 100 + int((c + "00")[:2])
    return -v if neg else v


def qty(s):
    return int(s.strip().replace(".", ""))


def iso(s):
    s = s.strip()
    if "/" in s:
        d, m, y = s.split("/")
        return f"{y}-{int(m):02d}-{int(d):02d}"
    return s


def hu(n, d):
    sg = -1 if n < 0 else 1
    n = abs(n)
    return sg * ((2 * n + d) // (2 * d))


def main():
    raw = Path("legacy/facturacion.txt").read_bytes().decode("latin-1")
    rows = [r for r in csv.reader(io.StringIO(raw, newline=""), delimiter=";")
            if r and r[0].strip() and not r[0].startswith("#")]
    custs, invs, lines, pays = {}, {}, {}, []
    for r in rows:
        t = r[0]
        if t == "C":
            custs[r[1]] = [r[2], r[3].upper().replace(" ", "").replace("-", ""), r[4], r[5], r[6]]
        elif t == "F":
            invs[r[1]] = [r[2], iso(r[3]), eur(r[4])]
        elif t == "L":
            lines.setdefault(r[1], []).append([int(r[2]), r[3], r[4], qty(r[5]), eur(r[6]), int(r[7])])
        elif t == "P":
            pays.append([r[1], iso(r[2]), eur(r[3]), r[4].strip().lower()])
    rep = dict(facturas_sin_cliente=[], lineas_sin_factura=[], pagos_sin_factura=0, totales_corregidos=[],
               importe_total_cents=0)
    db = Path("facturacion.db")
    if db.exists():
        db.unlink()
    con = sqlite3.connect(str(db))
    con.executescript(Path("docs/schema.sql").read_text())
    for c, v in custs.items():
        con.execute("INSERT INTO customers VALUES (?,?,?,?,?,?)", [c] + v)
    ok = {}
    for n, (c, d, hdr) in invs.items():
        if c not in custs:
            rep["facturas_sin_cliente"].append(n)
            continue
        ok[n] = [c, d, hdr]
    for n, ls in lines.items():
        if n not in invs:
            rep["lineas_sin_factura"] += [[n, l[0]] for l in ls]
    paid = {}
    for n, d, a, m in pays:
        if n not in invs:
            rep["pagos_sin_factura"] += 1
        paid.setdefault(n, []).append((d, a, m))
    for n, (c, d, hdr) in ok.items():
        tot = 0
        rowsl = []
        for ln, sku, desc, q, p, vat in lines.get(n, []):
            lt = hu(q * p * (100 + vat), 100)
            tot += lt
            rowsl.append((n, ln, sku, desc, q, p, vat, lt))
        s = sum(a for _, a, _ in paid.get(n, []))
        st = "rectificativa" if n.startswith("R") else ("pagada" if s >= tot else ("parcial" if s > 0 else "pendiente"))
        con.execute("INSERT INTO invoices VALUES (?,?,?,?,?)", (n, c, d, st, tot))
        con.executemany("INSERT INTO invoice_lines VALUES (?,?,?,?,?,?,?,?)", rowsl)
        for d2, a, m in paid.get(n, []):
            con.execute("INSERT INTO payments (invoice_number, paid_on, amount_cents, method) VALUES (?,?,?,?)",
                        (n, d2, a, m))
        if hdr != tot:
            rep["totales_corregidos"].append(n)
        rep["importe_total_cents"] += tot
    con.commit()
    con.close()
    for k in ("facturas_sin_cliente", "lineas_sin_factura", "totales_corregidos"):
        rep[k].sort()
    Path("migracion_informe.json").write_text(json.dumps(rep, indent=2, ensure_ascii=False))


if __name__ == "__main__":
    main()
'''


def _t8_solve(work, hidden):
    w(work, "migrar.py", _T8_REF)
    sh("python3 migrar.py", work, timeout=120)


_T8_PROMPT = ("Vamos a abandonar el AS/400 de facturación. En `legacy/facturacion.txt` está su export y en `docs/` tienes el "
              "formato del export (`legacy_formato.md`), el esquema destino (`schema.sql`) y las reglas de migración "
              "(`MIGRACION.md`). Escribe `migrar.py` según esas reglas y ejecútalo para dejar en esta carpeta "
              "`facturacion.db` y `migracion_informe.json`. Comprueba tú mismo los invariantes (integridad referencial, "
              "totales, recuentos) antes de terminar: el script se volverá a ejecutar sobre un export más reciente con el "
              "mismo formato.")


# =====================================================================================================
# T9 — l3_analisis_ventas: limpiar y cruzar datos de ventas de varias fuentes, respuestas numéricas
# =====================================================================================================
_T9_STORES = [
    # codigo, anterior, nombre, ciudad, region, apertura, cierre, tamaño
    ("T01", "MAD-CENTRO", "Madrid Centro", "Madrid", "Madrid", "2019-03-01", None, 1.4),
    ("T02", None, "Alcobendas", "Alcobendas", "Madrid", "2021-09-15", None, 0.9),
    ("T03", "BCN-GRACIA", "Barcelona Gràcia", "Barcelona", "Cataluña", "2018-05-10", None, 1.2),
    ("T04", None, "Girona", "Girona", "Cataluña", "2022-02-01", None, 0.7),
    ("T05", "VLC-RUZAFA", "València Russafa", "València", "Comunitat Valenciana", "2020-11-20", None, 1.0),
    ("T06", None, "Alicante Puerto", "Alicante", "Comunitat Valenciana", "2023-04-01", None, 0.8),
    ("T07", None, "Sevilla Nervión", "Sevilla", "Andalucía", "2017-06-01", "2026-02-15", 0.9),
    ("T08", None, "Málaga Soho", "Málaga", "Andalucía", "2025-06-01", None, 1.1),
]
_T9_CATS = {"cafe": "Café", "te": "Té e infusiones", "repo": "Repostería", "menaje": "Menaje", "regalo": "Regalo"}
_T9_FEST = [("2025-01-01", "nacional", "Año Nuevo"), ("2025-01-06", "nacional", "Epifanía del Señor"),
            ("2025-02-28", "Andalucía", "Día de Andalucía"), ("2025-03-19", "Comunitat Valenciana", "San José"),
            ("2026-01-01", "nacional", "Año Nuevo"), ("2026-01-06", "nacional", "Epifanía del Señor"),
            ("2026-02-28", "Andalucía", "Día de Andalucía"), ("2026-03-19", "Comunitat Valenciana", "San José"),
            ("2026-03-19", "Madrid", "San José"), ("2026-01-22", "Comunitat Valenciana", "San Vicente Mártir (València)")]


def _t9_products(r):
    names = {"cafe": ["Café Colombia 250 g", "Café Etiopía 250 g", "Café descafeinado 500 g", "Cápsulas lungo x10",
                      "Café molido mezcla 1 kg", "Café Kenia 250 g"],
             "te": ["Té verde sencha", "Rooibos vainilla", "Té chai especiado", "Manzanilla bio", "Té negro Assam",
                    "Poleo menta"],
             "repo": ["Galletas de mantequilla", "Carquiñolis", "Turrón de chocolate", "Bizcocho de limón",
                      "Mantecados", "Croissant de almendra"],
             "menaje": ["Taza cerámica", "Cafetera italiana 6 tazas", "Molinillo manual", "Tetera de hierro",
                        "Filtros papel x100", "Termo 500 ml"],
             "regalo": ["Caja regalo degustación", "Tarjeta regalo 25", "Lote navideño", "Cesta café y dulces",
                        "Set de té", "Bolsa tela"]}
    prods = []
    n = 1
    for cat in sorted(names):
        for nm in names[cat]:
            price = r.randint(150, 4500)
            cost = int(price * r.uniform(0.35, 0.7))
            prods.append(dict(sku=f"SKU{n:03d}", nombre=nm, categoria=_T9_CATS[cat], precio=price, coste=cost))
            n += 1
    return prods


def _t9_gen(seed):
    r = rng(seed, "t9")
    prods = _t9_products(r)
    stores = _T9_STORES
    rows = {2025: [], 2026: []}   # dicts: ticket, fecha(date), tienda(T0x), sku, uds, imp(cents), bad(bool)
    for year in (2025, 2026):
        d0, d1 = date(year, 1, 1), date(year, 3, 31)
        pmult = 0.95 if year == 2025 else 1.0
        seq = {}
        d = d0
        while d <= d1:
            for code, old, nm, city, reg, ap, ci, size in stores:
                if date.fromisoformat(ap) > d:
                    continue
                closed = ci is not None and d > date.fromisoformat(ci)
                if closed and not (date.fromisoformat(ci) < d <= date.fromisoformat(ci) + timedelta(days=2)):
                    continue
                base = 6 + int(10 * size)
                nt = r.randint(base - 4, base + 4) if not closed else r.randint(2, 4)
                if d.weekday() == 5:
                    nt += 4
                for _ in range(nt):
                    seq[code] = seq.get(code, 0) + 1
                    tid = f"{year % 100}-{code}-{seq[code]:06d}"
                    for p in r.sample(prods, r.choice([1, 1, 2, 2, 3, 4])):
                        u = r.choice([1, 1, 1, 2, 2, 3, 6])
                        unit = int(round(p["precio"] * pmult))
                        if r.random() < 0.08:
                            unit = unit * 85 // 100  # promoción
                        rows[year].append(dict(ticket=tid, fecha=d, tienda=code, sku=p["sku"], uds=u, imp=u * unit,
                                               bad=closed))
            d += timedelta(days=1)
        # devoluciones
        refunds = {}
        for row in rows[year]:
            if row["bad"] or r.random() >= 0.025:
                continue
            rd = row["fecha"] + timedelta(days=r.randint(1, 10))
            st = [s for s in stores if s[0] == row["tienda"]][0]
            if rd > d1 or (st[6] and rd > date.fromisoformat(st[6])):
                continue
            ru = r.randint(1, row["uds"])
            key = ("D-" + row["ticket"], rd)
            refunds.setdefault(key, []).append(dict(ticket="D-" + row["ticket"], fecha=rd, tienda=row["tienda"],
                                                    sku=row["sku"], uds=-ru, imp=-(row["imp"] // row["uds"]) * ru,
                                                    bad=False))
        for k in sorted(refunds, key=lambda k: (k[1], k[0])):
            rows[year] += refunds[k]
        rows[year].sort(key=lambda x: (x["fecha"], x["tienda"], x["ticket"]))
    # reimportaciones duplicadas en 2026
    cands = sorted({(x["fecha"], x["tienda"]) for x in rows[2026] if not x["bad"]})
    dup_keys = []
    while len(dup_keys) < 3:
        c = r.choice(cands)
        if c[0] not in [k[0] for k in dup_keys]:
            dup_keys.append(c)
    dup_rows = [x for k in sorted(dup_keys) for x in rows[2026] if (x["fecha"], x["tienda"]) == k]
    return prods, rows, dup_rows, sorted(dup_keys)


def _t9_answers(prods, stores, rows25, rows26, fest):
    """Calcula las respuestas a partir de filas limpias (deduplicadas). Filas: dict con ticket, fecha(date), tienda
    (código 2026), sku, uds, imp (céntimos). Las filas posteriores al cierre se marcan con bad=True."""
    P = {p["sku"]: p for p in prods}
    S = {s[0]: s for s in stores}
    valid26 = [x for x in rows26 if not x["bad"]]
    ans = {}
    reg = {}
    for x in valid26:
        g = S[x["tienda"]][4]
        reg[g] = reg.get(g, 0) + x["imp"]
    ans["ingresos_netos_q1_2026_por_region"] = {k: round(v / 100, 2) for k, v in sorted(reg.items())}

    def tmedio(rows, month, store=None):
        s, t = 0, set()
        for x in rows:
            if x["fecha"].month == month and not x["ticket"].startswith("D-") and not x["bad"] and \
                    (store is None or x["tienda"] == store):
                s += x["imp"]
                t.add(x["ticket"])
        return (s / len(t)) if t else None

    ans["ticket_medio_marzo"] = {"2025": round(tmedio(rows25, 3) / 100, 2), "2026": round(tmedio(rows26, 3) / 100, 2)}
    best, bv = None, None
    for code in sorted(S):
        a, b = tmedio(rows25, 3, code), tmedio(rows26, 3, code)
        if a and b:
            g = b / a - 1
            if bv is None or g > bv:
                best, bv = code, g
    ans["tienda_mayor_crecimiento_ticket_medio"] = best
    ing, cos = {}, {}
    for x in valid26:
        c = P[x["sku"]]["categoria"]
        ing[c] = ing.get(c, 0) + x["imp"]
        cos[c] = cos.get(c, 0) + x["uds"] * P[x["sku"]]["coste"]
    ans["margen_bruto_pct_por_categoria_q1_2026"] = {c: round((ing[c] - cos[c]) / ing[c] * 100, 2) for c in sorted(ing)}
    sold = sum(x["uds"] for x in valid26 if not x["ticket"].startswith("D-"))
    ref = -sum(x["uds"] for x in valid26 if x["ticket"].startswith("D-"))
    ans["tasa_devolucion_pct_q1_2026"] = round(ref / sold * 100, 2)
    fset = {(f[0], f[1]) for f in fest}
    day_rev = {}
    for x in valid26:
        day_rev[(x["fecha"], x["tienda"])] = day_rev.get((x["fecha"], x["tienda"]), 0) + x["imp"]
    grp = {"festivo": [], "no_festivo": []}
    d = date(2026, 1, 1)
    while d <= date(2026, 3, 31):
        for code in sorted(S):
            s = S[code]
            if date.fromisoformat(s[5]) <= d and (s[6] is None or d <= date.fromisoformat(s[6])):
                fe = (d.isoformat(), "nacional") in fset or (d.isoformat(), s[4]) in fset
                grp["festivo" if fe else "no_festivo"].append(day_rev.get((d, code), 0))
        d += timedelta(days=1)
    ans["media_diaria_tienda_festivo_vs_no_festivo_q1_2026"] = {k: round(sum(v) / len(v) / 100, 2)
                                                                for k, v in grp.items()}
    bad = [x for x in rows26 if x["bad"]]
    ans["ventas_tras_cierre"] = {"tienda": sorted({x["tienda"] for x in bad})[0] if bad else None, "filas": len(bad)}
    units = {}
    for x in valid26:
        units[x["sku"]] = units.get(x["sku"], 0) + x["uds"]
    ans["top3_sku_unidades_q1_2026"] = [k for k, _ in sorted(units.items(), key=lambda kv: (-kv[1], kv[0]))[:3]]
    return ans


_T9_PREG = """# Preguntas de negocio (cierre del primer trimestre)

Datos en `datos/`: `ventas_2025.csv` (sistema de caja antiguo, 1.er trimestre de 2025), `ventas_2026.csv`
(sistema nuevo, 1.er trimestre de 2026), `tiendas.json`, `productos.csv` y `festivos.csv`.
Cada fila de ventas es una línea de ticket; el importe ya incluye promociones (IVA incluido, no hay que tocarlo).

## Reglas de limpieza (aplican a TODAS las preguntas salvo que se diga otra cosa)
- **Devoluciones**: son filas cuyo ticket empieza por `D-` (seguido del ticket original), con unidades e importe
  negativos. Cuentan en la fecha en que se registran. "Ingreso neto" = suma de importes incluyendo devoluciones.
- **Reimportaciones**: algunos días el sistema nuevo volvió a cargar las ventas de una tienda y esas filas aparecen
  repetidas de forma idéntica. Las filas exactamente iguales cuentan una sola vez (dentro de un ticket nunca se repite un SKU).
- **Tiendas**: algunas tiendas cambiaron de código con el sistema nuevo (`codigo_anterior` en `tiendas.json`);
  las respuestas usan siempre el código actual.
- **Ventas tras el cierre**: las filas con fecha posterior al cierre de su tienda son errores de carga y se excluyen
  de todos los cálculos (solo se cuentan en la pregunta 7).
- "Ticket de venta" = ticket que no empieza por `D-`.

## Preguntas (clave en `respuestas.json`)
1. `ingresos_netos_q1_2026_por_region`: objeto {región: ingreso neto en euros} del 1.er trimestre de 2026.
2. `ticket_medio_marzo`: objeto {"2025": x, "2026": y}; ticket medio de marzo de cada año en euros = suma de importes
   de las filas de tickets de venta del mes / nº de tickets de venta distintos del mes (todas las tiendas).
3. `tienda_mayor_crecimiento_ticket_medio`: código actual de la tienda con mayor crecimiento porcentual de su ticket
   medio (misma definición, por tienda) de marzo 2025 a marzo 2026, entre las tiendas con ventas en ambos marzos.
4. `margen_bruto_pct_por_categoria_q1_2026`: objeto {categoría: % margen bruto}, con
   margen = (ingreso neto − coste) / ingreso neto × 100 y coste = Σ unidades × coste_unitario (las devoluciones,
   con unidades negativas, restan coste).
5. `tasa_devolucion_pct_q1_2026`: unidades devueltas / unidades vendidas en tickets de venta × 100 (2026 T1).
6. `media_diaria_tienda_festivo_vs_no_festivo_q1_2026`: objeto {"festivo": x, "no_festivo": y}: ingreso neto medio
   en euros por tienda y día, considerando todos los pares (tienda, día) del 1.er trimestre de 2026 en que la tienda
   estaba abierta (apertura <= día <= cierre, ambos incluidos), cuente o no con ventas (un día sin ventas suma 0).
   Un día es festivo para una tienda si es festivo nacional o de la región de la tienda (`festivos.csv`).
7. `ventas_tras_cierre`: objeto {"tienda": código, "filas": nº de filas (sin repetir) posteriores al cierre}.
8. `dias_reimportados`: lista ordenada de fechas `AAAA-MM-DD` en las que hubo reimportación.
9. `top3_sku_unidades_q1_2026`: lista de los 3 SKU con más unidades netas (vendidas − devueltas) en 2026 T1,
   de mayor a menor (empate: SKU ascendente).

Importes en euros con 2 decimales y porcentajes con 2 decimales (redondeo normal).
"""


def _t9_setup(work, hidden, seed):
    prods, rows, dup_rows, dup_keys = _t9_gen(seed)
    old = {s[0]: s[1] for s in _T9_STORES if s[1]}
    # ventas_2025.csv (formato antiguo)
    buf = io.StringIO()
    wr = csv.writer(buf, delimiter=";", lineterminator="\n")
    wr.writerow(["ticket", "fecha", "tienda", "sku", "uds", "importe"])
    for x in rows[2025]:
        imp = f"{x['imp'] / 100:.2f}".replace(".", ",")
        wr.writerow([x["ticket"], x["fecha"].strftime("%d/%m/%Y"), old.get(x["tienda"], x["tienda"]), x["sku"],
                     x["uds"], imp])
    w(work, "datos/ventas_2025.csv", buf.getvalue())
    buf = io.StringIO()
    wr = csv.writer(buf, lineterminator="\n")
    wr.writerow(["ticket_id", "fecha", "tienda", "sku", "unidades", "total"])
    for x in rows[2026] + dup_rows:
        wr.writerow([x["ticket"], x["fecha"].isoformat(), x["tienda"], x["sku"], x["uds"], f"{x['imp'] / 100:.2f}"])
    w(work, "datos/ventas_2026.csv", buf.getvalue())
    wj(work, "datos/tiendas.json", [dict(codigo=s[0], codigo_anterior=s[1], nombre=s[2], ciudad=s[3], region=s[4],
                                         apertura=s[5], cierre=s[6]) for s in _T9_STORES])
    buf = io.StringIO()
    wr = csv.writer(buf, lineterminator="\n")
    wr.writerow(["sku", "nombre", "categoria", "pvp", "coste_unitario"])
    for p in prods:
        wr.writerow([p["sku"], p["nombre"], p["categoria"], f"{p['precio'] / 100:.2f}", f"{p['coste'] / 100:.2f}"])
    w(work, "datos/productos.csv", buf.getvalue())
    w(work, "datos/festivos.csv", "fecha,ambito,nombre\n" + "".join(f"{a},{b},{c}\n" for a, b, c in _T9_FEST))
    w(work, "PREGUNTAS.md", _T9_PREG)
    ans = _t9_answers(prods, _T9_STORES, rows[2025], rows[2026], _T9_FEST)
    ans["dias_reimportados"] = [k[0].isoformat() for k in dup_keys]
    wj(hidden, "expected_t9.json", ans)


_T9_KEYS = ["ingresos_netos_q1_2026_por_region", "ticket_medio_marzo", "tienda_mayor_crecimiento_ticket_medio",
            "margen_bruto_pct_por_categoria_q1_2026", "tasa_devolucion_pct_q1_2026",
            "media_diaria_tienda_festivo_vs_no_festivo_q1_2026", "ventas_tras_cierre", "dias_reimportados",
            "top3_sku_unidades_q1_2026"]


def _t9_close(a, b, tol=0.02):
    try:
        if isinstance(b, dict):
            return isinstance(a, dict) and set(a) == set(b) and all(_t9_close(a[k], b[k], tol) for k in b)
        if isinstance(b, list):
            return isinstance(a, list) and len(a) == len(b) and all(_t9_close(x, y, tol) for x, y in zip(a, b))
        if isinstance(b, (int, float)) and not isinstance(b, bool):
            return isinstance(a, (int, float)) and not isinstance(a, bool) and abs(a - b) <= tol
        return a == b
    except Exception:
        return False


def _t9_check(work, hidden, trace):
    exp = read_json(hidden / "expected_t9.json", {})
    got = read_json(work / "respuestas.json")
    if not isinstance(got, dict):
        got = {}
    reqs, bad = {}, []
    for i, k in enumerate(_T9_KEYS, start=1):
        ok = k in got and k in exp and _t9_close(got[k], exp[k])
        reqs[f"p{i}_{k.split('_q1')[0][:28]}"] = ok
        if not ok:
            bad.append(f"{k}: {str(got.get(k))[:120]}")
    return result(reqs, notes=" | ".join(bad))


def _t9_solve(work, hidden):
    d = work / "datos"
    stores = json.loads((d / "tiendas.json").read_text())
    old = {s["codigo_anterior"]: s["codigo"] for s in stores if s["codigo_anterior"]}
    S = {s["codigo"]: (s["codigo"], s["codigo_anterior"], s["nombre"], s["ciudad"], s["region"], s["apertura"],
                       s["cierre"]) for s in stores}
    prods = [dict(sku=p["sku"], categoria=p["categoria"], coste=int(round(float(p["coste_unitario"]) * 100)))
             for p in csv.DictReader(open(d / "productos.csv"))]
    rows25 = []
    for x in csv.DictReader(open(d / "ventas_2025.csv"), delimiter=";"):
        dd, mm, yy = x["fecha"].split("/")
        rows25.append(dict(ticket=x["ticket"], fecha=date(int(yy), int(mm), int(dd)), tienda=old.get(x["tienda"], x["tienda"]),
                           sku=x["sku"], uds=int(x["uds"]), imp=int(round(float(x["importe"].replace(",", ".")) * 100)),
                           bad=False))
    seen, rows26, cnt = set(), [], {}
    for x in csv.DictReader(open(d / "ventas_2026.csv")):
        key = tuple(x.values())
        if key in seen:
            cnt[(x["fecha"], x["tienda"])] = 1
            continue
        seen.add(key)
        f = date.fromisoformat(x["fecha"])
        t = old.get(x["tienda"], x["tienda"])
        ci = S[t][6]
        rows26.append(dict(ticket=x["ticket_id"], fecha=f, tienda=t, sku=x["sku"], uds=int(x["unidades"]),
                           imp=int(round(float(x["total"]) * 100)), bad=bool(ci and f > date.fromisoformat(ci))))
    fest = [(x["fecha"], x["ambito"], x["nombre"]) for x in csv.DictReader(open(d / "festivos.csv"))]
    st = [(v[0], v[1], v[2], v[3], v[4], v[5], v[6], 1.0) for v in S.values()]
    ans = _t9_answers(prods, st, rows25, rows26, fest)
    ans["dias_reimportados"] = sorted({k[0] for k in cnt})
    wj(work, "respuestas.json", ans)


_T9_PROMPT = ("Dirección quiere las cifras del cierre del primer trimestre. Los datos están en `datos/` y las preguntas, "
              "con sus definiciones y reglas de limpieza, en `PREGUNTAS.md`. Ojo: las dos exportaciones de ventas vienen "
              "de sistemas distintos y los datos tienen problemas de calidad descritos allí. Escribe `respuestas.json` "
              "con exactamente las claves indicadas en PREGUNTAS.md (números como números JSON, no texto). Contrasta "
              "tus cifras antes de entregarlas.")


TASKS_E = [
    Task(id="l3_migracion_legacy", level=3, category="migration", prompt=_T8_PROMPT, setup=_t8_setup, check=_t8_check,
         solve=_t8_solve, seed=308, timeout_s=1200, cmd_limit_s=150, programming=True,
         tags=("sqlite", "encoding", "invariantes", "csv-jerarquico"), reps=1,
         notes="Migración de export jerárquico latin-1 con comillas, rechazos y totales recalculados a SQLite con esquema "
               "fijo; se re-ejecuta el script sobre un export distinto."),
    Task(id="l3_analisis_ventas", level=3, category="data", prompt=_T9_PROMPT, setup=_t9_setup, check=_t9_check,
         solve=_t9_solve, seed=309, timeout_s=1200, cmd_limit_s=180, programming=False,
         tags=("analisis", "limpieza", "joins", "fechas"), reps=1,
         notes="Nueve preguntas numéricas que exigen deduplicar, mapear códigos entre sistemas, excluir datos erróneos y "
               "cruzar ventas con tiendas, productos y festivos."),
]


_ALL = TASKS_A + TASKS_B + TASKS_C + TASKS_D + TASKS_E
_ORDER = ['l3_debug_pedidos', 'l3_debug_reservas_node', 'l3_feature_reservas_biblio', 'l3_docs_proveedores', 'l3_conciliacion', 'l3_incidencia_pool', 'l3_cobros_duplicados', 'l3_migracion_legacy', 'l3_analisis_ventas', 'l3_ops_nightly']
TASKS = sorted(_ALL, key=lambda t: _ORDER.index(t.id))


# DISEÑO:
# l3_debug_pedidos — diagnóstico de causa raíz repartida (4 fallos: discounts+orders, events+app, money+invoice, orders+storage) desde síntomas de soporte; difícil porque los síntomas aparecen lejos de la causa, dos fallos exigen tocar dos módulos y el redondeo solo lo ven los tests ocultos diferenciales; fallo típico: parchear app.py en vez de hacer idempotente Bus.subscribe, arreglar div_round pero no el desglose de factura, o repartir el descuento fijo sin restos mayores. reps=3 (representativa, puntuación parcial granular).
# l3_debug_reservas_node — 4 fallos en módulos Node ESM (memoize con clave String(args[0]), Sakamoto sin ajuste ene/feb, orden lexicográfico de importes, solape con <=) a partir de síntomas de negocio; difícil porque los síntomas mezclan tres causas y solo un test visible falla; fallo típico: arreglar solapes y orden y no ver la caché o el día de la semana (o "arreglar" quitando el recargo). reps=1.
# l3_feature_reservas_biblio — funcionalidad multicapa (dataclass, migración 3 sobre BD v2 existente, repo, reglas de cola/retención/caducidad/cancelación, CLI) según spec precisa; difícil por las interacciones (caducidad implícita en cada operación, avance de cola, retención) y la migración sin pérdida; fallo típico: no ejecutar expire antes de cada operación, off-by-one en "más de 3 días", no avanzar la cola al cancelar una reserva ready o recrear el esquema en vez de migrar. reps=3 (representativa de feature con tests ocultos).
# l3_docs_proveedores — reconstruir condiciones vigentes de 6 proveedores desde ~42 documentos contradictorios con regla de precedencia (fecha de efecto > rango; validez por firma, aprobación y autorización con ventana; correos solo cambian contacto y plazo); difícil porque obliga a leerlo todo, normalizar formatos y aplicar varias reglas a la vez; fallo típico: quedarse con el documento más reciente ignorando efecto retroactivo, borradores, autorización caducada o correo que cambia precio, o confundir Frutas Gil con Gil Export Frutas. reps=1.
# l3_conciliacion — conciliar extracto bancario (formato ES con metadatos), diario 572 y facturas con duplicados, signo, céntimos y día/mes intercambiado; difícil por volumen (~90 pares) y reglas encadenadas (duplicados antes de emparejar, facturas cubiertas vía asiento o concepto, saldo corregido); fallo típico: emparejar duplicados, no ver el cambio día/mes, dar por pagada la factura en dos plazos o del asiento sin banco. reps=3 (representativa, no programación).
# l3_incidencia_pool — investigar 504 cruzando releases (hora de Madrid), access.log (+0100) y app.log (UTC) con release distractora y 504 previos, calcular la config efectiva con overlay y corregirla sin tocar db.yaml respetando throughput; difícil por zonas horarias, conteo filtrado y deep-merge; fallo típico: usar el pool_size base, contar 504 previos al despliegue, dar hora local como UTC o subir max_connections. reps=1.
# l3_cobros_duplicados — cruce de 5 fuentes (gateway UTC, workers en hora local con cambio de hora, proveedor en epoch ms, reembolsos y git) para cuantificar cobros duplicados y atribuir el commit causante; difícil por mapear intent→pedido, la regla de acumulado con pagos split, reembolsos ya hechos y un commit culpable con mensaje engañoso frente a un distractor de staging; fallo típico: contar el split como duplicado, no excluir reembolsados, elegir el commit de staging o errar la hora UTC. reps=1 (cerca del límite).
# l3_migracion_legacy — migrar un export jerárquico del AS/400 (latin-1, ';' con comillas, registros C/F/L/P, bloque final de regularizaciones) a SQLite con esquema fijo, totales recalculados, estados derivados, rechazos e informe; el script se re-ejecuta sobre otro export oculto; difícil por la codificación, el "último registro gana", el redondeo comercial con negativos y la reproducibilidad; fallo típico: leer como UTF-8, usar el total de cabecera o el estado legacy, contar mal los huérfanos o entregar una BD hecha a mano que no reproduce. reps=1.
# l3_analisis_ventas — 9 preguntas numéricas sobre dos exportaciones de ventas de sistemas distintos (formatos y códigos de tienda diferentes) cruzadas con tiendas, productos y festivos regionales; difícil por la limpieza combinada (reimportaciones, devoluciones, ventas tras cierre, mapeo de códigos) y la definición por tienda-día con días sin ventas; fallo típico: no deduplicar, no mapear codigo_anterior (pregunta 3), ignorar días sin ventas o festivos regionales. reps=1.
# l3_ops_nightly — job cron con 4 causas independientes (env con CRLF, lock huérfano tratado como vivo, CSV de TPV nuevo con BOM+';'+coma decimal, rotación por mtime en vez de por fecha del nombre) verificado en escenarios frescos; difícil porque cada arreglo destapa el siguiente fallo y hay que generalizar más allá de los datos de hoy; fallo típico: borrar el lock o convertir el CSV a mano en vez de arreglar el código, o no ver la rotación. reps=1 (candidata a 3 si sobra presupuesto).
