"""Cliente del servicio web de Descarga Masiva de CFDI y Retenciones del SAT, versión 1.5 (30-may-2025).

Cuatro pasos: autenticación (token de 5 minutos), solicitud, verificación y descarga de paquetes.
Los mensajes se arman y firman igual que la librería de referencia phpcfdi/sat-ws-descarga-masiva:
sello RSA-SHA1 sobre el SignedInfo en C14N exclusivo y digest SHA-1 del nodo firmado sin espacios.
"""
from __future__ import annotations

import base64
import datetime as dt
import hashlib
import re
import time
import uuid
from dataclasses import dataclass, field
from xml.sax.saxutils import escape, quoteattr

import httpx
from lxml import etree

from .fiel import Fiel

URL_AUTENTICA = "https://cfdidescargamasivasolicitud.clouda.sat.gob.mx/Autenticacion/Autenticacion.svc"
URL_SOLICITA = "https://cfdidescargamasivasolicitud.clouda.sat.gob.mx/SolicitaDescargaService.svc"
URL_VERIFICA = "https://cfdidescargamasivasolicitud.clouda.sat.gob.mx/VerificaSolicitudDescargaService.svc"
URL_DESCARGA = "https://cfdidescargamasiva.clouda.sat.gob.mx/DescargaMasivaService.svc"

ACCION_AUTENTICA = "http://DescargaMasivaTerceros.gob.mx/IAutenticacion/Autentica"
ACCION_SOLICITA = "http://DescargaMasivaTerceros.sat.gob.mx/ISolicitaDescargaService/"
ACCION_VERIFICA = "http://DescargaMasivaTerceros.sat.gob.mx/IVerificaSolicitudDescargaService/VerificaSolicitudDescarga"
ACCION_DESCARGA = "http://DescargaMasivaTerceros.sat.gob.mx/IDescargaMasivaTercerosService/Descargar"

NS_DES = "http://DescargaMasivaTerceros.sat.gob.mx"
NS_U = "http://docs.oasis-open.org/wss/2004/01/oasis-200401-wss-wssecurity-utility-1.0.xsd"
NS_O = "http://docs.oasis-open.org/wss/2004/01/oasis-200401-wss-wssecurity-secext-1.0.xsd"
X509V3 = "http://docs.oasis-open.org/wss/2004/01/oasis-200401-wss-x509-token-profile-1.0#X509v3"
BASE64 = "http://docs.oasis-open.org/wss/2004/01/oasis-200401-wss-soap-message-security-1.0#Base64Binary"

ESTADOS = {1: "aceptada", 2: "en_proceso", 3: "terminada", 4: "error", 5: "rechazada", 6: "vencida"}

MENSAJES = {
    "300": "El SAT no reconoce al usuario (revisa que la e.firma sea del RFC que solicita).",
    "301": "El SAT rechazó el mensaje por estar mal formado.",
    "302": "El SAT rechazó el sello del mensaje.",
    "303": "El sello no corresponde al RFC solicitante.",
    "304": "El certificado está revocado o caducó. Renueva la e.firma en el SAT.",
    "305": "El certificado no es válido para este servicio (usa la e.firma, no el sello digital CSD).",
    "404": "El SAT tuvo un error interno. Intenta más tarde.",
    "5000": "Solicitud recibida.",
    "5002": "Ya se agotaron las solicitudes con estos mismos datos (el SAT permite pocas repeticiones idénticas).",
    "5003": "El periodo pedido rebasa el máximo de resultados. Divide el rango de fechas.",
    "5004": "El SAT no encontró comprobantes con esos filtros.",
    "5005": "Ya hay una solicitud idéntica en proceso.",
    "5006": "El SAT tuvo un error interno al procesar la solicitud.",
    "5007": "El paquete ya no existe (los paquetes duran 72 horas).",
    "5008": "Ya se descargó este paquete el máximo de veces permitido.",
    "5011": "Se alcanzó el límite de descargas por folio del día.",
}


class ErrorSAT(Exception):
    def __init__(self, mensaje: str, codigo: str = ""):
        super().__init__(mensaje)
        self.codigo = codigo


def _sin_espacios(xml: str) -> str:
    """Quita la sangría y saltos de línea entre etiquetas, como lo hace la librería de referencia."""
    return re.sub(r">\s+<", "><", re.sub(r"^\s+|\s+$", "", xml, flags=re.M).replace("\n", "")).strip()


def _fecha(f: dt.datetime) -> str:
    return f.strftime("%Y-%m-%dT%H:%M:%S")


@dataclass
class Solicitud:
    id_solicitud: str
    codigo: str
    mensaje: str


@dataclass
class Verificacion:
    codigo: str
    estado: int
    codigo_estado: str
    numero_cfdis: int
    mensaje: str
    paquetes: list[str] = field(default_factory=list)

    @property
    def estado_texto(self) -> str:
        return ESTADOS.get(self.estado, "desconocido")


class ServicioDescarga:
    def __init__(self, fiel: Fiel, *, urls: dict | None = None, cliente: httpx.Client | None = None,
                 tiempo_espera: float = 90):
        self.fiel = fiel
        u = urls or {}
        self.url_autentica = u.get("autentica", URL_AUTENTICA)
        self.url_solicita = u.get("solicita", URL_SOLICITA)
        self.url_verifica = u.get("verifica", URL_VERIFICA)
        self.url_descarga = u.get("descarga", URL_DESCARGA)
        self.http = cliente or httpx.Client(timeout=tiempo_espera)
        self._token: str | None = None
        self._token_expira = 0.0

    # ------------------------------------------------------------------ firma
    def _signed_info(self, digest: str, uri: str) -> str:
        return _sin_espacios(f"""
            <SignedInfo xmlns="http://www.w3.org/2000/09/xmldsig#">
                <CanonicalizationMethod Algorithm="http://www.w3.org/2001/10/xml-exc-c14n#"></CanonicalizationMethod>
                <SignatureMethod Algorithm="http://www.w3.org/2000/09/xmldsig#rsa-sha1"></SignatureMethod>
                <Reference URI="{uri}">
                    <Transforms>
                        <Transform Algorithm="http://www.w3.org/2001/10/xml-exc-c14n#"></Transform>
                    </Transforms>
                    <DigestMethod Algorithm="http://www.w3.org/2000/09/xmldsig#sha1"></DigestMethod>
                    <DigestValue>{digest}</DigestValue>
                </Reference>
            </SignedInfo>""")

    def _key_info(self) -> str:
        d = self.fiel.datos
        return _sin_espacios(f"""
            <KeyInfo>
                <X509Data>
                    <X509IssuerSerial>
                        <X509IssuerName>{escape(d.emisor)}</X509IssuerName>
                        <X509SerialNumber>{d.serie_decimal}</X509SerialNumber>
                    </X509IssuerSerial>
                    <X509Certificate>{self.fiel.certificado_b64}</X509Certificate>
                </X509Data>
            </KeyInfo>""")

    def _firma(self, a_digerir: str, uri: str = "", key_info: str = "") -> str:
        digest = base64.b64encode(hashlib.sha1(_sin_espacios(a_digerir).encode()).digest()).decode()
        signed = self._signed_info(digest, uri)
        valor = base64.b64encode(self.fiel.firma(signed.encode())).decode()
        signed = signed.replace('<SignedInfo xmlns="http://www.w3.org/2000/09/xmldsig#">', "<SignedInfo>")
        return (f'<Signature xmlns="http://www.w3.org/2000/09/xmldsig#">{signed}'
                f"<SignatureValue>{valor}</SignatureValue>{key_info or self._key_info()}</Signature>")

    # ------------------------------------------------------------------ mensajes
    def mensaje_autentica(self, creado: dt.datetime | None = None) -> str:
        creado = creado or dt.datetime.now(dt.timezone.utc)
        c = creado.strftime("%Y-%m-%dT%H:%M:%S.") + f"{creado.microsecond // 1000:03d}Z"
        e5 = creado + dt.timedelta(minutes=5)
        e = e5.strftime("%Y-%m-%dT%H:%M:%S.") + f"{e5.microsecond // 1000:03d}Z"
        token_id = f"uuid-{uuid.uuid4()}-4"
        key_info = (f'<KeyInfo><o:SecurityTokenReference><o:Reference URI="#{token_id}" ValueType="{X509V3}"/>'
                    f"</o:SecurityTokenReference></KeyInfo>")
        a_digerir = f'<u:Timestamp xmlns:u="{NS_U}" u:Id="_0"><u:Created>{c}</u:Created><u:Expires>{e}</u:Expires></u:Timestamp>'
        firma = self._firma(a_digerir, "#_0", key_info)
        return (f'<s:Envelope xmlns:s="http://schemas.xmlsoap.org/soap/envelope/" xmlns:u="{NS_U}"><s:Header>'
                f'<o:Security xmlns:o="{NS_O}" s:mustUnderstand="1">'
                f'<u:Timestamp u:Id="_0"><u:Created>{c}</u:Created><u:Expires>{e}</u:Expires></u:Timestamp>'
                f'<o:BinarySecurityToken u:Id="{token_id}" ValueType="{X509V3}" EncodingType="{BASE64}">'
                f"{self.fiel.certificado_b64}</o:BinarySecurityToken>{firma}</o:Security></s:Header>"
                f'<s:Body><Autentica xmlns="http://DescargaMasivaTerceros.gob.mx"/></s:Body></s:Envelope>')

    def _sobre(self, nodo: str, hijo: str, atributos: dict, interior: str = "") -> str:
        attrs = " ".join(f"{k}={quoteattr(str(v))}" for k, v in sorted(atributos.items()) if v not in (None, ""))
        a_digerir = f'<des:{nodo} xmlns:des="{NS_DES}"><des:{hijo} {attrs}>{interior}</des:{hijo}></des:{nodo}>'
        firma = self._firma(a_digerir)
        return (f'<s:Envelope xmlns:s="http://schemas.xmlsoap.org/soap/envelope/" xmlns:des="{NS_DES}" '
                f'xmlns:xd="http://www.w3.org/2000/09/xmldsig#"><s:Header/><s:Body>'
                f"<des:{nodo}><des:{hijo} {attrs}>{interior}{firma}</des:{hijo}></des:{nodo}></s:Body></s:Envelope>")

    def mensaje_solicitud(self, tipo: str, desde: dt.datetime, hasta: dt.datetime, *, paquete: str = "CFDI",
                          tipo_comprobante: str = "", estado: str = "", contraparte: str = "") -> tuple[str, str]:
        """tipo: 'emitidos' o 'recibidos'. paquete: 'CFDI' o 'Metadata'. Devuelve (nodo, xml)."""
        if desde >= hasta:
            raise ErrorSAT("La fecha inicial debe ser anterior a la final.")
        rfc = self.fiel.rfc
        a = {"FechaInicial": _fecha(desde), "FechaFinal": _fecha(hasta), "RfcSolicitante": rfc,
             "TipoSolicitud": paquete, "TipoComprobante": tipo_comprobante}
        interior = ""
        if tipo == "emitidos":
            nodo = "SolicitaDescargaEmitidos"
            a["RfcEmisor"] = rfc
            a["EstadoComprobante"] = estado or ""
            if contraparte:
                interior = f"<des:RfcReceptores><des:RfcReceptor>{escape(contraparte)}</des:RfcReceptor></des:RfcReceptores>"
        elif tipo == "recibidos":
            nodo = "SolicitaDescargaRecibidos"
            a["RfcReceptor"] = rfc
            a["RfcEmisor"] = contraparte
            # Desde la v1.5 los XML recibidos solo se entregan vigentes; pedirlos sin este filtro falla
            a["EstadoComprobante"] = "Vigente" if paquete == "CFDI" else (estado or "")
        else:
            raise ErrorSAT("Tipo de solicitud desconocido.")
        return nodo, self._sobre(nodo, "solicitud", a, interior)

    def mensaje_verifica(self, id_solicitud: str) -> str:
        return self._sobre("VerificaSolicitudDescarga", "solicitud",
                           {"IdSolicitud": id_solicitud, "RfcSolicitante": self.fiel.rfc})

    def mensaje_descarga(self, id_paquete: str) -> str:
        return self._sobre("PeticionDescargaMasivaTercerosEntrada", "peticionDescarga",
                           {"IdPaquete": id_paquete, "RfcSolicitante": self.fiel.rfc})

    # ------------------------------------------------------------------ transporte
    def _envia(self, url: str, accion: str, xml: str, token: str | None = None) -> etree._Element:
        encabezados = {"Content-Type": "text/xml; charset=utf-8", "Accept": "text/xml", "SOAPAction": f'"{accion}"'}
        if token:
            encabezados["Authorization"] = f'WRAP access_token="{token}"'
        try:
            r = self.http.post(url, content=xml.encode(), headers=encabezados)
        except httpx.HTTPError as e:
            raise ErrorSAT(f"No se pudo conectar con el SAT ({e.__class__.__name__}). Revisa tu internet o intenta más tarde.") from e
        try:
            raiz = etree.fromstring(r.content, etree.XMLParser(resolve_entities=False, no_network=True, huge_tree=True))
        except etree.XMLSyntaxError:
            raise ErrorSAT(f"El SAT respondió algo que no es XML (HTTP {r.status_code}). Puede estar en mantenimiento.")
        falla = _busca(raiz, "Fault")
        if falla is not None:
            texto = (_texto(falla, "faultstring") or "error sin descripción").strip()
            raise ErrorSAT(f"El SAT rechazó la petición: {texto}")
        return raiz

    def token(self) -> str:
        if self._token and time.time() < self._token_expira:
            return self._token
        raiz = self._envia(self.url_autentica, ACCION_AUTENTICA, self.mensaje_autentica())
        t = _texto(raiz, "AutenticaResult")
        if not t:
            raise ErrorSAT("El SAT no entregó el token de autenticación.")
        self._token, self._token_expira = t.strip(), time.time() + 240
        return self._token

    def solicita(self, tipo: str, desde: dt.datetime, hasta: dt.datetime, **kw) -> Solicitud:
        nodo, xml = self.mensaje_solicitud(tipo, desde, hasta, **kw)
        raiz = self._envia(self.url_solicita, ACCION_SOLICITA + nodo, xml, self.token())
        r = _busca(raiz, nodo + "Result")
        if r is None:
            raise ErrorSAT("Respuesta inesperada del SAT a la solicitud.")
        cod = r.get("CodEstatus", "")
        return Solicitud(r.get("IdSolicitud", ""), cod, MENSAJES.get(cod, r.get("Mensaje", "")))

    def verifica(self, id_solicitud: str) -> Verificacion:
        raiz = self._envia(self.url_verifica, ACCION_VERIFICA, self.mensaje_verifica(id_solicitud), self.token())
        r = _busca(raiz, "VerificaSolicitudDescargaResult")
        if r is None:
            raise ErrorSAT("Respuesta inesperada del SAT a la verificación.")
        paquetes = [(p.text or "").strip() for p in r.iter() if _local(p.tag) == "IdsPaquetes" and (p.text or "").strip()]
        cod_est = r.get("CodigoEstadoSolicitud", "")
        return Verificacion(r.get("CodEstatus", ""), int(r.get("EstadoSolicitud", "0") or 0), cod_est,
                            int(r.get("NumeroCFDIs", "0") or 0), MENSAJES.get(cod_est, r.get("Mensaje", "")), paquetes)

    def descarga(self, id_paquete: str) -> bytes:
        raiz = self._envia(self.url_descarga, ACCION_DESCARGA, self.mensaje_descarga(id_paquete), self.token())
        resp = _busca(raiz, "respuesta")
        cod = resp.get("CodEstatus", "") if resp is not None else ""
        if cod and cod != "5000":
            raise ErrorSAT(MENSAJES.get(cod, resp.get("Mensaje", "")), cod)
        paquete = _texto(raiz, "Paquete")
        if not paquete:
            raise ErrorSAT("El SAT no entregó el contenido del paquete.")
        return base64.b64decode(paquete)


def _local(tag) -> str:
    return etree.QName(tag).localname if isinstance(tag, str) else ""


def _busca(raiz, nombre):
    for n in raiz.iter():
        if _local(n.tag) == nombre:
            return n
    return None


def _texto(raiz, nombre) -> str:
    n = _busca(raiz, nombre)
    return (n.text or "") if n is not None else ""
