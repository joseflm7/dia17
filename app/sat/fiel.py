"""e.firma (FIEL) del contribuyente: lectura del .cer y .key del SAT y firma RSA-SHA1."""
from __future__ import annotations

import base64
import datetime as dt
from dataclasses import dataclass

from cryptography import x509
from cryptography.hazmat.primitives import hashes, serialization
from cryptography.hazmat.primitives.asymmetric import padding, rsa
from cryptography.x509.oid import NameOID, ObjectIdentifier

OID_RFC = ObjectIdentifier("2.5.4.45")      # x500UniqueIdentifier: "RFC / CURP"
OID_NOMBRE = ObjectIdentifier("2.5.4.41")


class ErrorFiel(Exception):
    pass


@dataclass
class DatosCertificado:
    rfc: str
    nombre: str
    numero: str           # número de certificado del SAT (20 dígitos)
    serie_decimal: str
    emisor: str
    desde: dt.datetime
    hasta: dt.datetime
    es_fiel: bool         # un CSD (sello digital) trae unidad organizacional; la e.firma no

    @property
    def vigente(self) -> bool:
        ahora = dt.datetime.now(dt.timezone.utc)
        return self.desde <= ahora <= self.hasta

    def a_dict(self) -> dict:
        return {"rfc": self.rfc, "nombre": self.nombre, "numero": self.numero, "emisor": self.emisor,
                "desde": self.desde.isoformat(), "hasta": self.hasta.isoformat(),
                "vigente": self.vigente, "es_fiel": self.es_fiel}


def _atributo(nombre: x509.Name, oid) -> str:
    v = nombre.get_attributes_for_oid(oid)
    return str(v[0].value) if v else ""


def lee_certificado(cer: bytes) -> tuple[x509.Certificate, DatosCertificado]:
    try:
        cert = x509.load_der_x509_certificate(cer)
    except ValueError:
        try:
            cert = x509.load_pem_x509_certificate(cer)
        except ValueError as e:
            raise ErrorFiel("El archivo .cer no es un certificado válido.") from e
    sujeto = cert.subject
    rfc = _atributo(sujeto, OID_RFC).split("/")[0].strip().upper()
    nombre = _atributo(sujeto, OID_NOMBRE) or _atributo(sujeto, NameOID.COMMON_NAME)
    serie = cert.serial_number
    crudo = serie.to_bytes((serie.bit_length() + 7) // 8, "big")
    try:
        numero = crudo.decode("ascii") if all(48 <= b <= 57 for b in crudo) else format(serie, "x")
    except UnicodeDecodeError:
        numero = format(serie, "x")
    es_fiel = not sujeto.get_attributes_for_oid(NameOID.ORGANIZATIONAL_UNIT_NAME)
    datos = DatosCertificado(
        rfc=rfc, nombre=nombre, numero=numero, serie_decimal=str(serie), emisor=cert.issuer.rfc4514_string(),
        desde=cert.not_valid_before_utc, hasta=cert.not_valid_after_utc, es_fiel=es_fiel)
    return cert, datos


class Fiel:
    """Certificado + llave privada desbloqueada con la contraseña. Nunca se guarda la llave abierta."""

    def __init__(self, cer: bytes, key: bytes, contrasena: str):
        self.cert, self.datos = lee_certificado(cer)
        llave = None
        for cod in ("utf-8", "latin-1"):
            try:
                llave = serialization.load_der_private_key(key, contrasena.encode(cod))
                break
            except (ValueError, TypeError):
                try:
                    llave = serialization.load_pem_private_key(key, contrasena.encode(cod))
                    break
                except (ValueError, TypeError):
                    continue
        if llave is None:
            raise ErrorFiel("La contraseña de la llave privada no es correcta o el archivo .key no es válido.")
        if not isinstance(llave, rsa.RSAPrivateKey):
            raise ErrorFiel("La llave privada no es RSA.")
        if llave.public_key().public_numbers() != self.cert.public_key().public_numbers():
            raise ErrorFiel("El .key no corresponde a ese .cer.")
        self._llave = llave

    def firma(self, datos: bytes) -> bytes:
        return self._llave.sign(datos, padding.PKCS1v15(), hashes.SHA1())

    @property
    def certificado_b64(self) -> str:
        return base64.b64encode(self.cert.public_bytes(serialization.Encoding.DER)).decode()

    @property
    def rfc(self) -> str:
        return self.datos.rfc


def verifica_firma(cert: x509.Certificate, datos: bytes, firma: bytes) -> bool:
    try:
        cert.public_key().verify(firma, datos, padding.PKCS1v15(), hashes.SHA1())
        return True
    except Exception:
        return False
