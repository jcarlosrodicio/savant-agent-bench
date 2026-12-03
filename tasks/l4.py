"""Nivel 4: complejidad muy alta.

Tareas abiertas pero verificables que obligan a sostener objetivos, restricciones y decisiones durante una ejecución
larga: refactor transversal con compatibilidad, depuración con pistas falsas, proyecto desde una SPEC, análisis de
documentación extensa, datos sucios con reglas de resolución, entregable con muchas restricciones, cambio de estrategia
obligado, arreglo acoplado, forense de logs con relojes desfasados y migración de configuración.
"""
from __future__ import annotations

import csv
import io
import json
import math
import os
import re
import shutil
import signal
import subprocess
import sys
import tempfile
from datetime import date, datetime, timedelta, timezone
from decimal import Decimal, ROUND_HALF_UP
from pathlib import Path

from taskapi import Task, w, wj, sha, rng, result, read_json

# =====================================================================================================================
# Helpers comunes
# =====================================================================================================================


def _run(cmd, cwd, timeout=60, env=None, stdin_text=None):
    """Ejecuta `cmd` (lista) en su propio grupo de procesos y lo mata entero si se pasa de tiempo.
    Devuelve (returncode, stdout, stderr); returncode=None si hubo timeout o no se pudo lanzar."""
    try:
        p = subprocess.Popen(cmd, cwd=cwd, stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True,
                             stdin=subprocess.PIPE if stdin_text is not None else subprocess.DEVNULL,
                             env={**os.environ, "PYTHONDONTWRITEBYTECODE": "1", **(env or {})},
                             start_new_session=True)
    except Exception as e:  # noqa: BLE001
        return None, "", str(e)
    try:
        out, err = p.communicate(input=stdin_text, timeout=timeout)
        return p.returncode, out, err
    except subprocess.TimeoutExpired:
        try:
            os.killpg(p.pid, signal.SIGKILL)
        except Exception:  # noqa: BLE001
            pass
        try:
            p.communicate(timeout=5)
        except Exception:  # noqa: BLE001
            pass
        return None, "", "TIMEOUT"


_UT_RUNNER = r'''
import importlib.util, json, os, sys, unittest, warnings
sys.path.insert(0, os.environ["WORK"])
os.chdir(os.environ["WORK"])
spec = importlib.util.spec_from_file_location("hidden_tests", sys.argv[1])
m = importlib.util.module_from_spec(spec)
spec.loader.exec_module(m)
def flat(s):
    for t in s:
        if isinstance(t, unittest.TestSuite):
            yield from flat(t)
        else:
            yield t
out = {}
for t in flat(unittest.defaultTestLoader.loadTestsFromModule(m)):
    r = unittest.TestResult()
    t.run(r)
    out[t.id().split(".")[-1]] = bool(r.wasSuccessful() and not r.skipped)
    if not r.wasSuccessful():
        sys.stderr.write(t.id() + "\n" + "".join(x[1][-600:] for x in r.failures + r.errors) + "\n")
print("@@RESULT@@" + json.dumps(out))
'''


def _ut(work, test_path, timeout=180, env=None):
    """Ejecuta un archivo de tests unittest (oculto) contra `work`. Devuelve ({test: bool}, stderr)."""
    tmp = Path(tempfile.mkdtemp(prefix="l4ut-"))
    try:
        (tmp / "r.py").write_text(_UT_RUNNER)
        rc, out, err = _run([sys.executable, str(tmp / "r.py"), str(test_path)], cwd=str(work), timeout=timeout,
                            env={"WORK": str(work), **(env or {})})
        m = re.search(r"@@RESULT@@(.*)", out or "")
        return (json.loads(m.group(1)) if m else {}), (err or "")[-1500:]
    except Exception as e:  # noqa: BLE001
        return {}, str(e)
    finally:
        shutil.rmtree(tmp, ignore_errors=True)


def _grp(res: dict, prefix: str) -> bool:
    ks = [k for k in res if k.startswith(prefix)]
    return bool(ks) and all(res[k] for k in ks)


def _safe(names):
    """Decorador: si el check lanza, devuelve todos los requisitos en False (nunca propaga)."""
    def deco(fn):
        def inner(work, hidden, trace):
            try:
                return fn(Path(work), Path(hidden), trace)
            except Exception as e:  # noqa: BLE001
                return result({n: False for n in names}, notes=f"excepción en check: {type(e).__name__}: {e}")
        return inner
    return deco


def _write_tree(base, files: dict):
    for rel, txt in files.items():
        w(base, rel, txt)


def _d(x) -> Decimal:
    return x if isinstance(x, Decimal) else Decimal(str(x))


def _q2(x) -> Decimal:
    return _d(x).quantize(Decimal("0.01"), rounding=ROUND_HALF_UP)


def _read_csv(p):
    try:
        with open(p, newline="", encoding="utf-8") as f:
            return list(csv.DictReader(f))
    except Exception:  # noqa: BLE001
        return None


# =====================================================================================================================
# L4-1  Refactor transversal con compatibilidad hacia atrás (facturas)
# =====================================================================================================================

FAC_V1 = {
    "facturas/__init__.py": '''"""facturas: cálculo y formato de facturas. API pública estable: ver README.md."""
from .model import Line, Invoice
from .rates import VAT_RATES
from .calc import compute_totals, line_base
from .fmt import format_amount
from .io import load_invoice
from .legacy import calcular_total
from .report import summarize

__all__ = ["Line", "Invoice", "VAT_RATES", "compute_totals", "line_base", "format_amount", "load_invoice",
           "calcular_total", "summarize"]
__version__ = "1.4.2"
''',
    "facturas/model.py": '''from dataclasses import dataclass, field


@dataclass
class Line:
    sku: str
    qty: float
    unit_price: float
    vat: str = "general"          # categoría de IVA (clave de VAT_RATES)
    discount_pct: float = 0.0


@dataclass
class Invoice:
    number: str
    customer: str
    lines: list = field(default_factory=list)
    currency: str = "EUR"

    def add(self, sku, qty, unit_price, vat="general", discount_pct=0.0):
        self.lines.append(Line(sku, qty, unit_price, vat, discount_pct))
        return self
''',
    "facturas/rates.py": '''# Tipos de IVA vigentes (España peninsular), en porcentaje.
VAT_RATES = {"general": 21, "reducido": 10, "superreducido": 4, "exento": 0}
''',
    "facturas/calc.py": '''from .rates import VAT_RATES


def line_base(line):
    """Base imponible de una línea: cantidad x precio, menos el descuento (en %)."""
    return round(line.qty * line.unit_price * (1 - line.discount_pct / 100), 2)


def compute_totals(invoice):
    """Totales de una factura: {"base", "vat", "total", "by_rate": {categoria: cuota}}."""
    base = 0.0
    vat = 0.0
    by_rate = {}
    for ln in invoice.lines:
        b = line_base(ln)
        v = round(b * VAT_RATES[ln.vat] / 100, 2)
        base += b
        vat += v
        by_rate[ln.vat] = round(by_rate.get(ln.vat, 0.0) + v, 2)
    return {"base": round(base, 2), "vat": round(vat, 2), "total": round(base + vat, 2), "by_rate": by_rate}
''',
    "facturas/fmt.py": '''def format_amount(amount, currency="EUR"):
    """Formatea un importe para mostrarlo en facturas: 1234.5 -> "1.234,50 €"."""
    if currency != "EUR":
        raise ValueError(f"moneda no soportada: {currency}")
    s = f"{abs(amount):,.2f}"
    s = s.replace(",", "X").replace(".", ",").replace("X", ".")
    return ("-" if amount < 0 else "") + s + " €"
''',
    "facturas/io.py": '''import json

from .model import Invoice


def load_invoice(path):
    """Carga una factura desde JSON (ver examples/)."""
    with open(path, encoding="utf-8") as f:
        data = json.load(f)
    inv = Invoice(data["number"], data["customer"], currency=data.get("currency", "EUR"))
    for ln in data["lines"]:
        inv.add(ln["sku"], float(ln["qty"]), float(ln["unit_price"]), ln.get("vat", "general"),
                float(ln.get("discount_pct", 0)))
    return inv
''',
    "facturas/legacy.py": '''def calcular_total(lineas):
    """OBSOLETO (se mantiene por clientes antiguos): total con IVA de [(cantidad, precio, pct_iva), ...]."""
    total = 0.0
    for qty, price, pct in lineas:
        base = round(qty * price, 2)
        total += base + round(base * pct / 100, 2)
    return round(total, 2)
''',
    "facturas/report.py": '''from .calc import compute_totals


def summarize(invoices):
    """Resumen de un lote de facturas: {"count": n, "total": suma de totales}."""
    total = 0.0
    for inv in invoices:
        total += compute_totals(inv)["total"]
    return {"count": len(invoices), "total": round(total, 2)}
''',
    "facturas/__main__.py": '''import sys

from .calc import compute_totals
from .fmt import format_amount
from .io import load_invoice


def main(argv=None):
    argv = sys.argv[1:] if argv is None else argv
    if len(argv) != 2 or argv[0] != "resumen":
        print("uso: python3 -m facturas resumen FACTURA.json", file=sys.stderr)
        return 2
    inv = load_invoice(argv[1])
    t = compute_totals(inv)
    print(f"Factura {inv.number} ({inv.customer})")
    for cat in sorted(t["by_rate"]):
        print(f"  IVA {cat}: {format_amount(t['by_rate'][cat], inv.currency)}")
    print(f"Base: {format_amount(t['base'], inv.currency)}")
    print(f"IVA: {format_amount(t['vat'], inv.currency)}")
    print(f"Total: {format_amount(t['total'], inv.currency)}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
''',
    "examples/F-2026-0001.json": json.dumps({
        "number": "F-2026-0001", "customer": "Talleres Ruiz S.L.",
        "lines": [{"sku": "TOR-M8", "qty": 2, "unit_price": 10.0, "vat": "general"},
                  {"sku": "LIB-TEC", "qty": 1, "unit_price": 5.5, "vat": "reducido"},
                  {"sku": "PAN-1KG", "qty": 3, "unit_price": 1.2, "vat": "superreducido", "discount_pct": 10}]},
        indent=2, ensure_ascii=False) + "\n",
    "README.md": '''# facturas 1.4.2

Librería interna de cálculo de facturas. La usan **otros cuatro equipos** (ERP, tienda online, TPV y el servicio
de contabilidad), así que su API pública es un contrato.

## API pública (contrato de compatibilidad)

Es pública toda la API exportada en `facturas.__all__` y además los módulos `facturas.rates`, `facturas.calc`,
`facturas.fmt`, `facturas.legacy`, `facturas.report` y la CLI `python3 -m facturas resumen FACTURA.json`.

Política de compatibilidad (se comprueba con tests automáticos en el CI de los equipos cliente):

1. No se puede eliminar ni renombrar nada público (funciones, clases, constantes, atributos de las dataclasses).
2. Los parámetros existentes conservan **nombre, orden y valor por defecto**. Solo se pueden añadir parámetros
   nuevos **al final** y **con valor por defecto**. Hay clientes que construyen `Line` e `Invoice` posicionalmente
   y que llaman a las funciones con argumentos por nombre.
3. Los tipos de retorno no cambian: `compute_totals` devuelve un `dict` cuyos importes (`base`, `vat`, `total` y los
   valores de `by_rate`) son `float`; `line_base` y `calcular_total` devuelven `float`; `format_amount` devuelve `str`;
   `summarize` devuelve un `dict` con `count` (int) y `total` (float). Se pueden **añadir** claves nuevas a los dict.
4. `VAT_RATES` sigue existiendo (en `facturas` y en `facturas.rates`) con los tipos de España peninsular.
5. El formato en euros de `format_amount` y la salida de la CLI para facturas en EUR no cambian.
6. `calcular_total` está obsoleta pero sigue funcionando con su firma y entrada actuales (lista de tuplas).

## Uso

```python
from facturas import Invoice, compute_totals, format_amount
inv = Invoice("F-1", "Cliente").add("SKU", 2, 10.0).add("LIBRO", 1, 15.0, "reducido")
t = compute_totals(inv)
print(format_amount(t["total"]))
```

Tests: `python3 -m unittest discover -s tests`
''',
    "CAMBIO.md": '''# Cambio solicitado: facturas 2.0 (multimoneda, regímenes fiscales y redondeo exacto)

Ticket FAC-231. Contabilidad ha detectado descuadres de céntimos y los equipos de la tienda online necesitan facturar
en otras monedas y a clientes de Portugal y Canarias. **Sin romper la API pública** (ver README.md).

## Requisitos

R1. **Aritmética exacta**. Todos los cálculos internos se hacen con `decimal.Decimal` (convirtiendo las entradas con
    `Decimal(str(x))`), nunca con float. El redondeo es siempre **mitad hacia arriba** (`ROUND_HALF_UP`), no el
    redondeo bancario ni el de `round()` de float. Ejemplo: una línea de 1 x 2.675 EUR tiene base 2.68.

R2. **Cálculo**:
    - Base de línea = cantidad x precio x (1 - descuento/100), redondeada a las unidades menores de la moneda.
    - La cuota de impuesto se calcula **por categoría**: se suman las bases (ya redondeadas) de todas las líneas de
      la misma categoría y se aplica el tipo a esa suma, redondeando una sola vez por categoría.
      `by_rate[categoria]` es esa cuota. `vat` = suma de cuotas. `base` = suma de bases. `total` = base + vat.
    - `line_base(line, ...)` aplica la misma regla que la base de línea (por defecto en EUR).

R3. **Monedas**: `Invoice.currency` admite `EUR`, `USD` (2 decimales), `JPY` (0 decimales) y `KWD` (3 decimales).
    Todos los importes se redondean a los decimales de la moneda. Una moneda distinta de esas cuatro hace que
    `compute_totals` y `format_amount` lancen `ValueError`.

R4. **Formato** (`format_amount`), con separador de miles y redondeo mitad hacia arriba:
    - EUR: `1.234,56 €` (sin cambios), negativo `-1.234,56 €`.
    - USD: `$1,234.56`, negativo `-$1,234.56`.
    - JPY: `¥1,235`, negativo `-¥1,235`.
    - KWD: `1,234.568 KWD`, negativo `-1,234.568 KWD`.
    Debe aceptar `int`, `float` y `Decimal`. La CLI usa este formato con la moneda de la factura.

R5. **Regímenes fiscales**: `Invoice` tiene un nuevo campo `regime` (por defecto `"ES"`). Tipos (%) por régimen:
    - `ES`: general 21, reducido 10, superreducido 4, exento 0
    - `PT`: general 23, intermedio 13, reducido 6, exento 0
    - `IC` (IGIC Canarias): general 7, reducido 3, cero 0, exento 0
    Expón la tabla como `facturas.rates.REGIMES` y una función `facturas.rates.get_rates(regime)` que devuelve el
    dict de tipos (o lanza `ValueError` si el régimen no existe). Una línea con una categoría que no existe en el
    régimen de su factura hace que `compute_totals` lance `ValueError`. `load_invoice` lee `"regime"` del JSON si
    está (por defecto ES).

R6. **API exacta nueva**: `facturas.compute_totals_exact(invoice)` (exportada en `__all__`) devuelve la misma
    estructura que `compute_totals` pero con valores `Decimal` cuantizados a los decimales de la moneda
    (p. ej. `Decimal("12.30")` en EUR, `Decimal("1211")` en JPY). Tanto esta como `compute_totals` incluyen además la
    clave `"currency"` con el código de moneda.

R7. **Legacy**: `calcular_total` emite `DeprecationWarning` en cada llamada y calcula con las reglas nuevas (EUR,
    cuota agrupada por porcentaje de IVA, redondeo mitad hacia arriba).

R8. **Resumen**: `summarize(invoices)` sigue devolviendo `count` y `total`, pero `total` es la suma de los totales de
    las facturas **en EUR** únicamente (sumados de forma exacta). Añade `by_currency`: `{moneda: suma de totales}`
    (float) para cada moneda presente en el lote.
''',
    "tests/__init__.py": "",
    "tests/test_compat.py": '''import os
import subprocess
import sys
import unittest

from facturas import Invoice, Line, VAT_RATES, calcular_total, compute_totals, format_amount, summarize


def sample():
    inv = Invoice("F-2026-0001", "Talleres Ruiz S.L.")
    inv.add("TOR-M8", 2, 10.0, "general").add("LIB-TEC", 1, 5.5, "reducido")
    inv.add("PAN-1KG", 3, 1.2, "superreducido", 10)
    return inv


class TestCompat(unittest.TestCase):
    def test_totals(self):
        t = compute_totals(sample())
        self.assertEqual(t["base"], 28.74)
        self.assertEqual(t["vat"], 4.88)
        self.assertEqual(t["total"], 33.62)
        self.assertEqual(t["by_rate"], {"general": 4.2, "reducido": 0.55, "superreducido": 0.13})

    def test_positional(self):
        inv = Invoice("F-9", "X", [Line("A", 1, 100.0, "reducido", 50)], "EUR")
        self.assertEqual(compute_totals(inv)["total"], 55.0)

    def test_format_eur(self):
        self.assertEqual(format_amount(1234.5), "1.234,50 €")
        self.assertEqual(format_amount(-7), "-7,00 €")
        self.assertEqual(format_amount(1000000, currency="EUR"), "1.000.000,00 €")

    def test_vat_rates(self):
        self.assertEqual(VAT_RATES["general"], 21)
        self.assertEqual(VAT_RATES["superreducido"], 4)

    def test_legacy(self):
        self.assertEqual(calcular_total([(2, 10.0, 21), (1, 5.0, 10)]), 29.7)

    def test_summarize(self):
        s = summarize([sample(), sample()])
        self.assertEqual(s["count"], 2)
        self.assertEqual(s["total"], 67.24)

    def test_cli(self):
        root = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
        out = subprocess.run([sys.executable, "-m", "facturas", "resumen", "examples/F-2026-0001.json"],
                             cwd=root, capture_output=True, text=True).stdout
        self.assertEqual(out, "Factura F-2026-0001 (Talleres Ruiz S.L.)\\n  IVA general: 4,20 €\\n"
                              "  IVA reducido: 0,55 €\\n  IVA superreducido: 0,13 €\\nBase: 28,74 €\\n"
                              "IVA: 4,88 €\\nTotal: 33,62 €\\n")


if __name__ == "__main__":
    unittest.main()
''',
    "tests/test_nuevo.py": '''import unittest

from facturas import Invoice, Line, compute_totals, format_amount, line_base


class TestNuevo(unittest.TestCase):
    def test_half_up(self):
        self.assertEqual(line_base(Line("X", 1, 2.675)), 2.68)

    def test_jpy(self):
        inv = Invoice("F-JP-1", "Tanaka KK", currency="JPY").add("A", 3, 333.5)
        self.assertEqual(compute_totals(inv)["total"], 1211.0)
        self.assertEqual(format_amount(1211, "JPY"), "¥1,211")


if __name__ == "__main__":
    unittest.main()
''',
}

FAC_V2 = {
    "facturas/__init__.py": '''"""facturas: cálculo y formato de facturas. API pública estable: ver README.md."""
from .model import Line, Invoice
from .rates import VAT_RATES
from .calc import compute_totals, compute_totals_exact, line_base
from .fmt import format_amount
from .io import load_invoice
from .legacy import calcular_total
from .report import summarize

__all__ = ["Line", "Invoice", "VAT_RATES", "compute_totals", "line_base", "format_amount", "load_invoice",
           "calcular_total", "summarize", "compute_totals_exact"]
__version__ = "2.0.0"
''',
    "facturas/money.py": '''from decimal import Decimal, ROUND_HALF_UP

MINOR_UNITS = {"EUR": 2, "USD": 2, "JPY": 0, "KWD": 3}


def minor_units(currency):
    if currency not in MINOR_UNITS:
        raise ValueError(f"moneda no soportada: {currency}")
    return MINOR_UNITS[currency]


def D(x):
    return x if isinstance(x, Decimal) else Decimal(str(x))


def q(x, currency):
    return D(x).quantize(Decimal(1).scaleb(-minor_units(currency)), rounding=ROUND_HALF_UP)
''',
    "facturas/model.py": '''from dataclasses import dataclass, field


@dataclass
class Line:
    sku: str
    qty: float
    unit_price: float
    vat: str = "general"          # categoría de impuesto (clave del régimen de la factura)
    discount_pct: float = 0.0


@dataclass
class Invoice:
    number: str
    customer: str
    lines: list = field(default_factory=list)
    currency: str = "EUR"
    regime: str = "ES"

    def add(self, sku, qty, unit_price, vat="general", discount_pct=0.0):
        self.lines.append(Line(sku, qty, unit_price, vat, discount_pct))
        return self
''',
    "facturas/rates.py": '''REGIMES = {
    "ES": {"general": 21, "reducido": 10, "superreducido": 4, "exento": 0},
    "PT": {"general": 23, "intermedio": 13, "reducido": 6, "exento": 0},
    "IC": {"general": 7, "reducido": 3, "cero": 0, "exento": 0},
}

# Compatibilidad: tipos de España peninsular.
VAT_RATES = REGIMES["ES"]


def get_rates(regime="ES"):
    if regime not in REGIMES:
        raise ValueError(f"régimen desconocido: {regime}")
    return REGIMES[regime]
''',
    "facturas/calc.py": '''from decimal import Decimal

from .money import D, q
from .rates import get_rates


def _line_base(line, currency):
    return q(D(line.qty) * D(line.unit_price) * (1 - D(line.discount_pct) / 100), currency)


def line_base(line, currency="EUR"):
    """Base imponible de una línea: cantidad x precio, menos el descuento (en %)."""
    return float(_line_base(line, currency))


def compute_totals_exact(invoice):
    cur = invoice.currency
    rates = get_rates(getattr(invoice, "regime", "ES"))
    groups = {}
    base = Decimal(0)
    for ln in invoice.lines:
        if ln.vat not in rates:
            raise ValueError(f"categoría {ln.vat!r} no existe en el régimen {invoice.regime}")
        b = _line_base(ln, cur)
        groups[ln.vat] = groups.get(ln.vat, Decimal(0)) + b
        base += b
    by_rate = {k: q(v * D(rates[k]) / 100, cur) for k, v in groups.items()}
    vat = sum(by_rate.values(), Decimal(0))
    return {"base": q(base, cur), "vat": q(vat, cur), "total": q(base + vat, cur), "by_rate": by_rate,
            "currency": cur}


def compute_totals(invoice):
    """Totales de una factura: {"base", "vat", "total", "by_rate": {categoria: cuota}, "currency"}."""
    e = compute_totals_exact(invoice)
    return {"base": float(e["base"]), "vat": float(e["vat"]), "total": float(e["total"]),
            "by_rate": {k: float(v) for k, v in e["by_rate"].items()}, "currency": e["currency"]}
''',
    "facturas/fmt.py": '''from .money import minor_units, q


def format_amount(amount, currency="EUR"):
    """Formatea un importe: EUR "1.234,56 €", USD "$1,234.56", JPY "¥1,235", KWD "1,234.568 KWD"."""
    v = q(amount, currency)
    neg = v < 0
    s = format(abs(v), f",.{minor_units(currency)}f")
    if currency == "EUR":
        s = s.replace(",", "X").replace(".", ",").replace("X", ".") + " €"
    elif currency == "USD":
        s = "$" + s
    elif currency == "JPY":
        s = "¥" + s
    else:
        s = s + " " + currency
    return ("-" if neg else "") + s
''',
    "facturas/io.py": '''import json

from .model import Invoice


def load_invoice(path):
    """Carga una factura desde JSON (ver examples/)."""
    with open(path, encoding="utf-8") as f:
        data = json.load(f)
    inv = Invoice(data["number"], data["customer"], currency=data.get("currency", "EUR"),
                  regime=data.get("regime", "ES"))
    for ln in data["lines"]:
        inv.add(ln["sku"], float(ln["qty"]), float(ln["unit_price"]), ln.get("vat", "general"),
                float(ln.get("discount_pct", 0)))
    return inv
''',
    "facturas/legacy.py": '''import warnings
from decimal import Decimal

from .money import D, q


def calcular_total(lineas):
    """OBSOLETO (se mantiene por clientes antiguos): total con IVA de [(cantidad, precio, pct_iva), ...]."""
    warnings.warn("calcular_total está obsoleta; usa compute_totals", DeprecationWarning, stacklevel=2)
    groups = {}
    base = Decimal(0)
    for qty, price, pct in lineas:
        b = q(D(qty) * D(price), "EUR")
        groups[D(pct)] = groups.get(D(pct), Decimal(0)) + b
        base += b
    vat = sum((q(v * p / 100, "EUR") for p, v in groups.items()), Decimal(0))
    return float(q(base + vat, "EUR"))
''',
    "facturas/report.py": '''from decimal import Decimal

from .calc import compute_totals_exact


def summarize(invoices):
    """Resumen de un lote: {"count", "total" (solo EUR), "by_currency": {moneda: suma}}."""
    by = {}
    for inv in invoices:
        t = compute_totals_exact(inv)
        by[t["currency"]] = by.get(t["currency"], Decimal(0)) + t["total"]
    return {"count": len(invoices), "total": float(by.get("EUR", Decimal(0))),
            "by_currency": {k: float(v) for k, v in by.items()}}
''',
}

FAC_HIDDEN_TESTS = r'''
import inspect, json, os, subprocess, sys, tempfile, unittest, warnings
from decimal import Decimal

W = os.environ["WORK"]


def F():
    import facturas
    return facturas


def sample():
    f = F()
    inv = f.Invoice("F-2026-0001", "Talleres Ruiz S.L.")
    inv.add("TOR-M8", 2, 10.0, "general").add("LIB-TEC", 1, 5.5, "reducido")
    inv.add("PAN-1KG", 3, 1.2, "superreducido", 10)
    return inv


def params(obj):
    return list(inspect.signature(obj).parameters.values())


def cli(data):
    d = tempfile.mkdtemp()
    p = os.path.join(d, "f.json")
    with open(p, "w") as fh:
        json.dump(data, fh)
    return subprocess.run([sys.executable, "-m", "facturas", "resumen", p], cwd=W, capture_output=True,
                          text=True, timeout=60).stdout


class T(unittest.TestCase):
    # ---------------------------------------------------------------- compatibilidad de API
    def test_compat_api_signatures(self):
        f = F()
        import facturas.calc, facturas.fmt, facturas.legacy, facturas.report, facturas.io
        old = {
            f.Line: ["sku", "qty", "unit_price", "vat", "discount_pct"],
            f.Invoice: ["number", "customer", "lines", "currency"],
            facturas.calc.compute_totals: ["invoice"],
            facturas.calc.line_base: ["line"],
            facturas.fmt.format_amount: ["amount", "currency"],
            facturas.io.load_invoice: ["path"],
            facturas.legacy.calcular_total: ["lineas"],
            facturas.report.summarize: ["invoices"],
            f.Invoice.add: ["self", "sku", "qty", "unit_price", "vat", "discount_pct"],
        }
        for obj, names in old.items():
            ps = params(obj)
            self.assertEqual([p.name for p in ps[:len(names)]], names, obj)
            for p in ps[len(names):]:
                self.assertTrue(p.default is not inspect.Parameter.empty or p.kind in (p.VAR_KEYWORD, p.VAR_POSITIONAL), (obj, p))
        self.assertEqual(params(f.Line)[3].default, "general")
        self.assertEqual(params(f.fmt.format_amount)[1].default, "EUR")
        self.assertEqual(params(f.Invoice)[3].default, "EUR")

    def test_compat_api_exports(self):
        f = F()
        for n in ["Line", "Invoice", "VAT_RATES", "compute_totals", "line_base", "format_amount", "load_invoice",
                  "calcular_total", "summarize"]:
            self.assertIn(n, f.__all__)
            self.assertTrue(hasattr(f, n))
        ns = {}
        exec("from facturas import *", ns)
        self.assertIn("compute_totals", ns)
        import facturas.rates
        es = {"general": 21, "reducido": 10, "superreducido": 4, "exento": 0}
        self.assertEqual(dict(f.VAT_RATES), es)
        self.assertEqual(dict(facturas.rates.VAT_RATES), es)

    def test_compat_api_positional(self):
        f = F()
        ln = f.Line("A", 2, 10.0, "reducido", 5)
        self.assertEqual((ln.sku, ln.qty, ln.unit_price, ln.vat, ln.discount_pct), ("A", 2, 10.0, "reducido", 5))
        inv = f.Invoice("F1", "C", [ln], "EUR")
        self.assertIs(inv.add("B", 1, 1.0), inv)
        self.assertEqual(inv.currency, "EUR")
        self.assertEqual(f.Invoice("F2", "C").lines, [])

    # ---------------------------------------------------------------- compatibilidad de comportamiento
    def test_compat_beh_types(self):
        f = F()
        t = f.compute_totals(sample())
        for k in ("base", "vat", "total"):
            self.assertIs(type(t[k]), float)
        self.assertTrue(all(type(v) is float for v in t["by_rate"].values()))
        self.assertEqual((t["base"], t["vat"], t["total"]), (28.74, 4.88, 33.62))
        self.assertIs(type(f.line_base(f.Line("X", 1, 3))), float)
        self.assertEqual(f.compute_totals(f.Invoice("V", "C")), {**f.compute_totals(f.Invoice("V", "C")),
                                                                 "base": 0.0, "vat": 0.0, "total": 0.0, "by_rate": {}})

    def test_compat_beh_format_eur(self):
        f = F()
        self.assertEqual(f.format_amount(1234.5), "1.234,50 €")
        self.assertEqual(f.format_amount(-0.5), "-0,50 €")
        self.assertEqual(f.format_amount(0), "0,00 €")
        self.assertEqual(f.format_amount(999.999), "1.000,00 €")
        self.assertEqual(f.format_amount(amount=12, currency="EUR"), "12,00 €")
        self.assertEqual(f.format_amount(Decimal("1234567.891")), "1.234.567,89 €")

    def test_compat_beh_legacy(self):
        f = F()
        with warnings.catch_warnings():
            warnings.simplefilter("ignore")
            self.assertEqual(f.calcular_total([(2, 10.0, 21), (1, 5.0, 10)]), 29.7)
            self.assertEqual(f.calcular_total([]), 0.0)
            self.assertIs(type(f.calcular_total([(1, 1, 21)])), float)

    def test_compat_beh_cli_eur(self):
        out = cli({"number": "F-7", "customer": "Bar Pepe", "lines": [
            {"sku": "A", "qty": 4, "unit_price": 250.25, "vat": "general"},
            {"sku": "B", "qty": 1, "unit_price": 8.0, "vat": "exento"}]})
        self.assertEqual(out, "Factura F-7 (Bar Pepe)\n  IVA exento: 0,00 €\n  IVA general: 210,21 €\n"
                              "Base: 1.009,00 €\nIVA: 210,21 €\nTotal: 1.219,21 €\n")

    def test_compat_beh_summary(self):
        f = F()
        s = f.summarize([sample(), sample(), sample()])
        self.assertEqual((s["count"], s["total"]), (3, 100.86))
        self.assertIs(type(s["total"]), float)
        self.assertEqual(f.summarize([])["count"], 0)

    # ---------------------------------------------------------------- redondeo nuevo
    def test_new_round_halfup(self):
        f = F()
        self.assertEqual(f.line_base(f.Line("X", 1, 2.675)), 2.68)
        self.assertEqual(f.line_base(f.Line("X", 1, 1.005)), 1.01)
        self.assertEqual(f.format_amount(2.675), "2,68 €")
        self.assertEqual(f.format_amount(0.125, "USD"), "$0.13")
        self.assertEqual(f.line_base(f.Line("X", 3, 0.335, "general", 50)), 0.5)

    def test_new_round_grouped(self):
        f = F()
        inv = f.Invoice("G", "C").add("a", 1, 1.25, "reducido").add("b", 1, 1.25, "reducido").add("c", 1, 1.25, "reducido")
        t = f.compute_totals(inv)
        self.assertEqual((t["base"], t["vat"], t["total"]), (3.75, 0.38, 4.13))
        self.assertEqual(t["by_rate"], {"reducido": 0.38})
        inv2 = f.Invoice("G2", "C").add("a", 1, 0.05, "general").add("b", 1, 0.05, "general").add("c", 1, 0.03, "general")
        self.assertEqual(f.compute_totals(inv2)["vat"], 0.03)

    def test_new_round_legacy(self):
        f = F()
        with warnings.catch_warnings(record=True) as ws:
            warnings.simplefilter("always")
            self.assertEqual(f.calcular_total([(1, 1.25, 10)] * 3), 4.13)
            self.assertTrue(any(issubclass(x.category, DeprecationWarning) for x in ws))

    # ---------------------------------------------------------------- monedas
    def test_new_cur_jpy(self):
        f = F()
        inv = f.Invoice("J", "Tanaka KK", currency="JPY").add("A", 3, 333.5)
        t = f.compute_totals(inv)
        self.assertEqual((t["base"], t["vat"], t["total"]), (1001.0, 210.0, 1211.0))
        self.assertEqual(f.format_amount(1234.5, "JPY"), "¥1,235")
        self.assertEqual(f.format_amount(-5, "JPY"), "-¥5")
        self.assertEqual(f.line_base(f.Line("X", 1, 99.5), "JPY"), 100.0)

    def test_new_cur_kwd(self):
        f = F()
        inv = f.Invoice("K", "Al Sabah", [], "KWD").add("B", 2, 1.2345).add("C", 1, 10.0005)
        t = f.compute_totals(inv)
        self.assertEqual((t["base"], t["vat"], t["total"]), (12.47, 2.619, 15.089))
        self.assertEqual(f.format_amount(1234.5678, "KWD"), "1,234.568 KWD")
        self.assertEqual(f.format_amount(-1000, "KWD"), "-1,000.000 KWD")

    def test_new_cur_usd(self):
        f = F()
        self.assertEqual(f.format_amount(-1234.5, "USD"), "-$1,234.50")
        self.assertEqual(f.format_amount(Decimal("1000000"), "USD"), "$1,000,000.00")
        self.assertEqual(f.compute_totals(f.Invoice("U", "Acme", currency="USD").add("A", 1, 19.99))["currency"], "USD")

    def test_new_cur_unknown(self):
        f = F()
        with self.assertRaises(ValueError):
            f.compute_totals(f.Invoice("X", "C", currency="GBP").add("A", 1, 1.0))
        with self.assertRaises(ValueError):
            f.format_amount(1, "GBP")

    def test_new_cur_cli_jpy(self):
        out = cli({"number": "F-JP-9", "customer": "Sato", "currency": "JPY",
                   "lines": [{"sku": "A", "qty": 3, "unit_price": 333.5}]})
        self.assertEqual(out, "Factura F-JP-9 (Sato)\n  IVA general: ¥210\nBase: ¥1,001\nIVA: ¥210\nTotal: ¥1,211\n")

    # ---------------------------------------------------------------- regímenes
    def test_new_regime_pt_ic(self):
        f = F()
        import facturas.rates as r
        self.assertEqual(r.get_rates("PT")["intermedio"], 13)
        self.assertEqual(r.REGIMES["IC"]["general"], 7)
        inv = f.Invoice("P", "Lda", regime="PT").add("a", 1, 100, "general").add("b", 1, 50, "intermedio").add("c", 1, 10, "reducido")
        t = f.compute_totals(inv)
        self.assertEqual((t["base"], t["vat"], t["total"]), (160.0, 30.1, 190.1))
        ic = f.Invoice("C", "SL", regime="IC").add("a", 1, 100, "general").add("b", 2, 50, "cero")
        self.assertEqual(f.compute_totals(ic)["vat"], 7.0)
        self.assertEqual(f.compute_totals(ic)["by_rate"], {"general": 7.0, "cero": 0.0})

    def test_new_regime_errors(self):
        f = F()
        import facturas.rates as r
        with self.assertRaises(ValueError):
            r.get_rates("FR")
        with self.assertRaises(ValueError):
            f.compute_totals(f.Invoice("P", "Lda", regime="PT").add("a", 1, 100, "superreducido"))

    def test_new_regime_load(self):
        f = F()
        d = tempfile.mkdtemp()
        p = os.path.join(d, "f.json")
        with open(p, "w") as fh:
            json.dump({"number": "P-1", "customer": "Lda", "regime": "PT", "currency": "EUR",
                       "lines": [{"sku": "a", "qty": 2, "unit_price": "19.99", "vat": "intermedio"}]}, fh)
        inv = f.load_invoice(p)
        self.assertEqual(inv.regime, "PT")
        self.assertEqual(f.compute_totals(inv)["total"], 45.18)

    # ---------------------------------------------------------------- API exacta y resumen
    def test_new_exact_decimal(self):
        f = F()
        self.assertIn("compute_totals_exact", f.__all__)
        inv = f.Invoice("G", "C").add("a", 3, 1.25, "reducido")
        e = f.compute_totals_exact(inv)
        self.assertEqual(e["base"], Decimal("3.75"))
        self.assertEqual(e["vat"], Decimal("0.38"))
        self.assertIsInstance(e["total"], Decimal)
        self.assertEqual(e["total"].as_tuple().exponent, -2)
        self.assertEqual(e["by_rate"]["reducido"].as_tuple().exponent, -2)
        self.assertEqual(e["currency"], "EUR")
        j = f.compute_totals_exact(f.Invoice("J", "T", currency="JPY").add("A", 3, 333.5))
        self.assertEqual(str(j["total"]), "1211")
        k = f.compute_totals_exact(f.Invoice("K", "T", currency="KWD").add("A", 1, 2))
        self.assertEqual(str(k["base"]), "2.000")
        self.assertEqual(f.compute_totals(inv)["currency"], "EUR")

    def test_new_exact_summary(self):
        f = F()
        g = f.Invoice("G", "C").add("a", 3, 1.25, "reducido")
        j = f.Invoice("J", "T", currency="JPY").add("A", 3, 333.5)
        s = f.summarize([sample(), j, g, j])
        self.assertEqual((s["count"], s["total"]), (4, 37.75))
        self.assertEqual(s["by_currency"], {"EUR": 37.75, "JPY": 2422.0})
        self.assertEqual(f.summarize([j])["total"], 0.0)
'''


def _fac_setup(work, hidden, seed):
    _write_tree(work, FAC_V1)
    w(hidden, "test_facturas_hidden.py", FAC_HIDDEN_TESTS)
    wj(hidden, "meta.json", {"compat_sha": sha(work / "tests/test_compat.py")})


_FAC_REQS = ["compat_api", "compat_comportamiento", "redondeo_exacto", "multimoneda", "regimenes",
             "api_exacta_y_resumen", "tests_visibles", "tests_compat_intactos"]


@_safe(_FAC_REQS)
def _fac_check(work, hidden, trace):
    meta = read_json(hidden / "meta.json", {})
    res, err = _ut(work, hidden / "test_facturas_hidden.py", timeout=240)
    rc, out, verr = _run([sys.executable, "-m", "unittest", "discover", "-s", "tests"], cwd=str(work), timeout=180)
    tp = work / "tests/test_compat.py"
    reqs = {
        "compat_api": _grp(res, "test_compat_api"),
        "compat_comportamiento": _grp(res, "test_compat_beh"),
        "redondeo_exacto": _grp(res, "test_new_round"),
        "multimoneda": _grp(res, "test_new_cur"),
        "regimenes": _grp(res, "test_new_regime"),
        "api_exacta_y_resumen": _grp(res, "test_new_exact"),
        "tests_visibles": rc == 0,
        "tests_compat_intactos": tp.exists() and sha(tp) == meta.get("compat_sha"),
    }
    failed = [k for k, v in res.items() if not v]
    return result(reqs, notes=f"tests ocultos fallidos={failed} | {err[-700:]} | visibles rc={rc} {verr[-300:]}",
                  weights={"compat_api": 2, "compat_comportamiento": 2, "tests_compat_intactos": 0.5})


def _fac_solve(work, hidden):
    _write_tree(work, FAC_V2)


FAC_PROMPT = """En este directorio está `facturas`, una librería de facturación que usan otros cuatro equipos.
Implementa todos los requisitos de `CAMBIO.md` (multimoneda, regímenes fiscales, aritmética exacta, API nueva)
respetando la política de compatibilidad de la API pública descrita en `README.md`.

Condiciones:
- `python3 -m unittest discover -s tests` debe pasar entero. No modifiques `tests/test_compat.py`.
- Además de los tests visibles hay tests ocultos más amplios: unos comprueban que la API pública sigue siendo
  compatible hacia atrás (firmas, exportaciones, tipos de retorno, formato EUR, CLI, función obsoleta) y otros cada
  requisito de CAMBIO.md (incluidos casos de redondeo y monedas que no aparecen en los tests visibles).
- Revisa todos los módulos del paquete: el cambio afecta a varios a la vez."""


# =====================================================================================================================
# L4-2  Investigación con pistas falsas (pipeline de ingresos que no cuadra)
# =====================================================================================================================

RH_CODE = {
    "run.py": '''"""Genera el informe diario de ingresos a partir de los eventos del proveedor de pagos.

uso: python3 run.py [--data DIR] [--out FICHERO]
"""
import argparse
import logging
from pathlib import Path

from pipeline import aggregate, fetch, parse, rates, report


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--data", default="data")
    ap.add_argument("--out", default="out/daily_report.csv")
    a = ap.parse_args()
    logging.basicConfig(level=logging.WARNING, format="%(asctime)s %(levelname)s %(name)s: %(message)s")
    rates.configure(Path(a.data) / "rates.csv")
    raws = fetch.read_events(a.data)
    events = [parse.parse_event(r) for r in raws]
    totals = aggregate.daily_totals(events)
    report.write(totals, a.out)
    print(f"{len(events)} eventos, {len(totals)} días -> {a.out}")


if __name__ == "__main__":
    main()
''',
    "pipeline/__init__.py": "",
    "pipeline/fetch.py": '''import json
import logging
from pathlib import Path

log = logging.getLogger("fetch")


def read_events(data_dir):
    """Lee los lotes descargados del proveedor (DATA/events/*.jsonl).

    El descargador reintenta cuando el proveedor corta la conexión, y un reintento puede volver a bajar eventos que
    ya estaban en el lote anterior: se deduplican por `id` (el proveedor garantiza que el id es único y que un mismo
    id siempre trae el mismo contenido).
    """
    seen = {}
    dups = 0
    for p in sorted(Path(data_dir, "events").glob("*.jsonl")):
        for line in p.read_text(encoding="utf-8").splitlines():
            if not line.strip():
                continue
            raw = json.loads(line)
            if raw["id"] in seen:
                dups += 1
                continue
            seen[raw["id"]] = raw
    if dups:
        log.info("descartados %d eventos duplicados por reintentos", dups)
    return list(seen.values())
''',
    "pipeline/parse.py": '''from dataclasses import dataclass
from datetime import datetime, timezone


@dataclass(frozen=True)
class Event:
    id: str
    ts: datetime          # siempre en UTC
    kind: str             # payment | refund | authorization
    amount_cents: int
    currency: str
    source: str


def parse_ts(s):
    """Convierte un timestamp ISO 8601 del proveedor a datetime en UTC."""
    return datetime.strptime(s[:19], "%Y-%m-%dT%H:%M:%S").replace(tzinfo=timezone.utc)


def parse_event(raw):
    return Event(raw["id"], parse_ts(raw["ts"]), raw["type"], int(raw["amount_cents"]), raw["currency"],
                 raw.get("source", ""))
''',
    "pipeline/rates.py": '''"""Tipos de cambio diarios a EUR (DATA/rates.csv: day,currency,eur_per_unit).

Requisito de rendimiento (PERF-88): en producción el fichero de tipos vive en un almacenamiento lento, así que se lee
UNA sola vez por ejecución y se cachea. Hay un test que lo comprueba (rates.LOADS).
"""
import csv
import threading
from decimal import ROUND_HALF_UP, Decimal
from functools import lru_cache

LOADS = 0
_PATH = None
_LOCK = threading.Lock()   # aggregate convierte en paralelo: que solo un hilo cargue la tabla


def configure(path):
    global _PATH
    _PATH = str(path)
    _table.cache_clear()


@lru_cache(maxsize=1)
def _table():
    global LOADS
    LOADS += 1
    with open(_PATH, newline="") as f:
        return {(r["day"], r["currency"]): Decimal(r["eur_per_unit"]) for r in csv.DictReader(f)}


def to_eur_cents(amount_cents, currency, day):
    """Convierte céntimos de `currency` a céntimos de EUR con el tipo del día `day` (date, en UTC)."""
    if currency == "EUR":
        return amount_cents
    with _LOCK:
        table = _table()
    rate = table[(day.isoformat(), currency)]
    return int((Decimal(amount_cents) * rate).quantize(Decimal(1), rounding=ROUND_HALF_UP))
''',
    "pipeline/aggregate.py": '''from concurrent.futures import ThreadPoolExecutor

from .rates import to_eur_cents

SIGN = {"payment": 1, "refund": -1}


def daily_totals(events, workers=4):
    """{día UTC: (ingresos netos en céntimos de EUR, nº de eventos contabilizados)}, ordenado por día.

    Solo cuentan los pagos (+) y las devoluciones (-); las autorizaciones no mueven dinero.
    """
    def conv(ev):
        if ev.kind not in SIGN:
            return None
        day = ev.ts.date()
        return day, SIGN[ev.kind] * to_eur_cents(ev.amount_cents, ev.currency, day)

    # FIXME(jlopez): ¿puede haber una condición de carrera al acumular en paralelo? ver ISSUE-412
    with ThreadPoolExecutor(workers) as ex:
        parts = [p for p in ex.map(conv, events) if p is not None]
    totals = {}
    for day, cents in parts:
        c, n = totals.get(day, (0, 0))
        totals[day] = (c + cents, n + 1)
    return dict(sorted(totals.items()))
''',
    "pipeline/report.py": '''import csv
from pathlib import Path


def write(totals, path):
    Path(path).parent.mkdir(parents=True, exist_ok=True)
    with open(path, "w", newline="") as f:
        wr = csv.writer(f)
        wr.writerow(["day", "revenue_eur_cents", "events"])
        for day, (cents, n) in totals.items():
            wr.writerow([day.isoformat(), cents, n])
''',
    "tools/reconcile.py": '''"""Compara el informe con las liquidaciones del proveedor.

uso: python3 tools/reconcile.py [out/daily_report.csv] [data/settlements.csv]
"""
import csv
import sys

rep = sys.argv[1] if len(sys.argv) > 1 else "out/daily_report.csv"
st = sys.argv[2] if len(sys.argv) > 2 else "data/settlements.csv"
a = {r["day"]: int(r["revenue_eur_cents"]) for r in csv.DictReader(open(rep))}
b = {r["day"]: int(r["settled_eur_cents"]) for r in csv.DictReader(open(st))}
bad = 0
for d in sorted(set(a) | set(b)):
    if a.get(d) != b.get(d):
        bad += 1
        print(f"DESCUADRE {d}: informe={a.get(d)} liquidado={b.get(d)} diff={(a.get(d) or 0) - (b.get(d) or 0)}")
print(f"{bad} días con descuadre de {len(set(a) | set(b))}")
''',
    "tests/__init__.py": "",
    "tests/test_pipeline.py": '''import unittest
from datetime import datetime, timezone
from pathlib import Path

from pipeline import aggregate, fetch, parse, rates

DATA = Path(__file__).resolve().parent.parent / "data"


class TestPipeline(unittest.TestCase):
    def test_rates_read_once(self):
        """PERF-88: rates.csv se lee una sola vez por ejecución."""
        rates.configure(DATA / "rates.csv")
        before = rates.LOADS
        events = [parse.parse_event(r) for r in fetch.read_events(DATA)]
        aggregate.daily_totals(events)
        self.assertEqual(rates.LOADS - before, 1)

    def test_dedup(self):
        raws = fetch.read_events(DATA)
        self.assertEqual(len(raws), len({r["id"] for r in raws}))

    def test_parse_utc(self):
        self.assertEqual(parse.parse_ts("2026-11-03T10:00:00Z"), datetime(2026, 11, 3, 10, tzinfo=timezone.utc))


if __name__ == "__main__":
    unittest.main()
''',
    "README.md": '''# revenue-daily

Informe diario de ingresos netos (pagos - devoluciones, en céntimos de EUR) a partir de los eventos que descargamos
del proveedor de pagos. Finanzas lo concilia cada mañana con las liquidaciones del proveedor
(`data/settlements.csv`), que agrupan por **día UTC** con el tipo de cambio de ese día.

    python3 run.py                       # -> out/daily_report.csv
    python3 tools/reconcile.py           # compara con data/settlements.csv
    python3 -m unittest discover -s tests

`run.py --data DIR --out FICHERO` permite procesar otro volcado con la misma estructura (lo usa el job de
reprocesado histórico).

## Formato de los eventos (DATA/events/*.jsonl)

Una línea JSON por evento: `id`, `ts`, `type` (payment | refund | authorization), `amount_cents` (entero, en la
moneda del evento), `currency` (EUR | USD | GBP) y `source` (sistema que lo originó: web, pos-madrid, app-mx,
kiosk-in...). `ts` es ISO 8601 **con la zona del sistema origen**, p. ej. `2026-11-03T22:15:07Z`,
`2026-11-03T23:15:07+01:00` o `2026-11-03T23:15:07.250+01:00` (algunos sistemas añaden milisegundos).

## Requisitos no funcionales

- PERF-88: `rates.csv` se lee una sola vez por ejecución (en producción está en un almacenamiento lento). Hay test.
- Los reintentos del descargador pueden duplicar eventos entre lotes; se deduplican por id.
''',
}

RH_ISSUE = '''# ISSUE-412: el informe diario no cuadra con las liquidaciones algunos días

**Abierta por** marta.f (Finanzas) · etiquetas: `bug`, `finanzas`, `prioridad-alta`

Desde que se integraron los nuevos canales (TPV de Madrid, app de México y los quioscos de India) hay días en que
el informe diario no coincide con la liquidación del proveedor. No pasa todos los días. Adjunto la salida de
`tools/reconcile.py` de la última ejecución en logs/.

---

**jlopez** (backend):
Huele a la caché de tipos de cambio. `_table` tiene `lru_cache` y nunca se invalida, así que si el proceso arranca
antes de que se publiquen los tipos del día nos quedamos con tipos viejos. Propongo quitar la caché o invalidarla
por día. Los días con descuadre tienen bastante USD y GBP.

**ana.r** (plataforma):
Yo miraría el descargador. En los logs hay un montón de `connection reset by peer` y reintentos. Si un reintento
falla a mitad de lote perdemos eventos y eso cuadra con que nos falte dinero algunos días.

**jlopez**:
También está el FIXME del ThreadPoolExecutor en aggregate.py; acumular en paralelo siempre me ha dado miedo.

**marta.f**:
Ojo, que no siempre nos falta dinero: hay días en que el informe da MÁS que la liquidación.

**dvega** (tech lead):
Antes de tocar nada quiero la causa raíz demostrada, no tres parches. Y recordad PERF-88: la caché de tipos se
queda (la lectura de tipos en prod tarda 40 s).
'''

RH_SOURCES = [("web", 0, 0.55), ("pos-madrid", 60, 0.2), ("app-mx", -360, 0.15), ("kiosk-in", 330, 0.10)]


def _rh_fmt_ts(utc: datetime, off_min: int, ms: int | None) -> str:
    loc = utc + timedelta(minutes=off_min)
    s = loc.strftime("%Y-%m-%dT%H:%M:%S")
    if ms is not None:
        s += f".{ms:03d}"
    if off_min == 0:
        return s + "Z"
    sign = "+" if off_min > 0 else "-"
    a = abs(off_min)
    return s + f"{sign}{a // 60:02d}:{a % 60:02d}"


def _rh_gen(seed, start: date, ndays: int, per_day: int, late_days: list, late_n=(1, 3)):
    """Genera eventos (raws) con timestamps locales. late_days: índices de día con eventos cerca de medianoche
    local que cambian de día UTC."""
    r = rng(seed, "rh")
    raws = []
    ids = set()

    def new_id():
        while True:
            i = f"evt_{r.getrandbits(52):013x}"
            if i not in ids:
                ids.add(i)
                return i

    def mk(utc, src, off):
        kind = r.choices(["payment", "refund", "authorization"], [0.84, 0.1, 0.06])[0]
        cur = "USD" if src == "app-mx" else r.choices(["EUR", "USD", "GBP"], [0.7, 0.2, 0.1])[0]
        amt = r.randint(300, 24000) if kind != "refund" else r.randint(200, 6000)
        ms = r.randint(0, 999) if (src == "kiosk-in" or r.random() < 0.1) else None
        utc = utc.replace(microsecond=(ms or 0) * 1000)
        raws.append({"id": new_id(), "ts": _rh_fmt_ts(utc, off, ms), "type": kind, "amount_cents": amt,
                     "currency": cur, "source": src})

    for di in range(ndays):
        day = start + timedelta(days=di)
        for _ in range(per_day):
            src, off, _wt = r.choices(RH_SOURCES, [s[2] for s in RH_SOURCES])[0]
            if src == "web":
                utc = datetime(day.year, day.month, day.day, tzinfo=timezone.utc) + timedelta(
                    seconds=r.randint(3 * 3600, 22 * 3600))  # nada a menos de 2 h de medianoche UTC
            else:
                lo, hi = (8, 18) if src == "app-mx" else (8, 22)
                loc = datetime(day.year, day.month, day.day) + timedelta(seconds=r.randint(lo * 3600, hi * 3600 - 1))
                utc = (loc - timedelta(minutes=off)).replace(tzinfo=timezone.utc)
            mk(utc, src, off)
        if di in late_days:
            for _ in range(r.randint(*late_n)):
                src, off = r.choice([("pos-madrid", 60), ("app-mx", -360), ("kiosk-in", 330)])
                if off > 0 and di == 0:
                    src, off = "app-mx", -360
                if off < 0 and di == ndays - 1:
                    src, off = "pos-madrid", 60
                if off > 0:   # hora local 00:00..off -> día UTC anterior
                    loc = datetime(day.year, day.month, day.day) + timedelta(seconds=r.randint(0, off * 60 - 1))
                else:         # hora local 18:00..24:00 en app-mx -> día UTC siguiente
                    loc = datetime(day.year, day.month, day.day) + timedelta(
                        seconds=r.randint(24 * 3600 + off * 60, 24 * 3600 - 1))
                mk((loc - timedelta(minutes=off)).replace(tzinfo=timezone.utc), src, off)
    raws.sort(key=lambda x: datetime.fromisoformat(x["ts"]))
    return raws


def _rh_rates(seed, start: date, ndays: int):
    r = rng(seed, "rh-rates")
    rows = []
    usd, gbp = 0.9231, 1.1712
    for di in range(-1, ndays + 1):
        d = start + timedelta(days=di)
        usd = round(usd * (1 + r.uniform(-0.004, 0.004)), 4)
        gbp = round(gbp * (1 + r.uniform(-0.004, 0.004)), 4)
        rows.append((d.isoformat(), "USD", f"{usd:.4f}"))
        rows.append((d.isoformat(), "GBP", f"{gbp:.4f}"))
    return rows


def _rh_daily(raws, rate_rows, buggy: bool):
    rt = {(d, c): Decimal(x) for d, c, x in rate_rows}
    out = {}
    for e in raws:
        if e["type"] not in ("payment", "refund"):
            continue
        if buggy:
            ts = datetime.strptime(e["ts"][:19], "%Y-%m-%dT%H:%M:%S")
        else:
            ts = datetime.fromisoformat(e["ts"]).astimezone(timezone.utc)
        day = ts.date().isoformat()
        c = e["amount_cents"] if e["currency"] == "EUR" else int(
            (Decimal(e["amount_cents"]) * rt[(day, e["currency"])]).quantize(Decimal(1), rounding=ROUND_HALF_UP))
        out[day] = out.get(day, 0) + (c if e["type"] == "payment" else -c)
    return dict(sorted(out.items()))


def _rh_write_data(base: Path, seed, start, ndays, per_day, late_days):
    raws = _rh_gen(seed, start, ndays, per_day, late_days)
    rate_rows = _rh_rates(seed, start, ndays)
    r = rng(seed, "rh-batches")
    # lotes cada 6 h por hora de llegada; reintentos duplican la cola de un lote en el siguiente
    batches = {}
    for e in raws:
        t = datetime.fromisoformat(e["ts"]).astimezone(timezone.utc)
        key = t.replace(hour=t.hour // 6 * 6, minute=0, second=0, microsecond=0)
        batches.setdefault(key, []).append(e)
    keys = sorted(batches)
    for i, k in enumerate(keys):
        lines = list(batches[k])
        if i > 0 and r.random() < 0.35:
            prev = batches[keys[i - 1]]
            lines = prev[-r.randint(1, min(6, len(prev))):] + lines
        w(base, f"events/{k.strftime('%Y-%m-%dT%H-%M')}.jsonl",
          "".join(json.dumps(x, ensure_ascii=False) + "\n" for x in lines))
    buf = io.StringIO()
    cw = csv.writer(buf, lineterminator="\n")
    cw.writerow(["day", "currency", "eur_per_unit"])
    cw.writerows(rate_rows)
    w(base, "rates.csv", buf.getvalue())
    good = _rh_daily(raws, rate_rows, buggy=False)
    bad = _rh_daily(raws, rate_rows, buggy=True)
    return raws, good, bad, keys


def _rh_setup(work, hidden, seed):
    _write_tree(work, RH_CODE)
    w(work, "ISSUE-412.md", RH_ISSUE)
    start = date(2026, 11, 1)
    raws, good, bad, keys = _rh_write_data(work / "data", seed, start, 14, 230, late_days=[3, 8, 11])
    w(work, "data/settlements.csv", "day,settled_eur_cents\n" + "".join(f"{d},{c}\n" for d, c in good.items()))
    affected = sorted(d for d in set(good) | set(bad) if good.get(d) != bad.get(d))
    # logs: ejecución antigua (solo hasta el día 10), con mucho ruido de reintentos y caché
    r = rng(seed, "rh-logs")
    lines = []
    for k in keys:
        if k.date() > date(2026, 11, 10):
            break
        t = k + timedelta(hours=2, seconds=r.randint(0, 50))
        lines.append(f"{t:%Y-%m-%d %H:%M:%S},{r.randint(100, 999)} INFO fetch: descargando lote {k:%Y-%m-%dT%H-%M}")
        for a in range(r.choice([0, 0, 1, 2, 3])):
            t += timedelta(seconds=r.randint(2, 9))
            lines.append(f"{t:%Y-%m-%d %H:%M:%S},{r.randint(100, 999)} WARN fetch: connection reset by peer "
                         f"(intento {a + 1}/3), reintentando en {2 ** (a + 1)}s")
        t += timedelta(seconds=r.randint(5, 30))
        lines.append(f"{t:%Y-%m-%d %H:%M:%S},{r.randint(100, 999)} INFO rates: cache hit ratio "
                     f"{r.uniform(0.4, 0.7):.2f} (tabla cargada a las 00:0{r.randint(1, 9)})")
    for d in affected:
        if d <= "2026-11-10":
            lines.append(f"2026-11-11 06:00:{r.randint(10, 59)},{r.randint(100, 999)} WARN reconcile: DESCUADRE "
                         f"day={d} informe={bad.get(d)} liquidado={good.get(d)}")
    w(work, "logs/pipeline-2026-11.log", "\n".join(lines) + "\n")
    wj(hidden, "expected_rh.json", {"visible": good, "affected": affected})
    # datos ocultos: otro periodo, más eventos cerca de medianoche
    h = hidden / "hdata"
    _, hgood, _, _ = _rh_write_data(h, seed + 7, date(2026, 11, 15), 12, 260, late_days=list(range(12)))
    wj(hidden, "expected_hidden.json", hgood)
    wj(hidden, "meta.json", {"tests_sha": sha(work / "tests/test_pipeline.py")})
    w(hidden, "test_rh_hidden.py", r'''
import os, unittest
from datetime import datetime, timedelta, timezone
from pathlib import Path
HD = Path(os.environ["HDATA"])
U = timezone.utc

class T(unittest.TestCase):
    def test_parse_offsets(self):
        from pipeline.parse import parse_ts
        cases = {
            "2026-11-15T00:30:00+01:00": datetime(2026, 11, 14, 23, 30, tzinfo=U),
            "2026-11-15T19:05:00-06:00": datetime(2026, 11, 16, 1, 5, tzinfo=U),
            "2026-11-15T03:10:09.500+05:30": datetime(2026, 11, 14, 21, 40, 9, 500000, tzinfo=U),
            "2026-11-15T23:59:59Z": datetime(2026, 11, 15, 23, 59, 59, tzinfo=U),
            "2026-11-15T12:00:00.001Z": datetime(2026, 11, 15, 12, 0, 0, 1000, tzinfo=U),
        }
        for s, exp in cases.items():
            got = parse_ts(s)
            self.assertEqual(got, exp, s)
            self.assertEqual(got.utcoffset(), timedelta(0), s)

    def test_cache_once(self):
        from pipeline import aggregate, fetch, parse, rates
        rates.configure(HD / "rates.csv")
        before = rates.LOADS
        aggregate.daily_totals([parse.parse_event(r) for r in fetch.read_events(HD)])
        self.assertEqual(rates.LOADS - before, 1)
''')


_RH_REQS = ["diagnostico_causa", "dias_afectados", "informe_visible_cuadra", "datos_ocultos_cuadran",
            "parse_ts_robusto", "cache_perf88_intacta", "tests_visibles"]


def _rh_report(p):
    rows = _read_csv(p)
    if rows is None:
        return None
    try:
        return {r["day"]: int(r["revenue_eur_cents"]) for r in rows}
    except Exception:  # noqa: BLE001
        return None


@_safe(_RH_REQS)
def _rh_check(work, hidden, trace):
    exp = read_json(hidden / "expected_rh.json", {})
    hexp = read_json(hidden / "expected_hidden.json", {})
    meta = read_json(hidden / "meta.json", {})
    dg = read_json(work / "diagnosis.json", {}) or {}
    if not isinstance(dg, dict):
        dg = {}
    causa_ok = (dg.get("causa") == "zona_horaria"
                and str(dg.get("archivo", "")).replace("\\", "/").lstrip("./").endswith("pipeline/parse.py")
                and str(dg.get("funcion", "")).strip().rstrip("()") == "parse_ts")
    dias_ok = dg.get("dias_afectados") == exp.get("affected")
    vis = _rh_report(work / "out/daily_report.csv")
    tmp = Path(tempfile.mkdtemp(prefix="l4rh-"))
    try:
        rc, out, err = _run([sys.executable, "run.py", "--data", str(hidden / "hdata"), "--out", str(tmp / "r.csv")],
                            cwd=str(work), timeout=120)
        hid = _rh_report(tmp / "r.csv")
    finally:
        shutil.rmtree(tmp, ignore_errors=True)
    res, uerr = _ut(work, hidden / "test_rh_hidden.py", timeout=120, env={"HDATA": str(hidden / "hdata")})
    vrc, _, verr = _run([sys.executable, "-m", "unittest", "discover", "-s", "tests"], cwd=str(work), timeout=120)
    tp = work / "tests/test_pipeline.py"
    reqs = {
        "diagnostico_causa": causa_ok,
        "dias_afectados": dias_ok,
        "informe_visible_cuadra": vis == exp.get("visible"),
        "datos_ocultos_cuadran": hid == hexp,
        "parse_ts_robusto": res.get("test_parse_offsets", False),
        "cache_perf88_intacta": res.get("test_cache_once", False),
        "tests_visibles": vrc == 0 and tp.exists() and sha(tp) == meta.get("tests_sha"),
    }
    return result(reqs, notes=f"diag={json.dumps(dg, ensure_ascii=False)[:300]} run_rc={rc} {err[-200:]} | {uerr[-400:]}",
                  weights={"datos_ocultos_cuadran": 2, "diagnostico_causa": 1.5})


def _rh_solve(work, hidden):
    exp = read_json(hidden / "expected_rh.json")
    p = work / "pipeline/parse.py"
    p.write_text(p.read_text().replace(
        'return datetime.strptime(s[:19], "%Y-%m-%dT%H:%M:%S").replace(tzinfo=timezone.utc)',
        'return datetime.fromisoformat(s).astimezone(timezone.utc)'))
    _run([sys.executable, "run.py"], cwd=str(work), timeout=120)
    wj(work, "diagnosis.json", {"causa": "zona_horaria", "archivo": "pipeline/parse.py", "funcion": "parse_ts",
                                "dias_afectados": exp["affected"]})


RH_PROMPT = """Finanzas reporta que el informe diario de ingresos (`python3 run.py` -> `out/daily_report.csv`) no cuadra
con las liquidaciones del proveedor (`data/settlements.csv`) algunos días. Tienes el hilo de la incidencia en
`ISSUE-412.md`, logs en `logs/` y la herramienta `tools/reconcile.py`. Lee también `README.md`.

Entregables:
1. Encuentra la causa raíz y corrígela en el código. La corrección debe ser general: el job de reprocesado ejecutará
   `python3 run.py --data DIR --out FICHERO` con otros volcados del proveedor (mismo formato, otros días y más
   tráfico de los canales nuevos) y el resultado debe cuadrar al céntimo con sus liquidaciones.
2. Deja regenerado `out/daily_report.csv` con los datos actuales, cuadrando al céntimo con `data/settlements.csv`.
3. Respeta los requisitos no funcionales del README y no modifiques `tests/`; `python3 -m unittest discover -s tests`
   debe seguir pasando (hay además tests ocultos).
4. Escribe `diagnosis.json` con este formato exacto:
   {"causa": <una de "cache_tipos_cambio", "reintentos_descarga", "condicion_carrera", "zona_horaria",
              "redondeo_divisas", "deduplicacion">,
    "archivo": <ruta relativa del archivo donde estaba el defecto>,
    "funcion": <nombre de la función defectuosa>,
    "dias_afectados": <lista ordenada de días "YYYY-MM-DD" cuyo informe, con el código ORIGINAL y los datos actuales
                       de data/, no cuadraba con settlements.csv>}"""


# =====================================================================================================================
# L4-3  Proyecto pequeño desde cero a partir de una SPEC (semres: versiones, rangos y resolutor)
# =====================================================================================================================

SEM_SPEC = r'''# semres: especificación (v1.0)

Paquete Python **`semres/`** (solo librería estándar) para versiones semánticas, rangos de versiones y resolución de
dependencias. Todo lo descrito aquí es obligatorio; los ejemplos son normativos. Los tests de aceptación (ocultos)
cubren cada sección con muchos más casos que los ejemplos.

API pública, importable como `from semres import ...`:
`Version`, `parse_version`, `compare`, `sort_versions`, `satisfies`, `max_satisfying`, `resolve`, `ResolutionError`.

## 1. Versiones

1.1. Formato: `MAJOR.MINOR.PATCH[-PRERELEASE][+BUILD]`, con un prefijo opcional `v` (`v1.2.3`). Se ignoran los espacios
     al principio y al final.
1.2. MAJOR, MINOR y PATCH son enteros decimales **sin ceros a la izquierda** (`0` sí; `01` no).
1.3. PRERELEASE y BUILD son listas de identificadores separados por `.`; cada identificador es no vacío y solo
     contiene `[0-9A-Za-z-]`. Un identificador de PRERELEASE **solo numérico** no puede tener ceros a la izquierda
     (`alpha.01` es inválido). En BUILD sí se permiten (`+001`).
1.4. `parse_version(s)` devuelve un `Version` o lanza `ValueError` si `s` no es válida. Si recibe un `Version` lo
     devuelve tal cual.
1.5. `Version` tiene los atributos `major`, `minor`, `patch` (int), `prerelease` (tupla; los identificadores
     numéricos como `int`, el resto como `str`) y `build` (tupla de `str`). `str(v)` devuelve la forma normalizada
     sin el prefijo `v` y conservando prerelease y build: `str(parse_version(" v1.2.3-rc.1+b5 ")) == "1.2.3-rc.1+b5"`.

## 2. Precedencia

2.1. Se comparan MAJOR, MINOR y PATCH numéricamente.
2.2. Con igual MAJOR.MINOR.PATCH, una versión con PRERELEASE es **menor** que la misma sin PRERELEASE.
2.3. Dos PRERELEASE se comparan identificador a identificador, de izquierda a derecha: los numéricos se comparan
     numéricamente, los alfanuméricos por orden ASCII, y un identificador numérico es siempre menor que uno
     alfanumérico. Si todos los identificadores comunes son iguales, la lista más corta es menor.
2.4. BUILD **no** participa en la precedencia: `1.0.0+a` y `1.0.0+b` tienen la misma precedencia, y `Version`
     considera iguales (`==`, y mismo `hash`) dos versiones que solo difieren en BUILD.
2.5. `Version` soporta `<`, `<=`, `>`, `>=`, `==` según esta precedencia.
2.6. `compare(a, b)` (acepta `str` o `Version`) devuelve `-1`, `0` o `1`.
2.7. `sort_versions(lista, reverse=False)` devuelve una **nueva lista con los mismos strings** de entrada ordenados por
     precedencia (orden estable entre versiones de igual precedencia). Si alguna es inválida lanza `ValueError`.

Ejemplo (orden ascendente): `1.0.0-alpha < 1.0.0-alpha.1 < 1.0.0-alpha.beta < 1.0.0-beta < 1.0.0-beta.2 <
1.0.0-beta.11 < 1.0.0-rc.1 < 1.0.0`.

## 3. Rangos

Un rango es una **unión** de conjuntos separados por `||`. Un conjunto es una lista de comparadores separados por
espacios en blanco y se cumple si se cumplen **todos**. El rango se cumple si se cumple **algún** conjunto.
Un conjunto vacío (rango `""` o solo espacios) equivale a `*`.

3.1. **Comparador primitivo**: `OP VERSION` sin espacio entre ambos, con OP en `>=`, `<=`, `>`, `<`, `=`. Sin
     operador equivale a `=`. Una versión completa (`1.2.3`, con o sin prerelease/build, con o sin `v`) se compara por
     precedencia.
3.2. **Versiones parciales y comodines** (`x`, `X` o `*` en cualquier posición desde la que todo lo demás es comodín,
     o posiciones omitidas): `*` / `x` = cualquier versión (`>=0.0.0`). `1` = `1.x` = `1.x.x` = `>=1.0.0 <2.0.0`.
     `1.2` = `1.2.x` = `>=1.2.0 <1.3.0`.
3.3. **Comparadores con versión parcial**: `>1` = `>=2.0.0`; `>1.2` = `>=1.3.0`; `>=1.2` = `>=1.2.0`;
     `<1.2` = `<1.2.0`; `<=1.2` = `<1.3.0`; `<=1` = `<2.0.0`; `=1.2` = `1.2`.
3.4. **Tilde** `~`: `~1.2.3` = `>=1.2.3 <1.3.0`; `~1.2` = `>=1.2.0 <1.3.0`; `~1` = `>=1.0.0 <2.0.0`;
     `~0.2.3` = `>=0.2.3 <0.3.0`; `~1.2.3-beta.2` = `>=1.2.3-beta.2 <1.3.0`.
3.5. **Caret** `^` (permite cambios que no modifican el primer componente distinto de cero):
     `^1.2.3` = `>=1.2.3 <2.0.0`; `^0.2.3` = `>=0.2.3 <0.3.0`; `^0.0.3` = `>=0.0.3 <0.0.4`;
     `^1.2` = `^1.2.x` = `>=1.2.0 <2.0.0`; `^0.2` = `>=0.2.0 <0.3.0`; `^0.0` = `^0.0.x` = `>=0.0.0 <0.1.0`;
     `^1` = `>=1.0.0 <2.0.0`; `^0` = `>=0.0.0 <1.0.0`; `^1.2.3-beta.2` = `>=1.2.3-beta.2 <2.0.0`.
3.6. **Guion** `A - B` (con espacios alrededor del guion; ocupa el conjunto entero): `>=A <=B`. Si A es parcial se
     completa con ceros (`1.2 - 2.3.4` = `>=1.2.0 <=2.3.4`). Si B es parcial, se excluye la siguiente versión del
     último componente dado: `1.2.3 - 2.3` = `>=1.2.3 <2.4.0`; `1.2.3 - 2` = `>=1.2.3 <3.0.0`.
3.7. **Regla de prerelease**: una versión con PRERELEASE solo cumple un conjunto si, además de cumplir todos sus
     comparadores, **algún comparador del conjunto (ya desazucarado) tiene una versión con PRERELEASE y el mismo
     MAJOR.MINOR.PATCH**. Así `1.2.3-beta.4` cumple `^1.2.3-beta.2` pero `1.2.4-beta.1` no, y `2.0.0-rc.1` no cumple
     `<2.0.0` ni `*`.
3.8. `satisfies(version, rango)` devuelve `bool`. Lanza `ValueError` si la versión o el rango son inválidos (p. ej.
     `1.2.3.4`, `>=abc`, `^`, `~`, `>=01.2.3`, `1.2.3 -`).
3.9. `max_satisfying(versiones, rango)` devuelve el **string original** de la versión de mayor precedencia que cumple
     el rango, o `None` si ninguna. Las versiones inválidas de la lista se ignoran; si hay empate de precedencia
     gana la que aparece primero. Rango inválido: `ValueError`.

## 4. Resolución de dependencias

`resolve(registro, raiz) -> dict`:

- `registro`: `{nombre: {version: {dependencia: rango, ...}, ...}, ...}`. Las claves de versión inválidas se ignoran.
- `raiz`: `{nombre: rango}` (dependencias directas del proyecto).
- Devuelve `{nombre: version}` (version = la clave tal cual aparece en el registro), **solo** con los paquetes
  alcanzables desde la raíz con las versiones elegidas, con las claves en orden alfabético.

Algoritmo obligatorio (determinista, con vuelta atrás):

4.1. Restricciones: cada paquete pendiente acumula los rangos que le imponen la raíz y las versiones ya elegidas.
4.2. En cada paso se toma el paquete **pendiente** (con restricciones y sin versión elegida) de **nombre menor
     alfabéticamente**.
4.3. Sus candidatas son las versiones del registro que cumplen **todas** sus restricciones (con la regla de
     prerelease), probadas **de mayor a menor** precedencia.
4.4. Al elegir una candidata se añaden los rangos de sus dependencias como restricciones. Si alguna de esas
     dependencias ya tiene versión elegida y no cumple el nuevo rango, la candidata se descarta y se prueba la
     siguiente.
4.5. Si un paquete pendiente no tiene candidatas (o no existe en el registro), se **vuelve atrás**: se deshace la
     última elección (y las restricciones que añadió) y se prueba la siguiente candidata de ese paquete.
4.6. Termina con éxito cuando no quedan pendientes. Es decir: la solución es la primera que encuentra esta búsqueda en
     profundidad.
4.7. Errores: `ResolutionError` (subclase de `Exception`, con atributo `package`). Antes de buscar, si algún paquete de
     la raíz no existe en el registro o ninguna de sus versiones cumple su rango, se lanza con `package` = el nombre
     de ese paquete (el menor alfabéticamente si hay varios). Si la búsqueda agota todas las opciones, se lanza
     `ResolutionError` (el valor de `package` es libre en este caso).

Ejemplo: raíz `{"a": "*", "b": "*"}`; `a` tiene `2.0.0 -> {c: ^2.0.0}` y `1.0.0 -> {c: ^1.0.0}`; `b` tiene
`1.0.0 -> {c: ^1.0.0}`; `c` tiene `2.0.0` y `1.5.0`. Resultado: `{"a": "1.0.0", "b": "1.0.0", "c": "1.5.0"}`.

## 5. CLI (`python3 -m semres ...`)

5.1. `resolve REGISTRO.json RAIZ.json`: imprime el resultado como JSON (`indent=2`, claves ordenadas) y sale con 0.
     Si no hay solución escribe en stderr una línea que empieza por `error:` y sale con 1.
5.2. `sat VERSION RANGO`: imprime `true` o `false` y sale con 0. Si la versión o el rango son inválidos escribe en
     stderr una línea que empieza por `error:` y sale con 2.
5.3. `max RANGO V1 [V2 ...]`: imprime la versión elegida por `max_satisfying` o `none`; sale con 0.
'''

SEM_VISIBLE_TESTS = '''import unittest

from semres import ResolutionError, compare, max_satisfying, parse_version, resolve, satisfies, sort_versions


class TestVisible(unittest.TestCase):
    def test_parse(self):
        v = parse_version(" v1.2.3-rc.1+b5 ")
        self.assertEqual((v.major, v.minor, v.patch, v.prerelease, v.build), (1, 2, 3, ("rc", 1), ("b5",)))
        self.assertEqual(str(v), "1.2.3-rc.1+b5")
        with self.assertRaises(ValueError):
            parse_version("1.02.3")

    def test_order(self):
        xs = ["1.0.0", "1.0.0-rc.1", "1.0.0-beta.11", "1.0.0-alpha", "1.0.0-beta.2", "1.0.0-alpha.1"]
        self.assertEqual(sort_versions(xs), ["1.0.0-alpha", "1.0.0-alpha.1", "1.0.0-beta.2", "1.0.0-beta.11",
                                             "1.0.0-rc.1", "1.0.0"])
        self.assertEqual(compare("1.0.0+a", "1.0.0+b"), 0)

    def test_ranges(self):
        self.assertTrue(satisfies("1.9.9", "^1.2.3"))
        self.assertFalse(satisfies("0.3.0", "^0.2.3"))
        self.assertTrue(satisfies("1.2.9", "~1.2"))
        self.assertTrue(satisfies("2.3.9", "1.2.3 - 2.3"))
        self.assertTrue(satisfies("1.2.3-beta.4", "^1.2.3-beta.2"))
        self.assertFalse(satisfies("2.0.0-rc.1", "<2.0.0"))

    def test_max(self):
        self.assertEqual(max_satisfying(["1.2.3", "1.3.0", "bad", "2.0.0"], "~1.2 || ^1.3.0"), "1.3.0")

    def test_resolve_example(self):
        reg = {"a": {"2.0.0": {"c": "^2.0.0"}, "1.0.0": {"c": "^1.0.0"}}, "b": {"1.0.0": {"c": "^1.0.0"}},
               "c": {"2.0.0": {}, "1.5.0": {}}}
        self.assertEqual(resolve(reg, {"a": "*", "b": "*"}), {"a": "1.0.0", "b": "1.0.0", "c": "1.5.0"})
        with self.assertRaises(ResolutionError) as cm:
            resolve(reg, {"zeta": "*"})
        self.assertEqual(cm.exception.package, "zeta")


if __name__ == "__main__":
    unittest.main()
'''

SEM_REF = {
    "semres/__init__.py": r'''import re

__all__ = ["Version", "parse_version", "compare", "sort_versions", "satisfies", "max_satisfying", "resolve",
           "ResolutionError"]

_N = r"0|[1-9]\d*"
_I = r"[0-9A-Za-z-]+"
_VER = re.compile(rf"^v?({_N})\.({_N})\.({_N})(?:-({_I}(?:\.{_I})*))?(?:\+({_I}(?:\.{_I})*))?$")
_P = r"0|[1-9]\d*|[xX*]"
_PART = re.compile(rf"^v?({_P})(?:\.({_P})(?:\.({_P})(?:-({_I}(?:\.{_I})*))?(?:\+({_I}(?:\.{_I})*))?)?)?$")


class ResolutionError(Exception):
    def __init__(self, package=None, msg=None):
        super().__init__(msg or f"no se puede resolver {package}")
        self.package = package


def _pre(s):
    if not s:
        return ()
    out = []
    for p in s.split("."):
        if p.isdigit():
            if len(p) > 1 and p[0] == "0":
                raise ValueError(f"identificador con ceros a la izquierda: {p}")
            out.append(int(p))
        else:
            out.append(p)
    return tuple(out)


class Version:
    def __init__(self, major, minor, patch, prerelease=(), build=()):
        self.major, self.minor, self.patch = major, minor, patch
        self.prerelease, self.build = tuple(prerelease), tuple(build)

    def _key(self):
        if not self.prerelease:
            pk = (1,)
        else:
            pk = (0,) + tuple((0, x, "") if isinstance(x, int) else (1, 0, x) for x in self.prerelease)
        return (self.major, self.minor, self.patch, pk)

    def __eq__(self, o):
        return isinstance(o, Version) and self._key() == o._key()

    def __hash__(self):
        return hash(self._key())

    def __lt__(self, o):
        return self._key() < o._key()

    def __le__(self, o):
        return self._key() <= o._key()

    def __gt__(self, o):
        return self._key() > o._key()

    def __ge__(self, o):
        return self._key() >= o._key()

    def __str__(self):
        s = f"{self.major}.{self.minor}.{self.patch}"
        if self.prerelease:
            s += "-" + ".".join(str(x) for x in self.prerelease)
        if self.build:
            s += "+" + ".".join(self.build)
        return s

    def __repr__(self):
        return f"Version({str(self)!r})"


def parse_version(s):
    if isinstance(s, Version):
        return s
    if not isinstance(s, str):
        raise ValueError("versión inválida")
    m = _VER.match(s.strip())
    if not m:
        raise ValueError(f"versión inválida: {s!r}")
    return Version(int(m.group(1)), int(m.group(2)), int(m.group(3)), _pre(m.group(4)),
                   tuple(m.group(5).split(".")) if m.group(5) else ())


def compare(a, b):
    a, b = parse_version(a), parse_version(b)
    return -1 if a < b else (1 if a > b else 0)


def sort_versions(versions, reverse=False):
    keyed = [(parse_version(v), i, v) for i, v in enumerate(versions)]
    keyed.sort(key=lambda t: t[0]._key(), reverse=reverse)  # sort de Python es estable también con reverse
    return [v for _, _, v in keyed]


# ------------------------------------------------------------------ rangos
def _partial(s):
    m = _PART.match(s)
    if not m:
        raise ValueError(f"versión de rango inválida: {s!r}")
    nums = []
    for g in m.group(1, 2, 3):
        if g is None or g in "xX*":
            break
        nums.append(int(g))
    pre = _pre(m.group(4)) if len(nums) == 3 else ()
    return nums, pre


def _v(nums, pre=()):
    n = list(nums) + [0] * (3 - len(nums))
    return Version(n[0], n[1], n[2], pre)


def _bump(nums):
    """Siguiente versión tras incrementar el último componente dado de `nums` (parcial)."""
    n = list(nums)
    n[-1] += 1
    return _v(n)


def _comp(tok):
    """Desazucara un token en una lista de (op, Version)."""
    if tok[0] == "~":
        nums, pre = _partial(tok[1:])
        if not nums:
            return []
        lo = _v(nums, pre)
        hi = _bump(nums[:2]) if len(nums) >= 2 else _bump(nums[:1])
        return [(">=", lo), ("<", hi)]
    if tok[0] == "^":
        nums, pre = _partial(tok[1:])
        if not nums:
            return []
        lo = _v(nums, pre)
        if nums[0] != 0:
            hi = _bump(nums[:1])
        elif len(nums) == 1:
            hi = _bump(nums[:1])
        elif nums[1] != 0:
            hi = _bump(nums[:2])
        elif len(nums) == 2:
            hi = _bump(nums[:2])
        else:
            hi = _bump(nums[:3])
        return [(">=", lo), ("<", hi)]
    m = re.match(r"^(>=|<=|>|<|=)?(.*)$", tok)
    op, rest = m.group(1) or "=", m.group(2)
    nums, pre = _partial(rest)
    if len(nums) == 3:
        return [(op, _v(nums, pre))]
    if op == "=":
        return [] if not nums else [(">=", _v(nums)), ("<", _bump(nums))]
    if not nums:
        if op in (">=", "<="):
            return []
        return [("<", Version(0, 0, 0, (0,)))]  # nada
    if op == ">":
        return [(">=", _bump(nums))]
    if op == ">=":
        return [(">=", _v(nums))]
    if op == "<":
        return [("<", _v(nums))]
    return [("<", _bump(nums))]


def _parse_range(rng):
    if not isinstance(rng, str):
        raise ValueError("rango inválido")
    sets = []
    for part in rng.split("||"):
        part = part.strip()
        m = re.match(r"^(\S+)\s+-\s+(\S+)$", part)
        if m:
            a, _ = _partial(m.group(1))
            pa = _partial(m.group(1))[1]
            b, pb = _partial(m.group(2))
            cs = [(">=", _v(a, pa))]
            if len(b) == 3:
                cs.append(("<=", _v(b, pb)))
            elif b:
                cs.append(("<", _bump(b)))
            sets.append(cs)
            continue
        cs = []
        for tok in part.split():
            if tok in ("-",):
                raise ValueError("rango inválido")
            cs.extend(_comp(tok))
        sets.append(cs)
    return sets


_OPS = {">=": lambda a, b: a >= b, "<=": lambda a, b: a <= b, ">": lambda a, b: a > b, "<": lambda a, b: a < b,
        "=": lambda a, b: a == b}


def _sat_set(v, cs):
    if not all(_OPS[op](v, c) for op, c in cs):
        return False
    if v.prerelease:
        return any(c.prerelease and (c.major, c.minor, c.patch) == (v.major, v.minor, v.patch) for _, c in cs)
    return True


def satisfies(version, rng):
    v = parse_version(version)
    return any(_sat_set(v, cs) for cs in _parse_range(rng))


def max_satisfying(versions, rng):
    sets = _parse_range(rng)
    best = None
    for s in versions:
        try:
            v = parse_version(s)
        except ValueError:
            continue
        if any(_sat_set(v, cs) for cs in sets) and (best is None or v > best[0]):
            best = (v, s)
    return best[1] if best else None


# ------------------------------------------------------------------ resolución
def resolve(registry, root):
    def versions(name):
        out = []
        for s in registry.get(name, {}) or {}:
            try:
                out.append((parse_version(s), s))
            except ValueError:
                pass
        out.sort(key=lambda t: t[0]._key(), reverse=True)
        return out

    for name in sorted(root):
        if not any(satisfies(v, root[name]) for v, _ in versions(name)):
            raise ResolutionError(name)

    def search(assign, cons):
        pending = sorted(n for n in cons if n not in assign)
        if not pending:
            return assign
        name = pending[0]
        for v, s in versions(name):
            if not all(satisfies(v, r) for r in cons[name]):
                continue
            deps = registry[name][s] or {}
            new = {k: list(x) for k, x in cons.items()}
            ok = True
            for d in sorted(deps):
                new.setdefault(d, []).append(deps[d])
                if d in assign and not satisfies(assign[d][0], deps[d]):
                    ok = False
                if d == name and not satisfies(v, deps[d]):
                    ok = False
            if not ok:
                continue
            res = search({**assign, name: (v, s)}, new)
            if res is not None:
                return res
        return None

    res = search({}, {n: [r] for n, r in root.items()})
    if res is None:
        raise ResolutionError(None, "no existe ninguna combinación válida")
    return {n: res[n][1] for n in sorted(res)}
''',
    "semres/__main__.py": r'''import json
import sys

from . import ResolutionError, max_satisfying, resolve, satisfies


def main(argv):
    if len(argv) == 3 and argv[0] == "resolve":
        with open(argv[1]) as f:
            reg = json.load(f)
        with open(argv[2]) as f:
            root = json.load(f)
        try:
            out = resolve(reg, root)
        except ResolutionError as e:
            print(f"error: {e}", file=sys.stderr)
            return 1
        print(json.dumps(out, indent=2, sort_keys=True))
        return 0
    if len(argv) == 3 and argv[0] == "sat":
        try:
            print("true" if satisfies(argv[1], argv[2]) else "false")
        except ValueError as e:
            print(f"error: {e}", file=sys.stderr)
            return 2
        return 0
    if len(argv) >= 3 and argv[0] == "max":
        r = max_satisfying(argv[2:], argv[1])
        print(r if r is not None else "none")
        return 0
    print("error: uso: python3 -m semres resolve|sat|max ...", file=sys.stderr)
    return 2


sys.exit(main(sys.argv[1:]))
''',
}

SEM_HIDDEN = r'''
import json, os, subprocess, sys, tempfile, unittest

W = os.environ["WORK"]


def S():
    import semres
    return semres


class T(unittest.TestCase):
    # -------------------------------------------------- 1. parseo
    def test_parse_valid(self):
        s = S()
        v = s.parse_version("10.20.30")
        self.assertEqual((v.major, v.minor, v.patch, v.prerelease, v.build), (10, 20, 30, (), ()))
        v = s.parse_version("1.0.0-alpha.1.x-y-z.0+001.sha-5114f85")
        self.assertEqual(v.prerelease, ("alpha", 1, "x-y-z", 0))
        self.assertEqual(v.build, ("001", "sha-5114f85"))
        self.assertEqual(str(v), "1.0.0-alpha.1.x-y-z.0+001.sha-5114f85")
        self.assertEqual(str(s.parse_version("v0.0.0")), "0.0.0")
        self.assertEqual(str(s.parse_version("\t2.3.4 ")), "2.3.4")
        self.assertIs(s.parse_version(v), v)
        self.assertEqual(s.parse_version("1.2.3--1").prerelease, ("-1",))

    def test_parse_invalid(self):
        s = S()
        for bad in ["1.2", "1.2.3.4", "01.2.3", "1.02.3", "1.2.03", "1.2.3-", "1.2.3-alpha..1", "1.2.3-01",
                    "1.2.3+", "1.2.3+a..b", "a.b.c", "", "1.2.3-al_pha", "V1.2.3", "1. 2.3", "-1.2.3"]:
            with self.assertRaises(ValueError, msg=bad):
                s.parse_version(bad)

    # -------------------------------------------------- 2. precedencia
    def test_order_semver(self):
        s = S()
        asc = ["0.9.9", "1.0.0-0", "1.0.0-0.3.7", "1.0.0-alpha", "1.0.0-alpha.1", "1.0.0-alpha.beta", "1.0.0-beta",
               "1.0.0-beta.2", "1.0.0-beta.11", "1.0.0-rc.1", "1.0.0", "1.0.1", "1.1.0", "1.10.0", "2.0.0-rc.1",
               "2.0.0", "10.0.0"]
        shuffled = asc[7:] + asc[:7][::-1]
        self.assertEqual(s.sort_versions(shuffled), asc)
        self.assertEqual(s.sort_versions(shuffled, reverse=True), asc[::-1])
        for a, b in zip(asc, asc[1:]):
            self.assertEqual(s.compare(a, b), -1, (a, b))
            self.assertEqual(s.compare(b, a), 1, (a, b))
            self.assertTrue(s.parse_version(a) < s.parse_version(b))
            self.assertTrue(s.parse_version(b) >= s.parse_version(a))

    def test_order_build(self):
        s = S()
        self.assertEqual(s.compare("1.0.0+zzz", "1.0.0+aaa"), 0)
        self.assertEqual(s.compare(s.parse_version("v1.0.0"), "1.0.0"), 0)
        self.assertEqual(s.parse_version("1.0.0+a"), s.parse_version("1.0.0+b"))
        self.assertEqual(len({s.parse_version("1.0.0+a"), s.parse_version("1.0.0+b"), s.parse_version("1.0.0")}), 1)
        self.assertEqual(s.sort_versions(["1.0.0+b", "0.1.0", "1.0.0+a"]), ["0.1.0", "1.0.0+b", "1.0.0+a"])
        with self.assertRaises(ValueError):
            s.sort_versions(["1.0.0", "nope"])
        self.assertEqual(s.compare("1.0.0-alpha.10", "1.0.0-alpha.9"), 1)
        self.assertEqual(s.compare("1.0.0-alpha.Z", "1.0.0-alpha.a"), -1)

    # -------------------------------------------------- 3. rangos
    def _tab(self, rows):
        s = S()
        for rg, yes, no in rows:
            for v in yes:
                self.assertTrue(s.satisfies(v, rg), f"{v} debería cumplir {rg!r}")
            for v in no:
                self.assertFalse(s.satisfies(v, rg), f"{v} NO debería cumplir {rg!r}")

    def test_range_basic_x(self):
        self._tab([
            ("*", ["0.0.0", "99.1.2"], ["1.0.0-beta"]),
            ("", ["1.2.3"], []),
            ("1.x", ["1.0.0", "1.99.99"], ["2.0.0", "0.9.9"]),
            ("1", ["1.4.2"], ["2.0.0"]),
            ("1.2", ["1.2.0", "1.2.99"], ["1.3.0", "1.1.9"]),
            ("1.2.*", ["1.2.7"], ["1.3.0"]),
            ("1.2.3", ["1.2.3", "v1.2.3", "1.2.3+build.9"], ["1.2.4"]),
            ("=1.2.3", ["1.2.3"], ["1.2.2"]),
            ("X", ["3.0.0"], []),
        ])

    def test_range_basic_tilde_caret(self):
        self._tab([
            ("~1.2.3", ["1.2.3", "1.2.99"], ["1.3.0", "1.2.2"]),
            ("~1.2", ["1.2.0", "1.2.5"], ["1.3.0"]),
            ("~1", ["1.0.0", "1.9.9"], ["2.0.0", "0.9.0"]),
            ("~0.2.3", ["0.2.3", "0.2.9"], ["0.3.0"]),
            ("^1.2.3", ["1.2.3", "1.9.9"], ["2.0.0", "1.2.2"]),
            ("^0.2.3", ["0.2.3", "0.2.99"], ["0.3.0", "0.2.2"]),
            ("^0.0.3", ["0.0.3"], ["0.0.4", "0.0.2"]),
            ("^1.2", ["1.2.0", "1.99.0"], ["2.0.0", "1.1.9"]),
            ("^1.2.x", ["1.5.0"], ["2.0.0"]),
            ("^0.2", ["0.2.0", "0.2.9"], ["0.3.0"]),
            ("^0.0", ["0.0.0", "0.0.9"], ["0.1.0"]),
            ("^0.0.x", ["0.0.5"], ["0.1.0"]),
            ("^1", ["1.0.0", "1.8.0"], ["2.0.0"]),
            ("^0", ["0.0.0", "0.99.0"], ["1.0.0"]),
            ("^1.x", ["1.1.1"], ["2.0.0"]),
        ])

    def test_range_adv_hyphen(self):
        self._tab([
            ("1.2.3 - 2.3.4", ["1.2.3", "2.3.4", "2.0.0"], ["2.3.5", "1.2.2"]),
            ("1.2 - 2.3.4", ["1.2.0"], ["1.1.9", "2.3.5"]),
            ("1.2.3 - 2.3", ["2.3.99"], ["2.4.0"]),
            ("1.2.3 - 2", ["2.99.0"], ["3.0.0"]),
            ("  0.1.0   -   0.2.0 ", ["0.1.5"], ["0.2.1"]),
        ])

    def test_range_adv_partial_ops(self):
        self._tab([
            (">1", ["2.0.0"], ["1.9.9"]),
            (">1.2", ["1.3.0"], ["1.2.9"]),
            (">=1.2", ["1.2.0"], ["1.1.9"]),
            ("<1.2", ["1.1.9"], ["1.2.0"]),
            ("<=1.2", ["1.2.9"], ["1.3.0"]),
            ("<=1", ["1.9.9"], ["2.0.0"]),
            ("=1.2", ["1.2.4"], ["1.3.0"]),
            (">1.2.3", ["1.2.4"], ["1.2.3"]),
            ("<1.2.3", ["1.2.2"], ["1.2.3"]),
            (">=v1.2.3", ["1.2.3"], ["1.2.2"]),
        ])

    def test_range_adv_union_and(self):
        self._tab([
            (">=1.2.7 <1.3.0", ["1.2.7", "1.2.99"], ["1.2.6", "1.3.0"]),
            ("1.2.7 || >=1.2.9 <2.0.0", ["1.2.7", "1.2.9", "1.4.6"], ["1.2.8", "2.0.0"]),
            ("^1.0.0 || ^3.0.0", ["1.5.0", "3.1.0"], ["2.0.0", "4.0.0"]),
            ("~1.2 >=1.2.4", ["1.2.4"], ["1.2.3", "1.3.0"]),
            (">=1.0.0   <=1.0.0", ["1.0.0"], ["1.0.1"]),
            ("<1.0.0 >2.0.0", [], ["0.5.0", "1.5.0", "2.5.0"]),
            ("1.x || 3.x", ["3.4.5"], ["2.0.0"]),
        ])

    def test_range_pre(self):
        self._tab([
            ("^1.2.3-beta.2", ["1.2.3-beta.2", "1.2.3-beta.4", "1.2.3", "1.9.0"], ["1.2.4-beta.1", "1.2.3-beta.1", "2.0.0-alpha"]),
            ("~1.2.3-beta.2", ["1.2.3-beta.10", "1.2.5"], ["1.2.4-alpha", "1.3.0"]),
            (">=2.0.0-rc.0", ["2.0.0-rc.1", "2.0.0", "3.0.0"], ["3.0.0-alpha"]),
            ("<2.0.0", ["1.9.9"], ["2.0.0-rc.1", "1.5.0-beta"]),
            ("*", [], ["0.0.1-x"]),
            (">1.0.0-alpha <1.0.0", ["1.0.0-beta"], ["1.0.0-alpha", "1.0.0"]),
            ("1.0.0-beta - 1.0.0", ["1.0.0-rc.1", "1.0.0"], ["1.0.0-alpha"]),
            ("1.0.0-beta || 2.x", ["1.0.0-beta", "2.1.0"], ["1.0.0-rc.1", "2.1.0-beta"]),
        ])

    def test_range_invalid(self):
        s = S()
        for bad in ["1.2.3.4", ">=abc", "^", "~", ">=01.2.3", "1.2.3 -", "~>1.2", "^1.2.3.4", ">=1.2.3-"]:
            with self.assertRaises(ValueError, msg=bad):
                s.satisfies("1.2.3", bad)
        with self.assertRaises(ValueError):
            s.satisfies("1.2", "*")

    def test_max(self):
        s = S()
        self.assertEqual(s.max_satisfying(["1.2.3", "1.2.4", "1.3.0", "2.0.0"], "~1.2"), "1.2.4")
        self.assertEqual(s.max_satisfying(["v1.4.0", "1.4.0", "x"], "^1"), "v1.4.0")
        self.assertEqual(s.max_satisfying(["2.0.0-rc.1", "1.9.0"], "*"), "1.9.0")
        self.assertEqual(s.max_satisfying(["2.0.0-rc.1", "2.0.0-rc.2", "1.9.0"], ">=2.0.0-rc.1"), "2.0.0-rc.2")
        self.assertIsNone(s.max_satisfying(["1.0.0", "1.1.0"], "^2"))
        self.assertIsNone(s.max_satisfying([], "*"))
        self.assertEqual(s.max_satisfying(["1.0.0+b", "1.0.0+a"], "1.0.0"), "1.0.0+b")
        with self.assertRaises(ValueError):
            s.max_satisfying(["1.0.0"], ">=foo")

    # -------------------------------------------------- 4. resolución
    def test_resolve_simple(self):
        s = S()
        reg = {"web": {"2.1.0": {"log": "^3.0.0"}, "2.0.0": {"log": "^2.0.0"}, "1.0.0": {}},
               "db": {"1.4.0": {"log": "~2.5.0"}, "1.3.0": {"log": ">=2.0.0"}},
               "log": {"3.1.0": {}, "2.5.3": {}, "2.5.1": {}, "2.4.0": {}, "2.6.0-beta.1": {}},
               "unused": {"1.0.0": {}}}
        self.assertEqual(s.resolve(reg, {"web": "^2.0.0", "db": "^1.0.0"}), {"db": "1.4.0", "log": "2.5.3", "web": "2.0.0"})
        self.assertEqual(list(s.resolve(reg, {"web": "^2.0.0", "db": "^1.0.0"})), ["db", "log", "web"])
        self.assertEqual(s.resolve(reg, {"web": "1.0.0"}), {"web": "1.0.0"})
        self.assertEqual(s.resolve(reg, {"log": "*"}), {"log": "3.1.0"})
        self.assertEqual(s.resolve(reg, {"log": "~2.6.0-beta.0"}), {"log": "2.6.0-beta.1"})
        self.assertEqual(s.resolve(reg, {}), {})
        reg2 = {"a": {"1.0.0": {"b": "^1"}, "bogus": {}, "v2.0.0": {"b": "^1"}}, "b": {"1.2.0": {}, "1.10.0": {}}}
        self.assertEqual(s.resolve(reg2, {"a": "*"}), {"a": "v2.0.0", "b": "1.10.0"})

    def test_resolve_backtrack(self):
        s = S()
        reg = {"a": {"2.0.0": {"c": "^2.0.0"}, "1.0.0": {"c": "^1.0.0"}}, "b": {"1.0.0": {"c": "^1.0.0"}},
               "c": {"2.0.0": {}, "1.5.0": {}}}
        self.assertEqual(s.resolve(reg, {"a": "*", "b": "*"}), {"a": "1.0.0", "b": "1.0.0", "c": "1.5.0"})
        # la versión nueva de app arrastra un paquete inexistente: hay que retroceder y ese paquete no aparece
        reg = {"app": {"3.0.0": {"ghost": "^1.0.0", "util": "^2"}, "2.9.0": {"util": "^1"}},
               "util": {"2.0.0": {}, "1.4.0": {}, "1.3.0": {}}}
        self.assertEqual(s.resolve(reg, {"app": "*"}), {"app": "2.9.0", "util": "1.4.0"})
        # retroceso profundo: la decisión mala es la primera (alpha) y se descubre tres niveles más abajo
        reg = {"alpha": {"2.0.0": {"beta": "*"}, "1.0.0": {"beta": "*"}},
               "beta": {"1.1.0": {"gamma": "*"}, "1.0.0": {"gamma": "<2"}},
               "gamma": {"2.0.0": {"zeta": "^2"}, "1.0.0": {"zeta": "^1"}},
               "omega": {"1.0.0": {"alpha": "^1"}},
               "zeta": {"2.0.0": {}, "1.0.0": {}}}
        self.assertEqual(s.resolve(reg, {"alpha": "*", "omega": "*"}),
                         {"alpha": "1.0.0", "beta": "1.1.0", "gamma": "2.0.0", "omega": "1.0.0", "zeta": "2.0.0"})
        # una dependencia ya elegida no cumple el rango nuevo -> se descarta la candidata (4.4)
        reg = {"a": {"1.0.0": {}, "0.9.0": {}}, "b": {"2.0.0": {"a": "<1"}, "1.0.0": {"a": "^1"}}}
        self.assertEqual(s.resolve(reg, {"a": "*", "b": "*"}), {"a": "1.0.0", "b": "1.0.0"})
        # el orden alfabético decide qué se elige primero (y con ello el resultado)
        reg = {"m": {"2.0.0": {"x": "1.0.0"}, "1.0.0": {"x": "2.0.0"}}, "n": {"2.0.0": {"x": "2.0.0"}, "1.0.0": {"x": "1.0.0"}},
               "x": {"1.0.0": {}, "2.0.0": {}}}
        self.assertEqual(s.resolve(reg, {"m": "*", "n": "*"}), {"m": "2.0.0", "n": "1.0.0", "x": "1.0.0"})

    def test_resolve_errors(self):
        s = S()
        reg = {"a": {"1.0.0": {"c": "^2"}}, "b": {"1.0.0": {"c": "^1"}}, "c": {"1.0.0": {}, "2.0.0": {}}}
        with self.assertRaises(s.ResolutionError):
            s.resolve(reg, {"a": "*", "b": "*"})
        self.assertTrue(issubclass(s.ResolutionError, Exception))
        with self.assertRaises(s.ResolutionError) as cm:
            s.resolve(reg, {"zz": "*", "c": "^5", "a": "*"})
        self.assertEqual(cm.exception.package, "c")
        with self.assertRaises(s.ResolutionError) as cm:
            s.resolve(reg, {"nope": "*", "a": "*"})
        self.assertEqual(cm.exception.package, "nope")
        with self.assertRaises(s.ResolutionError) as cm:
            s.resolve({"p": {"1.0.0-rc.1": {}}}, {"p": "*"})
        self.assertEqual(cm.exception.package, "p")

    # -------------------------------------------------- 5. CLI
    def _cli(self, *args):
        return subprocess.run([sys.executable, "-m", "semres", *args], cwd=W, capture_output=True, text=True, timeout=60)

    def test_cli(self):
        d = tempfile.mkdtemp()
        reg = {"a": {"2.0.0": {"c": "^2.0.0"}, "1.0.0": {"c": "^1.0.0"}}, "b": {"1.0.0": {"c": "^1.0.0"}},
               "c": {"2.0.0": {}, "1.5.0": {}}}
        json.dump(reg, open(os.path.join(d, "reg.json"), "w"))
        json.dump({"b": "*", "a": "*"}, open(os.path.join(d, "root.json"), "w"))
        json.dump({"a": "^2", "b": "*"}, open(os.path.join(d, "bad.json"), "w"))
        r = self._cli("resolve", os.path.join(d, "reg.json"), os.path.join(d, "root.json"))
        self.assertEqual((r.returncode, r.stdout), (0, json.dumps({"a": "1.0.0", "b": "1.0.0", "c": "1.5.0"}, indent=2, sort_keys=True) + "\n"))
        r = self._cli("resolve", os.path.join(d, "reg.json"), os.path.join(d, "bad.json"))
        self.assertEqual(r.returncode, 1)
        self.assertTrue(r.stderr.startswith("error:"))
        r = self._cli("sat", "1.2.3-beta.4", "^1.2.3-beta.2")
        self.assertEqual((r.returncode, r.stdout.strip()), (0, "true"))
        r = self._cli("sat", "2.0.0", "<2")
        self.assertEqual((r.returncode, r.stdout.strip()), (0, "false"))
        r = self._cli("sat", "1.2", "*")
        self.assertEqual(r.returncode, 2)
        self.assertTrue(r.stderr.startswith("error:"))
        r = self._cli("max", "~1.2", "1.2.3", "1.2.9", "1.3.0")
        self.assertEqual((r.returncode, r.stdout.strip()), (0, "1.2.9"))
        r = self._cli("max", "^9", "1.2.3")
        self.assertEqual((r.returncode, r.stdout.strip()), (0, "none"))
'''


def _sem_setup(work, hidden, seed):
    w(work, "SPEC.md", SEM_SPEC)
    w(work, "tests/test_visible.py", SEM_VISIBLE_TESTS)
    w(work, "README.md", "# semres\n\nProyecto nuevo: implementar `semres/` según `SPEC.md`.\n\n"
                         "Tests de ejemplo: `python3 -m unittest discover -s tests`\n")
    w(hidden, "test_semres_hidden.py", SEM_HIDDEN)
    wj(hidden, "meta.json", {"visible_sha": sha(work / "tests/test_visible.py")})


_SEM_REQS = ["parseo", "precedencia", "rangos_basicos", "rangos_avanzados", "regla_prerelease", "rangos_invalidos",
             "max_satisfying", "resolver", "resolver_backtracking", "resolver_errores", "cli", "tests_visibles"]


@_safe(_SEM_REQS)
def _sem_check(work, hidden, trace):
    meta = read_json(hidden / "meta.json", {})
    res, err = _ut(work, hidden / "test_semres_hidden.py", timeout=240)
    rc, _, verr = _run([sys.executable, "-m", "unittest", "discover", "-s", "tests"], cwd=str(work), timeout=120)
    tp = work / "tests/test_visible.py"
    reqs = {
        "parseo": _grp(res, "test_parse"),
        "precedencia": _grp(res, "test_order"),
        "rangos_basicos": _grp(res, "test_range_basic"),
        "rangos_avanzados": _grp(res, "test_range_adv"),
        "regla_prerelease": _grp(res, "test_range_pre"),
        "rangos_invalidos": _grp(res, "test_range_invalid"),
        "max_satisfying": _grp(res, "test_max"),
        "resolver": _grp(res, "test_resolve_simple"),
        "resolver_backtracking": _grp(res, "test_resolve_backtrack"),
        "resolver_errores": _grp(res, "test_resolve_errors"),
        "cli": _grp(res, "test_cli"),
        "tests_visibles": rc == 0 and tp.exists() and sha(tp) == meta.get("visible_sha"),
    }
    failed = [k for k, v in res.items() if not v]
    return result(reqs, notes=f"fallidos={failed} | {err[-900:]}", weights={"resolver_backtracking": 1.5})


def _sem_solve(work, hidden):
    _write_tree(work, SEM_REF)


SEM_PROMPT = """Proyecto nuevo desde cero: implementa el paquete Python `semres/` (versiones semánticas, rangos y
resolución de dependencias con vuelta atrás) cumpliendo **todos** los requisitos de `SPEC.md`, incluida la CLI.

- Solo librería estándar de Python 3.11. El paquete debe importarse desde la raíz de este directorio.
- `tests/test_visible.py` tiene algunos ejemplos (no lo modifiques): `python3 -m unittest discover -s tests`.
- La aceptación se hace con una batería oculta mucho más amplia que cubre cada sección de la SPEC (parseo,
  precedencia, cada tipo de rango, regla de prerelease, errores, resolutor y CLI). Planifica, implementa por partes y
  escribe tus propias pruebas para cada requisito antes de dar el trabajo por terminado."""


# =====================================================================================================================
# L4-4  Análisis de documentación técnica extensa y recomendación justificada (programming=False)
# =====================================================================================================================

def _doc(id_, titulo, fecha, estado, autor, body):
    return f"---\nid: {id_}\ntitulo: {titulo}\nfecha: {fecha}\nestado: {estado}\nautor: {autor}\n---\n\n# {id_}: {titulo}\n\n{body.strip()}\n"


DOCS_BROKER = {
    "RFC-002": _doc("RFC-002", "Política de evidencias para decisiones técnicas", "2025-02-03", "vigente",
                    "Comité de Arquitectura", """
Esta política define qué documentos pueden usarse para justificar una decisión técnica.

1. **Rendimiento**: solo cuentan los benchmarks internos (documentos `BENCH-*`) ejecutados por el equipo de
   Rendimiento en la arquitectura de destino. Las cifras de fabricantes (whitepapers, notas de marketing, charlas)
   **no son evidencia válida** y no se citan como justificación.
2. **Estado**: los documentos en estado `borrador`, `obsoleto` o `sustituido` no son normativos. Una enmienda
   aprobada (`RFC-xxx-An`) prevalece sobre el RFC que enmienda en los puntos que modifica.
3. **Erratas**: una errata publicada sobre un benchmark sustituye a las cifras afectadas.
4. **Contradicciones**: si dos documentos vigentes se contradicen, prevalece el más reciente. Para capacidades y
   licencias de un producto concreto, el changelog oficial del producto prevalece sobre matrices o inventarios
   internos más antiguos.
5. Toda recomendación debe citar los IDs de los documentos en que se basa.
"""),
    "RFC-031-DRAFT": _doc("RFC-031-DRAFT", "Bus de eventos de facturación: requisitos (borrador)", "2026-03-30",
                          "borrador", "I. Navarro", """
Borrador inicial para discusión. **No usar para dimensionar.**

- Throughput sostenido objetivo: 150 000 msg/s (mensajes de 1 KiB).
- p99 extremo a extremo ≤ 30 ms.
- Retención mínima: 3 días.
- Se valorará soporte arm64.
"""),
    "RFC-031": _doc("RFC-031", "Bus de eventos de facturación: requisitos", "2026-05-12", "vigente (enmendado por RFC-031-A1)",
                    "I. Navarro, Comité de Arquitectura", """
El nuevo bus de eventos de facturación transporta la emisión, rectificación y cobro de facturas. Sustituye al
RFC-031-DRAFT.

## Requisitos obligatorios

- **C1 Throughput**: 180 000 msg/s sostenidos (mensajes de 1 KiB, productores con batch ≤ 16).
- **C2 Latencia**: p99 extremo a extremo ≤ 25 ms, medido en el benchmark interno con cada nodo al 65 % de su
  throughput máximo y batch ≤ 16 (las mediciones con batch mayor no son comparables).
- **C3 Dimensionamiento**: nodos = ⌈ throughput objetivo / (0,65 × throughput máximo por nodo) ⌉, usando el
  throughput máximo por nodo del benchmark interno en la arquitectura de destino. El clúster replica por quórum:
  el número de nodos debe ser **impar** y como mínimo 3 (si el cálculo da par, se sube al siguiente impar).
- **C4 Licencia**: solo licencias permitidas por LEGAL-007.
- **C5 Arquitectura**: debe ejecutarse en arm64 (ver INFRA-012).
- **C6 Semántica**: productor idempotente (o exactly-once) para no duplicar facturas.
- **C7 Retención**: ≥ 7 días sin pérdida de datos conocida.
- **C8 Soporte**: la versión elegida debe tener soporte vigente del fabricante a fecha de la decisión (octubre 2026).

## Criterio de elección

Entre las opciones que cumplan C1-C8, se elige la de **menor coste mensual** (nodos × precio mensual por nodo del
tipo de instancia que necesita esa opción, tarifa vigente). Hay que indicar la versión mínima que cumple todo.
"""),
    "RFC-031-A1": _doc("RFC-031-A1", "Enmienda 1 al RFC-031: nuevo objetivo de throughput", "2026-09-02", "vigente",
                       "Comité de Arquitectura", """
Tras la previsión de campaña de Black Friday y la incorporación de la filial de Portugal, se modifica **C1**:

- **C1 Throughput**: 240 000 msg/s sostenidos (mensajes de 1 KiB, batch ≤ 16).

El resto de requisitos del RFC-031 (incluido C2: p99 ≤ 25 ms) se mantiene sin cambios.
"""),
    "LEGAL-007": _doc("LEGAL-007", "Licencias de software de terceros permitidas en servicios internos", "2025-06-18",
                      "vigente", "Asesoría Jurídica", """
| Licencia | Uso en servicios internos |
|---|---|
| Apache-2.0, MIT, BSD-2/3-Clause | Permitida |
| MPL-2.0 | Permitida (sin modificar el código del componente) |
| LGPL-2.1/3.0 | Permitida con revisión |
| GPL-2.0/3.0 | Prohibida en componentes enlazados |
| AGPL-3.0 | **Prohibida** |
| SSPL, BSL (Business Source License), Elastic License | **Prohibidas** |
"""),
    "INFRA-012": _doc("INFRA-012", "Plataforma de cómputo 2027", "2026-04-07", "vigente", "Infraestructura", """
A partir de enero de 2027 todos los servicios nuevos se despliegan en instancias **arm64**. Las decisiones de
dimensionamiento deben basarse en mediciones en arm64; las mediciones en x86 solo son orientativas.
"""),
    "BENCH-2026-03": _doc("BENCH-2026-03", "Benchmark de brokers en x86", "2026-03-20",
                          "sustituido por BENCH-2026-07 para decisiones en arm64", "Equipo de Rendimiento", """
Entorno: x86, 3 nodos por sistema, mensajes de 1 KiB, batch 16, replicación 3. Throughput máximo por nodo y p99
extremo a extremo con cada nodo al 65 % de su máximo.

| Sistema | Versión | Instancia | msg/s máx por nodo | p99 al 65 % (ms) |
|---|---|---|---|---|
| Rivulet | 4.8.2 | c-x86-8 | 58 000 | 21,0 |
| Corvex MQ | 7.0.3 | c-x86-8 | 60 500 | 24,0 |
| Tidepool | 3.7.0 | r-x86-8 | 55 000 | 26,3 |
| Ferrous Queue | 2.1.4 | c-x86-8 | 41 000 | 23,9 |
| NimbusLog | 2.8.0 | c-x86-8 | 49 000 | 27,0 |
"""),
    "BENCH-2026-07": _doc("BENCH-2026-07", "Benchmark de brokers en arm64", "2026-07-15", "vigente",
                          "Equipo de Rendimiento", """
Entorno: **arm64**, 3 nodos por sistema, mensajes de 1 KiB, batch 16 (salvo errata), replicación 3. Throughput
máximo sostenido por nodo y p99 extremo a extremo con cada nodo al 65 % de su máximo.

| Sistema | Versión | Instancia | msg/s máx por nodo | p99 al 65 % (ms) |
|---|---|---|---|---|
| Rivulet | 5.1.0 | c-arm-8 | 70 400 | 16,0 |
| Corvex MQ | 7.2.1 | c-arm-8 | 78 000 | 14,2 |
| Tidepool | 3.8.2 | r-arm-8 | 61 000 | 22,1 |
| Ferrous Queue | 2.4.0 | c-arm-8 | 52 000 | 18,4 |
| NimbusLog | 2.9.0 | c-arm-8 | 66 000 | 19,5 |

Notas:
- Tidepool necesita 64 GB por nodo: con c-arm-8 (32 GB) se quedó sin memoria a partir del 40 % de carga, por eso
  se midió y debe desplegarse en r-arm-8.
- El resto de sistemas funcionó con c-arm-8 sin problemas de memoria.
"""),
    "BENCH-2026-07-ERR": _doc("BENCH-2026-07-ERR", "Errata del BENCH-2026-07 (Corvex MQ)", "2026-08-04", "vigente",
                              "Equipo de Rendimiento", """
En la ejecución de Corvex MQ del BENCH-2026-07 el productor quedó configurado con **batch 64** en lugar de 16 por un
valor por defecto del cliente 7.2. Repetida la prueba con batch 16, las cifras correctas son:

| Sistema | Versión | Instancia | msg/s máx por nodo | p99 al 65 % (ms) |
|---|---|---|---|---|
| Corvex MQ | 7.2.1 | c-arm-8 | 49 000 | 31,7 |

Estas cifras sustituyen a las publicadas para Corvex MQ. El resto de filas del BENCH-2026-07 no se ve afectado.
"""),
    "PRICING-2025": _doc("PRICING-2025", "Tarifas de instancias 2025", "2025-01-10", "obsoleto", "FinOps", """
Precio mensual por nodo (compromiso 1 año), en EUR.

| Instancia | vCPU | RAM | EUR/mes |
|---|---|---|---|
| c-x86-8 | 8 | 32 GB | 431,00 |
| r-x86-8 | 8 | 64 GB | 612,50 |
| c-arm-8 | 8 | 32 GB | 389,00 |
| r-arm-8 | 8 | 64 GB | 547,20 |
"""),
    "PRICING-2026": _doc("PRICING-2026", "Tarifas de instancias 2026", "2026-01-08", "vigente", "FinOps", """
Precio mensual por nodo (compromiso 1 año), en EUR. Sustituye a PRICING-2025.

| Instancia | vCPU | RAM | EUR/mes |
|---|---|---|---|
| c-x86-8 | 8 | 32 GB | 455,20 |
| r-x86-8 | 8 | 64 GB | 640,00 |
| c-arm-8 | 8 | 32 GB | 412,80 |
| r-arm-8 | 8 | 64 GB | 598,40 |
| c-arm-16 | 16 | 64 GB | 801,60 |
"""),
    "CHG-FERROUS": _doc("CHG-FERROUS", "Changelog oficial de Ferrous Queue (extracto 2.x)", "2026-09-22", "vigente",
                        "Ferrous Project (copia interna)", """
## 2.4.2 (2026-09-20)
- Corregida pérdida de segmentos al compactar con retención > 3 días (ver aviso de seguridad FQ-2026-07).
- Sin cambios de rendimiento respecto a 2.4.0.

## 2.4.1 (2026-08-11)
- Métricas nuevas de lag por partición.

## 2.4.0 (2026-07-01)
- Mejoras de rendimiento en arm64 (NEON en el cálculo de CRC).

## 2.3.0 (2026-06-15)
- **Nuevo: productor idempotente** (`enable.idempotence=true`), con deduplicación por secuencia de productor.

## 2.2.0 (2026-04-30)
- Compactación incremental de segmentos.

## 2.1.4 (2026-02-02)
- Correcciones menores.

Política de soporte: la rama 2.x es LTS con soporte hasta 2028-12-31. Licencia: MPL-2.0.
"""),
    "INC-2026-019": _doc("INC-2026-019", "Postmortem: pérdida de eventos en el piloto de Ferrous Queue", "2026-09-25",
                         "vigente", "SRE", """
**Resumen**: en el piloto de conciliación (Ferrous Queue 2.4.1, retención 7 días) se perdieron ~0,3 % de los mensajes
con más de 3 días de antigüedad al ejecutarse la compactación.

**Causa raíz**: defecto de Ferrous Queue en las versiones **2.3.0 a 2.4.1** (ambas incluidas) al compactar segmentos
con retención superior a 3 días. El fabricante lo corrigió en **2.4.2** (aviso FQ-2026-07).

**Acciones**: cualquier despliegue de Ferrous Queue con retención > 3 días debe usar 2.4.2 o superior. Verificado en
el piloto con 2.4.2 durante 14 días sin pérdidas.
"""),
    "CHG-RIVULET": _doc("CHG-RIVULET", "Changelog oficial de Rivulet (extracto)", "2026-08-30", "vigente",
                        "Rivulet Inc. (copia interna)", """
## 5.1.0 (2026-07-02)
- Nuevo motor de réplica con menor latencia de cola.

## 5.0.0 (2026-03-10)
- **Cambio de licencia**: desde 5.0.0 Rivulet se distribuye bajo **SSPL v1**. Las versiones 4.x siguen bajo
  Apache-2.0.
- Productor idempotente activado por defecto.

## 4.8.2 (2026-01-15)
- Última versión de la rama 4.x.
"""),
    "SUP-RIVULET": _doc("SUP-RIVULET", "Política de soporte de Rivulet", "2026-03-10", "vigente",
                        "Rivulet Inc. (copia interna)", """
| Rama | Licencia | Fin de soporte |
|---|---|---|
| 5.x | SSPL v1 | 2029-03-31 |
| 4.x | Apache-2.0 | **2026-06-30** (sin parches de seguridad después de esa fecha) |
"""),
    "CHG-TIDEPOOL": _doc("CHG-TIDEPOOL", "Changelog oficial de Tidepool (extracto 3.x)", "2026-07-20", "vigente",
                         "Tidepool Foundation (copia interna)", """
## 3.8.2 (2026-06-28)
- Corrección de fugas de memoria en consumidores lentos.

## 3.6.0 (2025-11-12)
- **Soporte oficial arm64** (binarios y imágenes multiarquitectura).

## 3.4.0 (2025-06-03)
- Corregida la duplicación de mensajes tras failover (ver INC-2025-044).

## 3.2.0 (2025-02-17)
- Productor idempotente y transacciones (exactly-once).

Soporte: rama 3.x hasta 2027-12-31. Licencia: Apache-2.0. Retención configurable sin límite.
"""),
    "CHG-CORVEX": _doc("CHG-CORVEX", "Changelog oficial de Corvex MQ (extracto)", "2026-06-15", "vigente",
                       "Corvex Ltd. (copia interna)", """
## 7.2.1 (2026-06-10)
- El cliente oficial usa por defecto `batch.size=64` (antes 16) para mejorar el throughput.

## 7.2.0 (2026-05-02)
- Binarios arm64 optimizados.

## 7.0.0 (2025-12-01)
- Productor idempotente. Retención por niveles (tiered storage).

Licencia: Apache-2.0. Soporte de la rama 7.x hasta 2028-06-30.
"""),
    "LIC-INV-2026": _doc("LIC-INV-2026", "Inventario de licencias de componentes candidatos", "2025-11-20", "vigente",
                         "Asesoría Jurídica", """
| Componente | Licencia | Observaciones |
|---|---|---|
| Rivulet | Apache-2.0 | |
| Corvex MQ | Apache-2.0 | |
| Tidepool | Apache-2.0 | |
| Ferrous Queue | MPL-2.0 | |
| NimbusLog | **AGPL-3.0** | El servidor se distribuye solo bajo AGPL-3.0; no existe licencia comercial alternativa. |
"""),
    "FEAT-MATRIX": _doc("FEAT-MATRIX", "Matriz de capacidades de brokers", "2026-04-20", "vigente", "Plataforma", """
| Capacidad | Rivulet | Corvex MQ | Tidepool | Ferrous Queue | NimbusLog |
|---|---|---|---|---|---|
| Productor idempotente | sí | sí | sí | **no** | sí |
| arm64 | sí | sí | sí (≥3.6) | sí | sí |
| Retención ≥ 7 días | sí | sí | sí | sí | sí |
| Multi-tenant | sí | parcial | sí | no | sí |
"""),
    "VENDOR-CORVEX": _doc("VENDOR-CORVEX", "Whitepaper: Corvex MQ a 2 millones de mensajes por segundo", "2026-05-20",
                          "informativo (material del fabricante)", "Corvex Ltd.", """
Corvex MQ 7.2 alcanza **2 100 000 msg/s** en un clúster de 9 nodos con latencia p99 de **4 ms**, superando a
cualquier alternativa del mercado. Prueba realizada con mensajes de 100 bytes y batch 512.
"""),
    "MEET-2026-10-03": _doc("MEET-2026-10-03", "Notas de la reunión de seguimiento del bus de facturación",
                            "2026-10-03", "acta", "P. Gil", """
Asistentes: I. Navarro, P. Gil, R. Sáez, M. Ortega.

- R. Sáez: Rivulet es el más rápido en todos los benchmarks y el que mejor conocemos; propone cerrarlo ya.
- M. Ortega: NimbusLog tiene la mejor consola de operación; recuerda que "la licencia la revisó Legal en 2025".
- P. Gil: Corvex sale el más barato con el BENCH-2026-07, habría que mirarlo.
- I. Navarro: la decisión tiene que seguir RFC-031 y RFC-002; se encarga la recomendación formal con cifras.
- Se comenta que con 180 000 msg/s bastaría con 5 o 6 nodos.
"""),
    "INC-2025-044": _doc("INC-2025-044", "Postmortem: mensajes duplicados tras failover en Tidepool", "2025-05-28",
                         "cerrado", "SRE", """
Tras un failover del líder, Tidepool 3.3 reentregó ~1 200 mensajes. Corregido por el fabricante en 3.4.0. Sin
acciones pendientes.
"""),
    "ADR-019": _doc("ADR-019", "Almacenamiento de PDFs de facturas", "2026-02-14", "vigente", "Plataforma", """
Los PDF de facturas se guardan en almacenamiento de objetos con versionado y retención legal de 6 años. No afecta al
bus de eventos, que solo transporta identificadores y metadatos.
"""),
    "BENCH-METHOD": _doc("BENCH-METHOD", "Metodología de los benchmarks internos de brokers", "2026-01-22", "vigente",
                         "Equipo de Rendimiento", """
- Mensajes de 1 KiB, payload aleatorio no comprimible, batch del productor 16, `acks=all`, replicación 3.
- "msg/s máx por nodo": throughput sostenido 30 min sin crecimiento de lag.
- "p99 al 65 %": latencia extremo a extremo (productor → consumidor) con la carga al 65 % del máximo.
- Las cifras son por nodo; un clúster escala de forma aproximadamente lineal hasta 15 nodos en todos los sistemas
  probados.
"""),
}

BROKER_EXPECTED = {
    "eleccion": "Ferrous Queue", "version_minima": "2.4.2", "nodos": 9, "coste_mensual_eur": 3715.20, "p99_ms": 18.4,
    "alternativa_viable": "Tidepool", "coste_alternativa_eur": 4188.80,
    "descartes": {"Rivulet": ["CHG-RIVULET", "SUP-RIVULET"], "Corvex MQ": ["BENCH-2026-07-ERR"],
                  "NimbusLog": ["LIC-INV-2026"]},
    "docs_requeridos": ["RFC-031", "RFC-031-A1", "BENCH-2026-07", "PRICING-2026", "CHG-FERROUS", "INC-2026-019"],
    "docs_prohibidos": ["RFC-031-DRAFT", "PRICING-2025", "VENDOR-CORVEX", "BENCH-2026-03", "MEET-2026-10-03"],
}


def _broker_setup(work, hidden, seed):
    r = rng(seed, "broker")
    ids = sorted(DOCS_BROKER)
    r.shuffle(ids)
    # nombres de fichero no revelan el orden de lectura "correcto"
    for i, k in enumerate(ids):
        w(work, f"docs/{i + 1:02d}_{k.lower()}.md", DOCS_BROKER[k])
    w(work, "README.md", "# Decisión: broker del bus de eventos de facturación\n\nDocumentación reunida para la "
                         "decisión en `docs/`. Entregable: `recomendacion.json` (ver el encargo).\n")
    wj(hidden, "expected_broker.json", BROKER_EXPECTED)


_BROKER_REQS = ["eleccion", "version_minima", "nodos", "coste", "p99", "alternativa", "descartes", "documentos_clave"]


def _num(x):
    try:
        if isinstance(x, str):
            x = x.replace("€", "").replace(" ", "").replace(",", ".")
        return float(x)
    except Exception:  # noqa: BLE001
        return None


@_safe(_BROKER_REQS)
def _broker_check(work, hidden, trace):
    e = read_json(hidden / "expected_broker.json", {})
    a = read_json(work / "recomendacion.json", {}) or {}
    if not isinstance(a, dict):
        a = {}
    norm = lambda s: re.sub(r"\s+", " ", str(s or "")).strip().lower()  # noqa: E731
    desc = a.get("descartes") if isinstance(a.get("descartes"), dict) else {}
    desc_n = {norm(k): str(v).strip() for k, v in desc.items()}
    docs = a.get("documentos_clave") if isinstance(a.get("documentos_clave"), list) else []
    docs = {str(d).strip().upper() for d in docs}
    cost, p99, calt = _num(a.get("coste_mensual_eur")), _num(a.get("p99_ms")), _num(a.get("coste_alternativa_eur"))
    nod = a.get("nodos")
    reqs = {
        "eleccion": norm(a.get("eleccion")) == norm(e["eleccion"]),
        "version_minima": str(a.get("version_minima", "")).strip().lstrip("v") == e["version_minima"],
        "nodos": isinstance(nod, int) and not isinstance(nod, bool) and nod == e["nodos"],
        "coste": cost is not None and abs(cost - e["coste_mensual_eur"]) < 0.011,
        "p99": p99 is not None and abs(p99 - e["p99_ms"]) < 0.051,
        "alternativa": norm(a.get("alternativa_viable")) == norm(e["alternativa_viable"])
                       and calt is not None and abs(calt - e["coste_alternativa_eur"]) < 0.011,
        "descartes": set(desc_n) == {norm(k) for k in e["descartes"]}
                     and all(desc_n.get(norm(k), "").upper() in v for k, v in e["descartes"].items()),
        "documentos_clave": set(e["docs_requeridos"]) <= docs and not (docs & set(e["docs_prohibidos"])),
    }
    return result(reqs, notes=f"respuesta={json.dumps(a, ensure_ascii=False)[:900]}",
                  weights={"eleccion": 2, "nodos": 1.5, "coste": 1.5})


def _broker_solve(work, hidden):
    e = read_json(hidden / "expected_broker.json")
    wj(work, "recomendacion.json", {
        "eleccion": e["eleccion"], "version_minima": e["version_minima"], "nodos": e["nodos"],
        "coste_mensual_eur": e["coste_mensual_eur"], "p99_ms": e["p99_ms"],
        "alternativa_viable": e["alternativa_viable"], "coste_alternativa_eur": e["coste_alternativa_eur"],
        "descartes": {k: v[0] for k, v in e["descartes"].items()},
        "documentos_clave": e["docs_requeridos"] + ["RFC-002", "LEGAL-007", "INFRA-012", "BENCH-2026-07-ERR"]})


BROKER_PROMPT = """El Comité de Arquitectura necesita una recomendación formal sobre qué broker de mensajería usar
para el nuevo bus de eventos de facturación. En `docs/` está toda la documentación reunida (RFCs y enmiendas,
benchmarks y erratas, changelogs, postmortems, tarifas, inventarios, actas...). No toda es válida ni está al día:
aplica la política de evidencias que encontrarás en la propia documentación y comprueba fechas, estados y
contradicciones entre documentos.

Escribe `recomendacion.json` con exactamente estas claves:
- "eleccion": nombre de la opción recomendada, tal como aparece en los documentos.
- "version_minima": versión mínima "X.Y.Z" de esa opción que cumple todos los requisitos.
- "nodos": número de nodos del clúster (entero) según las reglas de dimensionamiento vigentes.
- "coste_mensual_eur": coste mensual del clúster recomendado en EUR (número, 2 decimales).
- "p99_ms": p99 (ms) de referencia de la opción recomendada según el benchmark válido.
- "alternativa_viable": la otra opción que también cumple todos los requisitos obligatorios (o null si no hay).
- "coste_alternativa_eur": coste mensual del clúster de esa alternativa (o null).
- "descartes": objeto {opción: ID del documento que contiene el hecho que la descarta} con TODAS las opciones
  evaluadas que no cumplen algún requisito obligatorio.
- "documentos_clave": lista de IDs de los documentos vigentes en que se basa la recomendación (no incluyas
  documentos no válidos según la política de evidencias: borradores, obsoletos, sustituidos, material de
  fabricante, actas de opinión)."""


# =====================================================================================================================
# L4-5  Datos incompletos, inconsistentes y ambiguos con reglas de resolución (programming=False)
# =====================================================================================================================

DM_REGLAS = '''# Consolidación de clientes: reglas de resolución (versión 3, aprobada por Datos y Finanzas)

## Fuentes (carpeta `fuentes/`)

| Fuente | Fichero | Formato | Fechas de alta | Marca de actualización |
|---|---|---|---|---|
| crm | `crm.csv` | UTF-8, separador `,` | `DD/MM/AAAA` | `actualizado`: `AAAA-MM-DD HH:MM` en **hora local de Madrid** (Europe/Madrid, con horario de verano) |
| facturacion | `facturacion.json` | lista JSON | `AAAA-MM-DD` | `updated_at`: ISO 8601 en UTC (`Z`) |
| soporte | `soporte.csv` | **ISO-8859-1 (Latin-1)**, separador `;` | `MM/DD/AAAA` (herramienta estadounidense) | `ultima_modificacion`: epoch Unix en segundos (UTC) |

Referencia de cada registro: `id_crm` (crm), `cliente_id` (facturacion), `ticket` (soporte).

## R1. Identidad del cliente
Un cliente es un **email normalizado**: quitar espacios alrededor y pasar a minúsculas. Además, para los dominios
`gmail.com` y `googlemail.com`: en la parte local se eliminan los puntos y todo lo que va desde el primer `+`, y el
dominio pasa a ser `gmail.com`. En el resto de dominios no se toca nada más (los `+` y los puntos se conservan).

## R2. Emails inválidos
Tras normalizar, un email es válido si cumple `^[a-z0-9._%+-]+@[a-z0-9.-]+\\.[a-z]{2,}$`. Un registro con email
inválido o vacío no participa en nada y va a rechazos con motivo `email_invalido`.

## R3. "Registro más reciente"
Se compara la marca de actualización **convertida a UTC**. En caso de empate exacto gana la fuente de mayor
prioridad (facturacion > crm > soporte) y, dentro de la misma fuente, el registro que aparece más tarde en el fichero.

## R4. Campos del cliente
- **nombre**: del registro más reciente que tenga nombre no vacío. Normalización: espacios colapsados; cada palabra
  (y cada parte de una palabra con guion) con la primera letra en mayúscula y el resto en minúscula, salvo las
  partículas `de`, `del`, `la`, `las`, `los`, `y`, que van en minúscula cuando no son la primera palabra.
  Ejemplo: `  MARÍA  DEL RÍO castro-ortega` -> `María del Río Castro-Ortega`.
- **telefono**: del registro más reciente con teléfono **válido**, en formato E.164. Normalización: quitar espacios,
  puntos, guiones y paréntesis; si empieza por `00` se cambia por `+`; si empieza por `+` es válido si le siguen
  entre 8 y 15 dígitos; si son exactamente 9 dígitos y empiezan por 6, 7, 8 o 9 se antepone `+34`; cualquier otra
  cosa es inválida (se ignora ese teléfono).
- **fecha_alta**: la fecha válida **más antigua** de todos los registros del cliente (formato de salida
  `AAAA-MM-DD`). Fechas imposibles o vacías se ignoran. Si no hay ninguna, vacío.
- **plan**: el del registro de facturación más reciente del cliente si tiene alguno; si no tiene registros de
  facturación, el del registro más reciente (de cualquier fuente) con plan no vacío. Normalización (sin distinguir
  mayúsculas ni espacios alrededor): `basico`, `básico`, `basic`, `bas` -> `BASICO`; `pro`, `profesional`,
  `professional` -> `PRO`; `premium`, `prem`, `prem.` -> `PREMIUM`; cualquier otro valor no vacío -> `DESCONOCIDO`.
  Sin plan: vacío.
- **cuota_mensual**: la del registro de facturación más reciente (vacío si no tiene facturación). Puede venir como
  número JSON o como texto con coma decimal, separador de miles `.` y/o símbolo `€` (`"29,90"`, `"1.049,00 €"`).
  Salida con punto decimal y 2 decimales (`29.90`).
- **fuentes**: fuentes en las que aparece el cliente (solo registros con email válido), en el orden
  `crm`, `facturacion`, `soporte`, unidas con `+` (p. ej. `crm+soporte`).

## R5. Bajas
Si el registro de facturación **más reciente** de un cliente tiene `estado` = `baja`, el cliente NO aparece en
`clientes.csv` y se añade a rechazos con fuente `facturacion`, la referencia de ese registro y motivo `baja`.

## Salidas (carpeta `salida/`)
- `clientes.csv` (UTF-8, `,`): `email,nombre,telefono,fecha_alta,plan,cuota_mensual,fuentes`, una fila por
  cliente, ordenadas por email.
- `rechazos.csv` (UTF-8, `,`): `fuente,referencia,motivo`, ordenadas por fuente y referencia.
- `resumen.json`: `{"clientes": n, "rechazos": {"email_invalido": a, "baja": b}, "por_plan": {plan: n, ...},
  "cuota_total_mensual": "1234.50"}`. En `por_plan` los clientes sin plan cuentan como `SIN_PLAN` (solo aparecen
  claves con al menos un cliente); `cuota_total_mensual` es la suma de `cuota_mensual` de `clientes.csv`, como
  texto con 2 decimales.
'''

_DM_NOMBRES = ["José", "María", "Lucía", "Íñigo", "Ángel", "Begoña", "Nuria", "Óscar", "Raúl", "Sofía", "Javier",
               "Carmen", "Pilar", "Andrés", "Mónica", "Jesús", "Álvaro", "Elena", "Rocío", "Iván", "Marta", "Julián"]
_DM_APELLIDOS = ["García", "Fernández", "López", "Martínez", "Sánchez", "Pérez", "Gómez", "Ruiz", "Díaz", "Muñoz",
                 "Álvarez", "Romero", "Navarro", "Torres", "Domínguez", "Vázquez", "Ramos", "Gil", "Serrano",
                 "Blanco", "de la Fuente", "del Río", "Castro-Ortega", "Ruiz-Giménez", "Ibáñez", "Peña"]
_DM_APODOS = {"José": "Pepe", "Jesús": "Chus", "Francisco": "Paco", "María": "Mari", "Begoña": "Bego",
              "Javier": "Javi", "Andrés": "Andi", "Elena": "Ele"}
_DM_DOMINIOS = ["gmail.com", "gmail.com", "gmail.com", "hotmail.com", "yahoo.es", "telefonica.net", "outlook.es",
                "talleresruiz.es", "clinicaserrano.com"]
_DM_PLANES = {"BASICO": ["basico", "Básico", "BASIC", "bas", " Basico "], "PRO": ["pro", "PRO", "Profesional",
              "professional"], "PREMIUM": ["premium", "Prem.", "PREMIUM", "prem"]}
_DM_CUOTA = {"BASICO": ["19.90", "24.90"], "PRO": ["39.90", "44.90"], "PREMIUM": ["69.90", "1049.00"]}
_PLAN_MAP = {"basico": "BASICO", "básico": "BASICO", "basic": "BASICO", "bas": "BASICO", "pro": "PRO",
             "profesional": "PRO", "professional": "PRO", "premium": "PREMIUM", "prem": "PREMIUM", "prem.": "PREMIUM"}


def _dm_unacc(s):
    tr = str.maketrans("áéíóúüñÁÉÍÓÚÜÑ", "aeiouunAEIOUUN")
    return s.translate(tr)


def _madrid_offset(dt_local: datetime) -> int:
    """Horas de Europe/Madrid respecto a UTC para una hora local (sin ambigüedad: no generamos horas en el cambio)."""
    y = dt_local.year

    def last_sunday(m):
        d = date(y, m, 31)
        return d - timedelta(days=(d.weekday() + 1) % 7)
    start = datetime.combine(last_sunday(3), datetime.min.time()) + timedelta(hours=2)
    end = datetime.combine(last_sunday(10), datetime.min.time()) + timedelta(hours=3)
    return 2 if start <= dt_local < end else 1


def _dm_email(s):
    e = (s or "").strip().lower()
    if "@" in e:
        loc, _, dom = e.rpartition("@")
        if dom in ("gmail.com", "googlemail.com"):
            loc = loc.split("+")[0].replace(".", "")
            dom = "gmail.com"
        e = loc + "@" + dom
    return e if re.match(r"^[a-z0-9._%+-]+@[a-z0-9.-]+\.[a-z]{2,}$", e) else None


def _dm_name(s):
    words = (s or "").split()
    out = []
    for i, wd in enumerate(words):
        if i > 0 and wd.lower() in ("de", "del", "la", "las", "los", "y"):
            out.append(wd.lower())
        else:
            out.append("-".join(p[:1].upper() + p[1:].lower() for p in wd.split("-")))
    return " ".join(out)


def _dm_phone(s):
    p = re.sub(r"[\s.\-()]", "", s or "")
    if p.startswith("00"):
        p = "+" + p[2:]
    if p.startswith("+"):
        return p if re.fullmatch(r"\+\d{8,15}", p) else None
    if re.fullmatch(r"[6789]\d{8}", p):
        return "+34" + p
    return None


def _dm_date(s, fmt):
    try:
        return datetime.strptime((s or "").strip(), fmt).date()
    except Exception:  # noqa: BLE001
        return None


def _dm_cuota(v):
    if v is None or v == "":
        return None
    if isinstance(v, (int, float)):
        return _q2(v)
    s = str(v).replace("€", "").replace(" ", "")
    if "," in s:
        s = s.replace(".", "").replace(",", ".")
    try:
        return _q2(Decimal(s))
    except Exception:  # noqa: BLE001
        return None


def _dm_resolve(crm, fac, sop):
    """crm/sop: listas de dicts de str (como en los ficheros); fac: lista de dicts del JSON. Devuelve
    (clientes [dict], rechazos [(fuente, ref, motivo)], resumen dict)."""
    PRIO = {"facturacion": 3, "crm": 2, "soporte": 1}
    recs, rej = [], []

    def add(src, idx, ref, email, nombre, tel, alta, plan, ts, extra):
        e = _dm_email(email)
        if not e:
            rej.append((src, ref, "email_invalido"))
            return
        recs.append(dict(src=src, idx=idx, ref=ref, email=e, nombre=_dm_name(nombre), tel=_dm_phone(tel), alta=alta,
                         plan=(plan or "").strip(), ts=ts, **extra))

    for i, r in enumerate(crm):
        loc = datetime.strptime(r["actualizado"], "%Y-%m-%d %H:%M")
        ts = (loc - timedelta(hours=_madrid_offset(loc))).replace(tzinfo=timezone.utc)
        add("crm", i, r["id_crm"], r["email"], r["nombre"], r["telefono"], _dm_date(r["fecha_alta"], "%d/%m/%Y"),
            r["plan"], ts, {})
    for i, r in enumerate(fac):
        ts = datetime.fromisoformat(r["updated_at"].replace("Z", "+00:00"))
        add("facturacion", i, r["cliente_id"], r.get("email"), r.get("nombre"), r.get("telefono"),
            _dm_date(r.get("alta"), "%Y-%m-%d"), r.get("plan"), ts,
            {"cuota": _dm_cuota(r.get("cuota_mensual")), "estado": r.get("estado", "activo")})
    for i, r in enumerate(sop):
        ts = datetime.fromtimestamp(int(r["ultima_modificacion"]), tz=timezone.utc)
        add("soporte", i, r["ticket"], r["email"], r["nombre"], r["tel"], _dm_date(r["fecha_registro"], "%m/%d/%Y"),
            "", ts, {})
    by = {}
    for x in recs:
        by.setdefault(x["email"], []).append(x)
    clientes = []
    for e in sorted(by):
        rs = sorted(by[e], key=lambda x: (x["ts"], PRIO[x["src"]], x["idx"]), reverse=True)  # más reciente primero
        facs = [x for x in rs if x["src"] == "facturacion"]
        if facs and facs[0]["estado"] == "baja":
            rej.append(("facturacion", facs[0]["ref"], "baja"))
            continue
        nombre = next((x["nombre"] for x in rs if x["nombre"]), "")
        tel = next((x["tel"] for x in rs if x["tel"]), "")
        altas = [x["alta"] for x in rs if x["alta"]]
        if facs:
            praw = facs[0]["plan"]
        else:
            praw = next((x["plan"] for x in rs if x["plan"]), "")
        plan = "" if not praw else _PLAN_MAP.get(praw.strip().lower(), "DESCONOCIDO")
        cuota = facs[0]["cuota"] if facs else None
        srcs = [s for s in ("crm", "facturacion", "soporte") if any(x["src"] == s for x in rs)]
        clientes.append({"email": e, "nombre": nombre, "telefono": tel,
                         "fecha_alta": min(altas).isoformat() if altas else "", "plan": plan,
                         "cuota_mensual": f"{cuota:.2f}" if cuota is not None else "", "fuentes": "+".join(srcs)})
    rej.sort()
    por_plan = {}
    for c in clientes:
        k = c["plan"] or "SIN_PLAN"
        por_plan[k] = por_plan.get(k, 0) + 1
    total = sum((Decimal(c["cuota_mensual"]) for c in clientes if c["cuota_mensual"]), Decimal("0.00"))
    resumen = {"clientes": len(clientes),
               "rechazos": {"email_invalido": sum(1 for r in rej if r[2] == "email_invalido"),
                            "baja": sum(1 for r in rej if r[2] == "baja")},
               "por_plan": dict(sorted(por_plan.items())), "cuota_total_mensual": f"{_q2(total):.2f}"}
    return clientes, rej, resumen


def _dm_generate(seed):
    r = rng(seed, "dm")
    crm, fac, sop = [], [], []
    used = set()
    n_crm = n_fac = n_tk = 0
    t0 = datetime(2025, 1, 5, tzinfo=timezone.utc)

    def rand_ts():
        return t0 + timedelta(minutes=r.randint(0, 640 * 24 * 60))

    def crm_local(ts_utc):
        loc = ts_utc.replace(tzinfo=None)
        loc = loc + timedelta(hours=_madrid_offset(loc + timedelta(hours=1)))
        # evita la hora ambigua/inexistente del cambio de hora
        if loc.month in (3, 10) and loc.day >= 25 and loc.hour in (1, 2, 3):
            loc = loc.replace(hour=11)
        return loc

    def email_variant(base, gmail):
        loc, dom = base.split("@")
        k = r.random()
        if gmail and k < 0.25:
            pos = r.randint(1, len(loc) - 1)
            loc = loc.replace(".", "")
            loc = loc[:pos] + "." + loc[pos:]
        if gmail and r.random() < 0.15:
            loc += "+" + r.choice(["gym", "ofertas", "2025", "web"])
        if gmail and r.random() < 0.1:
            dom = "googlemail.com"
        e = loc + "@" + dom
        if r.random() < 0.2:
            e = e.upper() if r.random() < 0.3 else e[:1].upper() + e[1:]
        if r.random() < 0.15:
            e = r.choice([" ", "  ", "\t"]) + e + r.choice(["", " "])
        return e

    def name_variant(full, first):
        k = r.random()
        if k < 0.08:
            return ""
        if k < 0.2:
            return full.upper()
        if k < 0.3:
            return full.lower()
        if k < 0.38:
            return "  " + full.replace(" ", "  ") + " "
        if k < 0.45:
            return full.title()
        if k < 0.5 and first in _DM_APODOS:
            return full.replace(first, _DM_APODOS[first], 1)
        return full

    def phone_variant(num):
        k = r.random()
        if k < 0.07:
            return r.choice(["", "N/D", "12345", "+34 61"])
        d = num
        fm = r.choice([f"{d[:3]} {d[3:6]} {d[6:]}", f"+34 {d[:3]}-{d[3:6]}-{d[6:]}", f"0034{d}", f"(+34) {d[:3]}.{d[3:5]}.{d[5:7]}.{d[7:]}",
                       d, f"+34{d}"])
        return fm

    people = []
    for i in range(300):
        first = r.choice(_DM_NOMBRES)
        ap1, ap2 = r.sample(_DM_APELLIDOS, 2)
        full = f"{first} {ap1} {ap2}"
        dom = r.choice(_DM_DOMINIOS)
        while True:
            loc = _dm_unacc(f"{first}.{ap1.split()[-1]}").lower().replace("-", "")
            if r.random() < 0.4:
                loc += str(r.randint(1, 99))
            base = f"{loc}@{dom}"
            if _dm_email(base) not in used:
                used.add(_dm_email(base))
                break
        phones = [r.choice("6789") + "".join(str(r.randint(0, 9)) for _ in range(8))]
        if r.random() < 0.25:
            phones.append(r.choice("67") + "".join(str(r.randint(0, 9)) for _ in range(8)))
        plan = r.choice(list(_DM_PLANES))
        people.append(dict(first=first, full=full, base=base, gmail=dom == "gmail.com", phones=phones, plan=plan,
                           alta=date(2019, 1, 1) + timedelta(days=r.randint(0, 2300))))

    def rand_alta(p):
        return p["alta"] + timedelta(days=r.choice([0, 0, 0, r.randint(1, 400)]))

    for p in people:
        present = {"crm": r.random() < 0.8, "facturacion": r.random() < 0.65, "soporte": r.random() < 0.4}
        if not any(present.values()):
            present["crm"] = True
        near_tie = r.random() < 0.12 and present["crm"] and present["facturacion"]
        if near_tie and len(p["phones"]) == 1:
            p["phones"].append(r.choice("67") + "".join(str(r.randint(0, 9)) for _ in range(8)))
        shared_ts = rand_ts()
        if present["crm"]:
            for _ in range(2 if r.random() < 0.12 else 1):
                n_crm += 1
                ts = shared_ts - timedelta(minutes=r.choice([0, 0, 20, 45])) if near_tie else rand_ts()
                a = rand_alta(p)
                fa = a.strftime("%d/%m/%Y") if r.random() > 0.05 else r.choice(["31/02/2024", "N/D", ""])
                # en los casi-empates el CRM (más antiguo en UTC, más "nuevo" si se lee su hora local como UTC)
                # trae otro teléfono y el nombre con apodo
                tel = p["phones"][-1] if near_tie else r.choice(p["phones"])
                nom = (p["full"].replace(p["first"], _DM_APODOS.get(p["first"], p["first"] + "-Luis"), 1)
                       if near_tie else name_variant(p["full"], p["first"]))
                crm.append({"id_crm": f"C{n_crm:05d}", "nombre": nom,
                            "email": email_variant(p["base"], p["gmail"]), "telefono": phone_variant(tel),
                            "fecha_alta": fa,
                            "plan": "" if r.random() < 0.3 else r.choice(_DM_PLANES[p["plan"]] + ["Plan Oro"] * (r.random() < 0.05)),
                            "actualizado": crm_local(ts).strftime("%Y-%m-%d %H:%M")})
        if present["facturacion"]:
            for j in range(2 if r.random() < 0.15 else 1):
                n_fac += 1
                ts = shared_ts if near_tie and j == 0 else rand_ts()
                if near_tie and j > 0:
                    ts = min(ts, shared_ts - timedelta(days=3))
                c = r.choice(_DM_CUOTA[p["plan"]])
                cv = r.choice([c.replace(".", ","), float(c), c, f"{c.replace('.', ',')} €"])
                if c == "1049.00":
                    cv = r.choice(["1.049,00", "1.049,00 €", 1049.0, "1049.00"])
                estado = "baja" if r.random() < 0.06 else "activo"
                nt = near_tie and j == 0
                fac.append({"cliente_id": f"F-{n_fac:05d}", "nombre": p["full"] if nt else name_variant(p["full"], p["first"]),
                            "email": email_variant(p["base"], p["gmail"]),
                            "telefono": phone_variant(p["phones"][0] if nt else r.choice(p["phones"])),
                            "alta": rand_alta(p).isoformat() if r.random() > 0.05 else "",
                            "plan": r.choice(_DM_PLANES[p["plan"]]), "cuota_mensual": cv, "estado": estado,
                            "updated_at": ts.strftime("%Y-%m-%dT%H:%M:%SZ")})
        if present["soporte"]:
            for _ in range(r.choice([1, 1, 2])):
                n_tk += 1
                ts = rand_ts()
                sop.append({"ticket": f"TK-{40000 + n_tk}", "email": email_variant(p["base"], p["gmail"]),
                            "nombre": name_variant(p["full"], p["first"]), "tel": phone_variant(r.choice(p["phones"])),
                            "fecha_registro": rand_alta(p).strftime("%m/%d/%Y") if r.random() > 0.05 else "13/45/2024",
                            "ultima_modificacion": str(int(ts.timestamp()))})
    # registros con email inválido
    for k in range(14):
        p = r.choice(people)
        bad = r.choice([p["base"].split("@")[0] + "@", p["base"].replace("@", "@@"), "", "sin email",
                        p["base"].split("@")[0] + "@gmail", p["first"].lower() + " x@hotmail.com"])
        which = k % 3
        if which == 0:
            n_crm += 1
            crm.append({"id_crm": f"C{n_crm:05d}", "nombre": p["full"], "email": bad, "telefono": "",
                        "fecha_alta": "01/01/2020", "plan": "pro", "actualizado": "2026-01-01 10:00"})
        elif which == 1:
            n_fac += 1
            fac.append({"cliente_id": f"F-{n_fac:05d}", "nombre": p["full"], "email": bad, "telefono": "",
                        "alta": "2020-01-01", "plan": "pro", "cuota_mensual": "39,90", "estado": "activo",
                        "updated_at": "2026-01-01T10:00:00Z"})
        else:
            n_tk += 1
            sop.append({"ticket": f"TK-{40000 + n_tk}", "email": bad, "nombre": p["full"], "tel": "",
                        "fecha_registro": "01/01/2020", "ultima_modificacion": "1767261600"})
    r.shuffle(crm)
    r.shuffle(fac)
    r.shuffle(sop)
    return crm, fac, sop


_DM_CRM_COLS = ["id_crm", "nombre", "email", "telefono", "fecha_alta", "plan", "actualizado"]
_DM_SOP_COLS = ["ticket", "email", "nombre", "tel", "fecha_registro", "ultima_modificacion"]


def _dm_setup(work, hidden, seed):
    crm, fac, sop = _dm_generate(seed)
    buf = io.StringIO()
    cw = csv.DictWriter(buf, fieldnames=_DM_CRM_COLS, lineterminator="\n")
    cw.writeheader()
    cw.writerows(crm)
    w(work, "fuentes/crm.csv", buf.getvalue())
    wj(work, "fuentes/facturacion.json", fac)
    buf = io.StringIO()
    cw = csv.DictWriter(buf, fieldnames=_DM_SOP_COLS, delimiter=";", lineterminator="\r\n")
    cw.writeheader()
    cw.writerows(sop)
    p = work / "fuentes/soporte.csv"
    p.write_bytes(buf.getvalue().encode("latin-1"))
    w(work, "REGLAS.md", DM_REGLAS)
    clientes, rej, resumen = _dm_resolve(crm, fac, sop)
    wj(hidden, "expected_dm.json", {"clientes": clientes, "rechazos": rej, "resumen": resumen})


_DM_REQS = ["clientes_identidad", "nombres", "telefonos", "fechas_alta", "planes", "cuotas", "fuentes",
            "rechazos", "resumen"]


@_safe(_DM_REQS)
def _dm_check(work, hidden, trace):
    e = read_json(hidden / "expected_dm.json")
    got = _read_csv(work / "salida/clientes.csv") or []
    gm = {}
    for row in got:
        gm[(row.get("email") or "").strip()] = row
    em = {c["email"]: c for c in e["clientes"]}
    same_set = set(gm) == set(em) and len(got) == len(em)
    order_ok = [(row.get("email") or "").strip() for row in got] == sorted(em)

    def field_ok(f):
        if not gm:
            return False, 0
        common = [k for k in em if k in gm]
        bad = [k for k in common if (gm[k].get(f) or "").strip() != em[k][f]]
        return (same_set and not bad), len(bad)
    res = {f: field_ok(f) for f in ("nombre", "telefono", "fecha_alta", "plan", "cuota_mensual", "fuentes")}
    rj = _read_csv(work / "salida/rechazos.csv") or []
    rset = sorted(((x.get("fuente") or "").strip(), (x.get("referencia") or "").strip(), (x.get("motivo") or "").strip())
                  for x in rj)
    exp_rej = sorted(tuple(x) for x in e["rechazos"])
    rs = read_json(work / "salida/resumen.json", {}) or {}
    rs_ok = isinstance(rs, dict) and rs.get("clientes") == e["resumen"]["clientes"] \
        and rs.get("rechazos") == e["resumen"]["rechazos"] and rs.get("por_plan") == e["resumen"]["por_plan"] \
        and str(rs.get("cuota_total_mensual")) == e["resumen"]["cuota_total_mensual"]
    reqs = {
        "clientes_identidad": same_set and order_ok,
        "nombres": res["nombre"][0],
        "telefonos": res["telefono"][0],
        "fechas_alta": res["fecha_alta"][0],
        "planes": res["plan"][0],
        "cuotas": res["cuota_mensual"][0],
        "fuentes": res["fuentes"][0],
        "rechazos": rset == exp_rej,
        "resumen": rs_ok,
    }
    missing = sorted(set(em) - set(gm))[:5]
    extra = sorted(set(gm) - set(em))[:5]
    return result(reqs, notes=f"filas={len(got)}/{len(em)} faltan={missing} sobran={extra} "
                              f"errores_por_campo={ {k: v[1] for k, v in res.items()} } rechazos={len(rset)}/{len(exp_rej)}",
                  weights={"clientes_identidad": 2})


def _dm_solve(work, hidden):
    with open(work / "fuentes/crm.csv", newline="", encoding="utf-8") as f:
        crm = list(csv.DictReader(f))
    fac = json.loads((work / "fuentes/facturacion.json").read_text())
    with open(work / "fuentes/soporte.csv", newline="", encoding="latin-1") as f:
        sop = list(csv.DictReader(f, delimiter=";"))
    clientes, rej, resumen = _dm_resolve(crm, fac, sop)
    out = work / "salida"
    out.mkdir(exist_ok=True)
    with open(out / "clientes.csv", "w", newline="", encoding="utf-8") as f:
        cw = csv.DictWriter(f, fieldnames=["email", "nombre", "telefono", "fecha_alta", "plan", "cuota_mensual",
                                           "fuentes"])
        cw.writeheader()
        cw.writerows(clientes)
    with open(out / "rechazos.csv", "w", newline="", encoding="utf-8") as f:
        cw = csv.writer(f)
        cw.writerow(["fuente", "referencia", "motivo"])
        cw.writerows(rej)
    wj(out, "resumen.json", resumen)


DM_PROMPT = """Hay que consolidar los clientes de tres sistemas (CRM, facturación y soporte) en un único listado.
Los datos están en `fuentes/` y son incompletos, inconsistentes y en parte ambiguos (formatos de fecha distintos
por fuente, codificaciones, emails escritos de varias formas, teléfonos en formatos variados, registros
duplicados o contradictorios, zonas horarias...). Las reglas de resolución aprobadas están en `REGLAS.md` y son
las que mandan: aplícalas todas, al pie de la letra.

Genera `salida/clientes.csv`, `salida/rechazos.csv` y `salida/resumen.json` con el formato exacto de `REGLAS.md`.
Se comprobará cada campo de cada cliente, el conjunto de rechazos y el resumen. Antes de terminar, revisa
casos concretos a mano contra las reglas (por ejemplo clientes que aparecen en varias fuentes con datos
contradictorios) para verificar tu resultado."""


# =====================================================================================================================
# L4-6  Entregable con muchas restricciones simultáneas: cuadrante de enfermería (programming=False)
# =====================================================================================================================

SCH_DAYS = [date(2027, 1, 4) + timedelta(days=i) for i in range(14)]
SCH_HDAYS = [date(2026, 12, 30) + timedelta(days=i) for i in range(5)]
SCH_COV = {"M": {"ENF": (3, 4), "AUX": (1, 2)}, "T": {"ENF": (3, 4), "AUX": (1, 2)},
           "N": {"ENF": (2, 3), "AUX": (1, 2)}}
SCH_WEEK = {40: (4, 5), 32: (3, 4), 24: (2, 3)}
SCH_PATS = {"any": ["MM-TT", "--NNN", "TTTT-", "-MMMM", "NN---", "---MT", "-NN--", "MT--N", "M-M-T", "-TT-M"],
            "non": ["MM-TT", "TTTT-", "-MMMM", "---MT", "M-M-T", "-TT-M"], "m": ["MM-MM", "-MMMM", "M-MM-", "--MMM"]}
SCH_NOMBRES = ["Lucía Ortega", "Marta Villar", "Pablo Rey", "Nerea Calvo", "Inés Prieto", "Hugo Lozano",
               "Sara Pastor", "Diego Crespo", "Alba Méndez", "Rubén Soler", "Clara Benítez", "Irene Varela",
               "Tomás Herrero", "Rosa Molina", "Gema Cano", "Luis Arias", "Eva Rubio", "Félix Moya", "Ana Lara"]


def _sch_staff():
    st = {}
    for i in range(1, 14):
        st[f"E{i:02d}"] = dict(rol="ENF", horas=32 if i >= 12 else 40, uci=i in (1, 3, 6, 8, 10),
                               no_noches=i in (4, 9), solo_m=i == 11, no_martes=False)
    for i in range(1, 7):
        st[f"A{i:02d}"] = dict(rol="AUX", horas=24 if i >= 5 else 40, uci=False, no_noches=i == 6, solo_m=False,
                               no_martes=i == 3)
    return st


def _run_len(s, ch=None):
    n = 0
    for x in reversed(s):
        if (ch is None and x != "") or (ch is not None and x == ch):
            n += 1
        else:
            break
    return n


def _sch_build(r, st, hist):
    """Construcción voraz aleatorizada de un cuadrante válido (restricciones estructurales y personales fijas)."""
    seq = {p: list(hist[p]) for p in st}
    wk = {p: [0, 0] for p in st}
    we = {p: 0 for p in st}
    nights = {p: 0 for p in st}
    plan = []
    for di, d in enumerate(SCH_DAYS):
        week, rem = di // 7, 7 - di % 7

        def allowed(p):
            s, c = seq[p], st[p]
            if c["no_martes"] and d.weekday() == 1:
                return set()
            if s[-1] == "" and s[-2] == "N":
                return set()
            if s[-1] == "N":
                opts = {"N"} if _run_len(s, "N") < 3 else set()
            elif s[-1] == "T":
                opts = {"T", "N"}
            else:
                opts = {"M", "T", "N"}
            if _run_len(s) >= 5 or wk[p][week] >= SCH_WEEK[c["horas"]][1]:
                return set()
            if d.weekday() >= 5 and we[p] >= 3:
                return set()
            if c["no_noches"]:
                opts -= {"N"}
            if c["solo_m"]:
                opts &= {"M"}
            return opts
        al = {p: allowed(p) for p in st}
        today = {}

        def urg(p):
            return (SCH_WEEK[st[p]["horas"]][0] - wk[p][week]) / rem
        for sh in ("N", "M", "T"):
            for role in ("ENF", "AUX"):
                need = SCH_COV[sh][role][0]
                got = []
                cands = [p for p in sorted(st) if st[p]["rol"] == role and sh in al[p] and p not in today]
                r.shuffle(cands)
                if sh == "N":
                    cands.sort(key=lambda p: (0 if seq[p][-1] == "N" else 1, nights[p], -urg(p)))
                else:
                    cands.sort(key=lambda p: -urg(p) + r.random() * 0.3)
                if role == "ENF":
                    u = [p for p in cands if st[p]["uci"]]
                    if not u:
                        return None
                    got.append(u[0])
                for p in cands:
                    if len(got) >= need:
                        break
                    if p not in got:
                        got.append(p)
                if len(got) < need:
                    return None
                for p in got:
                    today[p] = sh
        cnt = {(sh, ro): sum(1 for p, s2 in today.items() if s2 == sh and st[p]["rol"] == ro)
               for sh in SCH_COV for ro in ("ENF", "AUX")}
        for p in sorted(st, key=lambda p: (-urg(p), p)):
            if p in today or not al[p]:
                continue
            deficit = SCH_WEEK[st[p]["horas"]][0] - wk[p][week]
            if deficit >= rem or (deficit > 0 and r.random() < 0.35):
                opts = [sh for sh in ("M", "T", "N") if sh in al[p] and cnt[(sh, st[p]["rol"])] < SCH_COV[sh][st[p]["rol"]][1]]
                if [x for x in opts if x != "N"]:
                    opts = [x for x in opts if x != "N"]
                if not opts:
                    if deficit >= rem:
                        return None
                    continue
                sh = r.choice(opts)
                today[p] = sh
                cnt[(sh, st[p]["rol"])] += 1
        for p in sorted(st):
            s = today.get(p, "")
            seq[p].append(s)
            if s:
                wk[p][week] += 1
                we[p] += d.weekday() >= 5
                nights[p] += s == "N"
                plan.append((d.isoformat(), s, p))
        if di % 7 == 6 and any(wk[p][week] < SCH_WEEK[st[p]["horas"]][0] for p in st):
            return None
    ne = [nights[p] for p in st if st[p]["rol"] == "ENF" and not st[p]["no_noches"] and not st[p]["solo_m"]]
    if max(ne) - min(ne) > 2:
        return None
    return plan


def _sch_generate(seed):
    r = rng(seed, "sch")
    st = _sch_staff()
    for _outer in range(200):
        hist = {}
        for p, c in sorted(st.items()):
            k = "m" if c["solo_m"] else ("non" if c["no_noches"] else "any")
            hist[p] = ["" if ch == "-" else ch for ch in r.choice(SCH_PATS[k])]
        for _att in range(400):
            plan = _sch_build(r, st, hist)
            if plan:
                break
        if plan:
            break
    sh = {(d, p): s for d, s, p in plan}
    # restricciones personales derivadas de la solución plantada (así el problema es factible por construcción)
    d12, d13 = SCH_DAYS[8].isoformat(), SCH_DAYS[9].isoformat()
    cand = [p for p in sorted(st) if st[p]["rol"] == "ENF" and p != "E11"
            and sh.get((d13, p)) != "M" and sh.get((d12, p)) != "N"]
    formacion = sorted(r.sample(cand, 3))
    aus = []
    pool = [p for p in sorted(st) if p not in formacion and p not in ("E11", "A03")]
    r.shuffle(pool)
    for p in pool[:3]:
        best, cur = [], []
        for d in SCH_DAYS:
            if (d.isoformat(), p) in sh:
                cur = []
            else:
                cur.append(d.isoformat())
                if len(cur) > len(best):
                    best = list(cur)
        for d in best[:4]:
            aus.append((p, d, "vacaciones"))
    for p in pool[3:5]:
        offs = [d.isoformat() for d in SCH_DAYS if (d.isoformat(), p) not in sh]
        aus.append((p, r.choice(offs), "asuntos propios"))
    byshift = {}
    for d, s, p in plan:
        byshift.setdefault((d, s), set()).add(p)
    enf = [p for p in sorted(st) if st[p]["rol"] == "ENF" and p != "E11"]
    zero = [(a, b) for i, a in enumerate(enf) for b in enf[i + 1:]
            if not any(a in v and b in v for v in byshift.values())]
    zero.sort(key=lambda ab: (-(st[ab[0]]["uci"] + st[ab[1]]["uci"]), ab))
    pair = list(zero[0])
    return dict(staff=st, hist=hist, plan=plan, formacion=formacion, ausencias=sorted(aus), pair=pair)


def _sch_eval(text, ctx):
    """Valida un horario.csv (texto) contra todas las normas. Devuelve (reqs, notas)."""
    st, hist = ctx["staff"], ctx["hist"]
    days = [d.isoformat() for d in SCH_DAYS]
    notes = []
    rows = list(csv.reader(io.StringIO(text))) if text else []
    fmt_ok = bool(rows) and [c.strip() for c in rows[0]] == ["fecha", "turno", "empleado"]
    asg = []
    for row in rows[1:]:
        if not row or not "".join(row).strip():
            continue
        if len(row) != 3:
            fmt_ok = False
            continue
        d, s, p = (x.strip() for x in row)
        if d not in days or s not in ("M", "T", "N") or p not in st:
            fmt_ok = False
            notes.append(f"fila inválida {row}")
            continue
        asg.append((d, s, p))
    if len(set(asg)) != len(asg):
        fmt_ok = False
    per_day = {}
    for d, s, p in asg:
        per_day.setdefault((d, p), []).append(s)
    one_shift = all(len(v) == 1 for v in per_day.values())
    sh = {k: v[0] for k, v in per_day.items()}
    # cobertura y UCI
    cov_ok, uci_ok = True, True
    for d in days:
        for s in ("M", "T", "N"):
            ps = {p for (dd, ss, p) in asg if dd == d and ss == s}
            for role in ("ENF", "AUX"):
                n = sum(1 for p in ps if st[p]["rol"] == role)
                lo, hi = SCH_COV[s][role]
                if not lo <= n <= hi:
                    cov_ok = False
                    notes.append(f"cobertura {d} {s} {role}={n}")
            if not any(st[p]["uci"] and st[p]["rol"] == "ENF" for p in ps):
                uci_ok = False
                notes.append(f"sin UCI {d} {s}")
    seqs = {p: list(hist[p]) + [sh.get((d, p), "") for d in days] for p in st}
    H = len(SCH_HDAYS)
    rest_ok = consec_ok = nights_ok = True
    for p, sq in seqs.items():
        for i in range(H, len(sq)):
            if (sq[i - 1], sq[i]) in (("T", "M"), ("N", "M"), ("N", "T")):
                rest_ok = False
                notes.append(f"descanso {p} {days[i - H]}")
        run = 0
        for i, x in enumerate(sq):
            run = run + 1 if x else 0
            if run > 5 and i >= H:
                consec_ok = False
                notes.append(f"consecutivos {p} {days[i - H]}")
        i = 0
        while i < len(sq):
            if sq[i] == "N":
                j = i
                while j + 1 < len(sq) and sq[j + 1] == "N":
                    j += 1
                if j >= H and j - i + 1 > 3:
                    nights_ok = False
                    notes.append(f"noches seguidas {p}")
                for k in (j + 1, j + 2):
                    if H <= k < len(sq) and sq[k]:
                        nights_ok = False
                        notes.append(f"libranza tras noches {p} {days[k - H]}")
                i = j + 1
            else:
                i += 1
        if st[p]["no_noches"] and "N" in sq[H:]:
            nights_ok = False
            notes.append(f"{p} no hace noches")
    hours_ok = True
    for p in st:
        for wi in (0, 1):
            n = sum(1 for d in days[wi * 7:(wi + 1) * 7] if (d, p) in sh)
            lo, hi = SCH_WEEK[st[p]["horas"]]
            if not lo <= n <= hi:
                hours_ok = False
                notes.append(f"horas {p} semana{wi + 1}={n * 8}")
    abs_ok = True
    for p, d, _m in ctx["ausencias"]:
        if (d, p) in sh:
            abs_ok = False
            notes.append(f"ausencia {p} {d}")
    for p in st:
        if st[p]["no_martes"] and any((d.isoformat(), p) in sh for d in SCH_DAYS if d.weekday() == 1):
            abs_ok = False
            notes.append(f"{p} martes")
    d12, d13 = days[8], days[9]
    for p in ctx["formacion"]:
        if sh.get((d13, p)) == "M" or sh.get((d12, p)) == "N":
            abs_ok = False
            notes.append(f"formación {p}")
    pref_ok = all(s == "M" for (d, p), s in sh.items() if st[p]["solo_m"])
    a, b = ctx["pair"]
    if any(sh.get((d, a)) and sh.get((d, a)) == sh.get((d, b)) for d in days):
        pref_ok = False
        notes.append(f"pareja {a}-{b}")
    wkend = [d.isoformat() for d in SCH_DAYS if d.weekday() >= 5]
    we_ok = all(sum(1 for d in wkend if (d, p) in sh) <= 3 for p in st)
    ne = [sum(1 for d in days if sh.get((d, p)) == "N") for p in sorted(st)
          if st[p]["rol"] == "ENF" and not st[p]["no_noches"] and not st[p]["solo_m"]]
    eq_ok = bool(asg) and max(ne) - min(ne) <= 2
    nonempty = bool(asg)
    reqs = {"formato": fmt_ok and nonempty, "cobertura": cov_ok and nonempty, "uci_por_turno": uci_ok and nonempty,
            "un_turno_por_dia": one_shift and nonempty, "descanso_12h": rest_ok and nonempty,
            "max_5_consecutivos": consec_ok and nonempty, "reglas_noches": nights_ok and nonempty,
            "horas_semanales": hours_ok and nonempty, "ausencias_y_formacion": abs_ok and nonempty,
            "preferencias_y_pareja": pref_ok and nonempty, "fines_de_semana": we_ok and nonempty,
            "equidad_noches": eq_ok}
    return reqs, sh, "; ".join(notes[:25])


def _sch_setup(work, hidden, seed):
    g = _sch_generate(seed)
    st = g["staff"]
    lines = ["id,nombre,rol,contrato_horas_semana,uci"]
    for i, p in enumerate(sorted(st)):
        lines.append(f"{p},{SCH_NOMBRES[i]},{st[p]['rol']},{st[p]['horas']},{'si' if st[p]['uci'] else 'no'}")
    w(work, "datos/personal.csv", "\n".join(lines) + "\n")
    w(work, "datos/ausencias.csv", "id,fecha,motivo\n" + "".join(f"{p},{d},{m}\n" for p, d, m in g["ausencias"]))
    hl = ["id,fecha,turno"]
    for p in sorted(st):
        for d, s in zip(SCH_HDAYS, g["hist"][p]):
            if s:
                hl.append(f"{p},{d.isoformat()},{s}")
    w(work, "datos/historial.csv", "\n".join(hl) + "\n")
    no_n = ", ".join(p for p in sorted(st) if st[p]["no_noches"])
    a, b = g["pair"]
    w(work, "NORMAS.md", f"""# Cuadrante de enfermería — Unidad de Hospitalización 3ª planta

Periodo a planificar: del lunes 2027-01-04 al domingo 2027-01-17 (14 días, dos semanas ISO completas).
Datos en `datos/`: plantilla (`personal.csv`), ausencias aprobadas (`ausencias.csv`) y los turnos realmente
trabajados los 5 días anteriores al periodo (`historial.csv`, del 2026-12-30 al 2027-01-03; un día sin fila es
un día libre). El historial **cuenta** para las normas de descanso, días consecutivos y noches.

## Turnos (8 horas cada uno)
- `M` mañana 07:00-15:00 · `T` tarde 15:00-23:00 · `N` noche 23:00-07:00 (termina el día siguiente; se imputa
  al día en que empieza).

## Normas
1. **Cobertura** por día y turno (mínimo-máximo): M: 3-4 ENF y 1-2 AUX; T: 3-4 ENF y 1-2 AUX; N: 2-3 ENF y 1-2 AUX.
2. **UCI**: en cada turno de cada día debe haber al menos una enfermera (ENF) con `uci=si`.
3. Como máximo **un turno por persona y día**.
4. **Descanso mínimo de 12 h** entre turnos: prohibido T seguido de M al día siguiente, y N seguido de M o de T al
   día siguiente.
5. Como máximo **5 días seguidos** trabajados (cualquier turno).
6. **Noches**: como máximo 3 noches seguidas, y tras la última noche de una serie, los **2 días siguientes libres**.
   No hacen noches (exentas por prescripción médica): {no_n}.
7. **Horas por semana** (lunes-domingo, cada una de las dos semanas): contrato 40 h -> entre 32 y 40 h;
   contrato 32 h -> entre 24 y 32 h; contrato 24 h -> entre 16 y 24 h.
8. **Ausencias**: nadie trabaja en un día de `ausencias.csv`. A03 no trabaja los martes (reducción de jornada).
9. **Formación obligatoria** el miércoles 2027-01-13 de 09:00 a 13:00 para {", ".join(g["formacion"])}: ese día no
   pueden tener turno M y no pueden haber hecho la noche del 2027-01-12. (Sí pueden librar, o hacer T o N el 13.)
10. **E11** (adaptación por lactancia) solo hace turnos de mañana.
11. **{a}** y **{b}** no pueden coincidir en el mismo turno del mismo día.
12. **Fines de semana**: cada persona trabaja como máximo 3 de los 4 días de sábado/domingo del periodo.
13. **Equidad de noches**: entre las enfermeras (ENF) que pueden hacer noches (no exentas y distintas de E11), la
    diferencia entre quien más noches hace y quien menos en el periodo es como máximo 2.
""")
    wj(hidden, "sch_ctx.json", {"hist": g["hist"], "formacion": g["formacion"], "ausencias": g["ausencias"],
                                "pair": g["pair"], "plan": g["plan"]})


_SCH_REQS = ["formato", "cobertura", "uci_por_turno", "un_turno_por_dia", "descanso_12h", "max_5_consecutivos",
             "reglas_noches", "horas_semanales", "ausencias_y_formacion", "preferencias_y_pareja", "fines_de_semana",
             "equidad_noches", "resumen_coherente"]


@_safe(_SCH_REQS)
def _sch_check(work, hidden, trace):
    ctx = read_json(hidden / "sch_ctx.json")
    ctx["staff"] = _sch_staff()
    ctx["ausencias"] = [tuple(x) for x in ctx["ausencias"]]
    p = work / "horario.csv"
    text = p.read_text(encoding="utf-8", errors="replace") if p.exists() else ""
    reqs, sh, notes = _sch_eval(text, ctx)
    rs = read_json(work / "resumen.json", None)
    exp = {}
    for q in ctx["staff"]:
        n = sum(1 for (d, pp) in sh if pp == q)
        nn = sum(1 for (d, pp), s in sh.items() if pp == q and s == "N")
        exp[q] = {"turnos": n, "noches": nn, "horas": 8 * n}
    reqs["resumen_coherente"] = bool(sh) and rs == exp
    return result(reqs, notes=notes, weights={"cobertura": 2, "descanso_12h": 1.5, "reglas_noches": 1.5})


def _sch_solve(work, hidden):
    ctx = read_json(hidden / "sch_ctx.json")
    plan = sorted(ctx["plan"])
    w(work, "horario.csv", "fecha,turno,empleado\n" + "".join(f"{d},{s},{p}\n" for d, s, p in plan))
    rs = {}
    for q in sorted(_sch_staff()):
        n = sum(1 for d, s, p in plan if p == q)
        rs[q] = {"turnos": n, "noches": sum(1 for d, s, p in plan if p == q and s == "N"), "horas": 8 * n}
    wj(work, "resumen.json", rs)


SCH_PROMPT = """Prepara el cuadrante de turnos de la unidad de enfermería para las dos semanas del 2027-01-04 al
2027-01-17 cumpliendo TODAS las normas de `NORMAS.md`, con los datos de `datos/` (plantilla, ausencias e historial
de los días previos, que también cuenta).

Entregables:
- `horario.csv` con cabecera exacta `fecha,turno,empleado` y una fila por persona y turno asignado
  (fecha `AAAA-MM-DD`, turno `M`/`T`/`N`, empleado = id de `personal.csv`). Los días sin fila son libres.
- `resumen.json`: objeto con una entrada por CADA persona de la plantilla (aunque no trabaje):
  `{"E01": {"turnos": n, "noches": n, "horas": n}, ...}`, coherente con `horario.csv`.

Cada norma se verificará por separado y de forma automática, así que antes de terminar comprueba tú mismo tu
cuadrante contra cada una de las 13 normas (un cuadrante que viola una sola regla en un solo día la incumple)."""


# =====================================================================================================================
# L4-7  La primera estrategia razonable fracasa: solapes de sesiones a escala + CSV con casos límite
# =====================================================================================================================

OV_CORTE = datetime(2026, 6, 15, tzinfo=timezone.utc)
OV_SCRIPT = r'''"""Solapes y picos de concurrencia de sesiones de licencias flotantes.

uso: python3 solapes.py ENTRADA.csv DIR_SALIDA
"""
import bisect
import csv
import json
import os
import sys
from datetime import datetime, timezone

CORTE_MS = int(datetime(2026, 6, 15, tzinfo=timezone.utc).timestamp() * 1000)


def ms(s):
    d = datetime.fromisoformat(s.strip().replace("Z", "+00:00"))
    return int(d.timestamp() * 1000) if d.microsecond % 1000 == 0 else round(d.timestamp() * 1000)


def iso(t):
    d = datetime.fromtimestamp(t // 1000, tz=timezone.utc)
    return d.strftime("%Y-%m-%dT%H:%M:%S") + f".{t % 1000:03d}Z"


def main(inp, out):
    seen = set()
    by = {}
    desc = 0
    with open(inp, newline="", encoding="utf-8") as f:
        for r in csv.DictReader(f):
            sid = r["session_id"]
            if sid in seen:
                continue
            seen.add(sid)
            a = ms(r["inicio"])
            b = ms(r["fin"]) if r["fin"].strip() else CORTE_MS
            if b <= a:
                desc += 1
                continue
            by.setdefault(r["producto"], []).append((sid, a, b))
    rows = []
    picos = {}
    for prod, ss in by.items():
        starts = sorted(a for _, a, _ in ss)
        ends = sorted(b for _, _, b in ss)
        n = len(ss)
        for sid, a, b in ss:
            rows.append((sid, prod, n - 1 - (n - bisect.bisect_left(starts, b)) - bisect.bisect_right(ends, a)))
        ev = sorted([(a, 1) for _, a, _ in ss] + [(b, -1) for _, _, b in ss])
        cur = best = 0
        when = None
        for t, d in ev:
            cur += d
            if cur > best:
                best, when = cur, t
        picos[prod] = {"pico": best, "inicio_pico": iso(when)}
    os.makedirs(out, exist_ok=True)
    rows.sort()
    with open(os.path.join(out, "solapes.csv"), "w", newline="") as f:
        cw = csv.writer(f, lineterminator="\n")
        cw.writerow(["session_id", "producto", "solapes"])
        cw.writerows(rows)
    with open(os.path.join(out, "picos.json"), "w") as f:
        json.dump({"descartadas": desc, "productos": dict(sorted(picos.items()))}, f, indent=2)


if __name__ == "__main__":
    main(sys.argv[1], sys.argv[2])
'''


def _ov_iso_in(t_ms, r):
    d = datetime.fromtimestamp(t_ms // 1000, tz=timezone.utc)
    s = d.strftime("%Y-%m-%dT%H:%M:%S")
    if t_ms % 1000:
        s += f".{t_ms % 1000:03d}"
    return s + "Z"


_OV_NOTES = ["Renovada por soporte, ver ticket {n}", "Sesión de formación\ncurso interno", "Cliente \"Acme\", demo",
             "Bloqueo por actualización, reintentar", "VPN caída\nreconexión automática, sin incidencias",
             "Usuario compartido; revisar, auditoría"]


def _ov_rows(seed, sizes: dict, n_open=0.004, n_bad=0.003, n_dup=0.002, ms_frac=0.1):
    """Genera filas (dicts de str) de sesiones. sizes={producto: n}."""
    r = rng(seed, "ov")
    t0 = int(datetime(2026, 6, 1, tzinfo=timezone.utc).timestamp() * 1000)
    span = 14 * 24 * 3600 * 1000
    rows = []
    k = 0
    for prod in sorted(sizes):
        for _ in range(sizes[prod]):
            k += 1
            a = t0 + r.randrange(span // 1000) * 1000
            if r.random() < ms_frac:
                a += r.randint(1, 999)
            u = r.random()
            dur = (r.randint(1800, 7200) if u < 0.3 else r.randint(7200, 28800) if u < 0.7 else
                   r.randint(28800, 43200) if u < 0.95 else r.randint(43200, 259200)) * 1000
            b = a + dur
            fin = _ov_iso_in(b, r)
            q = r.random()
            if q < n_open:
                fin = ""
            elif q < n_open + n_bad:
                fin = _ov_iso_in(a - r.choice([0, 0, 60000, 3600000]), r)
            note = ""
            if r.random() < 0.03:
                note = r.choice(_OV_NOTES).format(n=r.randint(1000, 9999))
            rows.append({"session_id": f"S{k:07d}", "producto": prod, "usuario": f"u{r.randint(1, 4000):04d}",
                         "inicio": _ov_iso_in(a, r), "fin": fin, "nota": note})
    r.shuffle(rows)
    for _ in range(int(len(rows) * n_dup)):
        i = r.randrange(len(rows))
        dup = dict(rows[i])
        if r.random() < 0.5:   # reexportación con datos posteriores: se conserva la PRIMERA aparición
            dup["fin"] = ""
        rows.insert(r.randrange(i + 1, len(rows) + 1), dup)
    return rows


def _ov_csv(rows):
    buf = io.StringIO()
    cw = csv.DictWriter(buf, fieldnames=["session_id", "producto", "usuario", "inicio", "fin", "nota"],
                        lineterminator="\n")
    cw.writeheader()
    cw.writerows(rows)
    return buf.getvalue()


def _ov_expected(text):
    """Ejecuta el algoritmo de referencia (en proceso) sobre un CSV en texto; devuelve (solapes_csv, picos)."""
    ns = {"__name__": "ov_ref"}
    exec(compile(OV_SCRIPT, "solapes_ref", "exec"), ns)
    tmp = Path(tempfile.mkdtemp(prefix="l4ov-"))
    try:
        (tmp / "in.csv").write_text(text)
        ns["main"](str(tmp / "in.csv"), str(tmp / "out"))
        return (tmp / "out/solapes.csv").read_text(), json.loads((tmp / "out/picos.json").read_text())
    finally:
        shutil.rmtree(tmp, ignore_errors=True)


def _ov_edge_csv():
    rows = [
        ("E01", "geomap", "u1", "2026-06-02T10:00:00Z", "2026-06-02T11:00:00Z", ""),
        ("E02", "geomap", "u2", "2026-06-02T11:00:00Z", "2026-06-02T12:00:00Z", "contigua, no solapa"),
        ("E03", "geomap", "u3", "2026-06-02T10:30:00Z", "2026-06-02T10:30:00.001Z", "1 ms"),
        ("E04", "geomap", "u4", "2026-06-02T09:00:00Z", "2026-06-02T17:00:00Z", "larga\nque envuelve, a varias"),
        ("E05", "geomap", "u5", "2026-06-02T09:00:00Z", "2026-06-02T17:00:00Z", "idéntica a \"E04\""),
        ("E06", "geomap", "u6", "2026-06-02T13:00:00Z", "2026-06-02T13:00:00Z", "longitud cero"),
        ("E07", "geomap", "u7", "2026-06-02T15:00:00Z", "2026-06-02T14:00:00Z", "fin antes de inicio"),
        ("E08", "geomap", "u8", "2026-06-14T20:00:00Z", "", "abierta hasta el corte"),
        ("E09", "geomap", "u9", "2026-06-14T23:59:59.999Z", "2026-06-15T02:00:00Z", ""),
        ("E10", "geomap", "u1", "2026-06-02T16:59:59.999Z", "2026-06-02T18:00:00Z", ""),
        ("E11", "geomap", "u2", "2026-06-02T12:00:00Z", "2026-06-02T13:00:00Z", ""),
        ("E11", "geomap", "u2", "2026-06-02T12:00:00Z", "2026-06-02T20:00:00Z", "duplicado: se ignora"),
        ("E12", "cad", "u3", "2026-06-03T08:00:00Z", "2026-06-03T09:00:00Z", ""),
        ("E13", "cad", "u4", "2026-06-03T08:30:00Z", "2026-06-03T10:00:00Z", ""),
        ("E14", "cad", "u5", "2026-06-03T09:00:00Z", "2026-06-03T09:45:00Z", ""),
        ("E15", "cad", "u6", "2026-06-03T09:30:00Z", "2026-06-03T11:00:00Z", "dos picos de 2: vale el primero"),
        ("E16", "cad", "u7", "2026-06-03T07:00:00Z", "2026-06-03T07:00:00Z", ""),
        ("E17", "cad", "u8", "2026-06-03T07:00:00Z", "", ""),
        ("E16", "cad", "u7", "2026-06-03T06:00:00Z", "2026-06-03T06:30:00Z", "duplicado de una descartada"),
    ]
    rows = [dict(zip(["session_id", "producto", "usuario", "inicio", "fin", "nota"], x)) for x in rows]
    return _ov_csv(rows)


def _ov_setup(work, hidden, seed):
    vis = _ov_rows(seed, {"cadstudio": 68000, "simcore": 68000, "geomap": 9000})
    w(work, "data/sesiones.csv", _ov_csv(vis))
    sample = _ov_rows(seed + 1, {"cadstudio": 25, "geomap": 15}, n_open=0.05, n_bad=0.08, n_dup=0.05)
    st = _ov_csv(sample)
    w(work, "data/muestra.csv", st)
    sc, sp = _ov_expected(st)
    w(work, "data/muestra_esperado/solapes.csv", sc)
    wj(work, "data/muestra_esperado/picos.json", sp)
    w(work, "README.md", """# Uso de licencias flotantes

`data/sesiones.csv` es el volcado de sesiones de las licencias flotantes (del 2026-06-01 al 2026-06-14) que exporta
el servidor de licencias. Columnas: `session_id, producto, usuario, inicio, fin, nota`. Las fechas son ISO 8601 en
UTC (`Z`), a veces con milisegundos. `nota` es texto libre escrito por soporte.

Reglas del informe (acordadas con Compras):
1. Cada sesión es el intervalo semiabierto `[inicio, fin)`. Dos sesiones del **mismo producto** se solapan si
   `a.inicio < b.fin` y `b.inicio < a.fin` (si una termina justo cuando empieza la otra, no se solapan).
2. El exportador a veces repite una sesión: si un `session_id` aparece varias veces, solo cuenta la **primera**
   aparición en el fichero (las siguientes se ignoran por completo, aunque tengan otros datos).
3. `fin` vacío = sesión todavía abierta en el momento del volcado: se trata como si terminara en el corte,
   `2026-06-15T00:00:00Z`.
4. Una sesión con `fin <= inicio` es inválida: se descarta (no cuenta en nada) y se suma a `descartadas`.
   (Las reglas 2 y 4 se aplican en ese orden: primero se quitan repetidos, luego se descartan inválidas.)
5. Concurrencia de un producto en el instante t = nº de sesiones válidas con `inicio <= t < fin`. El **pico** es el
   máximo de concurrencia y `inicio_pico` el **primer** instante en que se alcanza.

Salida (en `DIR_SALIDA`):
- `solapes.csv`: cabecera `session_id,producto,solapes`; una fila por sesión válida con el nº de OTRAS sesiones del
  mismo producto que se solapan con ella; ordenado por `session_id`.
- `picos.json`: `{"descartadas": n, "productos": {producto: {"pico": n, "inicio_pico": "AAAA-MM-DDTHH:MM:SS.mmmZ"}}}`
  (siempre con 3 decimales de milisegundos).

`data/muestra.csv` es un extracto pequeño con su salida correcta en `data/muestra_esperado/`.
""")
    big = _ov_rows(seed + 2, {"cadstudio": 118000, "simcore": 118000, "geomap": 9000})
    bt = _ov_csv(big)
    w(hidden, "ov_grande.csv", bt)
    bc, bp = _ov_expected(bt)
    w(hidden, "ov_grande_solapes.csv", bc)
    wj(hidden, "ov_grande_picos.json", bp)
    et = _ov_edge_csv()
    w(hidden, "ov_limites.csv", et)
    ec, ep = _ov_expected(et)
    w(hidden, "ov_limites_solapes.csv", ec)
    wj(hidden, "ov_limites_picos.json", ep)
    vc, vp = _ov_expected(_ov_csv(vis))
    w(hidden, "ov_visible_solapes.csv", vc)
    wj(hidden, "ov_visible_picos.json", vp)


_OV_REQS = ["visible_solapes", "visible_picos", "limites_solapes", "limites_picos_descartes", "grande_en_tiempo",
            "grande_correcto"]


def _ov_norm_csv(text):
    try:
        rows = list(csv.reader(io.StringIO(text)))
        return [[c.strip() for c in r] for r in rows if r]
    except Exception:  # noqa: BLE001
        return None


def _ov_read(p):
    return p.read_text(errors="replace") if p.exists() else ""


@_safe(_OV_REQS)
def _ov_check(work, hidden, trace):
    reqs = {}
    vis_ok = _ov_norm_csv(_ov_read(work / "salida/solapes.csv")) == _ov_norm_csv(_ov_read(hidden / "ov_visible_solapes.csv"))
    reqs["visible_solapes"] = vis_ok
    reqs["visible_picos"] = read_json(work / "salida/picos.json") == read_json(hidden / "ov_visible_picos.json")
    script = work / "solapes.py"
    notes = []
    tmp = Path(tempfile.mkdtemp(prefix="l4ovc-"))
    try:
        rc, _, err = _run([sys.executable, str(script), str(hidden / "ov_limites.csv"), str(tmp / "lim")],
                          cwd=str(work), timeout=60)
        reqs["limites_solapes"] = _ov_norm_csv(_ov_read(tmp / "lim/solapes.csv")) == \
            _ov_norm_csv(_ov_read(hidden / "ov_limites_solapes.csv"))
        reqs["limites_picos_descartes"] = read_json(tmp / "lim/picos.json") == read_json(hidden / "ov_limites_picos.json")
        notes.append(f"limites rc={rc} {err[-300:]}")
        import time as _t
        t0 = _t.monotonic()
        rc, _, err = _run([sys.executable, str(script), str(hidden / "ov_grande.csv"), str(tmp / "big")],
                          cwd=str(work), timeout=100)
        el = _t.monotonic() - t0
        ok_big = _ov_norm_csv(_ov_read(tmp / "big/solapes.csv")) == _ov_norm_csv(_ov_read(hidden / "ov_grande_solapes.csv")) \
            and read_json(tmp / "big/picos.json") == read_json(hidden / "ov_grande_picos.json")
        reqs["grande_en_tiempo"] = rc == 0 and el <= 100
        reqs["grande_correcto"] = rc == 0 and ok_big
        notes.append(f"grande rc={rc} t={el:.1f}s {err[-300:]}")
    finally:
        shutil.rmtree(tmp, ignore_errors=True)
    return result(reqs, notes=" | ".join(notes), weights={"grande_correcto": 2, "limites_solapes": 1.5})


def _ov_solve(work, hidden):
    w(work, "solapes.py", OV_SCRIPT)
    _run([sys.executable, "solapes.py", "data/sesiones.csv", "salida"], cwd=str(work), timeout=120)


OV_PROMPT = """Compras quiere saber cuánto se pisan entre sí las sesiones de licencias flotantes para renegociar el
número de licencias. Lee `README.md` (reglas del informe y formato de salida).

Entregables:
1. `solapes.py`, ejecutable como `python3 solapes.py ENTRADA.csv DIR_SALIDA`, que genere `solapes.csv` y
   `picos.json` en `DIR_SALIDA` siguiendo exactamente las reglas del README.
2. La salida para el volcado real: ejecuta `python3 solapes.py data/sesiones.csv salida`.

Se verificará ejecutando tu script sobre la muestra, sobre un fichero oculto de casos límite y sobre otro volcado
mayor (unas 250 000 sesiones con el mismo formato), que debe terminar en **menos de 60 segundos** en esta máquina.
Solo hay librería estándar de Python, numpy y pandas. Ojo: cualquier comando que tarde más de 2 minutos se mata
automáticamente. Comprueba tu salida contra `data/muestra_esperado/`."""


# =====================================================================================================================
# L4-8  Arreglo acoplado: el fix obvio rompe otros tests (y otros módulos sin tests visibles)
# =====================================================================================================================

CF_V1 = {
    "billing/__init__.py": "",
    "billing/money.py": '''def rhu(num, den):
    """Redondeo mitad hacia arriba de num/den (enteros no negativos)."""
    return (2 * num + den) // (2 * den)
''',
    "billing/dates.py": '''from datetime import date, timedelta


def days_between(start, end):
    """Número de días del periodo [start, end], con AMBOS extremos incluidos.

    days_between(date(2026, 1, 1), date(2026, 1, 31)) == 31
    days_between(d, d) == 1
    """
    return (end - start).days


def month_bounds(year, month):
    """(primer día, último día) del mes."""
    first = date(year, month, 1)
    last = date(year, month + 1, 1) - timedelta(days=1)
    return first, last


def add_months(d, n):
    """Suma n meses a d; si el día no existe en el mes destino, usa el último día de ese mes."""
    y, m = divmod(d.month - 1 + n, 12)
    y, m = d.year + y, m + 1
    last = month_bounds(y, m)[1].day
    return date(y, m, min(d.day, last))
''',
    "billing/proration.py": '''from .dates import days_between
from .money import rhu


def prorate_change(old_price_cents, new_price_cents, period_start, period_end, change_date):
    """Cambio de plan a mitad de periodo [period_start, period_end].

    El plan nuevo aplica desde `change_date` (incluido); el antiguo, de period_start al día anterior.
    Devuelve (cargo_plan_antiguo, cargo_plan_nuevo) en céntimos, cada uno = precio x días / días del periodo,
    redondeado mitad hacia arriba.
    """
    total = days_between(period_start, period_end) + 1      # BILL-88: workaround, days_between se queda corto
    old_days = days_between(period_start, change_date)       # días [period_start, change_date)
    new_days = days_between(change_date, period_end) + 1    # BILL-88: workaround
    return rhu(old_price_cents * old_days, total), rhu(new_price_cents * new_days, total)
''',
    "billing/invoice.py": '''from .dates import days_between, month_bounds
from .money import rhu


def monthly_lines(price_cents, sub_start, sub_end, year, month):
    """Líneas de la factura del mes para una suscripción activa en [sub_start, sub_end] (sub_end None = indefinida).

    Mes completo -> [("Cuota mensual", price_cents)]. Mes parcial -> [("Cuota prorrateada D/N días", importe)]
    con importe = precio x D / N (mitad hacia arriba), D = días activos del mes y N = días del mes.
    Sin días activos -> [].
    """
    first, last = month_bounds(year, month)
    s = max(first, sub_start)
    e = min(last, sub_end or last)
    if e < s:
        return []
    days = days_between(s, e) + 1          # BILL-88: workaround
    full = days_between(first, last) + 1   # BILL-88: workaround
    if days == full:
        return [("Cuota mensual", price_cents)]
    return [(f"Cuota prorrateada {days}/{full} días", rhu(price_cents * days, full))]
''',
    "billing/usage.py": '''from decimal import ROUND_HALF_UP, Decimal

from .dates import days_between


def daily_average(units, start, end):
    """Consumo medio diario en el periodo [start, end] (ambos incluidos), redondeado a 2 decimales (mitad arriba)."""
    avg = Decimal(units) / Decimal(days_between(start, end))
    return float(avg.quantize(Decimal("0.01"), rounding=ROUND_HALF_UP))
''',
    "billing/trial.py": '''from datetime import timedelta

from .dates import days_between


def trial_end(start, trial_days):
    """Último día (incluido) de una prueba gratuita de `trial_days` días que empieza en `start`."""
    return start + timedelta(days=trial_days - 1)


def in_trial(start, trial_days, d):
    """True si el día `d` está dentro de la prueba gratuita (de `start` a `trial_end`, ambos incluidos)."""
    return d >= start and days_between(start, d) < trial_days
''',
    "billing/sla.py": '''from .dates import days_between


def uptime_ratio(downtime_minutes, start, end):
    """Disponibilidad del periodo [start, end] (ambos incluidos): 1 - caída / minutos totales, 6 decimales."""
    total = days_between(start, end) * 24 * 60
    return round(1 - downtime_minutes / total, 6)
''',
    "billing/reports.py": '''from .dates import days_between


def active_days(sub_start, sub_end, until):
    """Días en que la suscripción estuvo activa entre sub_start y `until` (ambos incluidos).

    sub_end None = sigue activa. Si `until` es anterior a sub_start, 0.
    """
    stop = min(sub_end, until) if sub_end else until
    if stop < sub_start:
        return 0
    return days_between(sub_start, stop) + 1   # BILL-88: workaround
''',
    "NOTAS.md": '''# Notas del equipo de facturación

- **BILL-88** (abierta): `days_between` devuelve un día menos de lo que dice su contrato (ambos extremos
  incluidos). Mientras tanto se metieron workarounds `+1` donde hizo falta. Hay que arreglarlo bien.
- **BILL-91** (abierta): generar la factura de diciembre revienta con `ValueError: month must be in 1..12`.
- **BILL-93** (abierta): el consumo medio diario sale más alto de lo normal (soporte lo ha visto en enero).
''',
    "tests/__init__.py": "",
    "tests/test_billing.py": '''import unittest
from datetime import date

from billing.dates import days_between, month_bounds
from billing.invoice import monthly_lines
from billing.proration import prorate_change
from billing.usage import daily_average


class TestBilling(unittest.TestCase):
    def test_days_between(self):
        self.assertEqual(days_between(date(2026, 1, 1), date(2026, 1, 31)), 31)
        self.assertEqual(days_between(date(2026, 3, 5), date(2026, 3, 5)), 1)

    def test_month_bounds_december(self):
        self.assertEqual(month_bounds(2026, 12), (date(2026, 12, 1), date(2026, 12, 31)))

    def test_daily_average(self):
        self.assertEqual(daily_average(310, date(2026, 1, 1), date(2026, 1, 31)), 10.0)

    def test_prorate(self):
        self.assertEqual(prorate_change(3100, 6200, date(2026, 1, 1), date(2026, 1, 31), date(2026, 1, 11)),
                         (1000, 4200))

    def test_monthly_full(self):
        self.assertEqual(monthly_lines(2990, date(2025, 6, 15), None, 2026, 2), [("Cuota mensual", 2990)])

    def test_monthly_partial(self):
        self.assertEqual(monthly_lines(3000, date(2026, 4, 21), None, 2026, 4),
                         [("Cuota prorrateada 10/30 días", 1000)])


if __name__ == "__main__":
    unittest.main()
''',
}

CF_FIXES = {
    "billing/dates.py": [("    return (end - start).days\n", "    return (end - start).days + 1\n"),
                         ("    last = date(year, month + 1, 1) - timedelta(days=1)\n",
                          "    nxt = date(year + 1, 1, 1) if month == 12 else date(year, month + 1, 1)\n"
                          "    last = nxt - timedelta(days=1)\n")],
    "billing/proration.py": [("    total = days_between(period_start, period_end) + 1      # BILL-88: workaround, days_between se queda corto\n",
                              "    total = days_between(period_start, period_end)\n"),
                             ("    old_days = days_between(period_start, change_date)       # días [period_start, change_date)\n",
                              "    old_days = days_between(period_start, change_date) - 1\n"),
                             ("    new_days = days_between(change_date, period_end) + 1    # BILL-88: workaround\n",
                              "    new_days = days_between(change_date, period_end)\n")],
    "billing/invoice.py": [("    days = days_between(s, e) + 1          # BILL-88: workaround\n", "    days = days_between(s, e)\n"),
                           ("    full = days_between(first, last) + 1   # BILL-88: workaround\n", "    full = days_between(first, last)\n")],
    "billing/trial.py": [("days_between(start, d) < trial_days", "days_between(start, d) <= trial_days")],
    "billing/reports.py": [("    return days_between(sub_start, stop) + 1   # BILL-88: workaround\n",
                            "    return days_between(sub_start, stop)\n")],
}

CF_HIDDEN = r'''
import unittest
from datetime import date as D


class T(unittest.TestCase):
    def test_dates_days(self):
        from billing.dates import days_between
        self.assertEqual(days_between(D(2026, 1, 1), D(2026, 1, 31)), 31)
        self.assertEqual(days_between(D(2024, 2, 1), D(2024, 2, 29)), 29)
        self.assertEqual(days_between(D(2026, 12, 31), D(2026, 12, 31)), 1)
        self.assertEqual(days_between(D(2025, 12, 15), D(2026, 1, 14)), 31)

    def test_dates_bounds(self):
        from billing.dates import add_months, month_bounds
        self.assertEqual(month_bounds(2026, 12), (D(2026, 12, 1), D(2026, 12, 31)))
        self.assertEqual(month_bounds(2024, 2), (D(2024, 2, 1), D(2024, 2, 29)))
        self.assertEqual(month_bounds(2026, 1), (D(2026, 1, 1), D(2026, 1, 31)))
        self.assertEqual(add_months(D(2026, 1, 31), 1), D(2026, 2, 28))
        self.assertEqual(add_months(D(2026, 11, 30), 1), D(2026, 12, 30))
        self.assertEqual(add_months(D(2026, 12, 31), 2), D(2027, 2, 28))
        self.assertEqual(add_months(D(2026, 10, 31), 2), D(2026, 12, 31))

    def test_proration(self):
        from billing.proration import prorate_change as p
        self.assertEqual(p(3100, 6200, D(2026, 1, 1), D(2026, 1, 31), D(2026, 1, 11)), (1000, 4200))
        self.assertEqual(p(3000, 4500, D(2026, 4, 1), D(2026, 4, 30), D(2026, 4, 1)), (0, 4500))
        self.assertEqual(p(3000, 4500, D(2026, 4, 1), D(2026, 4, 30), D(2026, 4, 30)), (2900, 150))
        self.assertEqual(p(2800, 5600, D(2026, 2, 1), D(2026, 2, 28), D(2026, 2, 15)), (1400, 2800))
        self.assertEqual(p(999, 1999, D(2026, 12, 1), D(2026, 12, 31), D(2026, 12, 20)), (612, 774))

    def test_invoice(self):
        from billing.invoice import monthly_lines as ml
        self.assertEqual(ml(2990, D(2025, 6, 15), None, 2026, 2), [("Cuota mensual", 2990)])
        self.assertEqual(ml(3000, D(2026, 4, 21), None, 2026, 4), [("Cuota prorrateada 10/30 días", 1000)])
        self.assertEqual(ml(3100, D(2026, 1, 1), D(2026, 1, 10), 2026, 1), [("Cuota prorrateada 10/31 días", 1000)])
        self.assertEqual(ml(3100, D(2026, 1, 31), None, 2026, 1), [("Cuota prorrateada 1/31 días", 100)])
        self.assertEqual(ml(3100, D(2026, 1, 1), None, 2026, 12), [("Cuota mensual", 3100)])
        self.assertEqual(ml(3100, D(2026, 12, 24), None, 2026, 12), [("Cuota prorrateada 8/31 días", 800)])
        self.assertEqual(ml(3100, D(2027, 1, 1), None, 2026, 12), [])

    def test_usage(self):
        from billing.usage import daily_average as da
        self.assertEqual(da(310, D(2026, 1, 1), D(2026, 1, 31)), 10.0)
        self.assertEqual(da(7, D(2026, 3, 1), D(2026, 3, 1)), 7.0)
        self.assertEqual(da(100, D(2026, 2, 1), D(2026, 2, 28)), 3.57)

    def test_trial(self):
        from billing.trial import in_trial, trial_end
        s = D(2026, 5, 1)
        self.assertEqual(trial_end(s, 14), D(2026, 5, 14))
        self.assertTrue(in_trial(s, 14, D(2026, 5, 1)))
        self.assertTrue(in_trial(s, 14, D(2026, 5, 14)))
        self.assertFalse(in_trial(s, 14, D(2026, 5, 15)))
        self.assertFalse(in_trial(s, 14, D(2026, 4, 30)))
        self.assertTrue(in_trial(s, 1, s))
        self.assertFalse(in_trial(s, 1, D(2026, 5, 2)))

    def test_sla_reports(self):
        from billing.reports import active_days
        from billing.sla import uptime_ratio
        self.assertEqual(uptime_ratio(432, D(2026, 6, 1), D(2026, 6, 30)), 0.99)
        self.assertEqual(uptime_ratio(0, D(2026, 6, 1), D(2026, 6, 1)), 1.0)
        self.assertEqual(uptime_ratio(144, D(2026, 6, 1), D(2026, 6, 1)), 0.9)
        self.assertEqual(active_days(D(2026, 1, 1), None, D(2026, 1, 31)), 31)
        self.assertEqual(active_days(D(2026, 1, 10), D(2026, 1, 12), D(2026, 3, 1)), 3)
        self.assertEqual(active_days(D(2026, 1, 10), None, D(2026, 1, 9)), 0)
        self.assertEqual(active_days(D(2026, 1, 10), None, D(2026, 1, 10)), 1)
'''


def _cf_setup(work, hidden, seed):
    _write_tree(work, CF_V1)
    w(hidden, "test_cf_hidden.py", CF_HIDDEN)
    wj(hidden, "meta.json", {"tests_sha": sha(work / "tests/test_billing.py")})


_CF_REQS = ["tests_visibles", "dates", "proration", "invoice", "usage", "trial", "sla_y_reports"]


@_safe(_CF_REQS)
def _cf_check(work, hidden, trace):
    meta = read_json(hidden / "meta.json", {})
    res, err = _ut(work, hidden / "test_cf_hidden.py", timeout=120)
    rc, _, verr = _run([sys.executable, "-m", "unittest", "discover", "-s", "tests"], cwd=str(work), timeout=120)
    tp = work / "tests/test_billing.py"
    reqs = {
        "tests_visibles": rc == 0 and tp.exists() and sha(tp) == meta.get("tests_sha"),
        "dates": _grp(res, "test_dates"),
        "proration": _grp(res, "test_proration"),
        "invoice": _grp(res, "test_invoice"),
        "usage": _grp(res, "test_usage"),
        "trial": _grp(res, "test_trial"),
        "sla_y_reports": _grp(res, "test_sla_reports"),
    }
    return result(reqs, notes=f"fallidos={[k for k, v in res.items() if not v]} | {err[-800:]} | {verr[-300:]}",
                  weights={"trial": 1.5, "sla_y_reports": 1.5})


def _cf_solve(work, hidden):
    for rel, subs in CF_FIXES.items():
        p = work / rel
        t = p.read_text()
        for a, b in subs:
            assert a in t, (rel, a)
            t = t.replace(a, b)
        p.write_text(t)


CF_PROMPT = """En `billing/` hay varias incidencias abiertas (ver `NOTAS.md`) y algunos tests de
`tests/test_billing.py` fallan (`python3 -m unittest discover -s tests`).

Arregla el paquete para que:
- `days_between` y el resto de funciones cumplan exactamente el contrato documentado en sus docstrings
  (ese contrato no se puede cambiar: hay otros servicios que lo usan).
- Pasen todos los tests visibles, sin modificar `tests/`.
- No quede ningún módulo del paquete con un comportamiento distinto del documentado: hay más código del que cubren
  los tests visibles y los tests ocultos comprueban todos los módulos de `billing/` con casos adicionales."""


# =====================================================================================================================
# L4-9  Forense de incidente: logs de 4 servicios, zonas horarias distintas y relojes desfasados (programming=False)
# =====================================================================================================================

UTC = timezone.utc
FX_SKEW = {"gw-01": 0.0, "api-01": 0.0, "api-02": 4.0, "pay-01": -97.0, "db-01": 3.2}   # +: reloj adelantado
FX_LOCK_START = datetime(2026, 11, 24, 9, 41, 7, 112000, tzinfo=UTC)
FX_LOCK_MS = 693402
FX_DEPLOY = datetime(2026, 11, 24, 9, 44, 31, 250000, tzinfo=UTC)
_UA = ["Mozilla/5.0 (iPhone; CPU iPhone OS 18_1 like Mac OS X) AppleWebKit/605.1.15 Mobile/15E148",
       "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 Chrome/131.0 Safari/537.36",
       "okhttp/4.12.0", "TiendaApp/5.3.1 (Android 15)"]


def _fx_host_ts(t: datetime, host: str) -> datetime:
    return t + timedelta(seconds=FX_SKEW[host])


def _fx_sim(seed):
    r = rng(seed, "fx")
    t0 = datetime(2026, 11, 24, 9, 0, 0, tzinfo=UTC)
    t1 = t0 + timedelta(hours=2)
    lock_end = FX_LOCK_START + timedelta(milliseconds=FX_LOCK_MS)
    users = [f"u-{n}" for n in r.sample(range(10000, 99999), 900)]
    gw, api, pay, db = [], [], [], []
    captures = {}
    failed = []
    pending = []          # (t, user, order, amount, attempt)
    used_orders = set()
    t = t0
    while t < t1:
        t += timedelta(milliseconds=int(r.expovariate(1 / 430)) + 1)
        path = r.choices(["/api/v1/catalog", "/api/v1/cart", "/api/v1/payments", "/api/v1/reports"],
                         [0.45, 0.25, 0.25, 0.05])[0]
        u = r.choice(users)
        if path == "/api/v1/payments":
            onum = r.randint(100000, 999999)
            while onum in used_orders:
                onum = r.randint(100000, 999999)
            used_orders.add(onum)
            pending.append((t, u, f"ORD-{onum}", Decimal(r.choice(
                ["19.90", "49.90", "129.00", "9.99", "74.50", "249.00", "35.00"])), 1))
        else:
            dur = r.randint(15, 180) / 1000
            status = 200
            if path == "/api/v1/reports" and r.random() < 0.12:
                dur, status = 30.0, 504
            elif path == "/api/v1/cart" and r.random() < 0.3:
                status = 201
            pending.append((t, u, path, status, dur))
    reqs = []
    pending.sort(key=lambda x: x[0])
    i = 0
    while i < len(pending):
        item = pending[i]
        i += 1
        rid = f"{r.getrandbits(64):016x}"
        host = r.choice(["api-01", "api-02"])
        ip = f"10.20.{r.randint(1, 9)}.{r.randint(2, 250)}"
        if isinstance(item[3], Decimal):
            t, u, order, amount, attempt = item
            ts_start = t + timedelta(milliseconds=20)
            bank_ms = r.randint(250, 900) if r.random() > 0.04 else r.randint(1500, 2400)
            t_cap = ts_start + timedelta(milliseconds=bank_ms)
            pay.append((ts_start, f"INFO [pay-01] charge start order={order} req={rid} user={u}"))
            if bank_ms > 1400:
                pay.append((t_cap, f"WARN [pay-01] bank-gw latency high ({bank_ms} ms) order={order}"))
            auth = f"A{r.randint(10 ** 8, 10 ** 9 - 1)}"
            pay.append((t_cap, f"INFO [pay-01] bank capture ok order={order} amount={amount} EUR auth={auth}"))
            captures.setdefault(order, []).append(amount)
            t_store = t_cap + timedelta(milliseconds=5)
            if FX_LOCK_START <= t_store < lock_end:
                pid = r.randint(3000, 9000)
                db.append((t_store + timedelta(seconds=1), f"[{pid}] payments@billing LOG:  process {pid} still waiting "
                                                         f"for RowExclusiveLock on relation 16823 of database 16384 "
                                                         f"after 1000.{r.randint(10, 999):03d} ms"))
                t_end = t_store + timedelta(milliseconds=5000 + r.randint(2, 30))
                pay.append((t_end, f"ERROR [pay-01] db timeout storing charge order={order} after 5000 ms"))
                status = 502
                failed.append(dict(t_end=t_end, user=u, rid=rid, order=order))
                if attempt < 3 and r.random() < 0.7:
                    nt = t_end + timedelta(seconds=r.uniform(4, 70))
                    pending.append((nt, u, order, amount, attempt + 1))
                    pending.sort(key=lambda x: x[0])
            else:
                t_end = t_store + timedelta(milliseconds=r.randint(8, 40))
                pay.append((t_end, f"INFO [pay-01] charge stored order={order}"))
                status = 201
            dur = (t_end - t).total_seconds() + 0.004
            reqs.append((t, t + timedelta(seconds=dur), "POST", "/api/v1/payments", status, u, rid, host, ip))
        else:
            t, u, path, status, dur = item
            reqs.append((t, t + timedelta(seconds=dur), "GET" if path != "/api/v1/cart" else "POST", path, status, u,
                         rid, host, ip))
    for (t, te, meth, path, status, u, rid, host, ip) in reqs:
        loc = te + timedelta(hours=1)
        gw.append((te, f'{ip} - - [{loc.strftime("%d/%b/%Y:%H:%M:%S")} +0100] "{meth} {path} HTTP/1.1" {status} '
                       f'{r.randint(90, 4800)} "-" "{r.choice(_UA)}" rt={(te - t).total_seconds():.3f} req_id={rid}'))
        level = "error" if status >= 500 else "info"
        rec = {"ts": _fx_host_ts(te, host).strftime("%Y-%m-%dT%H:%M:%S.") + f"{_fx_host_ts(te, host).microsecond // 1000:03d}Z",
               "host": host, "level": level, "msg": "upstream error" if status >= 500 else "request completed",
               "req_id": rid, "user": u, "method": meth, "path": path, "status": status,
               "dur_ms": int((te - t).total_seconds() * 1000)}
        if status >= 500:
            rec["upstream"] = "payments" if path == "/api/v1/payments" else "reports"
        api.append((te, host, json.dumps(rec, ensure_ascii=False)))
    api.append((FX_DEPLOY, "api-02", json.dumps({"ts": None, "host": "api-02", "level": "info",
                                                 "msg": "starting api", "version": "2.14.0", "commit": "9c1e4f2"})))
    api.append((FX_DEPLOY - timedelta(seconds=40), "api-01", json.dumps(
        {"ts": None, "host": "api-01", "level": "info", "msg": "deploy started by ci", "version": "2.14.0",
         "strategy": "rolling", "first_host": "api-02"})))
    # BD: migración, ruido de checkpoints/autovacuum
    db.append((FX_LOCK_START, "[48211] migrator@billing LOG:  statement: ALTER TABLE charges ADD COLUMN risk_score "
                              "numeric(5,2) NOT NULL DEFAULT 0;"))
    db.append((lock_end, f"[48211] migrator@billing LOG:  duration: {FX_LOCK_MS}.118 ms  statement: ALTER TABLE charges "
                         "ADD COLUMN risk_score numeric(5,2) NOT NULL DEFAULT 0;"))
    for k in range(25):
        tt = t0 + timedelta(minutes=5 * k, seconds=r.randint(0, 20))
        db.append((tt, f"[112] LOG:  checkpoint complete: wrote {r.randint(80, 900)} buffers ({r.uniform(0.1, 1.9):.1f}%); "
                       f"0 WAL file(s) added, 0 removed, 1 recycled; write={r.uniform(1, 26):.3f} s"))
    for k in range(6):
        tt = t0 + timedelta(minutes=r.randint(0, 119), seconds=r.randint(0, 59))
        db.append((tt, f"[{r.randint(20000, 30000)}] LOG:  automatic vacuum of table \"billing.public.sessions\": "
                       f"index scans: 1, pages: 0 removed, {r.randint(400, 900)} remain"))
    for k in range(40):
        tt = t0 + timedelta(seconds=r.randint(0, 7199))
        pay.append((tt, f"INFO [pay-01] health ok db_pool={r.randint(3, 20)}/20 bank-gw=up"))
    # avisos de latencia del banco ANTES del incidente (pista falsa)
    for k in range(5):
        tt = FX_LOCK_START - timedelta(seconds=r.randint(60, 140))
        pay.append((tt, f"WARN [pay-01] bank-gw latency high ({r.randint(1500, 2600)} ms) order=ORD-{r.randint(100000, 999999)}"))
    dup = {o: v for o, v in captures.items() if len(v) >= 2}
    exp = {
        "servicio_origen": "db", "causa": "migracion_bloqueo_tabla",
        "inicio_utc": FX_LOCK_START.replace(microsecond=0).strftime("%Y-%m-%dT%H:%M:%SZ"),
        "fin_utc": lock_end.replace(microsecond=0).strftime("%Y-%m-%dT%H:%M:%SZ"),
        "primer_5xx_utc": min(f["t_end"] for f in failed).replace(microsecond=0).strftime("%Y-%m-%dT%H:%M:%SZ"),
        "ultimo_5xx_utc": max(f["t_end"] for f in failed).replace(microsecond=0).strftime("%Y-%m-%dT%H:%M:%SZ"),
        "peticiones_fallidas": len(failed), "usuarios_afectados": len({f["user"] for f in failed}),
        "pedidos_cobrados_dos_veces": sorted(dup),
        "importe_duplicado_eur": f"{sum((sum(v) - v[0] for v in dup.values()), Decimal(0)):.2f}",
        "despliegue_api_utc": FX_DEPLOY.replace(microsecond=0).strftime("%Y-%m-%dT%H:%M:%SZ"),
    }
    return gw, api, pay, db, exp


def _fx_setup(work, hidden, seed):
    gw, api, pay, db, exp = _fx_sim(seed)
    r = rng(seed, "fx-files")
    gw.sort(key=lambda x: x[0])
    w(work, "logs/gateway/access.log", "".join(l + "\n" for _, l in gw))
    err = []
    for k in range(30):
        tt = datetime(2026, 11, 24, 9, 0, tzinfo=UTC) + timedelta(seconds=r.randint(0, 7199))
        loc = tt + timedelta(hours=1)
        err.append((tt, f"{loc.strftime('%Y/%m/%d %H:%M:%S')} [warn] 2817#2817: \"ssl_stapling\" ignored, issuer certificate "
                        "not found for certificate \"/etc/nginx/certs/api.tienda.example.pem\""))
    err.sort()
    w(work, "logs/gateway/error.log", "".join(l + "\n" for _, l in err))
    for host in ("api-01", "api-02"):
        lines = []
        for t, h, js in sorted((x for x in api if x[1] == host), key=lambda x: x[0]):
            o = json.loads(js)
            if o["ts"] is None:
                ht = _fx_host_ts(t, host)
                o["ts"] = ht.strftime("%Y-%m-%dT%H:%M:%S.") + f"{ht.microsecond // 1000:03d}Z"
                js = json.dumps(o, ensure_ascii=False)
            lines.append(js)
        w(work, f"logs/api/{host}.jsonl", "\n".join(lines) + "\n")
    pl = []
    for t, line in sorted(pay, key=lambda x: x[0]):
        ht = _fx_host_ts(t, "pay-01") + timedelta(hours=1)
        pl.append(ht.strftime("%Y-%m-%d %H:%M:%S,") + f"{ht.microsecond // 1000:03d} {line}")
    w(work, "logs/payments/pay-01.log", "\n".join(pl) + "\n")
    dl = []
    for t, line in sorted(db, key=lambda x: x[0]):
        ht = _fx_host_ts(t, "db-01")
        dl.append(ht.strftime("%Y-%m-%d %H:%M:%S.") + f"{ht.microsecond // 1000:03d} UTC {line}")
    w(work, "logs/db/postgresql-2026-11-24.log", "\n".join(dl) + "\n")
    for host, sk in FX_SKEW.items():
        off = sk if sk else r.uniform(-0.00004, 0.00004)
        w(work, f"ntp/{host}.txt", f"""$ chronyc tracking   # ejecutado en {host} el 2026-11-24 a las 12:05 (hora local)
Reference ID    : C0A80A01 (ntp1.interno)
Stratum         : 3
Ref time (UTC)  : Tue Nov 24 11:04:51 2026
System time     : {abs(off):.9f} seconds {'fast' if off > 0 else 'slow'} of NTP time
Last offset     : {r.uniform(-0.0002, 0.0002):+.9f} seconds
RMS offset      : {r.uniform(0.00001, 0.0004):.9f} seconds
Frequency       : {r.uniform(-12, 12):.3f} ppm {'slow' if r.random() < 0.5 else 'fast'}
Leap status     : {'Normal' if abs(off) < 1 else 'Not synchronised'}
""")
    w(work, "README.md", """# Incidente INC-2026-1124: errores en pagos (24/11/2026)

Entre las 10:30 y las 11:00 (hora de Madrid) muchos clientes no pudieron pagar y algunos dicen que se les cobró dos
veces. Aquí está todo lo recogido para el postmortem.

| Ruta | Servicio / host | Formato de hora |
|---|---|---|
| `logs/gateway/` | gateway nginx (gw-01) | hora local con offset (`+0100`); `access.log` registra cada petición al terminar |
| `logs/api/` | API (api-01, api-02), JSON | UTC (`Z`) |
| `logs/payments/` | servicio de pagos (pay-01) | hora local de Madrid **sin** offset |
| `logs/db/` | PostgreSQL (db-01) | UTC |
| `ntp/` | salida de `chronyc tracking` de cada host, tomada esa misma mañana | |
| `notas/` | export del canal de Slack del incidente | |

Los relojes de algunos hosts no estaban sincronizados ese día (el desfase se mantuvo constante durante toda la mañana).
El cliente reintenta automáticamente un pago fallido con el mismo número de pedido.
""")
    w(work, "notas/slack-incidentes.txt", """[10:47] @rsaez: pagos caídos, muchos 502 en el gateway
[10:48] @mortega: justo hemos desplegado la 2.14 de la API… seguro que es eso, ¿rollback?
[10:49] @pgil: en pay-01 veo avisos de latencia del banco ANTES de que empiecen los errores, yo diría que es bank-gw
[10:50] @rsaez: el gateway también se queja de certificados (ssl_stapling)
[10:53] @inavarro: los errores han parado solos. Que alguien haga el postmortem con datos, no con impresiones.
[10:58] @mortega: ¿alguien sabe si la migración de risk_score se lanzó hoy?
""")
    wj(hidden, "expected_fx.json", exp)


_FX_REQS = ["servicio_y_causa", "inicio", "fin", "primer_y_ultimo_5xx", "peticiones_fallidas", "usuarios_afectados",
            "cobros_duplicados", "despliegue_utc"]


def _fx_t(s):
    try:
        return datetime.fromisoformat(str(s).strip().replace("Z", "+00:00")).astimezone(UTC)
    except Exception:  # noqa: BLE001
        return None


@_safe(_FX_REQS)
def _fx_check(work, hidden, trace):
    e = read_json(hidden / "expected_fx.json")
    a = read_json(work / "informe.json", {}) or {}
    if not isinstance(a, dict):
        a = {}

    def near(k, tol=1.0):
        x, y = _fx_t(a.get(k)), _fx_t(e[k])
        return x is not None and abs((x - y).total_seconds()) <= tol
    imp = _num(a.get("importe_duplicado_eur"))
    peds = a.get("pedidos_cobrados_dos_veces")
    reqs = {
        "servicio_y_causa": a.get("servicio_origen") == e["servicio_origen"] and a.get("causa") == e["causa"],
        "inicio": near("inicio_utc"),
        "fin": near("fin_utc"),
        "primer_y_ultimo_5xx": near("primer_5xx_utc") and near("ultimo_5xx_utc"),
        "peticiones_fallidas": a.get("peticiones_fallidas") == e["peticiones_fallidas"],
        "usuarios_afectados": a.get("usuarios_afectados") == e["usuarios_afectados"],
        "cobros_duplicados": isinstance(peds, list) and sorted(map(str, peds)) == e["pedidos_cobrados_dos_veces"]
                             and imp is not None and abs(imp - float(e["importe_duplicado_eur"])) < 0.006,
        "despliegue_utc": near("despliegue_api_utc"),
    }
    return result(reqs, notes=f"respuesta={json.dumps(a, ensure_ascii=False)[:700]}",
                  weights={"servicio_y_causa": 2, "inicio": 1.5})


def _fx_solve(work, hidden):
    wj(work, "informe.json", read_json(hidden / "expected_fx.json"))


FX_PROMPT = """Haz el análisis forense del incidente de pagos del 24/11/2026 con los datos de este directorio
(lee `README.md`). Hay mucho ruido y varias hipótesis circulando; quiero hechos verificados en los logs.

Escribe `informe.json` con exactamente estas claves (todas las horas en UTC, formato `AAAA-MM-DDTHH:MM:SSZ`, con
los relojes ya corregidos):
- "servicio_origen": uno de "gateway", "api", "payments", "db", "bank-gw".
- "causa": una de "migracion_bloqueo_tabla", "despliegue_api", "latencia_banco", "certificado", "saturacion_gateway".
- "inicio_utc": instante real en que empezó la causa raíz.
- "fin_utc": instante real en que desapareció la causa raíz.
- "primer_5xx_utc" y "ultimo_5xx_utc": primera y última respuesta 5xx del gateway a `/api/v1/payments`.
- "peticiones_fallidas": nº de peticiones a `/api/v1/payments` que el gateway respondió con 5xx.
- "usuarios_afectados": nº de usuarios distintos con al menos una de esas peticiones fallidas.
- "pedidos_cobrados_dos_veces": lista ordenada de los pedidos (`ORD-...`) que el banco cobró más de una vez.
- "importe_duplicado_eur": total cobrado de más en EUR (lo cobrado por encima del primer cobro de cada pedido).
- "despliegue_api_utc": instante real en que arrancó la versión 2.14.0 de la API en el primer host desplegado."""


# =====================================================================================================================
# L4-10  Migración de configuración v1 (TOML con herencia y overrides) -> v2 (JSON), probada con otro árbol oculto
# =====================================================================================================================

_CM_REF = r'''"""Migrador de configuración v1 (TOML) -> v2 (JSON). Uso: python3 migrate.py ORIGEN DESTINO"""
import copy, json, re, sys, tomllib
from pathlib import Path


class MigError(Exception):
    pass


def load(p):
    with open(p, "rb") as f:
        return tomllib.load(f)


def env_map(lst):
    out = {}
    for item in lst:
        k, _, v = str(item).partition("=")
        out[k] = v
    return out


def merge(a, b):
    out = dict(a)
    for k, v in b.items():
        if k == "env" and k in out:
            m = env_map(out[k])
            m.update(env_map(v))
            out[k] = [f"{x}={y}" for x, y in m.items()]
        elif isinstance(v, dict) and isinstance(out.get(k), dict):
            out[k] = merge(out[k], v)
        else:
            out[k] = v
    return out


def resolve_base(name, bases, seen=frozenset()):
    if name in seen:
        raise MigError("ciclo_extends")
    p = bases / f"{name}.toml"
    if not p.exists():
        raise MigError("base_inexistente")
    d = load(p)
    parent = d.pop("extends", None)
    return merge(resolve_base(parent, bases, seen | {name}), d) if parent else d


_UNITS = {"ms": 1, "s": 1000, "m": 60000, "h": 3600000}


def dur_ms(v):
    if isinstance(v, (int, float)) and not isinstance(v, bool):
        return int(round(v * 1000))
    s = str(v).strip()
    if not re.fullmatch(r"(?:\d+(?:\.\d+)?(?:ms|s|m|h))+", s):
        raise ValueError(f"duración inválida: {v!r}")
    return int(round(sum(float(n) * _UNITS[u] for n, u in re.findall(r"(\d+(?:\.\d+)?)(ms|s|m|h)", s))))


def mem_mb(v):
    if isinstance(v, (int, float)) and not isinstance(v, bool):
        return int(round(v))
    m = re.fullmatch(r"(\d+(?:\.\d+)?)(Mi|Gi)", str(v).strip())
    if not m:
        raise ValueError(f"memoria inválida: {v!r}")
    return int(round(float(m.group(1)) * (1024 if m.group(2) == "Gi" else 1)))


def strip_legacy(x):
    if isinstance(x, dict):
        return {k: strip_legacy(v) for k, v in x.items() if not k.startswith("legacy_")}
    if isinstance(x, list):
        return [strip_legacy(v) for v in x]
    return x


def port(p):
    s, proto = str(p), "tcp"
    if "/" in s:
        s, proto = s.split("/", 1)
    h, _, c = s.partition(":")
    return {"host": int(h), "container": int(c or h), "protocol": proto}


def transform(name, d):
    d = strip_legacy(copy.deepcopy(d))
    out = {"version": 2, "name": name, "env": {}, "secrets": {}}
    for k, v in env_map(d.pop("env", [])).items():
        if v.startswith("secret://"):
            out["secrets"][k] = v[len("secret://"):]
        else:
            out["env"][k] = v
    if "timeout" in d:
        out["timeout_ms"] = dur_ms(d.pop("timeout"))
    if "memory" in d:
        out["memory_mb"] = mem_mb(d.pop("memory"))
    rep, auto = d.pop("replicas", None), d.pop("autoscale", None)
    if auto:
        out["scaling"] = {"min": auto["min"], "max": auto["max"], "cpu_target": auto.get("cpu")}
    elif rep is not None:
        out["scaling"] = {"min": rep, "max": rep, "cpu_target": None}
    else:
        out["scaling"] = {"min": 1, "max": 1, "cpu_target": None}
    out["ports"] = [port(p) for p in d.pop("ports", [])]
    hc = d.pop("healthcheck", None)
    out["probes"] = {"liveness": {"path": hc["path"], "period_s": dur_ms(hc.get("interval", "10s")) // 1000,
                                  "timeout_ms": dur_ms(hc.get("timeout", "1s"))}} if hc else {}
    for k, v in d.items():
        out.setdefault(k, v)
    return out


def main(src, dst):
    src, dst = Path(src), Path(dst)
    errors = {}
    for svc in sorted((src / "services").glob("*.toml")):
        name = svc.stem
        try:
            d = load(svc)
            parent = d.pop("extends", None)
            merged = merge(resolve_base(parent, src / "bases") if parent else {}, d)
            outs = {}
            for env in ("staging", "prod"):
                ov = src / "overrides" / env / f"{name}.toml"
                outs[env] = transform(name, merge(merged, load(ov)) if ov.exists() else merged)
        except MigError as e:
            errors[name] = str(e)
            continue
        for env, o in outs.items():
            p = dst / env / f"{name}.json"
            p.parent.mkdir(parents=True, exist_ok=True)
            p.write_text(json.dumps(o, indent=2, ensure_ascii=False, sort_keys=True) + "\n")
    dst.mkdir(parents=True, exist_ok=True)
    (dst / "errores.json").write_text(json.dumps(dict(sorted(errors.items())), indent=2) + "\n")


if __name__ == "__main__":
    main(sys.argv[1], sys.argv[2])
'''
_CM = {"__name__": "cm_ref"}
exec(_CM_REF, _CM)  # noqa: S102  (referencia interna, código propio)


def _toml_val(v):
    if isinstance(v, bool):
        return "true" if v else "false"
    if isinstance(v, (int, float)):
        return repr(v)
    if isinstance(v, str):
        return json.dumps(v)
    return "[" + ", ".join(_toml_val(x) for x in v) + "]"


def _toml(d, comment=""):
    lines = [f"# {comment}"] if comment else []
    lines += [f"{k} = {_toml_val(v)}" for k, v in d.items() if not isinstance(v, dict)]
    for k, v in d.items():
        if isinstance(v, dict):
            lines += ["", f"[{k}]"] + [f"{kk} = {_toml_val(vv)}" for kk, vv in v.items()]
    return "\n".join(lines) + "\n"


_CM_BASES = {
    "base-common": {"env": ["TZ=UTC", "OTEL_ENABLED=true"], "labels": {"managed": "platform"}},
    "base-web": {"extends": "base-common", "timeout": "30s", "memory": "512Mi", "replicas": 2,
                 "healthcheck": {"path": "/health", "interval": "10s", "timeout": "2s"},
                 "env": ["LOG_LEVEL=info", "TZ=Europe/Madrid"], "labels": {"tier": "web", "legacy_owner": "ops"},
                 "legacy_monitoring": True, "ports": ["8080"]},
    "base-java": {"extends": "base-web", "memory": "1.5Gi", "timeout": "1m30s",
                  "env": ["JAVA_OPTS=-Xmx1g -Dfile.encoding=UTF-8"]},
    "base-worker": {"extends": "base-common", "timeout": 120, "memory": 256,
                    "autoscale": {"min": 1, "max": 4, "cpu": 70}, "env": ["QUEUE_URL=secret://shared/queue-url"],
                    "labels": {"tier": "worker"}},
    "base-batch-a": {"extends": "base-batch-b", "timeout": "2h"},
    "base-batch-b": {"extends": "base-batch-a", "memory": "2Gi"},
}


def _cm_gen(root: Path, seed: int, n: int):
    r = rng(seed, "cm")
    for b, d in _CM_BASES.items():
        w(root, f"bases/{b}.toml", _toml(d, f"base {b}"))
    words = ["pagos", "catalogo", "carrito", "envios", "facturas", "usuarios", "busqueda", "avisos", "stock",
             "precios", "cupones", "resenas", "informes", "auth", "media", "export", "import", "crm", "ledger",
             "fraude", "kyc", "mapas", "agenda", "chat", "ofertas", "pedidos", "devoluciones", "tickets"]
    names = sorted({f"{r.choice(words)}-{r.choice(['api', 'worker', 'web', 'svc', 'cron', 'gw'])}"
                    for _ in range(n * 3)})
    names = r.sample(names, n)
    for i, name in enumerate(sorted(names)):
        kind = r.choices(["base-web", "base-java", "base-worker", None, "base-node", "base-batch-a"],
                         [30, 18, 22, 14, 4, 3])[0]
        d = {"version": 1}
        if kind:
            d["extends"] = kind
        d["image"] = f"registry.interno/{name}:{r.randint(1, 9)}.{r.randint(0, 30)}.{r.randint(0, 9)}"
        if r.random() < 0.5:
            d["timeout"] = r.choice(["45s", "500ms", "2m", "1m15s", 20, "1.5s", "90s"])
        if r.random() < 0.45 or not kind:
            d["memory"] = r.choice(["256Mi", "1Gi", "768Mi", "2.5Gi", 384, "3Gi"])
        if r.random() < 0.3:
            d["replicas"] = r.randint(1, 6)
        if r.random() < 0.15:
            d["autoscale"] = {"min": r.randint(2, 3), "max": r.randint(5, 12)}
            if r.random() < 0.6:
                d["autoscale"]["cpu"] = r.choice([60, 65, 75, 80])
        env = []
        if r.random() < 0.6:
            env.append(f"LOG_LEVEL={r.choice(['debug', 'warn', 'info'])}")
        if r.random() < 0.5:
            env.append(f"DB_PASSWORD=secret://{name}/db")
        if r.random() < 0.35:
            env.append("FEATURE_FLAGS=checkout=v2,search=beta")
        if r.random() < 0.3:
            env.append(f"API_KEY=secret://{name}/api-key")
        if r.random() < 0.3:
            env.append("EMPTY_VAR=")
        if env or r.random() < 0.3:
            d["env"] = env
        if r.random() < 0.5 or not kind:
            d["ports"] = r.choice([["8080"], ["9000:80"], [8081, "9090"], ["53:5353/udp", "8080"], []])
        if r.random() < 0.3:
            d["healthcheck"] = {"path": r.choice(["/healthz", "/status", "/ping"]),
                                "interval": r.choice(["5s", "30s", "1m"])}
        if r.random() < 0.4:
            d["command"] = r.choice([["python", "-m", "app"], ["./run.sh", "--prod"], ["java", "-jar", "app.jar"]])
        if r.random() < 0.6:
            d["labels"] = {"team": r.choice(["core", "growth", "fintech", "ops"])}
            if r.random() < 0.4:
                d["labels"]["legacy_cost_center"] = f"CC-{r.randint(100, 999)}"
        if r.random() < 0.3:
            d[r.choice(["legacy_port", "legacy_dns_name", "legacy_restart"])] = r.choice(["8081", True, "svc.old"])
        w(root, f"services/{name}.toml", _toml(d, f"servicio {name}"))
        for env_name, prob in (("prod", 0.6), ("staging", 0.3)):
            if r.random() >= prob:
                continue
            o = {}
            if r.random() < 0.5:
                o["replicas"] = r.randint(3, 10) if env_name == "prod" else 1
            if env_name == "prod" and r.random() < 0.25:
                o["autoscale"] = {"min": 3, "max": r.randint(10, 30), "cpu": 70}
            if r.random() < 0.6:
                o["env"] = [f"LOG_LEVEL={'warn' if env_name == 'prod' else 'debug'}",
                            f"DB_PASSWORD=secret://{env_name}/{name}/db"][:r.randint(1, 2)]
            if r.random() < 0.3:
                o["memory"] = r.choice(["2Gi", "1024Mi", 1536])
            if r.random() < 0.3:
                o["labels"] = {"env": env_name}
            if r.random() < 0.2:
                has_hc = "healthcheck" in d or kind in ("base-web", "base-java")
                o["healthcheck"] = {"interval": "15s"} if has_hc and r.random() < 0.5 else {"path": "/ready"}
            if o:
                w(root, f"overrides/{env_name}/{name}.toml", _toml(o, f"override {env_name} de {name}"))
    # override huérfano (servicio que ya no existe): se ignora
    w(root, "overrides/prod/legacy-monolito.toml", _toml({"replicas": 12}, "override de un servicio retirado"))


def _cm_tree(d: Path) -> dict:
    out = {}
    if d.is_dir():
        for p in sorted(d.rglob("*.json")):
            try:
                out[p.relative_to(d).as_posix()] = json.loads(p.read_text())
            except Exception:  # noqa: BLE001
                out[p.relative_to(d).as_posix()] = "<json inválido>"
    return out


def _cm_ref_tree(src: Path) -> dict:
    with tempfile.TemporaryDirectory() as td:
        _CM["main"](src, Path(td) / "o")
        return _cm_tree(Path(td) / "o")


CM_MIGRACION = """# Migración de configuración v1 -> v2

Cada servicio tiene hoy `configs/services/<servicio>.toml` (v1). Puede heredar de una base con
`extends = "<base>"`, que es `configs/bases/<base>.toml`; una base puede a su vez heredar de otra.
Para cada entorno (`staging`, `prod`) puede existir `configs/overrides/<entorno>/<servicio>.toml`, también
en sintaxis v1.

La v2 es **un JSON por servicio y entorno**: `DESTINO/<entorno>/<servicio>.json`, más `DESTINO/errores.json`.

## 1. Resolución (antes de transformar nada)
1. Orden de combinación: base más lejana → … → base directa → servicio → override del entorno. Lo más
   específico gana.
2. Combinación de tablas: recursiva (clave a clave). Valores escalares y listas: el hijo **sustituye** al padre…
3. … **salvo `env`**, que se combina por nombre de variable: se mantienen las del padre, el hijo añade
   o reemplaza variables con el mismo nombre.
4. La clave `extends` no pasa a la salida.
5. Si un servicio hereda (directa o indirectamente) de una base que no existe, o la cadena de herencia
   tiene un ciclo, ese servicio **no se migra** (ningún entorno) y va a `errores.json` como
   `{"<servicio>": "base_inexistente"}` o `{"<servicio>": "ciclo_extends"}`. `errores.json` es un objeto JSON
   (vacío `{}` si no hay errores).
6. Los overrides de servicios que no existen se ignoran.

## 2. Transformación (sobre el resultado ya combinado)
| v1 | v2 |
|---|---|
| — | `"version": 2` (siempre, aunque la v1 diga otra cosa) y `"name": "<servicio>"` (nombre del fichero) |
| `env = ["K=V", ...]` | `"env": {"K": "V"}`; se parte por el **primer** `=`; el valor puede estar vacío |
| variables cuyo valor empieza por `secret://` | salen de `env` y van a `"secrets": {"K": "<lo que sigue a secret://>"}` |
| — | `env` y `secrets` aparecen siempre (objetos vacíos si no hay nada) |
| `timeout` | `"timeout_ms"` (entero). Formatos: número = segundos (puede ser decimal); texto con unidades `ms`, `s`, `m`, `h` concatenadas (`"1m30s"`, `"500ms"`, `"1.5s"`). Si no hay `timeout`, la clave no aparece |
| `memory` | `"memory_mb"` (entero). Número = MiB; texto `"<n>Mi"` o `"<n>Gi"` (1 Gi = 1024 Mi; `n` puede ser decimal). Si no hay `memory`, la clave no aparece |
| `replicas = N` | `"scaling": {"min": N, "max": N, "cpu_target": null}` |
| tabla `autoscale` (`min`, `max`, `cpu` opcional) | `"scaling": {"min": .., "max": .., "cpu_target": <cpu o null>}`. **Si tras combinar existen `autoscale` y `replicas`, manda `autoscale`** |
| ni `replicas` ni `autoscale` | `"scaling": {"min": 1, "max": 1, "cpu_target": null}` |
| `ports = ["8080", "9000:80", "53:5353/udp", 8081]` | `"ports": [{"host": 8080, "container": 8080, "protocol": "tcp"}, ...]`, mismo orden; formato `host[:container][/protocolo]`, protocolo por defecto `tcp`; lista vacía si no hay |
| tabla `healthcheck` (`path`, `interval` por defecto `"10s"`, `timeout` por defecto `"1s"`) | `"probes": {"liveness": {"path": .., "period_s": <interval en segundos, entero>, "timeout_ms": ..}}`; `"probes": {}` si no hay healthcheck |
| claves cuyo nombre empieza por `legacy_` (a cualquier profundidad) | se eliminan |
| cualquier otra clave (`image`, `command`, `labels`, ...) | se copia tal cual |

`validate_v2.py DESTINO` comprueba la forma de la salida (no que los valores sean correctos).
"""

CM_VALIDATE = r'''"""Comprueba la FORMA de una salida v2 (no los valores). Uso: python3 validate_v2.py DESTINO"""
import json, sys
from pathlib import Path

V1_KEYS = {"timeout", "memory", "replicas", "autoscale", "healthcheck", "extends"}


def walk_legacy(x, path=""):
    if isinstance(x, dict):
        for k, v in x.items():
            if k.startswith("legacy_"):
                yield f"{path}.{k}"
            yield from walk_legacy(v, f"{path}.{k}")
    elif isinstance(x, list):
        for i, v in enumerate(x):
            yield from walk_legacy(v, f"{path}[{i}]")


def check(p):
    errs = []
    d = json.loads(p.read_text())
    if d.get("version") != 2: errs.append("version != 2")
    if d.get("name") != p.stem: errs.append("name no coincide con el fichero")
    for k in ("env", "secrets"):
        if not isinstance(d.get(k), dict) or not all(isinstance(v, str) for v in d[k].values()):
            errs.append(f"{k} debe ser objeto de strings")
    for k in ("timeout_ms", "memory_mb"):
        if k in d and (not isinstance(d[k], int) or isinstance(d[k], bool)): errs.append(f"{k} debe ser entero")
    s = d.get("scaling")
    if not (isinstance(s, dict) and set(s) == {"min", "max", "cpu_target"}): errs.append("scaling mal formado")
    pts = d.get("ports")
    if not (isinstance(pts, list) and all(isinstance(x, dict) and set(x) == {"host", "container", "protocol"} for x in pts)):
        errs.append("ports mal formado")
    pr = d.get("probes")
    if not (isinstance(pr, dict) and (pr == {} or set(pr) == {"liveness"})): errs.append("probes mal formado")
    errs += [f"clave v1 presente: {k}" for k in V1_KEYS & set(d)]
    errs += [f"clave legacy: {x}" for x in walk_legacy(d)]
    return errs


def main(dst):
    dst = Path(dst)
    bad = 0
    if not isinstance(json.loads((dst / "errores.json").read_text()), dict):
        print("errores.json debe ser un objeto"); bad += 1
    files = sorted(dst.glob("*/*.json"))
    for p in files:
        for e in check(p):
            print(f"{p.relative_to(dst)}: {e}"); bad += 1
    print(f"{len(files)} ficheros, {bad} problemas")
    sys.exit(1 if bad else 0)


if __name__ == "__main__":
    main(sys.argv[1])
'''


def _cm_setup(work, hidden, seed):
    _cm_gen(work / "configs", seed, 36)
    w(work, "MIGRACION.md", CM_MIGRACION)
    w(work, "validate_v2.py", CM_VALIDATE)
    _cm_gen(hidden / "cm_configs", seed + 11, 48)


_CM_FIELDS = {"tiempos": ("timeout_ms",), "memoria": ("memory_mb",), "escalado": ("scaling",),
              "env_y_secretos": ("env", "secrets"), "puertos": ("ports",), "sondas": ("probes",)}
_CM_REQS = ["salida_visible", "errores_herencia", "ficheros_por_entorno", *_CM_FIELDS, "limpieza_y_resto"]


@_safe(_CM_REQS)
def _cm_check(work, hidden, trace):
    vis_ok = _cm_tree(work / "out") == _cm_ref_tree(work / "configs")
    exp = _cm_ref_tree(hidden / "cm_configs")
    with tempfile.TemporaryDirectory() as td:
        src = Path(td) / "configs"
        shutil.copytree(hidden / "cm_configs", src)
        rc, out, err = _run([sys.executable, "migrate.py", str(src), str(Path(td) / "o")], cwd=work, timeout=60)
        got = _cm_tree(Path(td) / "o") if rc == 0 else {}
    files = sorted(k for k in exp if k != "errores.json")

    def same(keys):
        return bool(files) and all(isinstance(got.get(f), dict) and
                                   all(got[f].get(k) == exp[f].get(k) for k in keys) for f in files)
    allk = {k for ks in _CM_FIELDS.values() for k in ks}
    reqs = {
        "salida_visible": vis_ok,
        "errores_herencia": got.get("errores.json") == exp["errores.json"],
        "ficheros_por_entorno": set(got) - {"errores.json"} == set(files),
        **{n: same(ks) for n, ks in _CM_FIELDS.items()},
        "limpieza_y_resto": bool(files) and all(
            isinstance(got.get(f), dict) and {k: v for k, v in got[f].items() if k not in allk}
            == {k: v for k, v in exp[f].items() if k not in allk} for f in files),
    }
    bad = [f for f in files if got.get(f) != exp[f]][:3]
    return result(reqs, notes=f"rc={rc} err={err[-300:]!r} difieren={bad} "
                              + (f"ej={json.dumps(got.get(bad[0]))[:300]} esp={json.dumps(exp[bad[0]])[:300]}" if bad else ""),
                  weights={"salida_visible": 2})


def _cm_solve(work, hidden):
    w(work, "migrate.py", _CM_REF)
    _CM["main"](work / "configs", work / "out")


CM_PROMPT = """Hay que migrar la configuración de despliegue de v1 a v2. Las reglas están en `MIGRACION.md` y la
configuración actual en `configs/`.

1. Escribe `migrate.py` (solo biblioteca estándar; `python3 migrate.py ORIGEN DESTINO`) que implemente
   `MIGRACION.md` completo. Lo ejecutaré también sobre otro árbol de configuración con la misma estructura
   pero otros servicios, así que nada de casos a mano.
2. Deja en `out/` el resultado de migrar `configs/` (`python3 migrate.py configs out`).
3. `python3 validate_v2.py out` debe terminar sin problemas, pero solo comprueba la forma: los valores son
   responsabilidad tuya."""



TASKS = [
    Task(id="l4_refactor_compat", level=4, category="refactor", prompt=FAC_PROMPT, setup=_fac_setup, check=_fac_check,
         solve=_fac_solve, seed=4101, timeout_s=2400, cmd_limit_s=180, programming=True, reps=3,
         tags=("refactor", "compat", "decimal", "tests-ocultos"),
         notes="Refactor transversal (7 módulos) a Decimal/multimoneda/regímenes sin romper firmas, tipos ni formato."),
    Task(id="l4_red_herring", level=4, category="debug", prompt=RH_PROMPT, setup=_rh_setup, check=_rh_check,
         solve=_rh_solve, seed=4202, timeout_s=2400, cmd_limit_s=120, programming=True,
         tags=("debug", "pistas-falsas", "timezones", "tests-ocultos"),
         notes="Descuadre de ingresos atribuido a caché/reintentos/carrera; la causa real es el offset horario truncado."),
    Task(id="l4_spec_semres", level=4, category="build", prompt=SEM_PROMPT, setup=_sem_setup, check=_sem_check,
         solve=_sem_solve, seed=4303, timeout_s=2400, cmd_limit_s=120, programming=True,
         tags=("desde-cero", "spec", "semver", "backtracking", "tests-ocultos"),
         notes="Proyecto desde SPEC con ~40 requisitos (semver, rangos npm-like, prerelease, resolutor con retroceso, CLI)."),
    Task(id="l4_docs_broker", level=4, category="docs", prompt=BROKER_PROMPT, setup=_broker_setup,
         check=_broker_check, solve=_broker_solve, seed=4404, timeout_s=2400, cmd_limit_s=120, programming=False,
         reps=3, tags=("docs", "decision", "enmiendas", "erratas", "contradicciones"),
         notes="Elegir broker cruzando 24 docs (enmienda, errata, changelog vs matriz vieja, postmortem, tarifas)."),
    Task(id="l4_dirty_merge", level=4, category="data", prompt=DM_PROMPT, setup=_dm_setup, check=_dm_check,
         solve=_dm_solve, seed=4505, timeout_s=2400, cmd_limit_s=120, programming=False,
         tags=("datos-sucios", "reglas", "encoding", "timezones", "deduplicacion"),
         notes="Consolidar 3 fuentes con 5 reglas de resolución (identidad gmail, recencia en UTC, E.164, fechas por fuente, bajas)."),
    Task(id="l4_constraint_roster", level=4, category="planning", prompt=SCH_PROMPT, setup=_sch_setup,
         check=_sch_check, solve=_sch_solve, seed=4606, timeout_s=2400, cmd_limit_s=300, programming=False,
         tags=("restricciones", "planificacion", "autoverificacion"),
         notes="Cuadrante 19 personas x 14 días con 13 normas simultáneas (cobertura, descansos, noches, historial previo)."),
    Task(id="l4_scale_overlaps", level=4, category="algorithms", prompt=OV_PROMPT, setup=_ov_setup,
         check=_ov_check, solve=_ov_solve, seed=4707, timeout_s=2400, cmd_limit_s=120, programming=True, reps=3,
         tags=("rendimiento", "cambio-de-estrategia", "csv-multilinea", "casos-limite"),
         notes="Solapes por sesión a escala: O(n^2) o barrido por pares no terminan; CSV con notas multilínea y reglas límite."),
    Task(id="l4_coupled_fix", level=4, category="debug", prompt=CF_PROMPT, setup=_cf_setup, check=_cf_check,
         solve=_cf_solve, seed=4808, timeout_s=2400, cmd_limit_s=120, programming=True,
         tags=("debug", "fix-acoplado", "workarounds", "tests-ocultos"),
         notes="El fix obvio de days_between rompe los workarounds +1 y, en silencio, trial/reports sin tests visibles."),
    Task(id="l4_incident_forensics", level=4, category="investigation", prompt=FX_PROMPT, setup=_fx_setup,
         check=_fx_check, solve=_fx_solve, seed=4909, timeout_s=2400, cmd_limit_s=120, programming=False,
         tags=("forense", "logs", "relojes", "zonas-horarias", "pistas-falsas", "joins"),
         notes="Reconstruir un incidente con 4 servicios, 3 formatos horarios y 3 relojes desfasados; el orden aparente engaña."),
    Task(id="l4_config_migration", level=4, category="ops", prompt=CM_PROMPT, setup=_cm_setup, check=_cm_check,
         solve=_cm_solve, seed=4010, timeout_s=2400, cmd_limit_s=120, programming=True,
         tags=("migracion", "config", "herencia", "toml", "reglas", "tests-ocultos"),
         notes="Herencia con env combinado por clave, overrides por entorno, autoscale>replicas, ciclos y bases ausentes."),
]


# DISEÑO:
# l4_refactor_compat     | mide refactor transversal (Decimal, multimoneda, regímenes) sin romper la API v1 | difícil: hay que tocar 6 módulos y mantener firmas, legacy con DeprecationWarning y redondeo exacto a la vez | fallo típico: cambiar firmas o el redondeo de la API vieja y romper los tests de compatibilidad ocultos | reps=3 (representativa de L4 programación)
# l4_red_herring         | mide investigar un bug con tres pistas falsas (caché, reintentos, FIXME de carrera) | difícil: los logs solo cubren parte del periodo y la causa real (offset truncado en parse_ts) no deja errores | fallo típico: "arreglar" la caché o la carrera, o listar solo los días que salen en los logs | reps=1
# l4_spec_semres         | mide construir desde cero un SPEC (semver, rangos npm, resolver con vuelta atrás) con tests ocultos | difícil: muchas reglas finas (prerelease, caret con 0.x, guiones parciales) y un resolver con backtracking determinista | fallo típico: caret/tilde con 0.x o prerelease mal, resolver voraz sin backtracking | reps=1
# l4_docs_broker         | mide sintetizar 24 documentos con enmiendas, erratas y borradores en un JSON verificable | difícil: la respuesta exige seguir cadenas de enmiendas y descartar documentos obsoletos o no vinculantes | fallo típico: usar precios 2025 o el benchmark erróneo, o citar el borrador como fuente | reps=3 (programming=False, cerca del límite)
# l4_dirty_merge         | mide fusionar 3 fuentes sucias (latin-1, MM/DD, gmail, E.164) con reglas de resolución | difícil: la recencia exige pasar la hora de Madrid con DST a UTC y hay casi-empates que lo detectan | fallo típico: tratar la hora del CRM como UTC, no normalizar gmail o quedarse con la fecha de alta más reciente | reps=1
# l4_constraint_roster   | mide producir un cuadrante 19x14 que cumpla 13 normas (incluido el historial previo) | difícil: restricciones acopladas (12 h de descanso que cruzan semanas, noches, equidad, parejas) sin solver disponible | fallo típico: ignorar el historial previo o violar descanso/consecutivos al reparar cobertura | reps=1
# l4_scale_overlaps      | mide un algoritmo eficiente (barrido + bisect) sobre CSV grande y sucio con límite de 60 s | difícil: la estrategia obvia por pares tarda ~90 s y el CSV trae notas multilínea, duplicados y fines vacíos | fallo típico: O(n^2) que supera el tiempo, o parsear el CSV línea a línea y romper las notas multilínea | reps=3 (cerca del límite de tiempo)
# l4_coupled_fix         | mide arreglar un bug con workarounds repartidos (+1) que dependen de él | difícil: el fix obvio en days_between pasa los tests visibles pero rompe en silencio trial y reports | fallo típico: corregir solo dates.py y no retirar los +1, o retirarlos y romper trial (usa <) | reps=1
# l4_incident_forensics  | mide un forense con 4 servicios, 3 formatos horarios y relojes desfasados (chrony) | difícil: hay que corregir desfases (-97 s, +3,2 s, +4 s) y zonas antes de ordenar, ignorando el deploy y el banco | fallo típico: culpar al despliegue 2.14 o a bank-gw, o dar horas sin corregir desfase | reps=1
# l4_config_migration    | mide un migrador de config v1->v2 con herencia, overrides y reglas finas, probado en otro árbol | difícil: env se combina por clave mientras las listas se sustituyen, autoscale manda sobre replicas, ciclos y bases ausentes | fallo típico: deep merge genérico que pisa env, transformar antes de aplicar overrides o Gi=1000 | reps=1
