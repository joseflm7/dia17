"""Guarda en la base de datos los CFDI (XML), la metadata del SAT y la lista del 69-B."""
from __future__ import annotations

import csv
import io
import json
import zlib
from decimal import Decimal

from .cfdi.lector import ErrorLectura, expandir_archivos, leer_xml
from .cfdi.modelo import Factura
from .sat.metadata import lee_metadata
from .tiempo import ahora_utc


def _f(v: Decimal) -> float:
    return float(v or 0)


def _fila(f: Factura, cliente_id: str, direccion: str, origen: str) -> dict:
    return {
        "cliente_id": cliente_id, "uuid": f.uuid, "direccion": direccion, "tipo": f.tipo, "version": f.version,
        "fecha": f.fecha.isoformat() if f.fecha else "", "serie": f.serie, "folio": f.folio,
        "emisor_rfc": f.emisor_rfc, "emisor_nombre": f.emisor_nombre, "receptor_rfc": f.receptor_rfc,
        "receptor_nombre": f.receptor_nombre, "uso_cfdi": f.uso_cfdi, "metodo_pago": f.metodo_pago,
        "forma_pago": f.forma_pago, "moneda": f.moneda or "MXN", "tipo_cambio": _f(f.tipo_cambio) or 1,
        "subtotal": _f(f.subtotal), "descuento": _f(f.descuento), "total": _f(f.total), "iva": _f(f.iva_trasladado),
        "iva8": _f(f.iva8), "base16": _f(f.base16), "base8": _f(f.base8), "base0": _f(f.base0),
        "base_exento": _f(f.base_exento), "isr_retenido": _f(f.isr_retenido), "iva_retenido": _f(f.iva_retenido),
        "otros_traslados": _f(f.otros_traslados), "tipo_relacion": f.tipo_relacion,
        "relacionados": json.dumps(f.relacionados), "origen": origen, "creado": ahora_utc(),
    }




def guarda_factura(c, cliente: dict, f: Factura, xml: bytes, origen: str) -> str:
    """Devuelve 'nuevo', 'actualizado', 'ajeno' (no es del cliente) o 'sin_uuid'."""
    if not f.uuid:
        return "sin_uuid"
    rfc = cliente["rfc"].upper()
    if f.emisor_rfc == rfc:
        direccion = "emitido"
    elif f.receptor_rfc == rfc:
        direccion = "recibido"
    else:
        return "ajeno"
    fila = _fila(f, cliente["id"], direccion, origen)
    fila["xml"] = zlib.compress(xml, 6)
    previo = c.execute("SELECT id FROM cfdis WHERE cliente_id=? AND uuid=?", (cliente["id"], f.uuid)).fetchone()
    if previo:
        # Se conserva lo que dijo la metadata (vigente/cancelado) y lo que marcó el contador (excluir, nota)
        sets = ", ".join(f"{k}=:{k}" for k in fila if k not in ("cliente_id", "uuid", "creado"))
        c.execute(f"UPDATE cfdis SET {sets} WHERE id=:id", {**fila, "id": previo["id"]})
        estado = "actualizado"
    else:
        cols = ", ".join(fila)
        c.execute(f"INSERT INTO cfdis ({cols}) VALUES ({', '.join(':' + k for k in fila)})", fila)
        estado = "nuevo"
    if f.tipo == "P":
        contra_rfc = f.receptor_rfc if direccion == "emitido" else f.emisor_rfc
        contra_nombre = f.receptor_nombre if direccion == "emitido" else f.emisor_nombre
        vig = c.execute("SELECT vigente FROM cfdis WHERE cliente_id=? AND uuid=?", (cliente["id"], f.uuid)).fetchone()[0]
        c.execute("DELETE FROM pagos WHERE cliente_id=? AND uuid_pago=?", (cliente["id"], f.uuid))
        for p in f.pagos:
            c.execute(
                "INSERT OR REPLACE INTO pagos (cliente_id, uuid_pago, direccion, fecha_pago, forma_pago, uuid_docto, parcialidad, "
                "contraparte_rfc, contraparte_nombre, imp_pagado, imp_pagado_docto, base16, iva16, base8, iva8, base0, base_exento, "
                "iva_retenido, isr_retenido, vigente) VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)",
                (cliente["id"], f.uuid, direccion, p.fecha_pago.isoformat() if p.fecha_pago else (fila["fecha"]),
                 p.forma_pago, p.uuid_docto, p.parcialidad, contra_rfc, contra_nombre,
                 _f(p.a_mxn(p.imp_pagado)), _f(p.imp_pagado), _f(p.a_mxn(p.base_iva16)), _f(p.a_mxn(p.iva16)),
                 _f(p.a_mxn(p.base_iva8)), _f(p.a_mxn(p.iva8)), _f(p.a_mxn(p.base_iva0)), _f(p.a_mxn(p.base_exento)),
                 _f(p.a_mxn(p.iva_retenido)), _f(p.a_mxn(p.isr_retenido)), vig))
    return estado


def importa_archivos(c, cliente: dict, archivos: list[tuple[str, bytes]], origen: str = "subido") -> dict:
    xmls, _pdfs, errores = expandir_archivos(archivos)
    cuenta = {"nuevo": 0, "actualizado": 0, "ajeno": 0, "sin_uuid": 0}
    for nombre, contenido in xmls:
        try:
            f = leer_xml(contenido, nombre)
        except ErrorLectura as e:
            errores.append(str(e))
            continue
        cuenta[guarda_factura(c, cliente, f, contenido, origen)] += 1
    if cuenta["ajeno"]:
        errores.append(f"{cuenta['ajeno']} XML no son de {cliente['rfc']} (ni emitidos ni recibidos) y se ignoraron.")
    if cuenta["sin_uuid"]:
        errores.append(f"{cuenta['sin_uuid']} XML no tienen timbre fiscal (UUID) y se ignoraron.")
    return {"nuevos": cuenta["nuevo"], "actualizados": cuenta["actualizado"], "errores": errores[:50],
            "total_errores": len(errores)}


def importa_metadata(c, cliente: dict, zip_bytes: bytes) -> dict:
    rfc = cliente["rfc"].upper()
    nuevos = cancelados = 0
    for m in lee_metadata(zip_bytes):
        if not m["uuid"]:
            continue
        direccion = "emitido" if m["emisor_rfc"] == rfc else "recibido" if m["receptor_rfc"] == rfc else None
        if not direccion:
            continue
        fc = m["fecha_cancelacion"].isoformat() if m["fecha_cancelacion"] else None
        previo = c.execute("SELECT id, vigente FROM cfdis WHERE cliente_id=? AND uuid=?", (cliente["id"], m["uuid"])).fetchone()
        if previo:
            if previo["vigente"] and not m["vigente"]:
                cancelados += 1
            c.execute("UPDATE cfdis SET vigente=?, fecha_cancelacion=? WHERE id=?", (int(m["vigente"]), fc, previo["id"]))
            c.execute("UPDATE pagos SET vigente=? WHERE cliente_id=? AND uuid_pago=?", (int(m["vigente"]), cliente["id"], m["uuid"]))
        else:
            tipo = {"I": "I", "E": "E", "P": "P", "N": "N", "T": "T"}.get(m["efecto"][:1].upper(), "")
            c.execute("INSERT INTO cfdis (cliente_id, uuid, direccion, tipo, fecha, emisor_rfc, emisor_nombre, receptor_rfc, "
                      "receptor_nombre, total, vigente, fecha_cancelacion, origen, creado) VALUES (?,?,?,?,?,?,?,?,?,?,?,?, 'metadata', ?)",
                      (cliente["id"], m["uuid"], direccion, tipo, m["fecha"].isoformat() if m["fecha"] else "",
                       m["emisor_rfc"], m["emisor_nombre"], m["receptor_rfc"], m["receptor_nombre"], float(m["monto"]),
                       int(m["vigente"]), fc, ahora_utc()))
            nuevos += 1
    return {"nuevos": nuevos, "cancelados": cancelados}


def importa_efos(c, contenido: bytes) -> int:
    """Lista del artículo 69-B CFF que publica el SAT (CSV «Listado completo»)."""
    texto = None
    for enc in ("utf-8-sig", "latin-1"):
        try:
            texto = contenido.decode(enc)
            break
        except UnicodeDecodeError:
            continue
    filas = list(csv.reader(io.StringIO(texto or "")))
    cab = None
    for i, f in enumerate(filas[:10]):
        bajos = [x.strip().lower() for x in f]
        if "rfc" in bajos:
            cab = (i, bajos)
            break
    if not cab:
        raise ValueError("No encontré la columna «RFC». Descarga el «Listado completo» del 69-B en CSV desde el portal del SAT.")
    i0, bajos = cab
    i_rfc = bajos.index("rfc")
    i_nom = next((k for k, x in enumerate(bajos) if "nombre" in x), None)
    i_sit = next((k for k, x in enumerate(bajos) if "situaci" in x), None)
    n = 0
    ahora = ahora_utc()
    c.execute("DELETE FROM efos")
    for f in filas[i0 + 1:]:
        if len(f) <= i_rfc or not f[i_rfc].strip():
            continue
        sit = f[i_sit].strip() if i_sit is not None and len(f) > i_sit else "En la lista"
        if sit.lower().startswith(("desvirtuado", "sentencia favorable")):
            continue
        c.execute("INSERT OR REPLACE INTO efos (rfc, nombre, situacion, actualizado) VALUES (?,?,?,?)",
                  (f[i_rfc].strip().upper(), f[i_nom].strip() if i_nom is not None and len(f) > i_nom else "", sit, ahora))
        n += 1
    return n
