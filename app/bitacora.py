"""Bitácora encadenada: cada acción importante queda con la huella de la anterior."""
from __future__ import annotations

import hashlib
import json

from .tiempo import ahora_utc

GENESIS = "0" * 64


def _huella(prev: str, campos: dict) -> str:
    return hashlib.sha256((prev + json.dumps(campos, sort_keys=True, ensure_ascii=False)).encode()).hexdigest()


def anota(c, despacho_id: str, usuario: str, accion: str, cliente_id: str | None = None, **detalle) -> None:
    ult = c.execute("SELECT hash FROM bitacora WHERE despacho_id=? ORDER BY seq DESC LIMIT 1", (despacho_id,)).fetchone()
    prev = ult["hash"] if ult else GENESIS
    campos = {"despacho_id": despacho_id, "cliente_id": cliente_id, "usuario": usuario, "accion": accion,
              "detalle": json.dumps(detalle, ensure_ascii=False, sort_keys=True, default=str), "momento": ahora_utc()}
    c.execute("INSERT INTO bitacora (despacho_id, cliente_id, usuario, accion, detalle, momento, hash_prev, hash) "
              "VALUES (:despacho_id, :cliente_id, :usuario, :accion, :detalle, :momento, :prev, :hash)",
              {**campos, "prev": prev, "hash": _huella(prev, campos)})


def verifica(c, despacho_id: str) -> dict:
    prev, n = GENESIS, 0
    for f in c.execute("SELECT * FROM bitacora WHERE despacho_id=? ORDER BY seq", (despacho_id,)):
        campos = {k: f[k] for k in ("despacho_id", "cliente_id", "usuario", "accion", "detalle", "momento")}
        if f["hash_prev"] != prev or _huella(prev, campos) != f["hash"]:
            return {"integra": False, "total": n, "problema_en": f["seq"]}
        prev, n = f["hash"], n + 1
    return {"integra": True, "total": n, "ultima_huella": prev}
