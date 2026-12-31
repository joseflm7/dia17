"""API de Día 17: el despacho contable en un solo lugar."""
from __future__ import annotations

import contextlib
import datetime as dt
import hashlib
import json
import os
import re
import secrets
import tempfile
from pathlib import Path

from fastapi import Cookie, FastAPI, File, Form, HTTPException, Request, Response, UploadFile
from fastapi.responses import FileResponse, JSONResponse
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel, Field

from . import calendario as cal
from . import cripto, exporta, importador, papeles, tareas
from . import seguridad as S
from .banco.lector import ErrorBanco, Movimiento, leer_estado_cuenta
from .bitacora import anota, verifica as verifica_bitacora
from .cfdi.modelo import Factura
from .conciliacion.motor import conciliar
from .db import ajuste, bd, guarda_ajuste, nuevo_id
from .sat.fiel import ErrorFiel, Fiel, lee_certificado
from .tiempo import ahora_utc, hoy

VERSION = "1.0.0"
MODO = os.environ.get("DIA17_MODO", "local")
WEB = Path(__file__).resolve().parent.parent / "web" / "dist"
COOKIE = "d17s"
DURACION_SESION = dt.timedelta(hours=12)
MAX_SUBIDA = 60 * 1024 * 1024
RFC_RE = re.compile(r"^[A-ZÑ&]{3,4}\d{6}[A-Z0-9]{3}$")
PERIODO_RE = re.compile(r"^\d{4}-(0[1-9]|1[0-2])$")
ESTADOS_OBL = {"pendiente": "Pendiente", "en_proceso": "En proceso", "presentada": "Presentada", "pagada": "Pagada",
               "no_aplica": "No aplica"}
CATEGORIAS = {"estado_cuenta": "Estado de cuenta", "acuse": "Acuse de declaración", "linea_captura": "Línea de captura",
              "opinion": "Opinión de cumplimiento", "constancia": "Constancia de situación fiscal", "papel": "Papel de trabajo",
              "reporte": "Reporte mensual", "contrato": "Contrato", "factura": "Facturas (XML/PDF)", "otro": "Otro"}
_trabajador: tareas.Trabajador | None = None


@contextlib.asynccontextmanager
async def ciclo(app: FastAPI):
    global _trabajador
    bd()
    if os.environ.get("DIA17_TRABAJADOR", "1") == "1":
        _trabajador = tareas.Trabajador()
        _trabajador.start()
    yield
    if _trabajador:
        _trabajador.detener.set()


app = FastAPI(title="Día 17", version=VERSION, lifespan=ciclo,
              description="Sistema para despachos contables: descarga masiva del SAT, calendario, papeles de trabajo y portal del cliente.")


@app.middleware("http")
async def protege(request: Request, call_next):
    if request.method not in ("GET", "HEAD", "OPTIONS") and request.url.path.startswith("/api/") \
            and request.headers.get("x-dia17") != "1":
        return JSONResponse({"detail": "Solicitud no permitida."}, status_code=403)
    r = await call_next(request)
    r.headers.setdefault("X-Content-Type-Options", "nosniff")
    r.headers.setdefault("Referrer-Policy", "no-referrer")
    r.headers.setdefault("X-Frame-Options", "DENY")
    return r


# ------------------------------------------------------------------ utilidades
def _uno(c, sql: str, *p) -> dict | None:
    f = c.execute(sql, p).fetchone()
    return dict(f) if f else None


class FallaAcceso(HTTPException):
    confirmar = True


def _limita(c, clave: str, maximo: int = 6, minutos: int = 10) -> None:
    desde = (dt.datetime.now(dt.timezone.utc) - dt.timedelta(minutes=minutos)).isoformat()
    if c.execute("SELECT COUNT(*) FROM intentos WHERE clave=? AND momento>=?", (clave, desde)).fetchone()[0] >= maximo:
        raise HTTPException(429, f"Demasiados intentos. Espera {minutos} minutos.")


def _sesion(c, token: str | None) -> dict:
    if not token:
        raise HTTPException(401, "Inicia sesión.")
    s = _uno(c, "SELECT * FROM sesiones WHERE token_hash=?", S.huella_token(token))
    if not s or s["expira"] < ahora_utc():
        raise HTTPException(401, "Tu sesión terminó. Vuelve a entrar.")
    u = _uno(c, "SELECT id, despacho_id, correo, nombre, rol, cliente_id, activo FROM usuarios WHERE id=?", s["usuario_id"])
    if not u or not u["activo"]:
        raise HTTPException(401, "Usuario desactivado.")
    return u


def _equipo(c, token) -> dict:
    u = _sesion(c, token)
    if u["rol"] == "cliente":
        raise HTTPException(403, "Esta sección es solo para el despacho.")
    return u


def _admin(u: dict) -> None:
    if u["rol"] != "admin":
        raise HTTPException(403, "Solo un administrador puede hacer esto.")


def _cliente(c, u: dict, cid: str) -> dict:
    cli = _uno(c, "SELECT * FROM clientes WHERE id=? AND despacho_id=?", cid, u["despacho_id"])
    if not cli or (u["rol"] == "cliente" and u["cliente_id"] != cid):
        raise HTTPException(404, "Ese cliente no existe o no tienes acceso.")
    cli["obligaciones"] = json.loads(cli["obligaciones"] or "[]")
    return cli


def _periodo(p: str) -> tuple[int, int]:
    if not PERIODO_RE.match(p or ""):
        raise HTTPException(422, "El periodo debe tener la forma AAAA-MM.")
    a, m = p.split("-")
    return int(a), int(m)


def _inhabiles_extra(c) -> set[dt.date]:
    try:
        return {dt.date.fromisoformat(x) for x in json.loads(ajuste(c, "inhabiles_extra", "[]"))}
    except ValueError:
        return set()


def _descarga(nombre: str, contenido: bytes, tipo: str) -> Response:
    seguro = re.sub(r"[^A-Za-z0-9 ._-]", "_", nombre)
    return Response(contenido, media_type=tipo, headers={"Content-Disposition": f'attachment; filename="{seguro}"'})


async def _lee(archivo: UploadFile, maximo: int = MAX_SUBIDA) -> bytes:
    datos = await archivo.read(maximo + 1)
    if len(datos) > maximo:
        raise HTTPException(413, f"{archivo.filename}: el archivo es demasiado grande.")
    return datos


# ------------------------------------------------------------------ sesión y cuentas
class Registro(BaseModel):
    despacho: str = Field(min_length=2, max_length=120)
    nombre: str = Field(min_length=2, max_length=120)
    correo: str = Field(min_length=5, max_length=160)
    contrasena: str = Field(min_length=10, max_length=200)


class Acceso(BaseModel):
    correo: str
    contrasena: str


@app.get("/api/salud")
def salud():
    return {"ok": True, "version": VERSION}


@app.get("/api/estado")
def estado():
    with bd().tx(escritura=False) as c:
        n = c.execute("SELECT COUNT(*) FROM usuarios").fetchone()[0]
    return {"configurado": n > 0, "modo": MODO, "version": VERSION, "registro_abierto": MODO == "nube" or n == 0}


def _abre_sesion(response: Response, c, usuario_id: str) -> None:
    t = S.token()
    c.execute("INSERT INTO sesiones (token_hash, usuario_id, expira) VALUES (?,?,?)",
              (S.huella_token(t), usuario_id, (dt.datetime.now(dt.timezone.utc) + DURACION_SESION).isoformat()))
    response.set_cookie(COOKIE, t, httponly=True, samesite="strict", secure=MODO == "nube",
                        max_age=int(DURACION_SESION.total_seconds()))


@app.post("/api/registro")
def registro(datos: Registro, response: Response):
    correo = datos.correo.strip().lower()
    with bd().tx() as c:
        if MODO != "nube" and c.execute("SELECT COUNT(*) FROM usuarios").fetchone()[0]:
            raise HTTPException(403, "Este equipo ya tiene una cuenta. Pide a un administrador que te dé acceso.")
        if _uno(c, "SELECT id FROM usuarios WHERE correo=?", correo):
            raise HTTPException(409, "Ya existe una cuenta con ese correo.")
        did, uid = nuevo_id(), nuevo_id()
        c.execute("INSERT INTO despachos (id, nombre, creado) VALUES (?,?,?)", (did, datos.despacho.strip(), ahora_utc()))
        c.execute("INSERT INTO usuarios (id, despacho_id, correo, nombre, rol, hash, creado) VALUES (?,?,?,?, 'admin', ?, ?)",
                  (uid, did, correo, datos.nombre.strip(), S.hash_secreto(datos.contrasena), ahora_utc()))
        anota(c, did, correo, "crea_despacho")
        _abre_sesion(response, c, uid)
    return {"ok": True}


@app.post("/api/sesion")
def entra(datos: Acceso, request: Request, response: Response):
    correo = datos.correo.strip().lower()
    with bd().tx() as c:
        clave = f"acceso:{correo}"
        _limita(c, clave)
        u = _uno(c, "SELECT * FROM usuarios WHERE correo=? AND activo=1", correo)
        if not u or not S.verifica_secreto(datos.contrasena, u["hash"]):
            c.execute("INSERT INTO intentos (clave, momento) VALUES (?,?)", (clave, ahora_utc()))
            raise FallaAcceso(401, "Correo o contraseña incorrectos.")
        c.execute("DELETE FROM sesiones WHERE expira<?", (ahora_utc(),))
        _abre_sesion(response, c, u["id"])
    return {"ok": True, "rol": u["rol"]}


@app.delete("/api/sesion")
def sale(response: Response, d17s: str | None = Cookie(None)):
    if d17s:
        with bd().tx() as c:
            c.execute("DELETE FROM sesiones WHERE token_hash=?", (S.huella_token(d17s),))
    response.delete_cookie(COOKIE)
    return {"ok": True}


@app.get("/api/yo")
def yo(d17s: str | None = Cookie(None)):
    with bd().tx(escritura=False) as c:
        u = _sesion(c, d17s)
        desp = _uno(c, "SELECT * FROM despachos WHERE id=?", u["despacho_id"])
        cli = _uno(c, "SELECT id, nombre, rfc FROM clientes WHERE id=?", u["cliente_id"]) if u["cliente_id"] else None
    return {**u, "despacho": desp, "cliente": cli, "modo": MODO, "version": VERSION}


class NuevoUsuario(BaseModel):
    nombre: str = Field(min_length=2, max_length=120)
    correo: str = Field(min_length=5, max_length=160)
    rol: str = Field(pattern="^(admin|contador|auxiliar)$")
    contrasena: str = Field(min_length=10, max_length=200)


@app.get("/api/usuarios")
def usuarios(d17s: str | None = Cookie(None)):
    with bd().tx(escritura=False) as c:
        u = _equipo(c, d17s)
        return [dict(x) for x in c.execute("SELECT id, nombre, correo, rol, activo, creado FROM usuarios "
                                           "WHERE despacho_id=? AND rol!='cliente' ORDER BY nombre", (u["despacho_id"],))]


@app.post("/api/usuarios")
def crea_usuario(datos: NuevoUsuario, d17s: str | None = Cookie(None)):
    correo = datos.correo.strip().lower()
    with bd().tx() as c:
        u = _equipo(c, d17s)
        _admin(u)
        if _uno(c, "SELECT id FROM usuarios WHERE correo=?", correo):
            raise HTTPException(409, "Ya existe un usuario con ese correo.")
        c.execute("INSERT INTO usuarios (id, despacho_id, correo, nombre, rol, hash, creado) VALUES (?,?,?,?,?,?,?)",
                  (nuevo_id(), u["despacho_id"], correo, datos.nombre.strip(), datos.rol, S.hash_secreto(datos.contrasena), ahora_utc()))
        anota(c, u["despacho_id"], u["correo"], "crea_usuario", correo=correo, rol=datos.rol)
    return {"ok": True}


@app.post("/api/usuarios/{uid}/desactivar")
def desactiva_usuario(uid: str, d17s: str | None = Cookie(None)):
    with bd().tx() as c:
        u = _equipo(c, d17s)
        _admin(u)
        if uid == u["id"]:
            raise HTTPException(400, "No puedes quitarte el acceso a ti mismo.")
        c.execute("UPDATE usuarios SET activo=0 WHERE id=? AND despacho_id=?", (uid, u["despacho_id"]))
        c.execute("DELETE FROM sesiones WHERE usuario_id=?", (uid,))
        anota(c, u["despacho_id"], u["correo"], "desactiva_usuario", usuario_id=uid)
    return {"ok": True}


# ------------------------------------------------------------------ clientes
class DatosCliente(BaseModel):
    rfc: str = Field(min_length=12, max_length=13)
    nombre: str = Field(min_length=2, max_length=200)
    regimen: str = Field(pattern=r"^\d{3}$")
    obligaciones: list[str] | None = None
    tiene_empleados: bool = False
    coeficiente_utilidad: float = Field(0, ge=0, le=1)
    iva_resico_7: bool = False
    deduccion_ciega: bool = True
    contacto: str = ""
    telefono: str = ""
    correo: str = ""
    honorarios: float = Field(0, ge=0)
    notas: str = ""
    responsable_id: str | None = None
    descarga_auto: bool = False


class CambiosCliente(BaseModel):
    nombre: str | None = None
    regimen: str | None = Field(None, pattern=r"^\d{3}$")
    obligaciones: list[str] | None = None
    coeficiente_utilidad: float | None = Field(None, ge=0, le=1)
    iva_resico_7: bool | None = None
    deduccion_ciega: bool | None = None
    contacto: str | None = None
    telefono: str | None = None
    correo: str | None = None
    honorarios: float | None = Field(None, ge=0)
    notas: str | None = None
    responsable_id: str | None = None
    descarga_auto: bool | None = None
    activo: bool | None = None


@app.get("/api/catalogos")
def catalogos():
    return {"regimenes": [{"clave": k, "nombre": v[0], "tipo": v[1]} for k, v in cal.REGIMENES.items()],
            "obligaciones": [{"clave": k, "nombre": v[0], "periodicidad": v[1]} for k, v in cal.OBLIGACIONES.items()],
            "categorias": CATEGORIAS, "estados_obligacion": ESTADOS_OBL}


def _tipo_por_rfc(rfc: str) -> str:
    return "PM" if len(rfc) == 12 else "PF"


@app.post("/api/clientes")
def crea_cliente(datos: DatosCliente, d17s: str | None = Cookie(None)):
    rfc = datos.rfc.strip().upper()
    if not RFC_RE.match(rfc):
        raise HTTPException(422, "El RFC no tiene un formato válido.")
    tipo = _tipo_por_rfc(rfc)
    obl = datos.obligaciones if datos.obligaciones is not None else cal.obligaciones_sugeridas(tipo, datos.regimen, datos.tiene_empleados)
    obl = [o for o in obl if o in cal.OBLIGACIONES]
    with bd().tx() as c:
        u = _equipo(c, d17s)
        if _uno(c, "SELECT id FROM clientes WHERE despacho_id=? AND rfc=?", u["despacho_id"], rfc):
            raise HTTPException(409, "Ya tienes un cliente con ese RFC.")
        cid = nuevo_id()
        c.execute("INSERT INTO clientes (id, despacho_id, rfc, nombre, tipo, regimen, obligaciones, responsable_id, coeficiente_utilidad, "
                  "iva_resico_7, deduccion_ciega, contacto, telefono, correo, honorarios, notas, descarga_auto, creado) "
                  "VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)",
                  (cid, u["despacho_id"], rfc, datos.nombre.strip(), tipo, datos.regimen, json.dumps(obl),
                   datos.responsable_id or u["id"], datos.coeficiente_utilidad, int(datos.iva_resico_7), int(datos.deduccion_ciega),
                   datos.contacto, re.sub(r"\D", "", datos.telefono), datos.correo.strip().lower(), datos.honorarios, datos.notas,
                   int(datos.descarga_auto), ahora_utc()))
        anota(c, u["despacho_id"], u["correo"], "crea_cliente", cid, rfc=rfc)
    return {"id": cid}


def _estado_cartera(c, cli: dict, anio: int, mes: int, extra) -> dict:
    periodo = f"{anio}-{mes:02d}"
    ini, fin = papeles._rango(anio, mes)
    cuenta = {r["direccion"]: r["n"] for r in c.execute(
        "SELECT direccion, COUNT(*) n FROM cfdis WHERE cliente_id=? AND fecha>=? AND fecha<? GROUP BY direccion", (cli["id"], ini, fin))}
    ven = cal.vencimientos_del_periodo(anio, mes, cli["tipo"], cli["obligaciones"], extra)
    estados = {(r["clave"], r["periodo"]): r["estado"] for r in c.execute(
        "SELECT clave, periodo, estado FROM obligaciones WHERE cliente_id=?", (cli["id"],))}
    hoy_ = hoy()
    obls = []
    for v in ven:
        e = estados.get((v.clave, v.periodo), "pendiente")
        obls.append({**v.a_dict(), "estado": e, "vencida": e in ("pendiente", "en_proceso") and v.vence < hoy_})
    pap = _uno(c, "SELECT estado, resumen FROM papeles WHERE cliente_id=? AND periodo=?", cli["id"], periodo)
    ult = _uno(c, "SELECT estado, actualizada FROM descargas WHERE cliente_id=? ORDER BY actualizada DESC LIMIT 1", cli["id"])
    pend = c.execute("SELECT COUNT(*) FROM solicitudes WHERE cliente_id=? AND estado='pendiente'", (cli["id"],)).fetchone()[0]
    efirma = _uno(c, "SELECT vence, contrasena_cifrada IS NOT NULL recordada FROM efirmas WHERE cliente_id=?", cli["id"])
    hechas = sum(1 for o in obls if o["estado"] in ("presentada", "pagada", "no_aplica"))
    return {
        "emitidos": cuenta.get("emitido", 0), "recibidos": cuenta.get("recibido", 0),
        "obligaciones": obls, "obligaciones_hechas": hechas, "obligaciones_total": len(obls),
        "vencidas": sum(1 for o in obls if o["vencida"]),
        "papel": pap["estado"] if pap else "sin_abrir", "resumen": json.loads(pap["resumen"]) if pap else {},
        "ultima_descarga": ult, "documentos_pendientes": pend,
        "efirma": {"vence": efirma["vence"], "recordada": bool(efirma["recordada"]),
                   "por_vencer": efirma["vence"][:10] <= (hoy_ + dt.timedelta(days=45)).isoformat()} if efirma else None,
    }


@app.get("/api/clientes")
def lista_clientes(periodo: str | None = None, d17s: str | None = Cookie(None)):
    with bd().tx(escritura=False) as c:
        u = _equipo(c, d17s)
        if periodo:
            anio, mes = _periodo(periodo)
        else:
            h = hoy().replace(day=1) - dt.timedelta(days=1)
            anio, mes = h.year, h.month
        extra = _inhabiles_extra(c)
        resp = {r["id"]: r["nombre"] for r in c.execute("SELECT id, nombre FROM usuarios WHERE despacho_id=?", (u["despacho_id"],))}
        salida = []
        for f in c.execute("SELECT * FROM clientes WHERE despacho_id=? ORDER BY activo DESC, nombre", (u["despacho_id"],)):
            cli = dict(f)
            cli["obligaciones"] = json.loads(cli["obligaciones"] or "[]")
            cli["responsable"] = resp.get(cli["responsable_id"], "")
            cli["estado"] = _estado_cartera(c, cli, anio, mes, extra) if cli["activo"] else None
            salida.append(cli)
    return {"periodo": f"{anio}-{mes:02d}", "clientes": salida}


@app.get("/api/clientes/{cid}")
def ver_cliente(cid: str, d17s: str | None = Cookie(None)):
    with bd().tx(escritura=False) as c:
        u = _sesion(c, d17s)
        cli = _cliente(c, u, cid)
        e = _uno(c, "SELECT rfc, numero, vence, subida, contrasena_cifrada IS NOT NULL recordada FROM efirmas WHERE cliente_id=?", cid)
        if e:
            e["recordada"] = bool(e["recordada"])
            e["en_memoria"] = tareas.contrasena_en_memoria(cid)
        cli["efirma"] = e if u["rol"] != "cliente" else None
        cli["portal"] = [dict(x) for x in c.execute("SELECT id, nombre, correo, activo, creado FROM usuarios WHERE cliente_id=?", (cid,))] \
            if u["rol"] != "cliente" else []
    return cli


@app.patch("/api/clientes/{cid}")
def cambia_cliente(cid: str, datos: CambiosCliente, d17s: str | None = Cookie(None)):
    cambios = datos.model_dump(exclude_none=True)
    if "obligaciones" in cambios:
        cambios["obligaciones"] = json.dumps([o for o in cambios["obligaciones"] if o in cal.OBLIGACIONES])
    if "telefono" in cambios:
        cambios["telefono"] = re.sub(r"\D", "", cambios["telefono"])
    for k in ("iva_resico_7", "deduccion_ciega", "descarga_auto", "activo"):
        if k in cambios:
            cambios[k] = int(cambios[k])
    with bd().tx() as c:
        u = _equipo(c, d17s)
        _cliente(c, u, cid)
        if cambios:
            c.execute(f"UPDATE clientes SET {', '.join(k + '=?' for k in cambios)} WHERE id=?", (*cambios.values(), cid))
            anota(c, u["despacho_id"], u["correo"], "cambia_cliente", cid, campos=sorted(cambios))
    return {"ok": True}


# ------------------------------------------------------------------ e.firma
@app.post("/api/clientes/{cid}/efirma")
async def sube_efirma(cid: str, cer: UploadFile = File(...), key: UploadFile = File(...), contrasena: str = Form(...),
                      recordar: bool = Form(False), d17s: str | None = Cookie(None)):
    cer_b, key_b = await _lee(cer, 20000), await _lee(key, 20000)
    try:
        fiel = Fiel(cer_b, key_b, contrasena)
    except ErrorFiel as e:
        raise HTTPException(422, str(e))
    d = fiel.datos
    with bd().tx() as c:
        u = _equipo(c, d17s)
        cli = _cliente(c, u, cid)
        if d.rfc != cli["rfc"]:
            raise HTTPException(422, f"La e.firma es del RFC {d.rfc}, no de {cli['rfc']}.")
        if not d.es_fiel:
            raise HTTPException(422, "Ese es un Certificado de Sello Digital (CSD), no la e.firma. La descarga masiva requiere la e.firma.")
        if not d.vigente:
            raise HTTPException(422, f"La e.firma venció el {d.hasta.date().isoformat()}. El cliente debe renovarla en el SAT.")
        c.execute("INSERT OR REPLACE INTO efirmas (cliente_id, cer, key_cifrada, contrasena_cifrada, rfc, numero, vence, subida_por, subida) "
                  "VALUES (?,?,?,?,?,?,?,?,?)",
                  (cid, cer_b, cripto.cifra(key_b), cripto.cifra(contrasena.encode()) if recordar else None, d.rfc, d.numero,
                   d.hasta.isoformat(), u["correo"], ahora_utc()))
        anota(c, u["despacho_id"], u["correo"], "sube_efirma", cid, numero=d.numero, recordada=recordar)
    tareas.recuerda_en_memoria(cid, contrasena)
    return {"ok": True, "certificado": d.a_dict()}


class Contrasena(BaseModel):
    contrasena: str = Field(min_length=1, max_length=200)


@app.post("/api/clientes/{cid}/efirma/desbloquear")
def desbloquea_efirma(cid: str, datos: Contrasena, d17s: str | None = Cookie(None)):
    with bd().tx() as c:
        u = _equipo(c, d17s)
        _cliente(c, u, cid)
        clave = f"efirma:{cid}"
        _limita(c, clave, 5, 15)
        e = _uno(c, "SELECT * FROM efirmas WHERE cliente_id=?", cid)
        if not e:
            raise HTTPException(404, "Este cliente no tiene e.firma cargada.")
        try:
            Fiel(e["cer"], cripto.descifra(e["key_cifrada"]), datos.contrasena)
        except ErrorFiel:
            c.execute("INSERT INTO intentos (clave, momento) VALUES (?,?)", (clave, ahora_utc()))
            raise FallaAcceso(422, "La contraseña de la e.firma no es correcta.")
        c.execute("UPDATE descargas SET siguiente=? WHERE cliente_id=? AND estado='espera_contrasena'", (ahora_utc(), cid))
    tareas.recuerda_en_memoria(cid, datos.contrasena)
    return {"ok": True, "horas": tareas.HORAS_EN_MEMORIA}


@app.delete("/api/clientes/{cid}/efirma")
def borra_efirma(cid: str, d17s: str | None = Cookie(None)):
    with bd().tx() as c:
        u = _equipo(c, d17s)
        _cliente(c, u, cid)
        c.execute("DELETE FROM efirmas WHERE cliente_id=?", (cid,))
        c.execute("UPDATE clientes SET descarga_auto=0 WHERE id=?", (cid,))
        anota(c, u["despacho_id"], u["correo"], "borra_efirma", cid)
    tareas.olvida(cid)
    return {"ok": True}


# ------------------------------------------------------------------ descarga masiva
class PideDescarga(BaseModel):
    periodo: str | None = None
    desde: str | None = None
    hasta: str | None = None
    emitidos: bool = True
    recibidos: bool = True
    metadata: bool = True


@app.post("/api/clientes/{cid}/descargas")
def pide_descarga(cid: str, datos: PideDescarga, d17s: str | None = Cookie(None)):
    if datos.periodo:
        a, m = _periodo(datos.periodo)
        desde = dt.datetime(a, m, 1)
        ini, fin = papeles._rango(a, m)
        hasta = dt.datetime.fromisoformat(fin) - dt.timedelta(seconds=1)
    else:
        try:
            desde = dt.datetime.fromisoformat(datos.desde or "")
            hasta = dt.datetime.fromisoformat(datos.hasta or "")
        except ValueError:
            raise HTTPException(422, "Indica el periodo o las fechas de inicio y fin.")
        if hasta.time() == dt.time():
            hasta = hasta + dt.timedelta(days=1, seconds=-1)
    ahora = dt.datetime.now()
    if hasta > ahora:
        hasta = ahora.replace(microsecond=0) - dt.timedelta(minutes=5)
    if desde >= hasta:
        raise HTTPException(422, "El periodo todavía no empieza.")
    if desde.year < hoy().year - 5:
        raise HTTPException(422, "El SAT solo entrega comprobantes de los últimos cinco ejercicios y el actual.")
    tipos = [t for t, si in (("emitidos", datos.emitidos), ("recibidos", datos.recibidos)) if si]
    if not tipos:
        raise HTTPException(422, "Elige emitidos, recibidos o ambos.")
    with bd().tx() as c:
        u = _equipo(c, d17s)
        cli = _cliente(c, u, cid)
        if not _uno(c, "SELECT 1 FROM efirmas WHERE cliente_id=?", cid):
            raise HTTPException(422, "Primero carga la e.firma del cliente.")
        ids = tareas.crea_descargas(c, cli, desde, hasta, u["correo"], tipos, datos.metadata)
        anota(c, u["despacho_id"], u["correo"], "pide_descarga", cid, desde=desde.isoformat(), hasta=hasta.isoformat(), tipos=tipos)
    return {"ids": ids, "contrasena_lista": tareas.contrasena_en_memoria(cid) or _tiene_recordada(cid)}


def _tiene_recordada(cid: str) -> bool:
    with bd().tx(escritura=False) as c:
        r = c.execute("SELECT contrasena_cifrada IS NOT NULL FROM efirmas WHERE cliente_id=?", (cid,)).fetchone()
    return bool(r and r[0])


@app.get("/api/clientes/{cid}/descargas")
def lista_descargas(cid: str, d17s: str | None = Cookie(None)):
    with bd().tx(escritura=False) as c:
        u = _equipo(c, d17s)
        _cliente(c, u, cid)
        filas = [dict(r) for r in c.execute("SELECT * FROM descargas WHERE cliente_id=? ORDER BY creada DESC LIMIT 60", (cid,))]
    for f in filas:
        f["paquetes"] = json.loads(f["paquetes"])
        f.pop("descargados", None)
    return filas


@app.post("/api/descargas/{did}/avanzar")
def avanza_descarga(did: str, d17s: str | None = Cookie(None)):
    with bd().tx(escritura=False) as c:
        u = _equipo(c, d17s)
        d = _uno(c, "SELECT cliente_id FROM descargas WHERE id=?", did)
        if not d:
            raise HTTPException(404, "No existe esa descarga.")
        _cliente(c, u, d["cliente_id"])
    return tareas.procesa_una(did)


@app.post("/api/descargas/{did}/reintentar")
def reintenta_descarga(did: str, d17s: str | None = Cookie(None)):
    with bd().tx() as c:
        u = _equipo(c, d17s)
        d = _uno(c, "SELECT * FROM descargas WHERE id=?", did)
        if not d:
            raise HTTPException(404, "No existe esa descarga.")
        _cliente(c, u, d["cliente_id"])
        nuevo = "terminada" if d["paquetes"] != "[]" and d["estado"] == "error" else "pendiente"
        c.execute("UPDATE descargas SET estado=?, id_solicitud=CASE WHEN ?='pendiente' THEN '' ELSE id_solicitud END, "
                  "intentos=0, siguiente=?, mensaje='Reintentando…' WHERE id=?", (nuevo, nuevo, ahora_utc(), did))
    return {"ok": True}


# ------------------------------------------------------------------ CFDI
@app.post("/api/clientes/{cid}/cfdis")
async def sube_cfdis(cid: str, archivos: list[UploadFile] = File(...), d17s: str | None = Cookie(None)):
    datos = [(a.filename or "archivo", await _lee(a)) for a in archivos[:200]]
    with bd().tx() as c:
        u = _sesion(c, d17s)
        cli = _cliente(c, u, cid)
        r = importador.importa_archivos(c, cli, datos, "portal" if u["rol"] == "cliente" else "subido")
        anota(c, u["despacho_id"], u["correo"], "sube_cfdis", cid, nuevos=r["nuevos"], actualizados=r["actualizados"])
    return r


CAMPOS_LISTA = ("id, uuid, direccion, tipo, fecha, serie, folio, emisor_rfc, emisor_nombre, receptor_rfc, receptor_nombre, uso_cfdi, "
                "metodo_pago, forma_pago, moneda, subtotal, descuento, total, iva, isr_retenido, iva_retenido, vigente, "
                "fecha_cancelacion, excluir, nota, origen, xml IS NOT NULL tiene_xml")


@app.get("/api/clientes/{cid}/cfdis")
def lista_cfdis(cid: str, periodo: str | None = None, direccion: str | None = None, tipo: str | None = None,
                q: str | None = None, pagina: int = 1, d17s: str | None = Cookie(None)):
    cond, par = ["cliente_id=?"], [cid]
    if periodo:
        a, m = _periodo(periodo)
        ini, fin = papeles._rango(a, m)
        cond.append("fecha>=? AND fecha<?")
        par += [ini, fin]
    if direccion in ("emitido", "recibido"):
        cond.append("direccion=?")
        par.append(direccion)
    if tipo in ("I", "E", "P", "N", "T"):
        cond.append("tipo=?")
        par.append(tipo)
    if tipo == "cancelados":
        cond.append("vigente=0")
    if q:
        cond.append("(uuid LIKE ? OR emisor_rfc LIKE ? OR emisor_nombre LIKE ? OR receptor_rfc LIKE ? OR receptor_nombre LIKE ? OR folio LIKE ?)")
        par += [f"%{q.strip()}%"] * 6
    donde = " AND ".join(cond)
    pagina = max(1, pagina)
    with bd().tx(escritura=False) as c:
        u = _sesion(c, d17s)
        _cliente(c, u, cid)
        total = c.execute(f"SELECT COUNT(*), COALESCE(SUM(total),0) FROM cfdis WHERE {donde}", par).fetchone()
        filas = [dict(r) for r in c.execute(f"SELECT {CAMPOS_LISTA} FROM cfdis WHERE {donde} ORDER BY fecha DESC LIMIT 100 OFFSET ?",
                                             (*par, (pagina - 1) * 100))]
    return {"total": total[0], "suma": total[1], "pagina": pagina, "filas": filas}


@app.get("/api/clientes/{cid}/cfdis/{uuid}/xml")
def xml_cfdi(cid: str, uuid: str, d17s: str | None = Cookie(None)):
    import zlib
    with bd().tx(escritura=False) as c:
        u = _sesion(c, d17s)
        _cliente(c, u, cid)
        f = _uno(c, "SELECT xml FROM cfdis WHERE cliente_id=? AND uuid=?", cid, uuid.upper())
    if not f or not f["xml"]:
        raise HTTPException(404, "No tenemos el XML de ese comprobante (solo su metadata).")
    return _descarga(f"{uuid.upper()}.xml", zlib.decompress(f["xml"]), "application/xml")


class MarcaCfdi(BaseModel):
    excluir: bool | None = None
    nota: str | None = Field(None, max_length=500)


@app.patch("/api/clientes/{cid}/cfdis/{uuid}")
def marca_cfdi(cid: str, uuid: str, datos: MarcaCfdi, d17s: str | None = Cookie(None)):
    with bd().tx() as c:
        u = _equipo(c, d17s)
        _cliente(c, u, cid)
        if datos.excluir is not None:
            c.execute("UPDATE cfdis SET excluir=? WHERE cliente_id=? AND uuid=?", (int(datos.excluir), cid, uuid.upper()))
        if datos.nota is not None:
            c.execute("UPDATE cfdis SET nota=? WHERE cliente_id=? AND uuid=?", (datos.nota, cid, uuid.upper()))
        anota(c, u["despacho_id"], u["correo"], "marca_cfdi", cid, uuid=uuid.upper(), excluir=datos.excluir)
    return {"ok": True}


@app.get("/api/clientes/{cid}/cfdis-zip/{periodo}")
def zip_cfdis(cid: str, periodo: str, d17s: str | None = Cookie(None)):
    a, m = _periodo(periodo)
    ini, fin = papeles._rango(a, m)
    with bd().tx(escritura=False) as c:
        u = _sesion(c, d17s)
        cli = _cliente(c, u, cid)
        filas = [dict(r) for r in c.execute("SELECT uuid, direccion, fecha, xml FROM cfdis WHERE cliente_id=? AND fecha>=? AND fecha<?",
                                             (cid, ini, fin))]
    return _descarga(f"CFDI {cli['rfc']} {periodo}.zip", exporta.zip_xml(filas), "application/zip")


# ------------------------------------------------------------------ papeles de trabajo
def _calcula(c, cli: dict, periodo: str, despacho_id: str) -> tuple[dict, dict]:
    a, m = _periodo(periodo)
    ini_ant = dt.date(a - 1, 1, 1).isoformat()
    _, fin = papeles._rango(a, m)
    cfdis = [dict(r) for r in c.execute("SELECT * FROM cfdis WHERE cliente_id=? AND fecha>=? AND fecha<?", (cli["id"], ini_ant, fin))]
    for x in cfdis:
        x.pop("xml", None)
    pagos = [dict(r) for r in c.execute("SELECT * FROM pagos WHERE cliente_id=? AND fecha_pago>=? AND fecha_pago<?",
                                        (cli["id"], dt.date(a, 1, 1).isoformat(), fin))]
    fila = _uno(c, "SELECT * FROM papeles WHERE cliente_id=? AND periodo=?", cli["id"], periodo)
    aj = json.loads(fila["ajustes"]) if fila else {}
    previos = {"isr_pagado": 0.0, "isr_retenido": 0.0}
    for p in c.execute("SELECT periodo, resumen FROM papeles WHERE cliente_id=? AND periodo>=? AND periodo<?",
                       (cli["id"], f"{a}-01", periodo)):
        res = json.loads(p["resumen"] or "{}")
        previos["isr_pagado"] += float(res.get("isr_a_cargo", 0) or 0)
        previos["isr_retenido"] += float(res.get("isr_retenido_mes", 0) or 0)
    efos = {r["rfc"]: r["situacion"] for r in c.execute(
        "SELECT e.rfc, e.situacion FROM efos e JOIN (SELECT DISTINCT emisor_rfc FROM cfdis WHERE cliente_id=? AND direccion='recibido') x "
        "ON x.emisor_rfc=e.rfc", (cli["id"],))}
    r = papeles.Mes(cli, cfdis, pagos, a, m, previos, aj, efos).calcula()
    return papeles.publico(r), {"fila": fila, "ajustes": aj, "previos": previos}


def _resumen(r: dict) -> dict:
    return {"iva_a_cargo": r["iva"]["iva_a_cargo"], "iva_a_favor": r["iva"]["iva_a_favor"], "isr_a_cargo": r["isr"]["isr_a_cargo"],
            "isr_retenido_mes": r["isr"].get("isr_retenido_mes", 0), "total_a_pagar": r["total_a_pagar"],
            "errores": sum(1 for a in r["alertas"] if a["nivel"] == "error"),
            "advertencias": sum(1 for a in r["alertas"] if a["nivel"] == "advertencia"),
            "ingresos_mes": r["isr"].get("ingresos_mes", 0)}


@app.get("/api/clientes/{cid}/papeles/{periodo}")
def papel(cid: str, periodo: str, d17s: str | None = Cookie(None)):
    with bd().tx() as c:
        u = _equipo(c, d17s)
        cli = _cliente(c, u, cid)
        r, extra = _calcula(c, cli, periodo, u["despacho_id"])
        fila = extra["fila"]
        res = _resumen(r)
        if fila and fila["estado"] == "cerrado":
            guardado = json.loads(fila["resultado"])
            cambios = {k: (guardado["resumen"].get(k), res.get(k)) for k in ("iva_a_cargo", "isr_a_cargo", "total_a_pagar")
                       if abs(float(guardado["resumen"].get(k, 0) or 0) - float(res.get(k, 0) or 0)) > 0.5}
            return {**guardado["calculo"], "estado": "cerrado", "cerrado": fila["cerrado"], "cerrado_por": fila["cerrado_por"],
                    "huella": fila["huella"], "ajustes": extra["ajustes"], "cambios_desde_cierre": cambios}
        c.execute("INSERT INTO papeles (cliente_id, periodo, ajustes, resumen) VALUES (?,?, '{}', ?) "
                  "ON CONFLICT(cliente_id, periodo) DO UPDATE SET resumen=excluded.resumen", (cid, periodo, json.dumps(res)))
    return {**r, "estado": "abierto", "ajustes": extra["ajustes"], "previos": extra["previos"]}


class Ajustes(BaseModel):
    valores: dict[str, float]


AJUSTES_VALIDOS = {"iva_saldo_favor_previo", "otros_ingresos_acumulados", "perdidas_por_amortizar", "ptu_pagada",
                   "pagos_provisionales_previos", "isr_retenido_acumulado", "deducciones_adicionales", "predial"}


@app.put("/api/clientes/{cid}/papeles/{periodo}/ajustes")
def guarda_ajustes(cid: str, periodo: str, datos: Ajustes, d17s: str | None = Cookie(None)):
    _periodo(periodo)
    valores = {k: v for k, v in datos.valores.items() if k in AJUSTES_VALIDOS}
    with bd().tx() as c:
        u = _equipo(c, d17s)
        _cliente(c, u, cid)
        f = _uno(c, "SELECT estado FROM papeles WHERE cliente_id=? AND periodo=?", cid, periodo)
        if f and f["estado"] == "cerrado":
            raise HTTPException(409, "El papel de trabajo está cerrado. Reábrelo para cambiarlo.")
        c.execute("INSERT INTO papeles (cliente_id, periodo, ajustes) VALUES (?,?,?) "
                  "ON CONFLICT(cliente_id, periodo) DO UPDATE SET ajustes=excluded.ajustes", (cid, periodo, json.dumps(valores)))
        anota(c, u["despacho_id"], u["correo"], "ajusta_papel", cid, periodo=periodo, valores=valores)
    return {"ok": True}


@app.post("/api/clientes/{cid}/papeles/{periodo}/cerrar")
def cierra_papel(cid: str, periodo: str, d17s: str | None = Cookie(None)):
    with bd().tx() as c:
        u = _equipo(c, d17s)
        if u["rol"] == "auxiliar":
            raise HTTPException(403, "Un auxiliar no puede cerrar papeles de trabajo; pide a un contador que lo revise.")
        cli = _cliente(c, u, cid)
        r, extra = _calcula(c, cli, periodo, u["despacho_id"])
        foto = {"calculo": r, "resumen": _resumen(r)}
        texto = papeles.a_json(foto)
        huella = hashlib.sha256(texto.encode()).hexdigest()
        c.execute("INSERT INTO papeles (cliente_id, periodo, ajustes, resultado, resumen, estado, huella, cerrado, cerrado_por) "
                  "VALUES (?,?,?,?,?, 'cerrado', ?,?,?) ON CONFLICT(cliente_id, periodo) DO UPDATE SET resultado=excluded.resultado, "
                  "resumen=excluded.resumen, estado='cerrado', huella=excluded.huella, cerrado=excluded.cerrado, cerrado_por=excluded.cerrado_por",
                  (cid, periodo, json.dumps(extra["ajustes"]), texto, json.dumps(foto["resumen"]), huella, ahora_utc(), u["nombre"]))
        anota(c, u["despacho_id"], u["correo"], "cierra_papel", cid, periodo=periodo, huella=huella,
              total=foto["resumen"]["total_a_pagar"])
    return {"ok": True, "huella": huella}


@app.post("/api/clientes/{cid}/papeles/{periodo}/reabrir")
def reabre_papel(cid: str, periodo: str, d17s: str | None = Cookie(None)):
    with bd().tx() as c:
        u = _equipo(c, d17s)
        if u["rol"] == "auxiliar":
            raise HTTPException(403, "Solo un contador o administrador puede reabrir un papel de trabajo.")
        _cliente(c, u, cid)
        c.execute("UPDATE papeles SET estado='abierto' WHERE cliente_id=? AND periodo=?", (cid, periodo))
        anota(c, u["despacho_id"], u["correo"], "reabre_papel", cid, periodo=periodo)
    return {"ok": True}


def _papel_para_archivo(c, u, cid, periodo):
    cli = _cliente(c, u, cid)
    f = _uno(c, "SELECT estado, resultado FROM papeles WHERE cliente_id=? AND periodo=?", cid, periodo)
    if f and f["estado"] == "cerrado":
        r = json.loads(f["resultado"])["calculo"]
    else:
        r, _ = _calcula(c, cli, periodo, u["despacho_id"])
    desp = _uno(c, "SELECT nombre FROM despachos WHERE id=?", u["despacho_id"])["nombre"]
    return cli, r, desp


@app.get("/api/clientes/{cid}/papeles/{periodo}/excel")
def papel_excel(cid: str, periodo: str, d17s: str | None = Cookie(None)):
    with bd().tx(escritura=False) as c:
        u = _equipo(c, d17s)
        cli, r, desp = _papel_para_archivo(c, u, cid, periodo)
    return _descarga(f"Papel de trabajo {cli['rfc']} {periodo}.xlsx", exporta.papel_excel(r, desp),
                     "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet")


def _obligaciones_periodo(c, cli, periodo):
    a, m = _periodo(periodo)
    estados = {(r["clave"], r["periodo"]): r for r in c.execute("SELECT * FROM obligaciones WHERE cliente_id=?", (cli["id"],))}
    salida = []
    for v in cal.vencimientos_del_periodo(a, m, cli["tipo"], cli["obligaciones"], _inhabiles_extra(c)):
        e = estados.get((v.clave, v.periodo))
        est = e["estado"] if e else "pendiente"
        salida.append({**v.a_dict(), "estado": est, "estado_texto": ESTADOS_OBL[est], "monto": e["monto"] if e else None,
                       "numero_operacion": e["numero_operacion"] if e else "", "nota_despacho": e["nota"] if e else "",
                       "documento_id": e["documento_id"] if e else None, "vencida": est in ("pendiente", "en_proceso") and v.vence < hoy()})
    return salida


@app.get("/api/clientes/{cid}/papeles/{periodo}/reporte")
def papel_pdf(cid: str, periodo: str, d17s: str | None = Cookie(None)):
    with bd().tx(escritura=False) as c:
        u = _equipo(c, d17s)
        cli, r, desp = _papel_para_archivo(c, u, cid, periodo)
        obl = _obligaciones_periodo(c, cli, periodo)
        pend = [dict(x) for x in c.execute("SELECT titulo, detalle FROM solicitudes WHERE cliente_id=? AND estado='pendiente'", (cid,))]
    return _descarga(f"Reporte {cli['rfc']} {periodo}.pdf", exporta.reporte_pdf(r, desp, obl, pend), "application/pdf")


@app.post("/api/clientes/{cid}/papeles/{periodo}/publicar")
def publica_reporte(cid: str, periodo: str, d17s: str | None = Cookie(None)):
    """Guarda el reporte en PDF en los documentos del cliente para que lo vea en su portal."""
    with bd().tx() as c:
        u = _equipo(c, d17s)
        cli, r, desp = _papel_para_archivo(c, u, cid, periodo)
        pdf = exporta.reporte_pdf(r, desp, _obligaciones_periodo(c, cli, periodo),
                                  [dict(x) for x in c.execute("SELECT titulo, detalle FROM solicitudes WHERE cliente_id=? AND estado='pendiente'", (cid,))])
        did = _guarda_documento(c, u, cid, periodo, "reporte", f"Reporte {periodo}.pdf", "application/pdf", pdf, True)
    return {"id": did}


# ------------------------------------------------------------------ conciliación bancaria
def _factura(r: dict) -> Factura:
    from datetime import datetime
    from decimal import Decimal as Dm
    return Factura(archivo=r["uuid"], version="", uuid=r["uuid"], fecha=datetime.fromisoformat(r["fecha"][:19]) if r["fecha"] else None,
                   serie=r["serie"], folio=r["folio"], tipo=r["tipo"], emisor_rfc=r["emisor_rfc"], emisor_nombre=r["emisor_nombre"],
                   receptor_rfc=r["receptor_rfc"], receptor_nombre=r["receptor_nombre"], uso_cfdi=r["uso_cfdi"],
                   subtotal=Dm(str(r["subtotal"])), descuento=Dm(str(r["descuento"])), total=Dm(str(r["total"])), moneda=r["moneda"],
                   tipo_cambio=Dm(str(r["tipo_cambio"])), metodo_pago=r["metodo_pago"], forma_pago=r["forma_pago"],
                   iva_trasladado=Dm(str(r["iva"])), otros_traslados=Dm("0"), retenciones=Dm(str(r["isr_retenido"] + r["iva_retenido"])),
                   total_traslados_declarado=None, total_retenciones_declarado=None)


def _concilia(c, cli: dict, periodo: str) -> dict:
    a, m = _periodo(periodo)
    ini, fin = papeles._rango(a, m)
    ini_amplio = (dt.date(a, m, 1) - dt.timedelta(days=62)).isoformat()
    movs_bd = [dict(r) for r in c.execute("SELECT * FROM movimientos WHERE cliente_id=? AND periodo=? ORDER BY fecha", (cli["id"], periodo))]
    if not movs_bd:
        return {"movimientos": [], "resumen": {}}
    filas = [dict(r) for r in c.execute("SELECT * FROM cfdis WHERE cliente_id=? AND fecha>=? AND fecha<? AND vigente=1 "
                                         "AND tipo IN ('I','E') AND excluir=0", (cli["id"], ini_amplio, fin))]
    # Las PPD se pagan con complemento: se concilia el complemento (tipo P) por el monto pagado
    from decimal import Decimal as Dm
    facturas = []
    for r in filas:
        r.pop("xml", None)
        if r["metodo_pago"] != "PPD":
            facturas.append(_factura(r))
    for p in c.execute("SELECT p.*, f.serie, f.folio FROM pagos p LEFT JOIN cfdis f ON f.cliente_id=p.cliente_id AND f.uuid=p.uuid_pago "
                       "WHERE p.cliente_id=? AND p.fecha_pago>=? AND p.fecha_pago<? AND p.vigente=1", (cli["id"], ini_amplio, fin)):
        p = dict(p)
        emisor = (cli["rfc"], cli["nombre"]) if p["direccion"] == "emitido" else (p["contraparte_rfc"], p["contraparte_nombre"])
        receptor = (p["contraparte_rfc"], p["contraparte_nombre"]) if p["direccion"] == "emitido" else (cli["rfc"], cli["nombre"])
        facturas.append(_factura({"uuid": p["uuid_pago"], "fecha": p["fecha_pago"], "serie": p["serie"] or "", "folio": p["folio"] or "",
                                  "tipo": "I", "emisor_rfc": emisor[0], "emisor_nombre": emisor[1], "receptor_rfc": receptor[0],
                                  "receptor_nombre": receptor[1], "uso_cfdi": "", "subtotal": p["imp_pagado"], "descuento": 0,
                                  "total": p["imp_pagado"], "moneda": "MXN", "tipo_cambio": 1, "metodo_pago": "PUE", "forma_pago": "",
                                  "iva": p["iva16"], "isr_retenido": 0, "iva_retenido": 0}))
    manuales = {mv["id"]: mv for mv in movs_bd if mv["manual"]}
    movs = [Movimiento(id=i, fecha=dt.date.fromisoformat(mv["fecha"]), descripcion=mv["descripcion"], cargo=Dm(str(mv["cargo"])),
                       abono=Dm(str(mv["abono"])), referencia=mv["referencia"]) for i, mv in enumerate(movs_bd) if mv["id"] not in manuales]
    usados_manual = {mv["uuid"] for mv in manuales.values() if mv["uuid"]}
    facturas = [f for f in facturas if f.uuid not in usados_manual]
    res = conciliar(facturas, movs, cli["rfc"])
    por_mov = {}
    sin_mov = []
    for r in res:
        if r.movimiento is not None:
            por_mov[r.movimiento.id] = r
        elif r.factura is not None and r.factura.fecha and ini <= r.factura.fecha.date().isoformat() < fin:
            sin_mov.append({"uuid": r.factura.uuid, "fecha": r.factura.fecha.date().isoformat(), "total": float(r.factura.total),
                            "rfc": r.factura.receptor_rfc if r.factura.emisor_rfc == cli["rfc"] else r.factura.emisor_rfc,
                            "nombre": r.factura.receptor_nombre if r.factura.emisor_rfc == cli["rfc"] else r.factura.emisor_nombre,
                            "tipo": "cobro" if r.factura.emisor_rfc == cli["rfc"] else "pago"})
    for i, mv in enumerate(movs_bd):
        if mv["id"] in manuales:
            continue
        r = por_mov.get(i)
        if r:
            c.execute("UPDATE movimientos SET uuid=?, estado=?, confianza=?, motivo=? WHERE id=?",
                      (r.factura.uuid if r.factura else None, r.estado, r.confianza, r.motivo, mv["id"]))
    movs_bd = [dict(r) for r in c.execute("SELECT * FROM movimientos WHERE cliente_id=? AND periodo=? ORDER BY fecha", (cli["id"], periodo))]
    resumen = {}
    for mv in movs_bd:
        resumen[mv["estado"]] = resumen.get(mv["estado"], 0) + 1
    return {"movimientos": movs_bd, "resumen": resumen, "facturas_sin_movimiento": sin_mov}


@app.post("/api/clientes/{cid}/banco/{periodo}")
async def sube_banco(cid: str, periodo: str, archivo: UploadFile = File(...), cuenta: str = Form(""),
                     reemplazar: bool = Form(True), d17s: str | None = Cookie(None)):
    a, m = _periodo(periodo)
    contenido = await _lee(archivo, 15 * 1024 * 1024)
    try:
        movs = leer_estado_cuenta(archivo.filename or "estado.csv", contenido)
    except ErrorBanco as e:
        raise HTTPException(422, str(e))
    ini, fin = papeles._rango(a, m)
    with bd().tx() as c:
        u = _sesion(c, d17s)
        cli = _cliente(c, u, cid)
        if reemplazar:
            c.execute("DELETE FROM movimientos WHERE cliente_id=? AND periodo=? AND cuenta=?", (cid, periodo, cuenta))
        n = 0
        for mv in movs:
            if not (ini <= mv.fecha.isoformat() < fin):
                continue
            c.execute("INSERT INTO movimientos (id, cliente_id, periodo, cuenta, fecha, descripcion, referencia, cargo, abono) VALUES (?,?,?,?,?,?,?,?,?)",
                      (nuevo_id(), cid, periodo, cuenta, mv.fecha.isoformat(), mv.descripcion, mv.referencia, float(mv.cargo), float(mv.abono)))
            n += 1
        _guarda_documento(c, u, cid, periodo, "estado_cuenta", archivo.filename or "estado de cuenta",
                          archivo.content_type or "application/octet-stream", contenido, True)
        anota(c, u["despacho_id"], u["correo"], "sube_estado_cuenta", cid, periodo=periodo, movimientos=n)
        r = _concilia(c, cli, periodo) if u["rol"] != "cliente" else {}
    return {"movimientos": n, "fuera_del_periodo": len(movs) - n, "resumen": r.get("resumen", {})}


@app.get("/api/clientes/{cid}/banco/{periodo}")
def ver_conciliacion(cid: str, periodo: str, d17s: str | None = Cookie(None)):
    with bd().tx() as c:
        u = _equipo(c, d17s)
        cli = _cliente(c, u, cid)
        return _concilia(c, cli, periodo)


class MarcaMovimiento(BaseModel):
    uuid: str | None = None
    estado: str = Field(pattern="^(conciliada|sin factura|no requiere|)$")
    motivo: str = Field("", max_length=300)


@app.patch("/api/clientes/{cid}/movimientos/{mid}")
def marca_movimiento(cid: str, mid: str, datos: MarcaMovimiento, d17s: str | None = Cookie(None)):
    with bd().tx() as c:
        u = _equipo(c, d17s)
        _cliente(c, u, cid)
        if datos.estado == "":
            c.execute("UPDATE movimientos SET manual=0, uuid=NULL, estado='', motivo='' WHERE id=? AND cliente_id=?", (mid, cid))
        else:
            c.execute("UPDATE movimientos SET manual=1, uuid=?, estado=?, confianza=100, motivo=? WHERE id=? AND cliente_id=?",
                      ((datos.uuid or "").upper() or None, datos.estado, datos.motivo or f"marcado por {u['nombre']}", mid, cid))
    return {"ok": True}


# ------------------------------------------------------------------ obligaciones y calendario
@app.get("/api/calendario")
def calendario_mes(mes: str | None = None, d17s: str | None = Cookie(None)):
    with bd().tx(escritura=False) as c:
        u = _equipo(c, d17s)
        if mes:
            a, m = _periodo(mes)
        else:
            a, m = hoy().year, hoy().month
        extra = _inhabiles_extra(c)
        eventos = []
        for f in c.execute("SELECT * FROM clientes WHERE despacho_id=? AND activo=1", (u["despacho_id"],)):
            cli = dict(f)
            obl = json.loads(cli["obligaciones"] or "[]")
            estados = {(r["clave"], r["periodo"]): r["estado"] for r in c.execute(
                "SELECT clave, periodo, estado FROM obligaciones WHERE cliente_id=?", (cli["id"],))}
            for v in cal.que_vence_en(a, m, cli["tipo"], obl, extra):
                e = estados.get((v.clave, v.periodo), "pendiente")
                eventos.append({**v.a_dict(), "cliente_id": cli["id"], "cliente": cli["nombre"], "rfc": cli["rfc"], "estado": e,
                                "vencida": e in ("pendiente", "en_proceso") and v.vence < hoy()})
        feriados = [{"fecha": d_.isoformat(), "motivo": t} for d_, t in sorted(cal.inhabiles(a, extra).items()) if d_.month == m]
    return {"mes": f"{a}-{m:02d}", "eventos": sorted(eventos, key=lambda e: (e["vence"], e["cliente"])), "inhabiles": feriados,
            "hoy": hoy().isoformat()}


@app.get("/api/clientes/{cid}/obligaciones")
def obligaciones_cliente(cid: str, anio: int | None = None, d17s: str | None = Cookie(None)):
    with bd().tx(escritura=False) as c:
        u = _sesion(c, d17s)
        cli = _cliente(c, u, cid)
        anio = anio or hoy().year
        salida = []
        for m in range(1, 13):
            salida += _obligaciones_periodo(c, cli, f"{anio}-{m:02d}")
        salida += _obligaciones_periodo(c, cli, f"{anio - 1}-12") if anio > 2000 else []
    vistos, final = set(), []
    for o in sorted(salida, key=lambda o: o["vence"]):
        if (o["clave"], o["periodo"]) not in vistos:
            vistos.add((o["clave"], o["periodo"]))
            final.append(o)
    return final


class EstadoObligacion(BaseModel):
    estado: str = Field(pattern="^(pendiente|en_proceso|presentada|pagada|no_aplica)$")
    monto: float | None = None
    numero_operacion: str = Field("", max_length=60)
    nota: str = Field("", max_length=500)
    documento_id: str | None = None


@app.put("/api/clientes/{cid}/obligaciones/{clave}/{periodo}")
def marca_obligacion(cid: str, clave: str, periodo: str, datos: EstadoObligacion, d17s: str | None = Cookie(None)):
    if clave not in cal.OBLIGACIONES or not re.match(r"^\d{4}(-\d{2}|-B[1-6])?$", periodo):
        raise HTTPException(422, "Obligación o periodo no válido.")
    with bd().tx() as c:
        u = _equipo(c, d17s)
        _cliente(c, u, cid)
        c.execute("INSERT INTO obligaciones (id, cliente_id, clave, periodo, estado, monto, numero_operacion, nota, documento_id, actualizada, "
                  "actualizada_por) VALUES (?,?,?,?,?,?,?,?,?,?,?) ON CONFLICT(cliente_id, clave, periodo) DO UPDATE SET "
                  "estado=excluded.estado, monto=excluded.monto, numero_operacion=excluded.numero_operacion, nota=excluded.nota, "
                  "documento_id=COALESCE(excluded.documento_id, obligaciones.documento_id), actualizada=excluded.actualizada, "
                  "actualizada_por=excluded.actualizada_por",
                  (nuevo_id(), cid, clave, periodo, datos.estado, datos.monto, datos.numero_operacion, datos.nota, datos.documento_id,
                   ahora_utc(), u["nombre"]))
        anota(c, u["despacho_id"], u["correo"], "marca_obligacion", cid, clave=clave, periodo=periodo, estado=datos.estado,
              monto=datos.monto, numero_operacion=datos.numero_operacion)
    return {"ok": True}


# ------------------------------------------------------------------ documentos, solicitudes y mensajes
def _guarda_documento(c, u, cid, periodo, categoria, nombre, tipo, contenido, visible, solicitud_id=None) -> str:
    did = nuevo_id()
    c.execute("INSERT INTO documentos (id, cliente_id, periodo, categoria, nombre, tipo_mime, tamano, contenido, huella, visible_cliente, "
              "subido_por, subido_por_cliente, subido, solicitud_id) VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?)",
              (did, cid, periodo or "", categoria if categoria in CATEGORIAS else "otro", nombre[:200], tipo[:100], len(contenido),
               contenido, hashlib.sha256(contenido).hexdigest(), int(visible or u["rol"] == "cliente"), u["nombre"],
               int(u["rol"] == "cliente"), ahora_utc(), solicitud_id))
    if solicitud_id:
        c.execute("UPDATE solicitudes SET estado='recibida', respondida=? WHERE id=? AND cliente_id=?", (ahora_utc(), solicitud_id, cid))
    return did


@app.post("/api/clientes/{cid}/documentos")
async def sube_documento(cid: str, archivo: UploadFile = File(...), categoria: str = Form("otro"), periodo: str = Form(""),
                         visible: bool = Form(True), solicitud_id: str | None = Form(None), d17s: str | None = Cookie(None)):
    contenido = await _lee(archivo, 25 * 1024 * 1024)
    if periodo:
        _periodo(periodo)
    with bd().tx() as c:
        u = _sesion(c, d17s)
        _cliente(c, u, cid)
        did = _guarda_documento(c, u, cid, periodo, categoria, archivo.filename or "documento", archivo.content_type or "application/octet-stream",
                                contenido, visible, solicitud_id)
        anota(c, u["despacho_id"], u["correo"], "sube_documento", cid, nombre=archivo.filename, categoria=categoria)
        if (archivo.filename or "").lower().endswith((".xml", ".zip")) and categoria == "factura":
            importador.importa_archivos(c, _cliente(c, u, cid), [(archivo.filename, contenido)], "portal" if u["rol"] == "cliente" else "subido")
    return {"id": did}


@app.get("/api/clientes/{cid}/documentos")
def lista_documentos(cid: str, d17s: str | None = Cookie(None)):
    with bd().tx(escritura=False) as c:
        u = _sesion(c, d17s)
        _cliente(c, u, cid)
        filtro = " AND visible_cliente=1" if u["rol"] == "cliente" else ""
        return [dict(r) for r in c.execute(
            "SELECT id, periodo, categoria, nombre, tipo_mime, tamano, huella, visible_cliente, subido_por, subido_por_cliente, subido, "
            f"solicitud_id FROM documentos WHERE cliente_id=?{filtro} ORDER BY subido DESC", (cid,))]


@app.get("/api/clientes/{cid}/documentos/{did}")
def baja_documento(cid: str, did: str, d17s: str | None = Cookie(None)):
    with bd().tx(escritura=False) as c:
        u = _sesion(c, d17s)
        _cliente(c, u, cid)
        d_ = _uno(c, "SELECT * FROM documentos WHERE id=? AND cliente_id=?", did, cid)
    if not d_ or (u["rol"] == "cliente" and not d_["visible_cliente"]):
        raise HTTPException(404, "No existe ese documento.")
    return _descarga(d_["nombre"], d_["contenido"], d_["tipo_mime"])


@app.delete("/api/clientes/{cid}/documentos/{did}")
def borra_documento(cid: str, did: str, d17s: str | None = Cookie(None)):
    with bd().tx() as c:
        u = _equipo(c, d17s)
        _cliente(c, u, cid)
        d_ = _uno(c, "SELECT nombre, huella FROM documentos WHERE id=? AND cliente_id=?", did, cid)
        if not d_:
            raise HTTPException(404, "No existe ese documento.")
        c.execute("DELETE FROM documentos WHERE id=?", (did,))
        anota(c, u["despacho_id"], u["correo"], "borra_documento", cid, nombre=d_["nombre"], huella=d_["huella"])
    return {"ok": True}


class NuevaSolicitud(BaseModel):
    titulo: str = Field(min_length=3, max_length=160)
    detalle: str = Field("", max_length=1000)
    periodo: str = ""
    vence: str | None = None


@app.get("/api/clientes/{cid}/solicitudes")
def lista_solicitudes(cid: str, d17s: str | None = Cookie(None)):
    with bd().tx(escritura=False) as c:
        u = _sesion(c, d17s)
        _cliente(c, u, cid)
        return [dict(r) for r in c.execute("SELECT * FROM solicitudes WHERE cliente_id=? AND estado!='cancelada' ORDER BY estado DESC, creada DESC", (cid,))]


@app.post("/api/clientes/{cid}/solicitudes")
def crea_solicitud(cid: str, datos: NuevaSolicitud, d17s: str | None = Cookie(None)):
    with bd().tx() as c:
        u = _equipo(c, d17s)
        _cliente(c, u, cid)
        sid = nuevo_id()
        c.execute("INSERT INTO solicitudes (id, cliente_id, periodo, titulo, detalle, vence, creada, creada_por) VALUES (?,?,?,?,?,?,?,?)",
                  (sid, cid, datos.periodo, datos.titulo.strip(), datos.detalle.strip(), datos.vence, ahora_utc(), u["nombre"]))
    return {"id": sid}


class EstadoSolicitud(BaseModel):
    estado: str = Field(pattern="^(pendiente|recibida|cancelada)$")


@app.patch("/api/clientes/{cid}/solicitudes/{sid}")
def cambia_solicitud(cid: str, sid: str, datos: EstadoSolicitud, d17s: str | None = Cookie(None)):
    with bd().tx() as c:
        u = _equipo(c, d17s)
        _cliente(c, u, cid)
        c.execute("UPDATE solicitudes SET estado=?, respondida=CASE WHEN ?='recibida' THEN ? ELSE respondida END WHERE id=? AND cliente_id=?",
                  (datos.estado, datos.estado, ahora_utc(), sid, cid))
    return {"ok": True}


@app.post("/api/clientes/{cid}/solicitudes/paquete-mensual")
def solicitudes_mes(cid: str, periodo: str, d17s: str | None = Cookie(None)):
    """Pide de un jalón lo que el despacho necesita cada mes."""
    a, m = _periodo(periodo)
    texto = f"{cal.MESES[m - 1]} {a}"
    sa, sm = cal._mes_sig(a, m)
    vence = dt.date(sa, sm, 5).isoformat()
    with bd().tx() as c:
        u = _equipo(c, d17s)
        cli = _cliente(c, u, cid)
        existentes = {r["titulo"] for r in c.execute("SELECT titulo FROM solicitudes WHERE cliente_id=? AND periodo=?", (cid, periodo))}
        items = [f"Estados de cuenta bancarios de {texto}", f"Facturas en papel o de proveedores sin XML de {texto}"]
        if "imss" in cli["obligaciones"]:
            items.append(f"Incidencias de nómina de {texto} (altas, bajas, faltas, incapacidades)")
        n = 0
        for t in items:
            if t not in existentes:
                c.execute("INSERT INTO solicitudes (id, cliente_id, periodo, titulo, vence, creada, creada_por) VALUES (?,?,?,?,?,?,?)",
                          (nuevo_id(), cid, periodo, t, vence, ahora_utc(), u["nombre"]))
                n += 1
    return {"creadas": n}


class NuevoMensaje(BaseModel):
    texto: str = Field(min_length=1, max_length=2000)


@app.get("/api/clientes/{cid}/mensajes")
def mensajes(cid: str, d17s: str | None = Cookie(None)):
    with bd().tx() as c:
        u = _sesion(c, d17s)
        _cliente(c, u, cid)
        c.execute("UPDATE mensajes SET leido=1 WHERE cliente_id=? AND de_cliente=?", (cid, 0 if u["rol"] == "cliente" else 1))
        nombres = {r["id"]: r["nombre"] for r in c.execute("SELECT id, nombre FROM usuarios WHERE despacho_id=?", (u["despacho_id"],))}
        return [{**dict(r), "autor": nombres.get(r["autor_id"], "")} for r in
                c.execute("SELECT * FROM mensajes WHERE cliente_id=? ORDER BY creado", (cid,))]


@app.post("/api/clientes/{cid}/mensajes")
def manda_mensaje(cid: str, datos: NuevoMensaje, d17s: str | None = Cookie(None)):
    with bd().tx() as c:
        u = _sesion(c, d17s)
        _cliente(c, u, cid)
        c.execute("INSERT INTO mensajes (id, cliente_id, autor_id, de_cliente, texto, creado) VALUES (?,?,?,?,?,?)",
                  (nuevo_id(), cid, u["id"], int(u["rol"] == "cliente"), datos.texto.strip(), ahora_utc()))
    return {"ok": True}


# ------------------------------------------------------------------ portal del cliente
class AccesoPortal(BaseModel):
    nombre: str = Field(min_length=2, max_length=120)
    correo: str = Field(min_length=5, max_length=160)


@app.post("/api/clientes/{cid}/portal")
def da_acceso_portal(cid: str, datos: AccesoPortal, d17s: str | None = Cookie(None)):
    correo = datos.correo.strip().lower()
    temporal = "-".join(secrets.token_urlsafe(4).replace("_", "x").replace("-", "y") for _ in range(3))
    with bd().tx() as c:
        u = _equipo(c, d17s)
        _cliente(c, u, cid)
        if _uno(c, "SELECT id FROM usuarios WHERE correo=?", correo):
            raise HTTPException(409, "Ese correo ya tiene una cuenta.")
        c.execute("INSERT INTO usuarios (id, despacho_id, correo, nombre, rol, cliente_id, hash, creado) VALUES (?,?,?,?, 'cliente', ?,?,?)",
                  (nuevo_id(), u["despacho_id"], correo, datos.nombre.strip(), cid, S.hash_secreto(temporal), ahora_utc()))
        anota(c, u["despacho_id"], u["correo"], "da_acceso_portal", cid, correo=correo)
    return {"correo": correo, "contrasena_temporal": temporal}


@app.post("/api/clientes/{cid}/portal/{uid}/desactivar")
def quita_acceso_portal(cid: str, uid: str, d17s: str | None = Cookie(None)):
    with bd().tx() as c:
        u = _equipo(c, d17s)
        _cliente(c, u, cid)
        c.execute("UPDATE usuarios SET activo=0 WHERE id=? AND cliente_id=?", (uid, cid))
        c.execute("DELETE FROM sesiones WHERE usuario_id=?", (uid,))
    return {"ok": True}


class CambioContrasena(BaseModel):
    actual: str
    nueva: str = Field(min_length=10, max_length=200)


@app.post("/api/yo/contrasena")
def cambia_contrasena(datos: CambioContrasena, d17s: str | None = Cookie(None)):
    with bd().tx() as c:
        u = _sesion(c, d17s)
        h = c.execute("SELECT hash FROM usuarios WHERE id=?", (u["id"],)).fetchone()[0]
        if not S.verifica_secreto(datos.actual, h):
            raise HTTPException(422, "La contraseña actual no es correcta.")
        c.execute("UPDATE usuarios SET hash=? WHERE id=?", (S.hash_secreto(datos.nueva), u["id"]))
    return {"ok": True}


@app.get("/api/portal/resumen")
def portal_resumen(d17s: str | None = Cookie(None)):
    with bd().tx(escritura=False) as c:
        u = _sesion(c, d17s)
        if u["rol"] != "cliente":
            raise HTTPException(403, "Solo para clientes.")
        cli = _cliente(c, u, u["cliente_id"])
        h = hoy()
        prev = h.replace(day=1) - dt.timedelta(days=1)
        periodos = [f"{prev.year}-{prev.month:02d}", f"{h.year}-{h.month:02d}"]
        obl = []
        for p in periodos:
            obl += _obligaciones_periodo(c, cli, p)
        cerrados = [dict(r) for r in c.execute("SELECT periodo, resumen, cerrado FROM papeles WHERE cliente_id=? AND estado='cerrado' "
                                                "ORDER BY periodo DESC LIMIT 12", (cli["id"],))]
        for x in cerrados:
            x["resumen"] = json.loads(x["resumen"])
        pend = [dict(r) for r in c.execute("SELECT * FROM solicitudes WHERE cliente_id=? AND estado='pendiente' ORDER BY vence", (cli["id"],))]
        desp = _uno(c, "SELECT nombre, telefono, correo FROM despachos WHERE id=?", u["despacho_id"])
        no_leidos = c.execute("SELECT COUNT(*) FROM mensajes WHERE cliente_id=? AND de_cliente=0 AND leido=0", (cli["id"],)).fetchone()[0]
    return {"cliente": {k: cli[k] for k in ("id", "nombre", "rfc", "regimen", "tipo")}, "despacho": desp, "obligaciones": obl,
            "periodos_cerrados": cerrados, "solicitudes": pend, "mensajes_nuevos": no_leidos}


# ------------------------------------------------------------------ despacho: ajustes, 69-B, bitácora, respaldo
@app.get("/api/despacho")
def ver_despacho(d17s: str | None = Cookie(None)):
    with bd().tx(escritura=False) as c:
        u = _equipo(c, d17s)
        d_ = _uno(c, "SELECT * FROM despachos WHERE id=?", u["despacho_id"])
        d_["inhabiles_extra"] = json.loads(ajuste(c, "inhabiles_extra", "[]"))
        efos = c.execute("SELECT COUNT(*), MAX(actualizado) FROM efos").fetchone()
        d_["efos"] = {"total": efos[0], "actualizado": efos[1]}
        d_["bitacora"] = verifica_bitacora(c, u["despacho_id"])
    return d_


class CambiosDespacho(BaseModel):
    nombre: str | None = Field(None, min_length=2, max_length=120)
    rfc: str | None = None
    telefono: str | None = None
    correo: str | None = None
    inhabiles_extra: list[str] | None = None


@app.patch("/api/despacho")
def cambia_despacho(datos: CambiosDespacho, d17s: str | None = Cookie(None)):
    with bd().tx() as c:
        u = _equipo(c, d17s)
        _admin(u)
        cambios = datos.model_dump(exclude_none=True)
        if "inhabiles_extra" in cambios:
            fechas = []
            for f in cambios.pop("inhabiles_extra"):
                try:
                    fechas.append(dt.date.fromisoformat(f).isoformat())
                except ValueError:
                    raise HTTPException(422, f"Fecha no válida: {f}")
            guarda_ajuste(c, "inhabiles_extra", json.dumps(sorted(set(fechas))))
        if cambios:
            c.execute(f"UPDATE despachos SET {', '.join(k + '=?' for k in cambios)} WHERE id=?", (*cambios.values(), u["despacho_id"]))
    return {"ok": True}


@app.post("/api/efos")
async def sube_efos(archivo: UploadFile = File(...), d17s: str | None = Cookie(None)):
    contenido = await _lee(archivo, 80 * 1024 * 1024)
    with bd().tx() as c:
        u = _equipo(c, d17s)
        try:
            n = importador.importa_efos(c, contenido)
        except ValueError as e:
            raise HTTPException(422, str(e))
        anota(c, u["despacho_id"], u["correo"], "actualiza_69b", total=n)
    return {"total": n}


@app.get("/api/bitacora")
def bitacora(cliente_id: str | None = None, d17s: str | None = Cookie(None)):
    with bd().tx(escritura=False) as c:
        u = _equipo(c, d17s)
        if cliente_id:
            filas = c.execute("SELECT * FROM bitacora WHERE despacho_id=? AND cliente_id=? ORDER BY seq DESC LIMIT 300", (u["despacho_id"], cliente_id))
        else:
            filas = c.execute("SELECT * FROM bitacora WHERE despacho_id=? ORDER BY seq DESC LIMIT 300", (u["despacho_id"],))
        return [{**dict(r), "detalle": json.loads(r["detalle"])} for r in filas]


@app.get("/api/respaldo")
def respaldo(d17s: str | None = Cookie(None)):
    if MODO == "nube":
        raise HTTPException(404, "En la nube los respaldos los hace el servidor.")
    with bd().tx(escritura=False) as c:
        u = _equipo(c, d17s)
        _admin(u)
    tmp = Path(tempfile.mkdtemp()) / f"respaldo-dia17-{hoy().isoformat()}.sqlite3"
    bd().respaldo(str(tmp))
    return FileResponse(tmp, filename=tmp.name, media_type="application/octet-stream")


@app.post("/api/certificado/leer")
async def lee_cer(cer: UploadFile = File(...)):
    """Lee los datos públicos de un .cer (RFC, vigencia) sin guardar nada."""
    try:
        _, d = lee_certificado(await _lee(cer, 20000))
    except ErrorFiel as e:
        raise HTTPException(422, str(e))
    return d.a_dict()


# ------------------------------------------------------------------ interfaz web
if WEB.exists():
    app.mount("/assets", StaticFiles(directory=WEB / "assets"), name="assets")

    @app.get("/{ruta:path}", include_in_schema=False)
    def spa(ruta: str):
        archivo = (WEB / ruta).resolve()
        if ruta and archivo.is_file() and WEB.resolve() in archivo.parents:
            return FileResponse(archivo)
        return FileResponse(WEB / "index.html")
