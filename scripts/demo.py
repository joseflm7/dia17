"""Crea una base de datos de demostración con datos 100 % ficticios (RFC, nombres y UUID inventados).

Uso:  DIA17_DB=demo.sqlite3 python scripts/demo.py
Entrar con demo@dia17.mx / demostracion-2027  (portal del cliente: cliente@demo.mx / portal-demo-2027)
"""
from __future__ import annotations

import datetime as dt
import json
import os
import random
import sys
from pathlib import Path

RAIZ = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(RAIZ))
sys.path.insert(0, str(RAIZ / "scripts"))
sys.path.insert(0, str(RAIZ / "tests"))
os.environ.setdefault("DIA17_DB", str(RAIZ / "demo.sqlite3"))
os.environ["DIA17_TRABAJADOR"] = "0"
os.environ["DIA17_MODO"] = "local"

from fastapi.testclient import TestClient  # noqa: E402

import generador as G  # noqa: E402
from app import main, seguridad as S  # noqa: E402
from app.db import bd, nuevo_id  # noqa: E402
from app.tiempo import ahora_utc  # noqa: E402

H = {"X-Dia17": "1"}
random.seed(17)

CLIENTES = [
    {"rfc": "DDG150301AB1", "nombre": "Distribuidora Demo del Golfo SA de CV", "regimen": "601", "tiene_empleados": True,
     "coeficiente_utilidad": 0.0842, "contacto": "Laura Méndez", "telefono": "2871234567", "honorarios": 6500},
    {"rfc": "CFR180512XY3", "nombre": "Consultoría Ficticia Río SC", "regimen": "601", "coeficiente_utilidad": 0.2310,
     "contacto": "Arturo Ríos", "telefono": "2879876543", "honorarios": 4200},
    {"rfc": "EIRM900101AB2", "nombre": "María Fernanda Ejemplo Ruiz", "regimen": "626", "contacto": "María Fernanda",
     "telefono": "2875550101", "honorarios": 900},
    {"rfc": "PUSJ850615CD4", "nombre": "Juan Pablo Prueba Soto", "regimen": "612", "contacto": "Juan Pablo", "telefono": "2875550202",
     "honorarios": 1800},
    {"rfc": "DEAR700301GH6", "nombre": "Rosa Demo Arrienda", "regimen": "606", "contacto": "Rosa", "telefono": "2875550303",
     "honorarios": 700},
    {"rfc": "TMU200101EF5", "nombre": "Talleres Muestra de Tuxtepec SA de CV", "regimen": "601", "tiene_empleados": True,
     "coeficiente_utilidad": 0.0615, "contacto": "Ernesto Vela", "telefono": "2875550404", "honorarios": 5200},
]
CLIENTES_FINALES = [("CLI010101AA1", "Comercializadora Uno Demo", "601"), ("CLI020202BB2", "Abarrotes Dos Demo", "626"),
                    ("CLI030303CC3", "Hotel Tres Demo", "601"), ("CLI040404DD4", "Constructora Cuatro Demo", "601")]
PROVEEDORES = [("PRV010101AA1", "Papelería Demo Centro", "601", "G03"), ("PRV020202BB2", "Combustibles Demo", "601", "G03"),
               ("PRV030303CC3", "Mayorista Demo de Abarrotes", "601", "G01"), ("PRV040404DD4", "Telefonía Demo", "601", "G03"),
               ("PRV050505EE5", "Servicios Fantasma Demo", "601", "G03")]
EFOS_DEMO = "No,RFC,Nombre del Contribuyente,Situación del contribuyente\n1,PRV050505EE5,SERVICIOS FANTASMA DEMO,Definitivo\n"


def facturas_de(cli, anio, mes, n_ventas, n_gastos, semilla):
    emisor = (cli["rfc"], cli["nombre"].upper(), cli["regimen"])
    xmls = []
    for i in range(n_ventas):
        dia = random.randint(1, 27)
        rec = random.choice(CLIENTES_FINALES)
        monto = random.choice([1850, 3200, 4500, 7800, 12500, 18400, 23900])
        ppd = random.random() < 0.25
        ret_isr = round(monto * 0.0125, 2) if cli["regimen"] == "626" and rec[2] == "601" else 0
        u, x = G.factura(f"{semilla}-v-{anio}{mes:02d}-{i:03d}", f"{anio}-{mes:02d}-{dia:02d}", emisor, rec, monto,
                         metodo="PPD" if ppd else "PUE", ret_isr=ret_isr, descripcion="Venta de mercancía")
        xmls.append((u, x))
        if ppd and random.random() < 0.7:
            dpago = min(dia + random.randint(5, 20), 28)
            mes_p, anio_p = (mes, anio) if dpago > dia else (mes % 12 + 1, anio + (mes == 12))
            if (anio_p, mes_p) <= (2026, 12):
                total = round(monto * 1.16 - ret_isr, 2)
                up, xp = G.pago(f"{semilla}-p-{anio}{mes:02d}-{i:03d}", f"{anio_p}-{mes_p:02d}-{dpago:02d}", emisor, rec, u, total)
                xmls.append((up, xp))
    for i in range(n_gastos):
        dia = random.randint(1, 27)
        prov = random.choice(PROVEEDORES[:4]) if i else PROVEEDORES[4] if semilla == "c0" and mes == 12 else random.choice(PROVEEDORES[:4])
        monto = random.choice([480, 950, 1600, 2650, 3900, 6200])
        forma = "01" if (i == 1 and semilla == "c0") else "03"
        u, x = G.factura(f"{semilla}-g-{anio}{mes:02d}-{i:03d}", f"{anio}-{mes:02d}-{dia:02d}", prov[:3], emisor, monto, uso=prov[3],
                         forma=forma, descripcion="Compra")
        xmls.append((u, x))
    return xmls


def main_demo():
    ruta = Path(os.environ["DIA17_DB"])
    for extra in (ruta, ruta.with_suffix(".llave"), Path(str(ruta) + "-wal"), Path(str(ruta) + "-shm")):
        if extra.exists():
            extra.unlink()
    c = TestClient(main.app)
    c.post("/api/registro", json={"despacho": "Despacho Demo Contable", "nombre": "Ana Contadora Demo", "correo": "demo@dia17.mx",
                                  "contrasena": "demostracion-2027"}, headers=H).raise_for_status()
    c.patch("/api/despacho", json={"telefono": "2870000000", "correo": "contacto@despachodemo.mx"}, headers=H)
    c.post("/api/usuarios", json={"nombre": "Luis Auxiliar Demo", "correo": "luis@dia17.mx", "rol": "auxiliar",
                                  "contrasena": "auxiliar-demo-2027"}, headers=H)
    c.post("/api/efos", files={"archivo": ("69b.csv", EFOS_DEMO.encode("utf-8"), "text/csv")}, headers=H)
    ids = []
    for k, cli in enumerate(CLIENTES):
        cid = c.post("/api/clientes", json=cli, headers=H).json()["id"]
        ids.append(cid)
        xmls = []
        for anio, mes in ((2026, 10), (2026, 11), (2026, 12)):
            nv = 14 if k in (0, 5) else 6
            ng = 10 if k in (0, 5) else 4
            xmls += facturas_de(cli, anio, mes, nv, ng, f"c{k}")
        if k == 0:
            vent = [x for x in xmls if b'Folio="' in x[1] and b'TipoDeComprobante="I"' in x[1]][3]
            u, x = G.factura("c0-nota-dic", "2026-12-20", (cli["rfc"], cli["nombre"].upper(), "601"), CLIENTES_FINALES[0], 1200,
                             tipo="E", uso="G02", relacionado=vent[0])
            xmls.append((u, x))
        r = c.post(f"/api/clientes/{cid}/cfdis", files=[("archivos", ("demo.zip", G.a_zip(xmls), "application/zip"))], headers=H)
        r.raise_for_status()
    # Noviembre ya declarado para todos; diciembre en curso
    for k, cid in enumerate(ids):
        c.get(f"/api/clientes/{cid}/papeles/2026-10")
        c.post(f"/api/clientes/{cid}/papeles/2026-10/cerrar", headers=H)
        c.get(f"/api/clientes/{cid}/papeles/2026-11")
        if k not in (1, 3):
            c.post(f"/api/clientes/{cid}/papeles/2026-11/cerrar", headers=H)
        for o in c.get(f"/api/clientes/{cid}/obligaciones?anio=2026").json():
            if o["periodo"] in ("2026-10", "2026-B5") or (o["periodo"] == "2026-11" and k not in (1, 3)):
                c.put(f"/api/clientes/{cid}/obligaciones/{o['clave']}/{o['periodo']}",
                      json={"estado": "pagada" if o["clave"] in ("isr", "iva", "imss") else "presentada",
                            "numero_operacion": str(random.randint(10 ** 8, 10 ** 9))}, headers=H)
        c.get(f"/api/clientes/{cid}/papeles/2026-12")
        c.post(f"/api/clientes/{cid}/solicitudes/paquete-mensual?periodo=2026-12", headers=H)
    # Estado de cuenta de diciembre de la distribuidora
    cid = ids[0]
    filas = c.get(f"/api/clientes/{cid}/cfdis?periodo=2026-12").json()["filas"]
    lineas = ["Fecha,Concepto,Referencia,Cargo,Abono"]
    for f in filas:
        if f["tipo"] == "I" and f["metodo_pago"] == "PUE" and random.random() < 0.85:
            if f["direccion"] == "emitido":
                lineas.append(f"{f['fecha'][:10]},SPEI RECIBIDO {f['receptor_nombre'].upper()},{random.randint(10**6, 10**7)},,{f['total']:.2f}")
            else:
                lineas.append(f"{f['fecha'][:10]},PAGO A {f['emisor_rfc']},{random.randint(10**6, 10**7)},{f['total']:.2f},")
    lineas += ["2026-12-31,COMISION MANEJO DE CUENTA,,250.00,", "2026-12-15,DEPOSITO EN EFECTIVO,,,5400.00",
               "2026-12-17,PAGO REFERENCIADO SAT,,18450.00,"]
    c.post(f"/api/clientes/{cid}/banco/2026-12", files={"archivo": ("diciembre.csv", "\n".join(lineas).encode(), "text/csv")}, headers=H)
    # e.firma de prueba (autofirmada, no es del SAT) y un historial de descargas para que se vea la pantalla
    from fiel_prueba import genera
    cer, key, pw = genera(rfc=CLIENTES[0]["rfc"], nombre=CLIENTES[0]["nombre"].upper())
    c.post(f"/api/clientes/{cid}/efirma", data={"contrasena": pw, "recordar": "true"},
           files={"cer": ("demo.cer", cer), "key": ("demo.key", key)}, headers=H).raise_for_status()
    c.patch(f"/api/clientes/{cid}", json={"descarga_auto": True}, headers=H)
    with bd().tx() as cx:
        for tipo, paq, n in (("emitidos", "CFDI", 31), ("recibidos", "CFDI", 22), ("emitidos", "Metadata", 0), ("recibidos", "Metadata", 0)):
            cx.execute("INSERT INTO descargas (id, cliente_id, tipo, paquete, desde, hasta, id_solicitud, estado, mensaje, numero_cfdis, paquetes, "
                       "nuevos, creada, actualizada, siguiente, creada_por) VALUES (?,?,?,?,?,?,?, 'descargada', ?, ?, '[]', ?, ?, ?, '9999', 'descarga automática')",
                       (nuevo_id(), cid, tipo, paq, "2026-12-01T00:00:00", "2026-12-30T23:59:59", nuevo_id(),
                        f"Listo: {n} comprobantes nuevos." if n else "Estados de cancelación actualizados.", n, n,
                        "2026-12-31T07:05:00+00:00", "2026-12-31T07:21:00+00:00"))
    # Portal del cliente RESICO
    cid3 = ids[2]
    with bd().tx() as cx:
        cx.execute("INSERT INTO usuarios (id, despacho_id, correo, nombre, rol, cliente_id, hash, creado) "
                   "SELECT ?, despacho_id, 'cliente@demo.mx', 'María Fernanda', 'cliente', id, ?, ? FROM clientes WHERE id=?",
                   (nuevo_id(), S.hash_secreto("portal-demo-2027"), ahora_utc(), cid3))
    c.post(f"/api/clientes/{cid3}/mensajes", json={"texto": "Hola María Fernanda, ya quedó tu declaración de noviembre. Te dejamos el reporte."}, headers=H)
    c.post(f"/api/clientes/{cid3}/papeles/2026-11/publicar", headers=H)
    p = TestClient(main.app)
    p.post("/api/sesion", json={"correo": "cliente@demo.mx", "contrasena": "portal-demo-2027"}, headers=H)
    p.post(f"/api/clientes/{cid3}/mensajes", json={"texto": "¡Gracias! Esta semana subo el estado de cuenta de diciembre."}, headers=H)
    print("Demo lista en", ruta)


if __name__ == "__main__":
    main_demo()
