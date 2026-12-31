"""Modelos de datos del CFDI."""
from __future__ import annotations

from dataclasses import dataclass, field, asdict
from datetime import datetime
from decimal import Decimal


@dataclass
class Concepto:
    descripcion: str
    cantidad: Decimal
    valor_unitario: Decimal
    importe: Decimal
    descuento: Decimal = Decimal("0")
    clave_prod_serv: str = ""
    clave_unidad: str = ""
    unidad: str = ""
    no_identificacion: str = ""
    iva: Decimal = Decimal("0")
    retenciones: Decimal = Decimal("0")


@dataclass
class Factura:
    archivo: str
    version: str
    uuid: str
    fecha: datetime | None
    serie: str
    folio: str
    tipo: str  # I ingreso, E egreso, P pago, N nómina, T traslado
    emisor_rfc: str
    emisor_nombre: str
    receptor_rfc: str
    receptor_nombre: str
    uso_cfdi: str
    subtotal: Decimal
    descuento: Decimal
    total: Decimal
    moneda: str
    tipo_cambio: Decimal
    metodo_pago: str
    forma_pago: str
    iva_trasladado: Decimal
    otros_traslados: Decimal
    retenciones: Decimal
    total_traslados_declarado: Decimal | None
    total_retenciones_declarado: Decimal | None
    conceptos: list[Concepto] = field(default_factory=list)
    fecha_timbrado: datetime | None = None
    lugar_expedicion: str = ""
    emisor_regimen: str = ""
    receptor_regimen: str = ""
    condiciones_pago: str = ""
    isr_retenido: Decimal = Decimal("0")
    iva_retenido: Decimal = Decimal("0")
    base16: Decimal = Decimal("0")
    base8: Decimal = Decimal("0")
    base0: Decimal = Decimal("0")
    base_exento: Decimal = Decimal("0")
    iva8: Decimal = Decimal("0")
    relacionados: list[str] = field(default_factory=list)   # UUID relacionados (notas de crédito, sustituciones)
    tipo_relacion: str = ""
    pagos: list["PagoDocto"] = field(default_factory=list)   # complemento de pagos 2.0


    @property
    def total_mxn(self) -> Decimal:
        """Total convertido a pesos cuando la factura está en otra moneda."""
        if self.moneda in ("MXN", "XXX", ""):
            return self.total
        return (self.total * (self.tipo_cambio or Decimal("1"))).quantize(Decimal("0.01"))

    @property
    def folio_completo(self) -> str:
        return f"{self.serie}{'-' if self.serie and self.folio else ''}{self.folio}"

    def a_dict(self) -> dict:
        d = asdict(self)
        d.pop("conceptos")
        d.pop("pagos")
        d["num_conceptos"] = len(self.conceptos)
        d["total_mxn"] = self.total_mxn
        d["folio_completo"] = self.folio_completo
        return d


@dataclass
class Hallazgo:
    """Problema encontrado al validar una factura."""
    uuid: str
    archivo: str
    nivel: str  # "error" o "advertencia"
    codigo: str
    mensaje: str


@dataclass
class PagoDocto:
    """Un documento relacionado dentro del complemento de pagos (cada factura PPD que se abona)."""
    fecha_pago: datetime | None
    forma_pago: str
    moneda_pago: str
    tipo_cambio_pago: Decimal
    uuid_docto: str
    parcialidad: int
    saldo_anterior: Decimal
    imp_pagado: Decimal          # en la moneda del documento
    saldo_insoluto: Decimal
    equivalencia: Decimal        # EquivalenciaDR (documento -> pago)
    base_iva16: Decimal = Decimal("0")
    iva16: Decimal = Decimal("0")
    base_iva8: Decimal = Decimal("0")
    iva8: Decimal = Decimal("0")
    base_iva0: Decimal = Decimal("0")
    base_exento: Decimal = Decimal("0")
    iva_retenido: Decimal = Decimal("0")
    isr_retenido: Decimal = Decimal("0")
    moneda_docto: str = "MXN"

    def a_mxn(self, valor: Decimal) -> Decimal:
        """Convierte un importe del documento a pesos usando la equivalencia y el tipo de cambio del pago."""
        eq = self.equivalencia or Decimal("1")
        tc = self.tipo_cambio_pago if self.moneda_pago not in ("MXN", "") else Decimal("1")
        return (valor / eq * (tc or Decimal("1"))).quantize(Decimal("0.01"))
