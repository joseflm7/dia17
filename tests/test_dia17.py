import base64
import datetime as dt
import io
import json
import os
import sys
import tempfile
from decimal import Decimal
from pathlib import Path

import httpx
import pytest
from cryptography import x509
from lxml import etree

RAIZ = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(RAIZ))
sys.path.insert(0, str(RAIZ / "tests"))
sys.path.insert(0, str(RAIZ / "scripts"))

_tmp = tempfile.mkdtemp()
os.environ["DIA17_DB"] = str(Path(_tmp) / "prueba.sqlite3")
os.environ["DIA17_TRABAJADOR"] = "0"
os.environ["DIA17_MODO"] = "nube"

from fastapi.testclient import TestClient  # noqa: E402

import generador as G  # noqa: E402
from app import calendario as cal  # noqa: E402
from app import papeles, tareas  # noqa: E402
from app.db import bd  # noqa: E402
from app.main import app  # noqa: E402
from app.sat.fiel import verifica_firma  # noqa: E402
from fiel_prueba import genera  # noqa: E402

H = {"X-Dia17": "1"}
CLI = ("EKU9003173C9", "ESCUELA KEMPER URGATE", "601")
PROV = ("AAA010101AAA", "PROVEEDOR UNO", "601")
PROV2 = ("BBB020202BB2", "PAPELERIA DOS", "626")
CLIENTE_FINAL = ("CCC030303CC3", "CLIENTE FINAL", "601")


@pytest.fixture(scope="module")
def http():
    c = TestClient(app, base_url="https://testserver")
    r = c.post("/api/registro", json={"despacho": "Despacho Demo", "nombre": "Ana Contadora", "correo": "ana@demo.mx",
                                      "contrasena": "una-clave-larga-1"}, headers=H)
    assert r.status_code == 200, r.text
    return c


@pytest.fixture(scope="module")
def cliente(http):
    r = http.post("/api/clientes", json={"rfc": CLI[0], "nombre": CLI[1], "regimen": "601", "coeficiente_utilidad": 0.12,
                                         "tiene_empleados": True}, headers=H)
    assert r.status_code == 200, r.text
    return r.json()["id"]


def datos_mes():
    """Diciembre 2026: una venta PUE, una venta PPD cobrada con complemento, un gasto PUE, uno en efectivo, una nota de crédito."""
    x = []
    u1, a = G.factura("venta-pue-000001", "2026-12-03", CLI, CLIENTE_FINAL, 10000, uso="G03")
    x.append((u1, a))
    u2, b = G.factura("venta-ppd-000002", "2026-11-20", CLI, CLIENTE_FINAL, 5000, metodo="PPD")
    x.append((u2, b))
    up, p = G.pago("pago-recib-000003", "2026-12-10", CLI, CLIENTE_FINAL, u2, 5800)
    x.append((up, p))
    u3, c_ = G.factura("gasto-pue-000004", "2026-12-05", PROV, CLI, 2000, uso="G03")
    x.append((u3, c_))
    u4, d_ = G.factura("gasto-efe-000005", "2026-12-06", PROV2, CLI, 3000, forma="01", uso="G03")
    x.append((u4, d_))
    u5, e_ = G.factura("nota-cred-000006", "2026-12-15", CLI, CLIENTE_FINAL, 1000, tipo="E", uso="G02", relacionado=u1)
    x.append((u5, e_))
    u6, f_ = G.factura("gasto-ppd-000007", "2026-11-02", PROV, CLI, 4000, metodo="PPD")
    x.append((u6, f_))
    return x


# ---------------------------------------------------------------- calendario
def test_calendario_dia17_recorrido_y_diot():
    v = {x.clave: x for x in cal.vencimientos_del_periodo(2026, 12, "PM", ["isr", "iva", "diot", "conta_e"])}
    assert v["iva"].vence == dt.date(2027, 1, 18)          # 17-ene-2027 es domingo
    assert v["diot"].vence == dt.date(2027, 2, 2)          # 31-ene domingo -> 1-feb día de la Constitución -> 2-feb
    assert v["conta_e"].vence == dt.date(2027, 2, 3)
    assert cal._pascua(2027) == dt.date(2027, 3, 28)
    assert dt.date(2027, 3, 25) in cal.inhabiles(2027)     # Jueves Santo
    anual = [x for x in cal.que_vence_en(2027, 3, "PM", ["anual", "isr"]) if x.clave == "anual"]
    assert anual and anual[0].vence == dt.date(2027, 3, 31) and anual[0].periodo == "2026"


def test_tarifas():
    assert papeles.tasa_resico(Decimal("24000")) == Decimal("0.0100")
    assert papeles.tasa_resico(Decimal("60000")) == Decimal("0.0150")
    # 20,000 mensuales: 1,856.84 + (20,000 - 17,533.65) x 21.36 %
    assert papeles.isr_tarifa(Decimal("20000"), 1) == Decimal("2383.65")
    assert papeles.isr_tarifa(Decimal("40000"), 2) == papeles.isr_tarifa(Decimal("20000"), 1) * 2


# ---------------------------------------------------------------- seguridad básica
def test_csrf_y_sesion():
    c = TestClient(app, base_url="https://testserver")
    assert c.post("/api/sesion", json={"correo": "x@x.mx", "contrasena": "y"}).status_code == 403
    assert c.get("/api/clientes").status_code == 401
    for _ in range(6):
        c.post("/api/sesion", json={"correo": "ana@demo.mx", "contrasena": "mala"}, headers=H)
    assert c.post("/api/sesion", json={"correo": "ana@demo.mx", "contrasena": "una-clave-larga-1"}, headers=H).status_code == 429


# ---------------------------------------------------------------- CFDI y papel de trabajo
def test_sube_cfdis_y_papel(http, cliente):
    archivos = [("archivos", ("dic.zip", G.a_zip(datos_mes()), "application/zip"))]
    r = http.post(f"/api/clientes/{cliente}/cfdis", files=archivos, headers=H)
    assert r.status_code == 200, r.text
    assert r.json()["nuevos"] == 7
    r = http.get(f"/api/clientes/{cliente}/papeles/2026-12")
    assert r.status_code == 200, r.text
    p = r.json()
    iva = p["iva"]
    # Cobrado: PUE 1,600 + complemento 800 - nota de crédito 160 = 2,240
    assert iva["iva_causado"] == pytest.approx(2240.0)
    # Acreditable: solo el gasto PUE con transferencia (320); el de efectivo (480) no cuenta
    assert iva["iva_acreditable"] == pytest.approx(320.0)
    assert iva["iva_a_cargo"] == pytest.approx(1920.0)
    codigos = {a["codigo"] for a in p["alertas"]}
    assert "efectivo" in codigos and "ppd_sin_complemento" in codigos
    # ISR PM: ingresos nominales 10,000 - 1,000 (+ la PPD de noviembre 5,000) = 14,000 x 0.12 x 30 %
    assert p["isr"]["isr_a_cargo"] == pytest.approx(504.0)
    assert p["diot"][0]["rfc"] == PROV[0]


def test_cierra_papel_y_archivos(http, cliente):
    r = http.put(f"/api/clientes/{cliente}/papeles/2026-12/ajustes", json={"valores": {"iva_saldo_favor_previo": 100}}, headers=H)
    assert r.status_code == 200
    p = http.get(f"/api/clientes/{cliente}/papeles/2026-12").json()
    assert p["iva"]["iva_a_cargo"] == pytest.approx(1820.0)
    r = http.post(f"/api/clientes/{cliente}/papeles/2026-12/cerrar", headers=H)
    assert r.status_code == 200 and len(r.json()["huella"]) == 64
    assert http.put(f"/api/clientes/{cliente}/papeles/2026-12/ajustes", json={"valores": {}}, headers=H).status_code == 409
    x = http.get(f"/api/clientes/{cliente}/papeles/2026-12/excel")
    assert x.status_code == 200 and x.content[:2] == b"PK"
    from openpyxl import load_workbook
    wb = load_workbook(io.BytesIO(x.content))
    assert {"Resumen", "Cobrado", "Pagado", "Base DIOT", "Alertas"} <= set(wb.sheetnames)
    pdf = http.get(f"/api/clientes/{cliente}/papeles/2026-12/reporte")
    assert pdf.status_code == 200 and pdf.content[:4] == b"%PDF"
    # un comprobante nuevo después del cierre se señala como cambio
    u, xml = G.factura("venta-tarde-000008", "2026-12-28", CLI, CLIENTE_FINAL, 1000)
    http.post(f"/api/clientes/{cliente}/cfdis", files=[("archivos", ("t.xml", xml, "application/xml"))], headers=H)
    p = http.get(f"/api/clientes/{cliente}/papeles/2026-12").json()
    assert p["estado"] == "cerrado" and "iva_a_cargo" in p["cambios_desde_cierre"]


def test_bitacora_inalterable(http):
    import sqlite3
    with bd().tx(escritura=False) as c:
        d = c.execute("SELECT id FROM despachos").fetchone()[0]
    with pytest.raises(sqlite3.DatabaseError):
        with bd().tx() as c:
            c.execute("UPDATE bitacora SET accion='x'")
    r = http.get("/api/despacho").json()
    assert r["bitacora"]["integra"] and r["bitacora"]["total"] > 3


def test_69b(http, cliente):
    csv_ = "No,RFC,Nombre del Contribuyente,Situación del contribuyente\n1,BBB020202BB2,PAPELERIA DOS,Definitivo\n2,ZZZ,X,Desvirtuado\n"
    r = http.post("/api/efos", files={"archivo": ("69b.csv", csv_.encode("latin-1"), "text/csv")}, headers=H)
    assert r.status_code == 200 and r.json()["total"] == 1
    http.post(f"/api/clientes/{cliente}/papeles/2026-12/reabrir", headers=H)
    p = http.get(f"/api/clientes/{cliente}/papeles/2026-12").json()
    assert any(a["codigo"] == "efos" for a in p["alertas"])


def test_conciliacion(http, cliente):
    csv_ = ("Fecha,Concepto,Cargo,Abono\n2026-12-03,SPEI RECIBIDO CLIENTE FINAL,,11600.00\n2026-12-10,SPEI CCC030303CC3,,5800.00\n"
            "2026-12-05,PAGO PROVEEDOR UNO AAA010101AAA,2320.00,\n2026-12-31,COMISION MANEJO DE CUENTA,150.00,\n")
    r = http.post(f"/api/clientes/{cliente}/banco/2026-12", files={"archivo": ("dic.csv", csv_.encode(), "text/csv")}, headers=H)
    assert r.status_code == 200, r.text
    v = http.get(f"/api/clientes/{cliente}/banco/2026-12").json()
    estados = {m["descripcion"][:12]: m["estado"] for m in v["movimientos"]}
    assert estados["SPEI RECIBID"] in ("conciliada", "probable")
    assert estados["SPEI CCC0303"] == "conciliada"
    assert estados["COMISION MAN"] == "sin factura"


def test_obligaciones_y_calendario(http, cliente):
    r = http.put(f"/api/clientes/{cliente}/obligaciones/iva/2026-12", json={"estado": "presentada", "monto": 1820,
                                                                          "numero_operacion": "123456"}, headers=H)
    assert r.status_code == 200
    cal_ = http.get("/api/calendario?mes=2027-01").json()
    ev = [e for e in cal_["eventos"] if e["clave"] == "iva"]
    assert ev and ev[0]["estado"] == "presentada" and ev[0]["vence"] == "2027-01-18"
    cart = http.get("/api/clientes?periodo=2026-12").json()
    est = cart["clientes"][0]["estado"]
    assert est["emitidos"] >= 3 and est["obligaciones_total"] >= 4


# ---------------------------------------------------------------- portal del cliente
def test_portal(http, cliente):
    r = http.post(f"/api/clientes/{cliente}/portal", json={"nombre": "Dueño", "correo": "dueno@kemper.mx"}, headers=H)
    temporal = r.json()["contrasena_temporal"]
    http.post(f"/api/clientes/{cliente}/solicitudes/paquete-mensual?periodo=2026-12", headers=H)
    otro = http.post("/api/clientes", json={"rfc": "XYZ010101AB1", "nombre": "Otro", "regimen": "601"}, headers=H).json()["id"]
    p = TestClient(app, base_url="https://testserver")
    assert p.post("/api/sesion", json={"correo": "dueno@kemper.mx", "contrasena": temporal}, headers=H).status_code == 200
    res = p.get("/api/portal/resumen").json()
    assert res["cliente"]["rfc"] == CLI[0] and len(res["solicitudes"]) >= 2
    assert p.get(f"/api/clientes/{otro}").status_code == 404
    assert p.get(f"/api/clientes/{cliente}/papeles/2026-12").status_code == 403
    assert p.get("/api/clientes").status_code == 403
    sol = res["solicitudes"][0]["id"]
    r = p.post(f"/api/clientes/{cliente}/documentos", data={"categoria": "estado_cuenta", "periodo": "2026-12", "solicitud_id": sol},
               files={"archivo": ("estado.pdf", b"%PDF-1.4 prueba", "application/pdf")}, headers=H)
    assert r.status_code == 200
    sols = http.get(f"/api/clientes/{cliente}/solicitudes").json()
    assert any(s["id"] == sol and s["estado"] == "recibida" for s in sols)
    p.post(f"/api/clientes/{cliente}/mensajes", json={"texto": "Ya subí el estado de cuenta"}, headers=H)
    assert http.get(f"/api/clientes/{cliente}/mensajes").json()[-1]["de_cliente"] == 1


# ---------------------------------------------------------------- e.firma y descarga masiva con un SAT simulado
class SATSimulado:
    def __init__(self, paquete_cfdi: bytes, paquete_meta: bytes):
        self.paquete_cfdi, self.paquete_meta = paquete_cfdi, paquete_meta
        self.solicitudes = {}
        self.verificaciones = 0

    def _verifica_sello(self, doc):
        ds = "http://www.w3.org/2000/09/xmldsig#"
        si = doc.find(f".//{{{ds}}}SignedInfo")
        valor = base64.b64decode(doc.find(f".//{{{ds}}}SignatureValue").text)
        cert_txt = doc.find(f".//{{{ds}}}X509Certificate")
        if cert_txt is None:
            cert_txt = doc.find(".//{http://docs.oasis-open.org/wss/2004/01/oasis-200401-wss-wssecurity-secext-1.0.xsd}BinarySecurityToken")
        cert = x509.load_der_x509_certificate(base64.b64decode(cert_txt.text))
        assert verifica_firma(cert, etree.tostring(si, method="c14n", exclusive=True), valor), "sello inválido"

    def __call__(self, request: httpx.Request) -> httpx.Response:
        accion = request.headers["SOAPAction"].strip('"')
        doc = etree.fromstring(request.content)
        self._verifica_sello(doc)
        sobre = '<s:Envelope xmlns:s="http://schemas.xmlsoap.org/soap/envelope/"><s:Body>{}</s:Body></s:Envelope>'
        if accion.endswith("Autentica"):
            return httpx.Response(200, text=sobre.format('<AutenticaResponse xmlns="http://DescargaMasivaTerceros.gob.mx">'
                                                        '<AutenticaResult>TOKEN-PRUEBA</AutenticaResult></AutenticaResponse>'))
        assert request.headers["Authorization"] == 'WRAP access_token="TOKEN-PRUEBA"'
        if "SolicitaDescarga" in accion:
            nodo = accion.rsplit("/", 1)[1]
            sol = doc.find(".//{http://DescargaMasivaTerceros.sat.gob.mx}solicitud")
            i = f"SOL-{len(self.solicitudes) + 1}"
            self.solicitudes[i] = sol.get("TipoSolicitud")
            return httpx.Response(200, text=sobre.format(f'<{nodo}Response xmlns="http://DescargaMasivaTerceros.sat.gob.mx">'
                                                        f'<{nodo}Result IdSolicitud="{i}" CodEstatus="5000" Mensaje="ok"/></{nodo}Response>'))
        if accion.endswith("VerificaSolicitudDescarga"):
            self.verificaciones += 1
            i = doc.find(".//{http://DescargaMasivaTerceros.sat.gob.mx}solicitud").get("IdSolicitud")
            listo = self.verificaciones > 2
            paq = f"<IdsPaquetes>{i}_01</IdsPaquetes>" if listo else ""
            return httpx.Response(200, text=sobre.format(
                '<VerificaSolicitudDescargaResponse xmlns="http://DescargaMasivaTerceros.sat.gob.mx">'
                f'<VerificaSolicitudDescargaResult CodEstatus="5000" EstadoSolicitud="{3 if listo else 2}" CodigoEstadoSolicitud="5000" '
                f'NumeroCFDIs="2" Mensaje="ok">{paq}</VerificaSolicitudDescargaResult></VerificaSolicitudDescargaResponse>'))
        if accion.endswith("Descargar"):
            i = doc.find(".//{http://DescargaMasivaTerceros.sat.gob.mx}peticionDescarga").get("IdPaquete").split("_")[0]
            contenido = self.paquete_meta if self.solicitudes[i] == "Metadata" else self.paquete_cfdi
            return httpx.Response(200, text=(
                '<s:Envelope xmlns:s="http://schemas.xmlsoap.org/soap/envelope/"><s:Header>'
                '<h:respuesta CodEstatus="5000" Mensaje="ok" xmlns:h="http://DescargaMasivaTerceros.sat.gob.mx"/></s:Header>'
                '<s:Body><RespuestaDescargaMasivaTercerosSalida xmlns="http://DescargaMasivaTerceros.sat.gob.mx">'
                f'<Paquete>{base64.b64encode(contenido).decode()}</Paquete></RespuestaDescargaMasivaTercerosSalida></s:Body></s:Envelope>'))
        return httpx.Response(500, text="?")


def test_efirma_rechazos(http, cliente):
    cer, key, pw = genera(rfc="OTR010101AB2")
    r = http.post(f"/api/clientes/{cliente}/efirma", data={"contrasena": pw},
                  files={"cer": ("a.cer", cer), "key": ("a.key", key)}, headers=H)
    assert r.status_code == 422 and "RFC" in r.json()["detail"]
    cer, key, pw = genera(rfc=CLI[0], csd=True)
    r = http.post(f"/api/clientes/{cliente}/efirma", data={"contrasena": pw},
                  files={"cer": ("a.cer", cer), "key": ("a.key", key)}, headers=H)
    assert r.status_code == 422 and "CSD" in r.json()["detail"]
    cer, key, pw = genera(rfc=CLI[0])
    r = http.post(f"/api/clientes/{cliente}/efirma", data={"contrasena": "incorrecta"},
                  files={"cer": ("a.cer", cer), "key": ("a.key", key)}, headers=H)
    assert r.status_code == 422


def test_descarga_masiva_simulada(http, cliente):
    u, xml = G.factura("ene-venta-000009", "2026-10-04", CLI, CLIENTE_FINAL, 2500)
    u2, xml2 = G.factura("ene-gasto-000010", "2026-10-05", PROV, CLI, 800)
    meta = G.metadata_zip([{"uuid": u2, "emisor": PROV[0], "receptor": CLI[0], "fecha": "2026-10-05", "monto": "928.00",
                            "efecto": "I", "estatus": "0", "cancelacion": "2026-10-06T09:00:00"}])
    sat = SATSimulado(G.a_zip([(u, xml), (u2, xml2)]), meta)
    tareas.URLS_SAT = {"autentica": "https://sat.prueba/a", "solicita": "https://sat.prueba/s",
                       "verifica": "https://sat.prueba/v", "descarga": "https://sat.prueba/d"}
    tareas.FABRICA_HTTP = lambda: httpx.Client(transport=httpx.MockTransport(sat))
    cer, key, pw = genera(rfc=CLI[0])
    r = http.post(f"/api/clientes/{cliente}/efirma", data={"contrasena": pw, "recordar": "false"},
                  files={"cer": ("fiel.cer", cer), "key": ("fiel.key", key)}, headers=H)
    assert r.status_code == 200, r.text
    with bd().tx(escritura=False) as c:
        guardada = c.execute("SELECT key_cifrada, contrasena_cifrada FROM efirmas").fetchone()
    assert guardada["key_cifrada"] != key and guardada["contrasena_cifrada"] is None
    r = http.post(f"/api/clientes/{cliente}/descargas", json={"periodo": "2026-10", "emitidos": False, "recibidos": True}, headers=H)
    assert r.status_code == 200, r.text
    ids = r.json()["ids"]
    for _ in range(8):
        for i in ids:
            tareas.procesa_una(i)
    ds = http.get(f"/api/clientes/{cliente}/descargas").json()
    assert all(d["estado"] == "descargada" for d in ds if d["id"] in ids), ds
    lista = http.get(f"/api/clientes/{cliente}/cfdis?periodo=2026-10").json()
    por = {f["uuid"]: f for f in lista["filas"]}
    assert por[u2]["vigente"] == 0 and por[u]["direccion"] == "emitido"
    # sin contraseña en memoria la descarga espera en vez de fallar
    tareas.olvida(cliente)
    r = http.post(f"/api/clientes/{cliente}/descargas", json={"periodo": "2026-11", "metadata": False}, headers=H)
    estado = tareas.procesa_una(r.json()["ids"][0])
    assert estado["estado"] == "espera_contrasena"
    assert http.post(f"/api/clientes/{cliente}/efirma/desbloquear", json={"contrasena": pw}, headers=H).status_code == 200
    assert tareas.procesa_una(r.json()["ids"][0])["estado"] == "aceptada"


def test_isr_resta_pagos_anteriores(http, cliente):
    u, x = G.factura("ene-pm-000011", "2026-11-10", CLI, CLIENTE_FINAL, 20000)
    http.post(f"/api/clientes/{cliente}/cfdis", files=[("archivos", ("n.xml", x, "application/xml"))], headers=H)
    nov = http.get(f"/api/clientes/{cliente}/papeles/2026-11").json()
    http.post(f"/api/clientes/{cliente}/papeles/2026-11/cerrar", headers=H)
    dic = http.get(f"/api/clientes/{cliente}/papeles/2026-12").json()
    previos = dict((t, v) for t, v in dic["isr"]["renglones"])["Pagos provisionales anteriores"]
    assert previos == pytest.approx(nov["isr"]["isr_a_cargo"]) and previos > 0
