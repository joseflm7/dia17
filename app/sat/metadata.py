"""Lectura de los paquetes de Metadata del SAT (texto separado por «~»)."""
from __future__ import annotations

import io
import zipfile
from datetime import datetime
from decimal import Decimal, InvalidOperation


def _fecha(v: str):
    try:
        return datetime.fromisoformat(v.strip()[:19]) if v and v.strip() else None
    except ValueError:
        return None


def lee_metadata(zip_bytes: bytes) -> list[dict]:
    filas = []
    with zipfile.ZipFile(io.BytesIO(zip_bytes)) as z:
        for info in z.infolist():
            if info.is_dir() or not info.filename.lower().endswith(".txt"):
                continue
            texto = z.read(info).decode("utf-8-sig", errors="replace")
            lineas = [l for l in texto.splitlines() if l.strip()]
            if not lineas:
                continue
            cab = [c.strip().lower() for c in lineas[0].split("~")]
            for l in lineas[1:]:
                v = dict(zip(cab, [x.strip() for x in l.split("~")]))
                try:
                    monto = Decimal(v.get("monto", "0") or "0")
                except InvalidOperation:
                    monto = Decimal("0")
                filas.append({
                    "uuid": v.get("uuid", "").upper(),
                    "emisor_rfc": v.get("rfcemisor", "").upper(), "emisor_nombre": v.get("nombreemisor", ""),
                    "receptor_rfc": v.get("rfcreceptor", "").upper(), "receptor_nombre": v.get("nombrereceptor", ""),
                    "fecha": _fecha(v.get("fechaemision", "")), "monto": monto,
                    "efecto": v.get("efectocomprobante", ""),
                    "vigente": v.get("estatus", "1") == "1",
                    "fecha_cancelacion": _fecha(v.get("fechacancelacion", "")),
                })
    return filas
