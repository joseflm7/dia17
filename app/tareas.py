"""Descarga masiva en segundo plano: solicita, verifica cada cierto tiempo, baja los paquetes y los importa.

La contraseña de la e.firma nunca se escribe en disco a menos que el despacho elija «recordarla»
(para la descarga automática nocturna); si no, vive solo en memoria unas horas.
"""
from __future__ import annotations

import datetime as dt
import json
import logging
import os
import threading
import time

from . import cripto, importador
from .bitacora import anota
from .db import ajuste, bd, guarda_ajuste, nuevo_id
from .sat.fiel import ErrorFiel, Fiel
from .sat.servicio import ErrorSAT, ServicioDescarga
from .tiempo import ahora_utc, hoy

log = logging.getLogger("dia17.tareas")

_contrasenas: dict[str, tuple[str, float]] = {}        # cliente_id -> (contraseña, expira)
_candado = threading.Lock()
HORAS_EN_MEMORIA = 10
ESPERAS = [60, 120, 300, 600, 900, 1800, 3600]          # segundos entre verificaciones
URLS_SAT: dict | None = None                            # las pruebas apuntan a un SAT simulado
FABRICA_HTTP = None


def recuerda_en_memoria(cliente_id: str, contrasena: str) -> None:
    with _candado:
        _contrasenas[cliente_id] = (contrasena, time.time() + HORAS_EN_MEMORIA * 3600)


def olvida(cliente_id: str) -> None:
    with _candado:
        _contrasenas.pop(cliente_id, None)


def contrasena_en_memoria(cliente_id: str) -> bool:
    with _candado:
        v = _contrasenas.get(cliente_id)
        return bool(v and v[1] > time.time())


def fiel_de(c, cliente_id: str) -> Fiel:
    e = c.execute("SELECT * FROM efirmas WHERE cliente_id=?", (cliente_id,)).fetchone()
    if not e:
        raise ErrorFiel("Este cliente no tiene e.firma cargada.")
    contrasena = None
    with _candado:
        v = _contrasenas.get(cliente_id)
        if v and v[1] > time.time():
            contrasena = v[0]
    if contrasena is None and e["contrasena_cifrada"]:
        contrasena = cripto.descifra(e["contrasena_cifrada"]).decode()
    if contrasena is None:
        raise ErrorFiel("Escribe la contraseña de la e.firma para continuar con la descarga.")
    return Fiel(e["cer"], cripto.descifra(e["key_cifrada"]), contrasena)


def _servicio(fiel: Fiel) -> ServicioDescarga:
    kw = {"urls": URLS_SAT} if URLS_SAT else {}
    if FABRICA_HTTP:
        kw["cliente"] = FABRICA_HTTP()
    return ServicioDescarga(fiel, **kw)


def _ahora_mas(seg: int) -> str:
    return (dt.datetime.now(dt.timezone.utc) + dt.timedelta(seconds=seg)).isoformat(timespec="seconds")


def crea_descargas(c, cliente: dict, desde: dt.datetime, hasta: dt.datetime, usuario: str,
                   tipos=("emitidos", "recibidos"), metadata: bool = True) -> list[str]:
    ids = []
    for tipo in tipos:
        for paquete in (["CFDI", "Metadata"] if metadata else ["CFDI"]):
            i = nuevo_id()
            ahora = ahora_utc()
            c.execute("INSERT INTO descargas (id, cliente_id, tipo, paquete, desde, hasta, estado, creada, actualizada, siguiente, "
                      "creada_por) VALUES (?,?,?,?,?,?, 'pendiente', ?,?,?,?)",
                      (i, cliente["id"], tipo, paquete, desde.isoformat(), hasta.isoformat(), ahora, ahora, ahora, usuario))
            ids.append(i)
    return ids


def _actualiza(c, did: str, **campos) -> None:
    campos["actualizada"] = ahora_utc()
    sets = ", ".join(f"{k}=?" for k in campos)
    c.execute(f"UPDATE descargas SET {sets} WHERE id=?", (*campos.values(), did))


def procesa_una(did: str) -> dict:
    """Avanza un paso una solicitud de descarga. Devuelve su estado."""
    with bd().tx() as c:
        d = c.execute("SELECT * FROM descargas WHERE id=?", (did,)).fetchone()
        if not d:
            return {}
        d = dict(d)
        cli = dict(c.execute("SELECT * FROM clientes WHERE id=?", (d["cliente_id"],)).fetchone())
        try:
            fiel = fiel_de(c, cli["id"])
        except (ErrorFiel, ValueError) as e:
            _actualiza(c, did, estado="espera_contrasena", mensaje=str(e), siguiente=_ahora_mas(600))
            return {"estado": "espera_contrasena", "mensaje": str(e)}
    srv = _servicio(fiel)
    intentos = d["intentos"] + 1
    espera = ESPERAS[min(intentos - 1, len(ESPERAS) - 1)]
    try:
        if d["estado"] in ("pendiente", "espera_contrasena") and not d["id_solicitud"]:
            s = srv.solicita(d["tipo"], dt.datetime.fromisoformat(d["desde"]), dt.datetime.fromisoformat(d["hasta"]),
                             paquete=d["paquete"])
            with bd().tx() as c:
                if s.codigo == "5000":
                    _actualiza(c, did, id_solicitud=s.id_solicitud, estado="aceptada", mensaje="El SAT aceptó la solicitud.",
                               intentos=0, siguiente=_ahora_mas(45))
                elif s.codigo == "5004":
                    _actualiza(c, did, estado="sin_datos", mensaje=s.mensaje, siguiente="9999")
                else:
                    _actualiza(c, did, estado="error", mensaje=f"{s.mensaje} (código {s.codigo})", siguiente="9999")
            return {"estado": "aceptada" if s.codigo == "5000" else "error", "mensaje": s.mensaje}

        if d["estado"] in ("aceptada", "en_proceso", "espera_contrasena"):
            v = srv.verifica(d["id_solicitud"])
            with bd().tx() as c:
                if v.estado in (1, 2):
                    _actualiza(c, did, estado="en_proceso", intentos=intentos, siguiente=_ahora_mas(espera),
                               mensaje="El SAT está preparando los paquetes.")
                    return {"estado": "en_proceso"}
                if v.estado == 3:
                    if v.codigo_estado == "5004" or (not v.paquetes and v.numero_cfdis == 0):
                        _actualiza(c, did, estado="sin_datos", mensaje="No hay comprobantes en ese periodo.", siguiente="9999")
                        return {"estado": "sin_datos"}
                    _actualiza(c, did, estado="terminada", paquetes=json.dumps(v.paquetes), numero_cfdis=v.numero_cfdis,
                               siguiente=ahora_utc(), mensaje=f"{v.numero_cfdis} comprobantes listos en {len(v.paquetes)} paquete(s).")
                    d.update(estado="terminada", paquetes=json.dumps(v.paquetes))
                else:
                    _actualiza(c, did, estado=v.estado_texto, mensaje=v.mensaje or "El SAT no pudo completar la solicitud.",
                               siguiente="9999")
                    return {"estado": v.estado_texto}

        if d["estado"] == "terminada":
            hechos = set(json.loads(d["descargados"]))
            nuevos = d["nuevos"]
            for paq in json.loads(d["paquetes"]):
                if paq in hechos:
                    continue
                contenido = srv.descarga(paq)
                with bd().tx() as c:
                    if d["paquete"] == "Metadata":
                        r = importador.importa_metadata(c, cli, contenido)
                    else:
                        r = importador.importa_archivos(c, cli, [(f"{paq}.zip", contenido)], origen="sat")
                    nuevos += r["nuevos"]
                    hechos.add(paq)
                    _actualiza(c, did, descargados=json.dumps(sorted(hechos)), nuevos=nuevos)
            with bd().tx() as c:
                _actualiza(c, did, estado="descargada", siguiente="9999",
                           mensaje=f"Listo: {nuevos} comprobantes nuevos.")
                anota(c, cli["despacho_id"], "descarga automática", "descarga_sat", cli["id"], tipo=d["tipo"],
                      paquete=d["paquete"], desde=d["desde"], hasta=d["hasta"], nuevos=nuevos)
            return {"estado": "descargada", "nuevos": nuevos}
    except ErrorSAT as e:
        with bd().tx() as c:
            definitivo = e.codigo in ("5007", "5008") or intentos >= 8
            _actualiza(c, did, intentos=intentos, mensaje=str(e),
                       estado="error" if definitivo else d["estado"], siguiente="9999" if definitivo else _ahora_mas(espera))
        return {"estado": "error", "mensaje": str(e)}
    except ErrorFiel as e:
        with bd().tx() as c:
            _actualiza(c, did, estado="error", mensaje=str(e), siguiente="9999")
        return {"estado": "error", "mensaje": str(e)}
    return {"estado": d["estado"]}


def pendientes() -> list[str]:
    with bd().tx(escritura=False) as c:
        return [r["id"] for r in c.execute(
            "SELECT id FROM descargas WHERE estado IN ('pendiente','aceptada','en_proceso','terminada','espera_contrasena') "
            "AND siguiente<=? ORDER BY creada LIMIT 20", (ahora_utc(),))]


def sincroniza_diaria() -> int:
    """Una vez al día: pide al SAT lo del mes anterior y lo que va del actual para los clientes con descarga automática."""
    creadas = 0
    with bd().tx() as c:
        marca = hoy().isoformat()
        if ajuste(c, "ultima_sincronizacion") == marca:
            return 0
        guarda_ajuste(c, "ultima_sincronizacion", marca)
        for cli in c.execute("SELECT cl.* FROM clientes cl JOIN efirmas e ON e.cliente_id=cl.id "
                             "WHERE cl.activo=1 AND cl.descarga_auto=1 AND e.contrasena_cifrada IS NOT NULL").fetchall():
            h = dt.datetime.combine(hoy(), dt.time()) - dt.timedelta(seconds=1)
            primero = hoy().replace(day=1)
            desde = dt.datetime.combine((primero - dt.timedelta(days=1)).replace(day=1), dt.time())
            if h > desde:
                creadas += len(crea_descargas(c, dict(cli), desde, h, "descarga automática"))
    return creadas


class Trabajador(threading.Thread):
    def __init__(self, intervalo: int = 20):
        super().__init__(daemon=True, name="dia17-descargas")
        self.intervalo = intervalo
        self.detener = threading.Event()

    def run(self) -> None:
        while not self.detener.is_set():
            try:
                if os.environ.get("DIA17_SINCRONIZA", "1") == "1":
                    sincroniza_diaria()
                for did in pendientes():
                    procesa_una(did)
            except Exception:  # el trabajador nunca debe morir
                log.exception("Falla en el trabajador de descargas")
            self.detener.wait(self.intervalo)
