"""Genera una e.firma de PRUEBA (autofirmada, ficticia) con la misma forma que las del SAT."""
import datetime as dt

from cryptography import x509
from cryptography.hazmat.primitives import hashes, serialization
from cryptography.hazmat.primitives.asymmetric import rsa
from cryptography.x509.oid import NameOID, ObjectIdentifier


def genera(rfc="EKU9003173C9", nombre="ESCUELA KEMPER URGATE SA DE CV", contrasena="12345678a", csd=False):
    llave = rsa.generate_private_key(public_exponent=65537, key_size=2048)
    atributos = [x509.NameAttribute(NameOID.COMMON_NAME, nombre),
                 x509.NameAttribute(ObjectIdentifier("2.5.4.41"), nombre),
                 x509.NameAttribute(NameOID.ORGANIZATION_NAME, nombre),
                 x509.NameAttribute(ObjectIdentifier("2.5.4.45"), f"{rfc} / XIQB891116QE4")]
    if csd:
        atributos.append(x509.NameAttribute(NameOID.ORGANIZATIONAL_UNIT_NAME, "Sucursal 1"))
    sujeto = x509.Name(atributos)
    emisor = x509.Name([x509.NameAttribute(NameOID.COMMON_NAME, "AC DE PRUEBAS (NO ES DEL SAT)"),
                        x509.NameAttribute(NameOID.ORGANIZATION_NAME, "Pruebas Dia 17")])
    serie = int.from_bytes(b"30001000000500003416", "big")
    ahora = dt.datetime.now(dt.timezone.utc)
    cert = (x509.CertificateBuilder().subject_name(sujeto).issuer_name(emisor).public_key(llave.public_key())
            .serial_number(serie).not_valid_before(ahora - dt.timedelta(days=30))
            .not_valid_after(ahora + dt.timedelta(days=365 * 4)).sign(llave, hashes.SHA256()))
    cer = cert.public_bytes(serialization.Encoding.DER)
    key = llave.private_bytes(serialization.Encoding.DER, serialization.PrivateFormat.PKCS8,
                              serialization.BestAvailableEncryption(contrasena.encode()))
    return cer, key, contrasena
