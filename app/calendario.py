"""Calendario de obligaciones fiscales y de seguridad social por cliente.

Reglas generales (México):
- Pagos mensuales de ISR, IVA y retenciones: a más tardar el día 17 del mes siguiente (CFF 6, LISR 14, LIVA 5-D).
- DIOT: la LIVA (32-VIII) dice día 17, pero la regla 4.5.1 de la RMF permite todo el mes siguiente.
- Contabilidad electrónica (balanza): personas morales a más tardar el día 3 del segundo mes posterior;
  personas físicas el día 5 (regla 2.8.1.7).
- Cuotas IMSS: día 17 del mes siguiente. RCV e INFONAVIT: bimestrales, el 17 del mes siguiente al bimestre.
- Declaración anual: personas morales 31 de marzo; personas físicas 30 de abril.
- PTU: personas morales a más tardar el 30 de mayo; personas físicas el 29 de junio.
- Si el último día cae en día inhábil, se recorre al siguiente día hábil (CFF 12).
"""
from __future__ import annotations

import calendar
import datetime as dt
from dataclasses import dataclass

MESES = ["enero", "febrero", "marzo", "abril", "mayo", "junio", "julio", "agosto", "septiembre", "octubre",
         "noviembre", "diciembre"]

REGIMENES = {
    "601": ("General de Ley Personas Morales", "PM"),
    "603": ("Personas Morales con Fines no Lucrativos", "PM"),
    "605": ("Sueldos y Salarios", "PF"),
    "606": ("Arrendamiento", "PF"),
    "612": ("Actividades Empresariales y Profesionales", "PF"),
    "621": ("Incorporación Fiscal", "PF"),
    "625": ("Plataformas Tecnológicas", "PF"),
    "626": ("Régimen Simplificado de Confianza", "PF/PM"),
}

# Obligaciones que puede tener un cliente. clave -> (nombre, periodicidad)
OBLIGACIONES = {
    "isr": ("Pago provisional de ISR", "mensual"),
    "iva": ("Declaración mensual de IVA", "mensual"),
    "ret_isr_sueldos": ("Retenciones de ISR por sueldos", "mensual"),
    "ret_isr_iva_terceros": ("Retenciones de ISR e IVA a terceros", "mensual"),
    "diot": ("DIOT", "mensual"),
    "conta_e": ("Contabilidad electrónica (balanza)", "mensual"),
    "imss": ("Cuotas IMSS", "mensual"),
    "infonavit": ("RCV e INFONAVIT", "bimestral"),
    "isn": ("Impuesto sobre nóminas (estatal)", "mensual"),
    "anual": ("Declaración anual", "anual"),
    "ptu": ("Pago de PTU", "anual"),
}


def _pascua(anio: int) -> dt.date:
    """Algoritmo de Butcher (calendario gregoriano)."""
    a, b, c = anio % 19, anio // 100, anio % 100
    d, e = b // 4, b % 4
    f = (b + 8) // 25
    g = (b - f + 1) // 3
    h = (19 * a + b - d - g + 15) % 30
    i, k = c // 4, c % 4
    l = (32 + 2 * e + 2 * i - h - k) % 7
    m = (a + 11 * h + 22 * l) // 451
    mes = (h + l - 7 * m + 114) // 31
    dia = ((h + l - 7 * m + 114) % 31) + 1
    return dt.date(anio, mes, dia)


def _n_lunes(anio: int, mes: int, n: int) -> dt.date:
    d = dt.date(anio, mes, 1)
    d += dt.timedelta(days=(7 - d.weekday()) % 7)
    return d + dt.timedelta(weeks=n - 1)


def inhabiles(anio: int, extra: set[dt.date] | None = None) -> dict[dt.date, str]:
    """Días inhábiles para el cómputo de plazos fiscales (LFT 74, CFF 12 y RMF 2.1.6)."""
    p = _pascua(anio)
    dias = {
        dt.date(anio, 1, 1): "Año Nuevo",
        _n_lunes(anio, 2, 1): "Día de la Constitución",
        _n_lunes(anio, 3, 3): "Natalicio de Benito Juárez",
        p - dt.timedelta(days=3): "Jueves Santo",
        p - dt.timedelta(days=2): "Viernes Santo",
        dt.date(anio, 5, 1): "Día del Trabajo",
        dt.date(anio, 9, 16): "Día de la Independencia",
        _n_lunes(anio, 11, 3): "Día de la Revolución",
        dt.date(anio, 12, 12): "Día de la Virgen de Guadalupe (inhábil SAT)",
        dt.date(anio, 12, 25): "Navidad",
    }
    if anio % 6 == 0:
        dias[dt.date(anio, 10, 1)] = "Transmisión del Poder Ejecutivo"
    for d in extra or ():
        if d.year == anio:
            dias.setdefault(d, "Día inhábil agregado por el despacho")
    return dias


def recorre(fecha: dt.date, extra: set[dt.date] | None = None) -> dt.date:
    """Si el plazo vence en sábado, domingo o día inhábil, se recorre al siguiente día hábil."""
    cache: dict[int, dict] = {}
    while True:
        feriados = cache.setdefault(fecha.year, inhabiles(fecha.year, extra))
        if fecha.weekday() < 5 and fecha not in feriados:
            return fecha
        fecha += dt.timedelta(days=1)


def _mes_sig(anio: int, mes: int, n: int = 1) -> tuple[int, int]:
    total = anio * 12 + (mes - 1) + n
    return total // 12, total % 12 + 1


@dataclass
class Vencimiento:
    clave: str
    nombre: str
    periodo: str           # "2027-01" mensual, "2027-B1" bimestral, "2026" anual
    periodo_texto: str
    vence: dt.date
    vence_original: dt.date
    nota: str = ""

    def a_dict(self) -> dict:
        return {"clave": self.clave, "nombre": self.nombre, "periodo": self.periodo, "periodo_texto": self.periodo_texto,
                "vence": self.vence.isoformat(), "vence_original": self.vence_original.isoformat(), "nota": self.nota,
                "recorrida": self.vence != self.vence_original}


def obligaciones_sugeridas(tipo: str, regimen: str, tiene_empleados: bool = False) -> list[str]:
    """Obligaciones habituales según el régimen. El despacho las puede ajustar por cliente."""
    o = ["isr", "iva", "anual"]
    if regimen == "626":
        # RESICO: relevados de DIOT y contabilidad electrónica (regla 3.13.17 RMF; confirmar cada ejercicio)
        pass
    elif regimen in ("605",):
        o = ["anual"]
    else:
        o += ["diot"]
        if tipo == "PM" or regimen == "612":
            o += ["conta_e"]
    if regimen in ("606",):
        o = [x for x in o if x != "conta_e"]
    if tiene_empleados:
        o += ["ret_isr_sueldos", "imss", "infonavit", "isn", "ptu"]
    if tipo == "PM":
        o += ["ret_isr_iva_terceros"]
    return list(dict.fromkeys(o))


def vencimientos_del_periodo(anio: int, mes: int, tipo: str, obligaciones: list[str],
                             extra: set[dt.date] | None = None) -> list[Vencimiento]:
    """Todo lo que corresponde al periodo (mes de operaciones) anio-mes y cuándo vence."""
    sa, sm = _mes_sig(anio, mes)
    periodo = f"{anio}-{mes:02d}"
    texto = f"{MESES[mes - 1]} {anio}"
    salida = []

    def agrega(clave, original, nota="", per=periodo, per_txt=texto):
        nombre = OBLIGACIONES[clave][0]
        salida.append(Vencimiento(clave, nombre, per, per_txt, recorre(original, extra), original, nota))

    dia17 = dt.date(sa, sm, 17)
    for clave in ("isr", "iva", "ret_isr_sueldos", "ret_isr_iva_terceros", "imss", "isn"):
        if clave in obligaciones:
            nota = "La fecha del impuesto estatal depende de cada entidad; ajústala si es distinta." if clave == "isn" else ""
            agrega(clave, dia17, nota)
    if "diot" in obligaciones:
        agrega("diot", dt.date(sa, sm, calendar.monthrange(sa, sm)[1]),
               "Regla 4.5.1 RMF: durante el mes siguiente. Conviene presentarla junto con el IVA del día 17.")
    if "conta_e" in obligaciones:
        a2, m2 = _mes_sig(anio, mes, 2)
        agrega("conta_e", dt.date(a2, m2, 3 if tipo == "PM" else 5), "Balanza de comprobación del mes.")
    if "infonavit" in obligaciones and mes % 2 == 0:
        b = mes // 2
        agrega("infonavit", dia17, "", f"{anio}-B{b}",
               f"bimestre {b} de {anio} ({MESES[mes - 2]}-{MESES[mes - 1]})")
    # Anuales: se muestran en el mes en que vencen, referidas al ejercicio anterior
    if mes == 3 and "anual" in obligaciones and tipo == "PM":
        agrega("anual", dt.date(anio, 3, 31), "Ejercicio anterior.", str(anio - 1), f"ejercicio {anio - 1}")
    if mes == 4 and "anual" in obligaciones and tipo != "PM":
        agrega("anual", dt.date(anio, 4, 30), "Ejercicio anterior.", str(anio - 1), f"ejercicio {anio - 1}")
    if "ptu" in obligaciones:
        if mes == 5 and tipo == "PM":
            agrega("ptu", dt.date(anio, 5, 30), "Dentro de los 60 días siguientes a la anual (LFT 122).", str(anio - 1), f"ejercicio {anio - 1}")
        if mes == 6 and tipo != "PM":
            agrega("ptu", dt.date(anio, 6, 29), "Personas físicas con trabajadores.", str(anio - 1), f"ejercicio {anio - 1}")
    return salida


def que_vence_en(anio: int, mes: int, tipo: str, obligaciones: list[str], extra=None) -> list[Vencimiento]:
    """Vencimientos cuya fecha límite cae en el mes indicado (para la vista de calendario)."""
    cand = []
    for k in range(0, 3):
        a, m = _mes_sig(anio, mes, -k)
        cand += vencimientos_del_periodo(a, m, tipo, obligaciones, extra)
    vistos, salida = set(), []
    for v in cand:
        llave = (v.clave, v.periodo)
        if v.vence.year == anio and v.vence.month == mes and llave not in vistos:
            vistos.add(llave)
            salida.append(v)
    return sorted(salida, key=lambda v: (v.vence, v.nombre))
