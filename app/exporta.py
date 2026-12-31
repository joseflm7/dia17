"""Archivos que salen del sistema: papel de trabajo en Excel (con fórmulas), reporte mensual en PDF y XML en ZIP."""
from __future__ import annotations

import io
import zipfile
import zlib

from openpyxl import Workbook
from openpyxl.styles import Alignment, Border, Font, PatternFill, Side
from openpyxl.utils import get_column_letter
from reportlab.lib import colors
from reportlab.lib.pagesizes import letter
from reportlab.lib.styles import ParagraphStyle, getSampleStyleSheet
from reportlab.lib.units import mm
from reportlab.platypus import Paragraph, SimpleDocTemplate, Spacer, Table, TableStyle

from .calendario import MESES

AZUL = "1D3A5F"
VERDE = "1F8A5B"
MONEDA = '"$"#,##0.00;[Red]-"$"#,##0.00'
_fino = Side(style="thin", color="D5DCE4")


def _titulo_mes(periodo: str) -> str:
    a, m = periodo.split("-")
    return f"{MESES[int(m) - 1]} {a}"


def _encabezado(ws, fila: int, columnas: list[str]):
    for i, t in enumerate(columnas, 1):
        cel = ws.cell(row=fila, column=i, value=t)
        cel.font = Font(bold=True, color="FFFFFF")
        cel.fill = PatternFill("solid", fgColor=AZUL)
        cel.alignment = Alignment(horizontal="center", vertical="center", wrap_text=True)
    ws.row_dimensions[fila].height = 30


def _detalle(wb, nombre: str, filas: list[dict], extra_col: str | None = None) -> tuple[str, int, dict]:
    ws = wb.create_sheet(nombre)
    cols = ["Fecha", "Origen", "UUID", "RFC", "Nombre", "Uso", "Forma", "Base 16 %", "Base 8 %", "Base 0 %", "Exento",
            "IVA 16 %", "IVA 8 %", "IVA retenido", "ISR retenido", "Ingreso / gasto sin IVA", "Total"]
    if extra_col:
        cols.append(extra_col)
    _encabezado(ws, 1, cols)
    for r, f in enumerate(filas, 2):
        valores = [f["fecha"], f["origen"], f["uuid"], f["rfc"], f["nombre"], f.get("uso", ""), f.get("forma", ""),
                   f["base16"], f["base8"], f["base0"], f["exento"], f["iva"], f["iva8"], f["iva_ret"], f["isr_ret"],
                   f["ingreso"], f["total"]]
        if extra_col:
            valores.append("Sí" if f.get("acreditable") else "No")
        for i, v in enumerate(valores, 1):
            cel = ws.cell(row=r, column=i, value=float(v) if hasattr(v, "quantize") else v)
            if 8 <= i <= 17:
                cel.number_format = MONEDA
    ultima = max(len(filas) + 1, 2)
    tot = ultima + 1
    ws.cell(row=tot, column=1, value="Totales").font = Font(bold=True)
    refs = {}
    for i in range(8, 18):
        L = get_column_letter(i)
        cel = ws.cell(row=tot, column=i, value=f"=SUM({L}2:{L}{ultima})")
        cel.number_format = MONEDA
        cel.font = Font(bold=True)
        refs[cols[i - 1]] = f"'{nombre}'!{L}{tot}"
    if extra_col:
        X = get_column_letter(len(cols))
        for i, k in ((12, "IVA 16 % acreditable"), (13, "IVA 8 % acreditable")):
            L = get_column_letter(i)
            cel = ws.cell(row=tot + 1, column=i, value=f'=SUMIFS({L}2:{L}{ultima},{X}2:{X}{ultima},"Sí")')
            cel.number_format = MONEDA
            refs[k] = f"'{nombre}'!{L}{tot + 1}"
        ws.cell(row=tot + 1, column=1, value="Solo acreditable").font = Font(italic=True)
    anchos = [11, 22, 38, 15, 34, 6, 6] + [14] * 10 + [12]
    for i, a in enumerate(anchos[:len(cols)], 1):
        ws.column_dimensions[get_column_letter(i)].width = a
    ws.freeze_panes = "A2"
    ws.auto_filter.ref = f"A1:{get_column_letter(len(cols))}{ultima}"
    return nombre, tot, refs


def papel_excel(r: dict, despacho: str) -> bytes:
    wb = Workbook()
    ws = wb.active
    ws.title = "Resumen"
    cli = r["cliente"]
    ws["A1"] = f"Papel de trabajo — {cli['nombre']} ({cli['rfc']})"
    ws["A1"].font = Font(bold=True, size=14, color=AZUL)
    ws["A2"] = f"Periodo: {_titulo_mes(r['periodo'])} · Régimen {cli['regimen']} · Preparó: {despacho}"
    ws["A2"].font = Font(color="5B6B7D")
    _, _, rc = _detalle(wb, "Cobrado", r["iva"]["detalle_cobrado"])
    _, _, rp = _detalle(wb, "Pagado", r["iva"]["detalle_pagado"], "Acreditable")
    iva = r["iva"]
    fila = 4

    def seccion(titulo):
        nonlocal fila
        fila += 1
        c = ws.cell(row=fila, column=1, value=titulo)
        c.font = Font(bold=True, color="FFFFFF")
        c.fill = PatternFill("solid", fgColor=VERDE)
        ws.cell(row=fila, column=2).fill = PatternFill("solid", fgColor=VERDE)
        fila += 1

    def renglon(texto, valor, negrita=False, formato=MONEDA):
        nonlocal fila
        ws.cell(row=fila, column=1, value=texto).font = Font(bold=negrita)
        c = ws.cell(row=fila, column=2, value=valor)
        c.number_format = formato
        c.font = Font(bold=negrita)
        c.border = Border(bottom=_fino)
        fila += 1
        return f"B{fila - 1}"

    seccion(f"IVA — {iva['esquema']}")
    if "7 %" in iva["esquema"]:
        a = renglon("Actos cobrados gravados (16 % y 8 %)", f"={rc['Base 16 %']}+{rc['Base 8 %']}")
        b = renglon("IVA causado al 7 %", f"=ROUND({a}*0.07,2)")
        cc = renglon("IVA retenido por clientes", f"={rc['IVA retenido']}")
        s = renglon("Saldo a favor de meses anteriores", float(iva["saldo_favor_aplicado"]))
        neto = f"{b}-{cc}-{s}"
    else:
        renglon("Actos cobrados al 16 %", f"={rc['Base 16 %']}")
        renglon("Actos cobrados al 8 % (frontera)", f"={rc['Base 8 %']}")
        renglon("Actos cobrados al 0 %", f"={rc['Base 0 %']}")
        renglon("Actos cobrados exentos", f"={rc['Exento']}")
        b = renglon("IVA causado", f"={rc['IVA 16 %']}+{rc['IVA 8 %']}")
        cc = renglon("IVA retenido por clientes", f"={rc['IVA retenido']}")
        ac = renglon("IVA acreditable (pagado)", f"={rp['IVA 16 % acreditable']}+{rp['IVA 8 % acreditable']}")
        s = renglon("Saldo a favor de meses anteriores", float(iva["saldo_favor_aplicado"]))
        neto = f"{b}-{cc}-{ac}-{s}"
    renglon("IVA a cargo", f"=MAX({neto},0)", True)
    renglon("IVA a favor", f"=MAX(-({neto}),0)", True)

    isr = r["isr"]
    seccion(f"ISR — {isr['metodo']}")
    for texto, valor in isr.get("renglones", []):
        es_tasa = "Tasa" in texto or "Coeficiente" in texto
        renglon(texto, float(valor), texto.startswith("ISR a cargo"), "0.0000" if es_tasa else MONEDA)
    if isr.get("aviso"):
        ws.cell(row=fila, column=1, value="Nota: " + isr["aviso"]).font = Font(italic=True, color="9A6700")
        fila += 1

    ret = r["retenciones"]
    seccion("Retenciones a enterar")
    renglon("ISR retenido a terceros", f"={rp['ISR retenido']}")
    renglon("IVA retenido a terceros", f"={rp['IVA retenido']}")
    renglon("Recibos de nómina emitidos en el mes", ret["recibos_nomina"], formato="0")

    seccion("Total estimado a pagar")
    renglon("IVA + ISR + retenciones", float(r["total_a_pagar"]), True)
    ws.column_dimensions["A"].width = 62
    ws.column_dimensions["B"].width = 20

    # DIOT
    wd = wb.create_sheet("Base DIOT")
    cols = ["RFC", "Nombre", "Tipo de tercero", "Tipo de operación", "Base 16 %", "Base 8 %", "Base 0 %", "Exento",
            "IVA 16 % pagado", "IVA 8 % pagado", "IVA retenido", "Operaciones", "Lista 69-B"]
    _encabezado(wd, 1, cols)
    for i, f in enumerate(r["diot"], 2):
        vals = [f["rfc"], f["nombre"], f["tipo_tercero"], f["operacion"], f["base16"], f["base8"], f["base0"], f["exento"],
                f["iva"], f["iva8"], f["iva_ret"], f["operaciones"], f["efos"]]
        for j, v in enumerate(vals, 1):
            c = wd.cell(row=i, column=j, value=float(v) if hasattr(v, "quantize") else v)
            if 5 <= j <= 11:
                c.number_format = MONEDA
    for j, a in enumerate([15, 36, 22, 14] + [14] * 7 + [11, 16], 1):
        wd.column_dimensions[get_column_letter(j)].width = a

    # Alertas
    wa = wb.create_sheet("Alertas")
    _encabezado(wa, 1, ["Nivel", "Alerta", "UUID", "Monto"])
    for i, a in enumerate(r["alertas"], 2):
        wa.cell(row=i, column=1, value=a["nivel"])
        wa.cell(row=i, column=2, value=a["texto"])
        wa.cell(row=i, column=3, value=a["uuid"])
        c = wa.cell(row=i, column=4, value=a["monto"])
        c.number_format = MONEDA
    wa.column_dimensions["B"].width = 100
    wa.column_dimensions["C"].width = 38
    buf = io.BytesIO()
    wb.save(buf)
    return buf.getvalue()


def _dinero(v) -> str:
    return f"${float(v or 0):,.2f}"


def reporte_pdf(r: dict, despacho: str, obligaciones: list[dict], pendientes: list[dict]) -> bytes:
    buf = io.BytesIO()
    doc = SimpleDocTemplate(buf, pagesize=letter, leftMargin=18 * mm, rightMargin=18 * mm, topMargin=16 * mm,
                            bottomMargin=16 * mm, title=f"Reporte {r['periodo']} {r['cliente']['rfc']}")
    est = getSampleStyleSheet()
    h1 = ParagraphStyle("h1", parent=est["Heading1"], textColor=colors.HexColor("#" + AZUL), fontSize=17, spaceAfter=2)
    h2 = ParagraphStyle("h2", parent=est["Heading2"], textColor=colors.HexColor("#" + AZUL), fontSize=12, spaceBefore=10)
    p = ParagraphStyle("p", parent=est["BodyText"], fontSize=9.5, leading=13)
    gris = ParagraphStyle("g", parent=p, textColor=colors.HexColor("#5B6B7D"))
    cli = r["cliente"]
    iva, isr, ret = r["iva"], r["isr"], r["retenciones"]
    hist = [Paragraph(f"Reporte mensual · {_titulo_mes(r['periodo']).capitalize()}", h1),
            Paragraph(f"{cli['nombre']} · RFC {cli['rfc']} · Preparado por {despacho}", gris), Spacer(1, 8)]

    def tabla(filas, anchos, negrita_ultima=True):
        t = Table(filas, colWidths=anchos)
        estilo = [("FONT", (0, 0), (-1, -1), "Helvetica", 9.5), ("ALIGN", (1, 0), (-1, -1), "RIGHT"),
                  ("LINEBELOW", (0, 0), (-1, -1), 0.4, colors.HexColor("#D5DCE4")),
                  ("BOTTOMPADDING", (0, 0), (-1, -1), 5), ("TOPPADDING", (0, 0), (-1, -1), 5)]
        if negrita_ultima:
            estilo += [("FONT", (0, -1), (-1, -1), "Helvetica-Bold", 10)]
        t.setStyle(TableStyle(estilo))
        return t

    hist.append(Paragraph("Lo que hay que pagar", h2))
    hist.append(tabla([["IVA", _dinero(iva["iva_a_cargo"])], ["ISR", _dinero(isr["isr_a_cargo"])],
                       ["Retenciones a terceros", _dinero(ret["isr_retenido_a_terceros"] + ret["iva_retenido_a_terceros"])],
                       ["Total estimado", _dinero(r["total_a_pagar"])]], [120 * mm, 50 * mm]))
    if iva["iva_a_favor"]:
        hist.append(Paragraph(f"Además queda un saldo a favor de IVA de {_dinero(iva['iva_a_favor'])}.", p))

    hist.append(Paragraph("Cómo se calculó el IVA", h2))
    hist.append(tabla([["Ventas cobradas (sin IVA)", _dinero(iva["actos_16"] + iva["actos_8"] + iva["actos_0"] + iva["actos_exentos"])],
                       ["IVA cobrado a sus clientes", _dinero(iva["iva_causado"])],
                       ["IVA que le retuvieron", _dinero(iva["iva_retenido_por_clientes"])],
                       ["IVA pagado en compras y gastos (acreditable)", _dinero(iva["iva_acreditable"])],
                       ["IVA del mes", _dinero(iva["iva_a_cargo"] - iva["iva_a_favor"])]], [120 * mm, 50 * mm]))
    hist.append(Paragraph("Cómo se calculó el ISR", h2))
    hist.append(Paragraph(isr["metodo"], gris))
    hist.append(tabla([[t, (f"{float(v):.4f}" if ("Tasa" in t or "Coeficiente" in t) else _dinero(v))]
                       for t, v in isr.get("renglones", [])] or [["Sin cálculo automático", "—"]], [120 * mm, 50 * mm]))

    malas = [a for a in r["alertas"] if a["nivel"] in ("error", "advertencia")]
    if malas:
        hist.append(Paragraph("Puntos a revisar", h2))
        for a in malas[:15]:
            hist.append(Paragraph("• " + a["texto"], p))
    if pendientes:
        hist.append(Paragraph("Documentos que necesitamos de usted", h2))
        for s in pendientes:
            hist.append(Paragraph("• " + s["titulo"] + (f" — {s['detalle']}" if s.get("detalle") else ""), p))
    if obligaciones:
        hist.append(Paragraph("Calendario de este periodo", h2))
        hist.append(tabla([[o["nombre"], o["vence"], o.get("estado_texto", "")] for o in obligaciones],
                          [95 * mm, 35 * mm, 40 * mm], negrita_ultima=False))
    hist.append(Spacer(1, 10))
    hist.append(Paragraph("Cifras calculadas con los CFDI descargados del SAT y la información que nos proporcionó. "
                          "Pueden cambiar si llegan comprobantes nuevos o cancelaciones antes de presentar.", gris))
    doc.build(hist)
    return buf.getvalue()


def zip_xml(filas: list[dict]) -> bytes:
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w", zipfile.ZIP_DEFLATED) as z:
        for f in filas:
            if f["xml"]:
                carpeta = "Emitidos" if f["direccion"] == "emitido" else "Recibidos"
                z.writestr(f"{carpeta}/{f['fecha'][:7]}/{f['uuid']}.xml", zlib.decompress(f["xml"]))
    return buf.getvalue()
