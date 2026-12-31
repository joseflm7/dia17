"""Papeles de trabajo mensuales: IVA (flujo de efectivo), ISR provisional, retenciones, base de la DIOT y alertas.

Trabaja con los renglones de la tabla `cfdis` y `pagos` (ya leídos del XML). Todo en pesos.
Los cálculos son una propuesta para que el contador la revise: cada cifra se puede rastrear hasta los UUID.
"""
from __future__ import annotations

import datetime as dt
import json
from collections import defaultdict
from decimal import ROUND_HALF_UP, Decimal

D0 = Decimal("0")
C = Decimal("0.01")

USOS_ACREDITABLES = {"G01", "G03", "I01", "I02", "I03", "I04", "I05", "I06", "I07", "I08"}
USOS_GASTO = {"G01", "G03"}
RFC_GENERICO_NAC = "XAXX010101000"
RFC_GENERICO_EXT = "XEXX010101000"

# RESICO personas físicas (LISR 113-E), ingresos mensuales efectivamente cobrados sin IVA
TASAS_RESICO = [(Decimal("25000"), Decimal("0.0100")), (Decimal("50000"), Decimal("0.0110")),
                (Decimal("83333.33"), Decimal("0.0150")), (Decimal("208333.33"), Decimal("0.0200")),
                (Decimal("999999999999"), Decimal("0.0250"))]

# Tarifa mensual art. 96 LISR (Anexo 8 RMF 2026, vigente en 2027 mientras no se publique otra)
TARIFA_MENSUAL = [
    ("0.01", "0.00", "1.92"), ("844.60", "16.22", "6.40"), ("7168.52", "420.95", "10.88"),
    ("12598.03", "1011.68", "16.00"), ("14644.65", "1339.14", "17.92"), ("17533.65", "1856.84", "21.36"),
    ("35362.84", "5665.16", "23.52"), ("55736.69", "10457.09", "30.00"), ("106410.51", "25659.23", "32.00"),
    ("141880.67", "37009.69", "34.00"), ("425642.00", "133488.54", "35.00"),
]
TASA_PM = Decimal("0.30")


def d(v) -> Decimal:
    if v is None or v == "":
        return D0
    return Decimal(str(v)).quantize(C, ROUND_HALF_UP)


def r2(v: Decimal) -> Decimal:
    return v.quantize(C, ROUND_HALF_UP)


def isr_tarifa(base: Decimal, meses: int = 1) -> Decimal:
    """ISR con la tarifa mensual acumulada a `meses` (pagos provisionales de personas físicas)."""
    if base <= 0:
        return D0
    fila = None
    for li, cuota, tasa in TARIFA_MENSUAL:
        li_m = Decimal(li) * meses if Decimal(li) > 1 else Decimal(li)
        if base >= li_m:
            fila = (li_m, Decimal(cuota) * meses, Decimal(tasa) / 100)
    li_m, cuota, tasa = fila
    return r2(cuota + (base - li_m) * tasa)


def tasa_resico(ingresos_mes: Decimal) -> Decimal:
    for tope, tasa in TASAS_RESICO:
        if ingresos_mes <= tope:
            return tasa
    return TASAS_RESICO[-1][1]


def _mxn(row: dict, campo: str) -> Decimal:
    v = d(row.get(campo))
    tc = Decimal(str(row.get("tipo_cambio") or 1))
    if (row.get("moneda") or "MXN") not in ("MXN", "XXX", ""):
        v = r2(v * tc)
    return v


def _rango(anio: int, mes: int) -> tuple[str, str]:
    ini = dt.date(anio, mes, 1)
    fin = dt.date(anio + (mes == 12), mes % 12 + 1, 1)
    return ini.isoformat(), fin.isoformat()


def _en(fecha: str | None, ini: str, fin: str) -> bool:
    return bool(fecha) and ini <= fecha[:10] < fin


class Mes:
    """Reúne los comprobantes del mes de un cliente y calcula su papel de trabajo."""

    def __init__(self, cliente: dict, cfdis: list[dict], pagos: list[dict], anio: int, mes: int,
                 previos: dict | None = None, ajustes: dict | None = None, efos: dict | None = None):
        self.cli = cliente
        self.cfdis = [c for c in cfdis if not c.get("excluir")]
        self.excluidos = [c for c in cfdis if c.get("excluir")]
        self.por_uuid = {c["uuid"]: c for c in cfdis}
        self.pagos = pagos
        self.anio, self.mes = anio, mes
        self.ini, self.fin = _rango(anio, mes)
        self.ini_anio = dt.date(anio, 1, 1).isoformat()
        self.previos = previos or {}         # {"isr_pagado": x, "isr_retenido": y, "ingresos": ..., "deducciones": ...}
        self.aj = ajustes or {}              # captura manual del contador
        self.efos = efos or {}               # rfc -> situación en la lista del 69-B

    # ------------------------------------------------------------- flujo de efectivo
    def _flujo(self, direccion: str, ini: str, fin: str) -> list[dict]:
        """Renglones de dinero efectivamente cobrado (emitido) o pagado (recibido) en el rango."""
        filas = []
        for c in self.cfdis:
            if c["direccion"] != direccion or not c["vigente"] or c["tipo"] not in ("I", "E"):
                continue
            if c["tipo"] == "I" and c["metodo_pago"] == "PPD":
                continue
            if not _en(c["fecha"], ini, fin):
                continue
            signo = Decimal(-1) if c["tipo"] == "E" else Decimal(1)
            filas.append({
                "origen": "nota de crédito" if c["tipo"] == "E" else "factura PUE", "uuid": c["uuid"],
                "fecha": c["fecha"][:10], "rfc": c["receptor_rfc" if direccion == "emitido" else "emisor_rfc"],
                "nombre": c["receptor_nombre" if direccion == "emitido" else "emisor_nombre"],
                "uso": c.get("uso_cfdi", ""), "forma": c.get("forma_pago", ""),
                "base16": signo * _mxn(c, "base16"), "base8": signo * _mxn(c, "base8"),
                "base0": signo * _mxn(c, "base0"), "exento": signo * _mxn(c, "base_exento"),
                "iva": signo * (_mxn(c, "iva") - _mxn(c, "iva8")), "iva8": signo * _mxn(c, "iva8"),
                "iva_ret": signo * _mxn(c, "iva_retenido"), "isr_ret": signo * _mxn(c, "isr_retenido"),
                "ingreso": signo * (_mxn(c, "subtotal") - _mxn(c, "descuento")),
                "total": signo * _mxn(c, "total"),
            })
        for p in self.pagos:
            if p["direccion"] != direccion or not p.get("vigente", 1) or not _en(p["fecha_pago"], ini, fin):
                continue
            doc = self.por_uuid.get(p["uuid_docto"])
            if doc is not None and doc.get("excluir"):
                continue
            base = d(p["base16"]) + d(p["base8"]) + d(p["base0"]) + d(p["base_exento"])
            filas.append({
                "origen": f"complemento de pago (parcialidad {p['parcialidad']})", "uuid": p["uuid_docto"],
                "uuid_pago": p["uuid_pago"], "fecha": p["fecha_pago"][:10],
                "rfc": p.get("contraparte_rfc", ""), "nombre": p.get("contraparte_nombre", ""),
                "uso": doc.get("uso_cfdi", "") if doc else "", "forma": p.get("forma_pago", ""),
                "base16": d(p["base16"]), "base8": d(p["base8"]), "base0": d(p["base0"]), "exento": d(p["base_exento"]),
                "iva": d(p["iva16"]), "iva8": d(p["iva8"]), "iva_ret": d(p["iva_retenido"]), "isr_ret": d(p["isr_retenido"]),
                "ingreso": base if base else d(p["imp_pagado"]) - d(p["iva16"]) - d(p["iva8"]),
                "total": d(p["imp_pagado"]), "sin_factura": doc is None,
            })
        return filas

    def cobrado(self, ini=None, fin=None):
        return self._flujo("emitido", ini or self.ini, fin or self.fin)

    def pagado(self, ini=None, fin=None):
        filas = self._flujo("recibido", ini or self.ini, fin or self.fin)
        for f in filas:
            f["acreditable"] = (f["uso"] in USOS_ACREDITABLES or f["origen"] == "nota de crédito" or not f["uso"]) \
                and not (f["forma"] == "01" and abs(f["total"]) > 2000)
            f["deducible"] = f["acreditable"] and (f["uso"] in USOS_GASTO or f["origen"] == "nota de crédito" or not f["uso"])
        return filas

    # ------------------------------------------------------------------ IVA
    def iva(self) -> dict:
        cob, pag = self.cobrado(), self.pagado()
        s = lambda filas, k: sum((f[k] for f in filas), D0)
        acred = [f for f in pag if f["acreditable"]]
        if self.cli.get("iva_resico_7"):
            base = s(cob, "base16") + s(cob, "base8")
            causado = r2(base * Decimal("0.07"))
            ret_cli = s(cob, "iva_ret")
            acreditable = D0
            esquema = "Opción RESICO 7 % sobre lo cobrado (sin acreditamiento)"
        else:
            causado = s(cob, "iva") + s(cob, "iva8")
            ret_cli = s(cob, "iva_ret")
            acreditable = s(acred, "iva") + s(acred, "iva8")
            esquema = "Flujo de efectivo (LIVA 1-B y 5)"
        saldo_previo = d(self.aj.get("iva_saldo_favor_previo"))
        neto = causado - ret_cli - acreditable - saldo_previo
        return {
            "esquema": esquema,
            "actos_16": s(cob, "base16"), "actos_8": s(cob, "base8"), "actos_0": s(cob, "base0"), "actos_exentos": s(cob, "exento"),
            "iva_causado": causado, "iva_retenido_por_clientes": ret_cli,
            "compras_16": s(acred, "base16"), "compras_8": s(acred, "base8"), "compras_0": s(acred, "base0"),
            "compras_exentas": s(acred, "exento"),
            "iva_acreditable": acreditable, "iva_no_acreditable": s([f for f in pag if not f["acreditable"]], "iva"),
            "saldo_favor_aplicado": saldo_previo,
            "iva_a_cargo": max(neto, D0), "iva_a_favor": max(-neto, D0),
            "detalle_cobrado": cob, "detalle_pagado": pag,
        }

    # ------------------------------------------------------------------ ISR
    def isr(self) -> dict:
        reg = self.cli.get("regimen", "")
        if reg == "626" and self.cli.get("tipo") == "PM":
            return self._isr_resico_pm()
        if reg in ("601", "603"):
            return self._isr_pm()
        if reg == "626":
            return self._isr_resico_pf()
        if reg in ("612", "606"):
            return self._isr_pf_tarifa(reg)
        return {"metodo": "Sin cálculo automático para este régimen. Captura el pago manualmente.", "isr_a_cargo": D0,
                "renglones": []}

    def _ingresos_nominales(self, ini: str, fin: str) -> Decimal:
        tot = D0
        for c in self.cfdis:
            if c["direccion"] == "emitido" and c["vigente"] and c["tipo"] in ("I", "E") and _en(c["fecha"], ini, fin):
                v = _mxn(c, "subtotal") - _mxn(c, "descuento")
                tot += -v if c["tipo"] == "E" else v
        return tot

    def _retenciones_isr(self, ini: str, fin: str, acumulado: bool) -> Decimal:
        cob = self.cobrado(ini, fin)
        return sum((f["isr_ret"] for f in cob), D0)

    def _isr_pm(self) -> dict:
        ingresos = self._ingresos_nominales(self.ini_anio, self.fin) + d(self.aj.get("otros_ingresos_acumulados"))
        cu = Decimal(str(self.cli.get("coeficiente_utilidad") or 0))
        utilidad = r2(ingresos * cu)
        perdidas = d(self.aj.get("perdidas_por_amortizar"))
        ptu = d(self.aj.get("ptu_pagada"))
        base = max(utilidad - perdidas - ptu, D0)
        isr = r2(base * TASA_PM)
        previos = d(self.aj.get("pagos_provisionales_previos", self.previos.get("isr_pagado")))
        retenido = d(self.aj.get("isr_retenido_acumulado", self.previos.get("isr_retenido", 0))) + \
            self._retenciones_isr(self.ini, self.fin, False)
        a_cargo = max(isr - previos - retenido, D0)
        return {
            "metodo": "Pago provisional de personas morales (LISR 14): coeficiente de utilidad sobre ingresos nominales acumulados",
            "renglones": [
                ("Ingresos nominales acumulados del ejercicio", ingresos),
                ("Coeficiente de utilidad", cu), ("Utilidad fiscal estimada", utilidad),
                ("Pérdidas fiscales por amortizar", perdidas), ("PTU pagada en el ejercicio", ptu),
                ("Base del pago provisional", base), ("ISR al 30 %", isr),
                ("Pagos provisionales anteriores", previos), ("ISR retenido acumulado", retenido),
                ("ISR a cargo del mes", a_cargo)],
            "isr_a_cargo": a_cargo, "isr_del_periodo": isr, "isr_retenido_mes": self._retenciones_isr(self.ini, self.fin, False),
            "ingresos_mes": self._ingresos_nominales(self.ini, self.fin), "aviso": "" if cu else
            "Falta el coeficiente de utilidad del cliente (sale de la declaración anual del ejercicio anterior).",
        }

    def _isr_resico_pm(self) -> dict:
        cob = self.cobrado(self.ini_anio, self.fin)
        pag = self.pagado(self.ini_anio, self.fin)
        ingresos = sum((f["ingreso"] for f in cob), D0)
        deducciones = sum((f["ingreso"] for f in pag if f["deducible"]), D0) + d(self.aj.get("deducciones_adicionales"))
        base = max(ingresos - deducciones - d(self.aj.get("ptu_pagada")) - d(self.aj.get("perdidas_por_amortizar")), D0)
        isr = r2(base * TASA_PM)
        previos = d(self.aj.get("pagos_provisionales_previos", self.previos.get("isr_pagado")))
        retenido = sum((f["isr_ret"] for f in cob), D0)
        a_cargo = max(isr - previos - retenido, D0)
        return {
            "metodo": "RESICO personas morales (LISR 206 y 207): ingresos cobrados menos deducciones pagadas, acumulado",
            "renglones": [("Ingresos cobrados acumulados", ingresos), ("Deducciones pagadas acumuladas", deducciones),
                          ("Base acumulada", base), ("ISR al 30 %", isr), ("Pagos provisionales anteriores", previos),
                          ("ISR retenido acumulado", retenido), ("ISR a cargo del mes", a_cargo)],
            "isr_a_cargo": a_cargo, "isr_del_periodo": isr, "isr_retenido_mes": sum((f["isr_ret"] for f in self.cobrado()), D0),
            "ingresos_mes": sum((f["ingreso"] for f in self.cobrado()), D0),
        }

    def _isr_resico_pf(self) -> dict:
        cob = self.cobrado()
        ingresos = sum((f["ingreso"] for f in cob), D0)
        tasa = tasa_resico(ingresos)
        isr = r2(max(ingresos, D0) * tasa)
        retenido = sum((f["isr_ret"] for f in cob), D0)
        a_cargo = max(isr - retenido, D0)
        return {
            "metodo": "RESICO personas físicas (LISR 113-E): tasa sobre ingresos cobrados del mes, pago definitivo",
            "renglones": [("Ingresos efectivamente cobrados del mes (sin IVA)", ingresos), ("Tasa aplicable", tasa * 100),
                          ("ISR del mes", isr), ("ISR retenido por personas morales (1.25 %)", retenido),
                          ("ISR a cargo", a_cargo)],
            "isr_a_cargo": a_cargo, "isr_del_periodo": isr, "isr_retenido_mes": retenido, "ingresos_mes": ingresos,
            "aviso": "Si los ingresos del año rebasan $5,000,000 el cliente sale del RESICO." if ingresos > 400000 else "",
        }

    def _isr_pf_tarifa(self, reg: str) -> dict:
        cob_mes = self.cobrado()
        ret_mes = sum((f["isr_ret"] for f in cob_mes), D0)
        if reg == "606":
            ingresos = sum((f["ingreso"] for f in cob_mes), D0)
            deduccion = r2(ingresos * Decimal("0.35")) if self.cli.get("deduccion_ciega", 1) else \
                sum((f["ingreso"] for f in self.pagado() if f["deducible"]), D0)
            predial = d(self.aj.get("predial"))
            base = max(ingresos - deduccion - predial, D0)
            isr = isr_tarifa(base, 1)
            a_cargo = max(isr - ret_mes, D0)
            return {"metodo": "Arrendamiento (LISR 116): tarifa mensual del art. 96",
                    "renglones": [("Ingresos cobrados del mes", ingresos),
                                  ("Deducción (35 % opcional o comprobada)", deduccion), ("Predial", predial),
                                  ("Base", base), ("ISR según tarifa", isr), ("ISR retenido", ret_mes), ("ISR a cargo", a_cargo)],
                    "isr_a_cargo": a_cargo, "isr_del_periodo": isr, "isr_retenido_mes": ret_mes, "ingresos_mes": ingresos}
        cob = self.cobrado(self.ini_anio, self.fin)
        pag = self.pagado(self.ini_anio, self.fin)
        ingresos = sum((f["ingreso"] for f in cob), D0)
        deducciones = sum((f["ingreso"] for f in pag if f["deducible"]), D0) + d(self.aj.get("deducciones_adicionales"))
        ptu = d(self.aj.get("ptu_pagada"))
        perdidas = d(self.aj.get("perdidas_por_amortizar"))
        base = max(ingresos - deducciones - ptu - perdidas, D0)
        isr = isr_tarifa(base, self.mes)
        previos = d(self.aj.get("pagos_provisionales_previos", self.previos.get("isr_pagado")))
        retenido = sum((f["isr_ret"] for f in cob), D0)
        a_cargo = max(isr - previos - retenido, D0)
        return {
            "metodo": f"Actividad empresarial y profesional (LISR 106): tarifa acumulada a {self.mes} mes(es)",
            "renglones": [("Ingresos cobrados acumulados", ingresos), ("Deducciones pagadas acumuladas", deducciones),
                          ("PTU pagada", ptu), ("Pérdidas por amortizar", perdidas), ("Base acumulada", base),
                          ("ISR según tarifa acumulada", isr), ("Pagos provisionales anteriores", previos),
                          ("ISR retenido acumulado", retenido), ("ISR a cargo del mes", a_cargo)],
            "isr_a_cargo": a_cargo, "isr_del_periodo": isr, "isr_retenido_mes": ret_mes,
            "ingresos_mes": sum((f["ingreso"] for f in cob_mes), D0),
            "aviso": "Las inversiones (usos I01 a I08) no se deducen aquí: agrega la depreciación en «deducciones adicionales».",
        }

    # ------------------------------------------------------------------ retenciones y DIOT
    def retenciones(self) -> dict:
        pag = self.pagado()
        isr = sum((f["isr_ret"] for f in pag), D0)
        iva = sum((f["iva_ret"] for f in pag), D0)
        nomina = [c for c in self.cfdis if c["direccion"] == "emitido" and c["tipo"] == "N" and c["vigente"]
                  and _en(c["fecha"], self.ini, self.fin)]
        return {"isr_retenido_a_terceros": isr, "iva_retenido_a_terceros": iva,
                "recibos_nomina": len(nomina), "total_nomina": sum((_mxn(c, "total") for c in nomina), D0)}

    def diot(self) -> list[dict]:
        por = defaultdict(lambda: defaultdict(lambda: D0))
        nombres = {}
        for f in self.pagado():
            if not f["acreditable"] and f["origen"] != "nota de crédito":
                continue
            rfc = f["rfc"] or "(sin RFC)"
            nombres.setdefault(rfc, f["nombre"])
            for k in ("base16", "base8", "base0", "exento", "iva", "iva8", "iva_ret"):
                por[rfc][k] += f[k]
            por[rfc]["operaciones"] += 1
        filas = []
        for rfc, v in sorted(por.items(), key=lambda x: -(x[1]["base16"] + x[1]["base8"] + x[1]["base0"])):
            tipo = "05 Proveedor extranjero" if rfc == RFC_GENERICO_EXT else "15 Proveedor global" if rfc == RFC_GENERICO_NAC \
                else "04 Proveedor nacional"
            filas.append({"rfc": rfc, "nombre": nombres.get(rfc, ""), "tipo_tercero": tipo, "operacion": "85 Otros",
                          **{k: v[k] for k in ("base16", "base8", "base0", "exento", "iva", "iva8", "iva_ret")},
                          "operaciones": int(v["operaciones"]), "efos": self.efos.get(rfc, "")})
        return filas

    # ------------------------------------------------------------------ alertas
    def alertas(self, hoy: dt.date | None = None) -> list[dict]:
        hoy = hoy or dt.date.today()
        a = []

        def agrega(nivel, codigo, texto, uuid="", monto=None):
            a.append({"nivel": nivel, "codigo": codigo, "texto": texto, "uuid": uuid,
                      "monto": float(monto) if monto is not None else None})

        pagado_por_docto = defaultdict(lambda: D0)
        for p in self.pagos:
            if p.get("vigente", 1):
                pagado_por_docto[(p["direccion"], p["uuid_docto"])] += d(p["imp_pagado_docto"] or p["imp_pagado"])
        limite = (dt.date(self.anio, self.mes, 1) - dt.timedelta(days=1)).isoformat()
        for c in self.cfdis:
            if not c["vigente"] or c["tipo"] != "I":
                continue
            if c["metodo_pago"] == "PPD" and c["fecha"][:10] <= limite and c["fecha"][:10] >= self.ini_anio:
                saldo = d(c["total"]) - pagado_por_docto[(c["direccion"], c["uuid"])]
                if saldo > 1:
                    if c["direccion"] == "recibido":
                        agrega("advertencia", "ppd_sin_complemento",
                               f"{c['emisor_nombre'] or c['emisor_rfc']} no ha enviado complemento de pago por ${saldo:,.2f}: "
                               "el IVA no es acreditable hasta que llegue.", c["uuid"], saldo)
                    else:
                        agrega("info", "por_cobrar", f"Factura PPD a {c['receptor_nombre'] or c['receptor_rfc']} con saldo "
                               f"${saldo:,.2f}. Si ya la cobró, falta emitir el complemento de pago.", c["uuid"], saldo)
            if not _en(c["fecha"], self.ini, self.fin):
                continue
            if c["metodo_pago"] == "PUE" and c["forma_pago"] == "99":
                agrega("error", "pue_99", "Factura PUE con forma de pago 99 (por definir): debió emitirse como PPD.", c["uuid"])
            if c["direccion"] == "recibido":
                if c["forma_pago"] == "01" and _mxn(c, "total") > 2000:
                    agrega("advertencia", "efectivo", f"Gasto de ${_mxn(c, 'total'):,.2f} pagado en efectivo: no es deducible "
                           "(LISR 27-III) ni su IVA acreditable.", c["uuid"], _mxn(c, "total"))
                if c["uso_cfdi"] and c["uso_cfdi"] not in USOS_ACREDITABLES and c["uso_cfdi"] != "G02":
                    agrega("advertencia", "uso_cfdi", f"Factura de {c['emisor_nombre'] or c['emisor_rfc']} con uso {c['uso_cfdi']}: "
                           "no se consideró deducible ni acreditable.", c["uuid"])
                sit = self.efos.get(c["emisor_rfc"])
                if sit:
                    agrega("error", "efos", f"{c['emisor_nombre'] or c['emisor_rfc']} aparece en la lista del 69-B como "
                           f"«{sit}». Sus facturas pueden considerarse operaciones inexistentes.", c["uuid"], _mxn(c, "total"))
                if c["receptor_rfc"] and self.cli.get("rfc") and c["receptor_rfc"] != self.cli["rfc"]:
                    agrega("error", "rfc_ajeno", "Factura recibida a nombre de otro RFC.", c["uuid"])
        for c in self.excluidos:
            if _en(c["fecha"], self.ini, self.fin):
                agrega("info", "excluido", "Comprobante excluido manualmente del papel de trabajo.", c["uuid"])
        cancelados = [c for c in self.por_uuid.values() if not c["vigente"] and c.get("fecha_cancelacion")
                      and _en(c["fecha_cancelacion"], self.ini, self.fin) and c["fecha"][:10] < self.ini]
        for c in cancelados:
            agrega("advertencia", "cancelado_despues", f"Se canceló en este mes una factura de {c['fecha'][:7]}: "
                   "revisa si hay que corregir la declaración de ese mes.", c["uuid"])
        for f in self.pagado() + self.cobrado():
            if f.get("sin_factura"):
                agrega("advertencia", "falta_factura", "Hay un complemento de pago de una factura que no está en el sistema: "
                       "descárgala del SAT o súbela.", f["uuid"])
        orden = {"error": 0, "advertencia": 1, "info": 2}
        return sorted(a, key=lambda x: orden[x["nivel"]])

    # ------------------------------------------------------------------ todo junto
    def calcula(self) -> dict:
        iva = self.iva()
        isr = self.isr()
        ret = self.retenciones()
        alertas = self.alertas()
        emitidos = [c for c in self.cfdis if c["direccion"] == "emitido" and _en(c["fecha"], self.ini, self.fin)]
        recibidos = [c for c in self.cfdis if c["direccion"] == "recibido" and _en(c["fecha"], self.ini, self.fin)]
        return {
            "cliente": {k: self.cli.get(k) for k in ("id", "rfc", "nombre", "regimen", "tipo")},
            "periodo": f"{self.anio}-{self.mes:02d}",
            "conteo": {"emitidos": len(emitidos), "recibidos": len(recibidos),
                       "cancelados": sum(1 for c in emitidos + recibidos if not c["vigente"])},
            "iva": iva, "isr": isr, "retenciones": ret, "diot": self.diot(), "alertas": alertas,
            "total_a_pagar": iva["iva_a_cargo"] + isr["isr_a_cargo"] + ret["isr_retenido_a_terceros"] + ret["iva_retenido_a_terceros"],
        }


def a_json(obj) -> str:
    def conv(o):
        if isinstance(o, Decimal):
            return float(o)
        if isinstance(o, (dt.date, dt.datetime)):
            return o.isoformat()
        raise TypeError(type(o))
    return json.dumps(obj, default=conv, ensure_ascii=False)


def publico(resultado: dict) -> dict:
    """Convierte Decimal a float para responder en JSON."""
    return json.loads(a_json(resultado))
