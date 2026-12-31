"""Genera CFDI 4.0 FICTICIOS (sin sello real) para pruebas y para la demostración.

Ningún RFC ni UUID corresponde a un contribuyente real; los UUID se derivan de una semilla.
"""
from __future__ import annotations

import hashlib
import io
import zipfile
from decimal import Decimal

NS = 'xmlns:cfdi="http://www.sat.gob.mx/cfd/4" xmlns:tfd="http://www.sat.gob.mx/TimbreFiscalDigital" xmlns:pago20="http://www.sat.gob.mx/Pagos20"'


def uuid_de(semilla: str) -> str:
    h = hashlib.sha256(semilla.encode()).hexdigest().upper()
    return f"{h[:8]}-{h[8:12]}-4{h[13:16]}-A{h[17:20]}-{h[20:32]}"


def _m(v) -> str:
    return f"{Decimal(str(v)):.2f}"


def factura(semilla, fecha, emisor, receptor, subtotal, *, tasa="0.160000", metodo="PUE", forma="03", uso="G03",
            tipo="I", ret_isr=0, ret_iva=0, relacionado=None, descripcion="Servicio"):
    st = Decimal(str(subtotal))
    iva = (st * Decimal(tasa)).quantize(Decimal("0.01"))
    total = st + iva - Decimal(str(ret_isr)) - Decimal(str(ret_iva))
    uuid = uuid_de(semilla)
    ret = ""
    if ret_isr or ret_iva:
        partes = ""
        if ret_isr:
            partes += f'<cfdi:Retencion Impuesto="001" Importe="{_m(ret_isr)}"/>'
        if ret_iva:
            partes += f'<cfdi:Retencion Impuesto="002" Importe="{_m(ret_iva)}"/>'
        ret = f"<cfdi:Retenciones>{partes}</cfdi:Retenciones>"
    tot_ret = f' TotalImpuestosRetenidos="{_m(Decimal(str(ret_isr)) + Decimal(str(ret_iva)))}"' if ret else ""
    rel = f'<cfdi:CfdiRelacionados TipoRelacion="01"><cfdi:CfdiRelacionado UUID="{relacionado}"/></cfdi:CfdiRelacionados>' if relacionado else ""
    forma_attr = f' FormaPago="{forma}"' if metodo == "PUE" else ' FormaPago="99"'
    xml = (f'<?xml version="1.0" encoding="UTF-8"?><cfdi:Comprobante {NS} Version="4.0" Serie="A" Folio="{semilla[-6:]}" '
           f'Fecha="{fecha}T10:00:00" SubTotal="{_m(st)}" Moneda="MXN" Total="{_m(total)}" TipoDeComprobante="{tipo}" '
           f'Exportacion="01" MetodoPago="{metodo}"{forma_attr} LugarExpedicion="68300" NoCertificado="00001000000500000000" '
           f'Sello="FICTICIO" Certificado="FICTICIO">{rel}'
           f'<cfdi:Emisor Rfc="{emisor[0]}" Nombre="{emisor[1]}" RegimenFiscal="{emisor[2]}"/>'
           f'<cfdi:Receptor Rfc="{receptor[0]}" Nombre="{receptor[1]}" DomicilioFiscalReceptor="68300" '
           f'RegimenFiscalReceptor="{receptor[2]}" UsoCFDI="{uso}"/>'
           f'<cfdi:Conceptos><cfdi:Concepto ClaveProdServ="80101500" Cantidad="1" ClaveUnidad="E48" Descripcion="{descripcion}" '
           f'ValorUnitario="{_m(st)}" Importe="{_m(st)}" ObjetoImp="02"><cfdi:Impuestos><cfdi:Traslados>'
           f'<cfdi:Traslado Base="{_m(st)}" Impuesto="002" TipoFactor="Tasa" TasaOCuota="{tasa}" Importe="{_m(iva)}"/>'
           f'</cfdi:Traslados></cfdi:Impuestos></cfdi:Concepto></cfdi:Conceptos>'
           f'<cfdi:Impuestos TotalImpuestosTrasladados="{_m(iva)}"{tot_ret}>{ret}<cfdi:Traslados>'
           f'<cfdi:Traslado Base="{_m(st)}" Impuesto="002" TipoFactor="Tasa" TasaOCuota="{tasa}" Importe="{_m(iva)}"/>'
           f'</cfdi:Traslados></cfdi:Impuestos>'
           f'<cfdi:Complemento><tfd:TimbreFiscalDigital Version="1.1" UUID="{uuid}" FechaTimbrado="{fecha}T10:01:00" '
           f'RfcProvCertif="SPR190613I52" SelloCFD="X" NoCertificadoSAT="00001000000500000000" SelloSAT="X"/></cfdi:Complemento>'
           f'</cfdi:Comprobante>')
    return uuid, xml.encode()


def pago(semilla, fecha_pago, emisor, receptor, uuid_docto, monto_total, parcialidad=1, saldo_ant=None):
    total = Decimal(str(monto_total))
    base = (total / Decimal("1.16")).quantize(Decimal("0.01"))
    iva = total - base
    saldo_ant = Decimal(str(saldo_ant if saldo_ant is not None else monto_total))
    uuid = uuid_de(semilla)
    xml = (f'<?xml version="1.0" encoding="UTF-8"?><cfdi:Comprobante {NS} Version="4.0" Serie="P" Folio="{semilla[-6:]}" '
           f'Fecha="{fecha_pago}T12:00:00" SubTotal="0" Moneda="XXX" Total="0" TipoDeComprobante="P" Exportacion="01" '
           f'LugarExpedicion="68300" NoCertificado="00001000000500000000" Sello="FICTICIO" Certificado="FICTICIO">'
           f'<cfdi:Emisor Rfc="{emisor[0]}" Nombre="{emisor[1]}" RegimenFiscal="{emisor[2]}"/>'
           f'<cfdi:Receptor Rfc="{receptor[0]}" Nombre="{receptor[1]}" DomicilioFiscalReceptor="68300" '
           f'RegimenFiscalReceptor="{receptor[2]}" UsoCFDI="CP01"/>'
           f'<cfdi:Conceptos><cfdi:Concepto ClaveProdServ="84111506" Cantidad="1" ClaveUnidad="ACT" Descripcion="Pago" '
           f'ValorUnitario="0" Importe="0" ObjetoImp="01"/></cfdi:Conceptos>'
           f'<cfdi:Complemento><pago20:Pagos Version="2.0"><pago20:Totales TotalTrasladosBaseIVA16="{_m(base)}" '
           f'TotalTrasladosImpuestoIVA16="{_m(iva)}" MontoTotalPagos="{_m(total)}"/>'
           f'<pago20:Pago FechaPago="{fecha_pago}T12:00:00" FormaDePagoP="03" MonedaP="MXN" TipoCambioP="1" Monto="{_m(total)}">'
           f'<pago20:DoctoRelacionado IdDocumento="{uuid_docto}" MonedaDR="MXN" EquivalenciaDR="1" NumParcialidad="{parcialidad}" '
           f'ImpSaldoAnt="{_m(saldo_ant)}" ImpPagado="{_m(total)}" ImpSaldoInsoluto="{_m(saldo_ant - total)}" ObjetoImpDR="02">'
           f'<pago20:ImpuestosDR><pago20:TrasladosDR><pago20:TrasladoDR BaseDR="{_m(base)}" ImpuestoDR="002" TipoFactorDR="Tasa" '
           f'TasaOCuotaDR="0.160000" ImporteDR="{_m(iva)}"/></pago20:TrasladosDR></pago20:ImpuestosDR></pago20:DoctoRelacionado>'
           f'</pago20:Pago></pago20:Pagos>'
           f'<tfd:TimbreFiscalDigital Version="1.1" UUID="{uuid}" FechaTimbrado="{fecha_pago}T12:01:00" RfcProvCertif="SPR190613I52" '
           f'SelloCFD="X" NoCertificadoSAT="00001000000500000000" SelloSAT="X"/></cfdi:Complemento></cfdi:Comprobante>')
    return uuid, xml.encode()


def a_zip(xmls: list[tuple[str, bytes]]) -> bytes:
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w") as z:
        for uuid, x in xmls:
            z.writestr(f"{uuid}.xml", x)
    return buf.getvalue()


def metadata_zip(filas: list[dict]) -> bytes:
    cab = "Uuid~RfcEmisor~NombreEmisor~RfcReceptor~NombreReceptor~RfcPac~FechaEmision~FechaCertificacionSat~Monto~EfectoComprobante~Estatus~FechaCancelacion"
    lineas = [cab] + [f"{f['uuid']}~{f['emisor']}~E~{f['receptor']}~R~SPR190613I52~{f['fecha']}T10:00:00~{f['fecha']}T10:01:00~"
                      f"{f['monto']}~{f['efecto']}~{f['estatus']}~{f.get('cancelacion', '')}" for f in filas]
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w") as z:
        z.writestr("metadata.txt", "\r\n".join(lineas))
    return buf.getvalue()
