"""Cifrado de secretos en reposo (llave privada de la e.firma y, si se pide, su contraseña).

La llave maestra vive fuera de la base de datos: en modo escritorio, en un archivo junto a los datos
(con permisos solo del usuario); en la nube, en la variable de entorno DIA17_LLAVE_MAESTRA.
Así una copia de la base de datos por sí sola no sirve para firmar nada.
"""
from __future__ import annotations

import os
from pathlib import Path

from cryptography.fernet import Fernet, InvalidToken

_f: Fernet | None = None


def _llave() -> bytes:
    env = os.environ.get("DIA17_LLAVE_MAESTRA")
    if env:
        return env.encode()
    ruta = Path(os.environ.get("DIA17_LLAVE_ARCHIVO") or Path(os.environ.get("DIA17_DB", "dia17.sqlite3")).with_suffix(".llave"))
    if ruta.exists():
        return ruta.read_bytes().strip()
    llave = Fernet.generate_key()
    ruta.parent.mkdir(parents=True, exist_ok=True)
    ruta.write_bytes(llave)
    try:
        os.chmod(ruta, 0o600)
    except OSError:
        pass
    return llave


def fernet() -> Fernet:
    global _f
    if _f is None:
        _f = Fernet(_llave())
    return _f


def reinicia() -> None:
    global _f
    _f = None


def cifra(datos: bytes) -> bytes:
    return fernet().encrypt(datos)


def descifra(datos: bytes) -> bytes:
    try:
        return fernet().decrypt(datos)
    except InvalidToken as e:
        raise ValueError("No se pudo descifrar: la llave maestra cambió o el dato está dañado.") from e
