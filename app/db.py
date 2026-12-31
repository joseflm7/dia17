"""Base de datos (SQLite en modo WAL). Las escrituras van de una en una con un candado.

La bitácora es un libro de solo agregar encadenado con SHA-256: unos disparadores impiden modificarla o borrarla,
así el despacho puede demostrar quién hizo qué y cuándo (presentó una declaración, cerró un papel de trabajo…).
"""
from __future__ import annotations

import os
import sqlite3
import threading
import uuid
from contextlib import contextmanager
from pathlib import Path
from typing import Iterator

ESQUEMA = """
CREATE TABLE IF NOT EXISTS ajustes (clave TEXT PRIMARY KEY, valor TEXT NOT NULL);
CREATE TABLE IF NOT EXISTS despachos (
    id TEXT PRIMARY KEY, nombre TEXT NOT NULL, rfc TEXT NOT NULL DEFAULT '', telefono TEXT NOT NULL DEFAULT '',
    correo TEXT NOT NULL DEFAULT '', creado TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS usuarios (
    id TEXT PRIMARY KEY,
    despacho_id TEXT NOT NULL REFERENCES despachos(id),
    correo TEXT NOT NULL UNIQUE,
    nombre TEXT NOT NULL,
    rol TEXT NOT NULL CHECK (rol IN ('admin', 'contador', 'auxiliar', 'cliente')),
    cliente_id TEXT REFERENCES clientes(id),          -- solo para el portal del cliente
    hash TEXT NOT NULL,
    activo INTEGER NOT NULL DEFAULT 1,
    creado TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS clientes (
    id TEXT PRIMARY KEY,
    despacho_id TEXT NOT NULL REFERENCES despachos(id),
    rfc TEXT NOT NULL,
    nombre TEXT NOT NULL,
    tipo TEXT NOT NULL CHECK (tipo IN ('PF', 'PM')),
    regimen TEXT NOT NULL,
    obligaciones TEXT NOT NULL DEFAULT '[]',
    responsable_id TEXT REFERENCES usuarios(id),
    coeficiente_utilidad REAL NOT NULL DEFAULT 0,
    iva_resico_7 INTEGER NOT NULL DEFAULT 0,
    deduccion_ciega INTEGER NOT NULL DEFAULT 1,
    contacto TEXT NOT NULL DEFAULT '',
    telefono TEXT NOT NULL DEFAULT '',
    correo TEXT NOT NULL DEFAULT '',
    honorarios REAL NOT NULL DEFAULT 0,
    notas TEXT NOT NULL DEFAULT '',
    descarga_auto INTEGER NOT NULL DEFAULT 0,
    activo INTEGER NOT NULL DEFAULT 1,
    creado TEXT NOT NULL,
    UNIQUE (despacho_id, rfc)
);
CREATE TABLE IF NOT EXISTS efirmas (
    cliente_id TEXT PRIMARY KEY REFERENCES clientes(id),
    cer BLOB NOT NULL,
    key_cifrada BLOB NOT NULL,                        -- la .key va cifrada con la llave maestra del equipo/servidor
    contrasena_cifrada BLOB,                          -- solo si el despacho eligió recordarla (descarga automática)
    rfc TEXT NOT NULL, numero TEXT NOT NULL, vence TEXT NOT NULL,
    subida_por TEXT NOT NULL, subida TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS cfdis (
    id INTEGER PRIMARY KEY,
    cliente_id TEXT NOT NULL REFERENCES clientes(id),
    uuid TEXT NOT NULL,
    direccion TEXT NOT NULL CHECK (direccion IN ('emitido', 'recibido')),
    tipo TEXT NOT NULL DEFAULT '',
    version TEXT NOT NULL DEFAULT '',
    fecha TEXT NOT NULL DEFAULT '',
    serie TEXT NOT NULL DEFAULT '', folio TEXT NOT NULL DEFAULT '',
    emisor_rfc TEXT NOT NULL DEFAULT '', emisor_nombre TEXT NOT NULL DEFAULT '',
    receptor_rfc TEXT NOT NULL DEFAULT '', receptor_nombre TEXT NOT NULL DEFAULT '',
    uso_cfdi TEXT NOT NULL DEFAULT '', metodo_pago TEXT NOT NULL DEFAULT '', forma_pago TEXT NOT NULL DEFAULT '',
    moneda TEXT NOT NULL DEFAULT 'MXN', tipo_cambio REAL NOT NULL DEFAULT 1,
    subtotal REAL NOT NULL DEFAULT 0, descuento REAL NOT NULL DEFAULT 0, total REAL NOT NULL DEFAULT 0,
    iva REAL NOT NULL DEFAULT 0, iva8 REAL NOT NULL DEFAULT 0,
    base16 REAL NOT NULL DEFAULT 0, base8 REAL NOT NULL DEFAULT 0, base0 REAL NOT NULL DEFAULT 0, base_exento REAL NOT NULL DEFAULT 0,
    isr_retenido REAL NOT NULL DEFAULT 0, iva_retenido REAL NOT NULL DEFAULT 0, otros_traslados REAL NOT NULL DEFAULT 0,
    tipo_relacion TEXT NOT NULL DEFAULT '', relacionados TEXT NOT NULL DEFAULT '[]',
    vigente INTEGER NOT NULL DEFAULT 1,
    fecha_cancelacion TEXT,
    excluir INTEGER NOT NULL DEFAULT 0,
    nota TEXT NOT NULL DEFAULT '',
    origen TEXT NOT NULL DEFAULT 'subido',            -- sat, subido, metadata, portal
    xml BLOB,                                         -- comprimido con zlib; vacío si solo hay metadata
    creado TEXT NOT NULL,
    UNIQUE (cliente_id, uuid)
);
CREATE INDEX IF NOT EXISTS cfdis_fecha ON cfdis (cliente_id, fecha);
CREATE TABLE IF NOT EXISTS pagos (
    id INTEGER PRIMARY KEY,
    cliente_id TEXT NOT NULL REFERENCES clientes(id),
    uuid_pago TEXT NOT NULL,
    direccion TEXT NOT NULL,
    fecha_pago TEXT NOT NULL,
    forma_pago TEXT NOT NULL DEFAULT '',
    uuid_docto TEXT NOT NULL,
    parcialidad INTEGER NOT NULL DEFAULT 1,
    contraparte_rfc TEXT NOT NULL DEFAULT '', contraparte_nombre TEXT NOT NULL DEFAULT '',
    imp_pagado REAL NOT NULL DEFAULT 0,               -- en pesos
    imp_pagado_docto REAL NOT NULL DEFAULT 0,         -- en la moneda de la factura (para el saldo)
    base16 REAL NOT NULL DEFAULT 0, iva16 REAL NOT NULL DEFAULT 0, base8 REAL NOT NULL DEFAULT 0, iva8 REAL NOT NULL DEFAULT 0,
    base0 REAL NOT NULL DEFAULT 0, base_exento REAL NOT NULL DEFAULT 0,
    iva_retenido REAL NOT NULL DEFAULT 0, isr_retenido REAL NOT NULL DEFAULT 0,
    vigente INTEGER NOT NULL DEFAULT 1,
    UNIQUE (cliente_id, uuid_pago, uuid_docto, parcialidad)
);
CREATE INDEX IF NOT EXISTS pagos_fecha ON pagos (cliente_id, fecha_pago);
CREATE TABLE IF NOT EXISTS descargas (
    id TEXT PRIMARY KEY,
    cliente_id TEXT NOT NULL REFERENCES clientes(id),
    tipo TEXT NOT NULL,                               -- emitidos / recibidos
    paquete TEXT NOT NULL,                            -- CFDI / Metadata
    desde TEXT NOT NULL, hasta TEXT NOT NULL,
    id_solicitud TEXT NOT NULL DEFAULT '',
    estado TEXT NOT NULL,                             -- pendiente, aceptada, en_proceso, terminada, descargada, error, rechazada, vencida, sin_datos
    mensaje TEXT NOT NULL DEFAULT '',
    numero_cfdis INTEGER NOT NULL DEFAULT 0,
    paquetes TEXT NOT NULL DEFAULT '[]',
    descargados TEXT NOT NULL DEFAULT '[]',
    nuevos INTEGER NOT NULL DEFAULT 0,
    intentos INTEGER NOT NULL DEFAULT 0,
    creada TEXT NOT NULL, actualizada TEXT NOT NULL, siguiente TEXT NOT NULL,
    creada_por TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS obligaciones (
    id TEXT PRIMARY KEY,
    cliente_id TEXT NOT NULL REFERENCES clientes(id),
    clave TEXT NOT NULL, periodo TEXT NOT NULL,
    estado TEXT NOT NULL CHECK (estado IN ('pendiente', 'en_proceso', 'presentada', 'pagada', 'no_aplica')),
    monto REAL, numero_operacion TEXT NOT NULL DEFAULT '', nota TEXT NOT NULL DEFAULT '',
    documento_id TEXT, actualizada TEXT NOT NULL, actualizada_por TEXT NOT NULL,
    UNIQUE (cliente_id, clave, periodo)
);
CREATE TABLE IF NOT EXISTS papeles (
    cliente_id TEXT NOT NULL REFERENCES clientes(id),
    periodo TEXT NOT NULL,
    ajustes TEXT NOT NULL DEFAULT '{}',
    resultado TEXT,                                   -- foto del cálculo al cerrar
    resumen TEXT NOT NULL DEFAULT '{}',               -- totales y número de alertas del último cálculo (para la cartera)
    estado TEXT NOT NULL DEFAULT 'abierto' CHECK (estado IN ('abierto', 'cerrado')),
    huella TEXT NOT NULL DEFAULT '',
    cerrado TEXT, cerrado_por TEXT,
    PRIMARY KEY (cliente_id, periodo)
);
CREATE TABLE IF NOT EXISTS documentos (
    id TEXT PRIMARY KEY,
    cliente_id TEXT NOT NULL REFERENCES clientes(id),
    periodo TEXT NOT NULL DEFAULT '',
    categoria TEXT NOT NULL,                          -- estado_cuenta, acuse, linea_captura, opinion, constancia, contrato, otro
    nombre TEXT NOT NULL, tipo_mime TEXT NOT NULL DEFAULT 'application/octet-stream',
    tamano INTEGER NOT NULL, contenido BLOB NOT NULL, huella TEXT NOT NULL,
    visible_cliente INTEGER NOT NULL DEFAULT 1,
    subido_por TEXT NOT NULL, subido_por_cliente INTEGER NOT NULL DEFAULT 0, subido TEXT NOT NULL,
    solicitud_id TEXT
);
CREATE TABLE IF NOT EXISTS solicitudes (
    id TEXT PRIMARY KEY,
    cliente_id TEXT NOT NULL REFERENCES clientes(id),
    periodo TEXT NOT NULL DEFAULT '',
    titulo TEXT NOT NULL, detalle TEXT NOT NULL DEFAULT '',
    estado TEXT NOT NULL DEFAULT 'pendiente' CHECK (estado IN ('pendiente', 'recibida', 'cancelada')),
    vence TEXT, creada TEXT NOT NULL, creada_por TEXT NOT NULL, respondida TEXT
);
CREATE TABLE IF NOT EXISTS mensajes (
    id TEXT PRIMARY KEY,
    cliente_id TEXT NOT NULL REFERENCES clientes(id),
    autor_id TEXT NOT NULL, de_cliente INTEGER NOT NULL, texto TEXT NOT NULL, creado TEXT NOT NULL, leido INTEGER NOT NULL DEFAULT 0
);
CREATE TABLE IF NOT EXISTS movimientos (
    id TEXT PRIMARY KEY,
    cliente_id TEXT NOT NULL REFERENCES clientes(id),
    periodo TEXT NOT NULL, cuenta TEXT NOT NULL DEFAULT '',
    fecha TEXT NOT NULL, descripcion TEXT NOT NULL DEFAULT '', referencia TEXT NOT NULL DEFAULT '',
    cargo REAL NOT NULL DEFAULT 0, abono REAL NOT NULL DEFAULT 0,
    uuid TEXT, estado TEXT NOT NULL DEFAULT '', confianza INTEGER NOT NULL DEFAULT 0, motivo TEXT NOT NULL DEFAULT '',
    manual INTEGER NOT NULL DEFAULT 0
);
CREATE INDEX IF NOT EXISTS movimientos_periodo ON movimientos (cliente_id, periodo);
CREATE TABLE IF NOT EXISTS efos (
    rfc TEXT PRIMARY KEY, nombre TEXT NOT NULL DEFAULT '', situacion TEXT NOT NULL, actualizado TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS bitacora (
    seq INTEGER PRIMARY KEY,
    despacho_id TEXT NOT NULL, cliente_id TEXT, usuario TEXT NOT NULL,
    accion TEXT NOT NULL, detalle TEXT NOT NULL DEFAULT '{}', momento TEXT NOT NULL,
    hash_prev TEXT NOT NULL, hash TEXT NOT NULL
);
CREATE TRIGGER IF NOT EXISTS bitacora_sin_cambios BEFORE UPDATE ON bitacora
BEGIN SELECT RAISE(ABORT, 'La bitácora no se puede modificar.'); END;
CREATE TRIGGER IF NOT EXISTS bitacora_sin_borrar BEFORE DELETE ON bitacora
BEGIN SELECT RAISE(ABORT, 'La bitácora no se puede borrar.'); END;
CREATE TABLE IF NOT EXISTS sesiones (
    token_hash TEXT PRIMARY KEY, usuario_id TEXT NOT NULL, expira TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS intentos (clave TEXT NOT NULL, momento TEXT NOT NULL);
CREATE INDEX IF NOT EXISTS intentos_clave ON intentos (clave, momento);
"""


def nuevo_id() -> str:
    return uuid.uuid4().hex


class BaseDatos:
    def __init__(self, ruta: str):
        self.ruta = ruta
        self._candado = threading.RLock()
        if ruta != ":memory:":
            Path(ruta).parent.mkdir(parents=True, exist_ok=True)

    def conexion(self) -> sqlite3.Connection:
        c = sqlite3.connect(self.ruta, timeout=30, isolation_level=None, check_same_thread=False)
        c.row_factory = sqlite3.Row
        c.execute("PRAGMA foreign_keys=ON")
        c.execute("PRAGMA journal_mode=WAL")
        c.execute("PRAGMA synchronous=FULL")
        return c

    @contextmanager
    def tx(self, escritura: bool = True) -> Iterator[sqlite3.Connection]:
        c = self.conexion()
        try:
            if escritura:
                with self._candado:
                    c.execute("BEGIN IMMEDIATE")
                    try:
                        yield c
                        c.execute("COMMIT")
                    except BaseException as e:
                        c.execute("COMMIT" if getattr(e, "confirmar", False) else "ROLLBACK")
                        raise
            else:
                yield c
        finally:
            c.close()

    def crea_esquema(self) -> None:
        c = self.conexion()
        try:
            c.executescript(ESQUEMA)
        finally:
            c.close()

    def respaldo(self, destino: str) -> None:
        origen = self.conexion()
        copia = sqlite3.connect(destino)
        try:
            with self._candado:
                origen.backup(copia)
        finally:
            copia.close()
            origen.close()


_bd: BaseDatos | None = None


def bd() -> BaseDatos:
    global _bd
    ruta = os.environ.get("DIA17_DB", "dia17.sqlite3")
    if _bd is None or _bd.ruta != ruta:
        _bd = BaseDatos(ruta)
        _bd.crea_esquema()
    return _bd


def ajuste(c: sqlite3.Connection, clave: str, defecto: str = "") -> str:
    r = c.execute("SELECT valor FROM ajustes WHERE clave=?", (clave,)).fetchone()
    return r["valor"] if r else defecto


def guarda_ajuste(c: sqlite3.Connection, clave: str, valor: str) -> None:
    c.execute("INSERT INTO ajustes(clave, valor) VALUES(?, ?) ON CONFLICT(clave) DO UPDATE SET valor=excluded.valor",
              (clave, valor))
