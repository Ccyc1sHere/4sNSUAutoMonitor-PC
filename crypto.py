"""平台前端加密规则（与 Android CryptoUtils 一致）。"""
from __future__ import annotations

import base64

from cryptography.hazmat.primitives.ciphers import Cipher, algorithms, modes

STATIC_KEY = "neuedu_nse_12345"
CAPTCHA_IMAGE_WIDTH = 310


def _aes_cbc_zero_encrypt(plain: str, key: str, iv: str) -> str:
    raw = plain.encode("utf-8")
    if len(raw) % 16:
        raw += b"\x00" * (16 - len(raw) % 16)
    encryptor = Cipher(
        algorithms.AES(key.encode("utf-8")),
        modes.CBC(iv.encode("utf-8")),
    ).encryptor()
    out = encryptor.update(raw) + encryptor.finalize()
    return base64.b64encode(out).decode("ascii")


def aes_cbc_zero_decrypt(value: str, key: str, iv: str) -> str:
    try:
        raw = base64.b64decode(value)
        decryptor = Cipher(
            algorithms.AES(key.encode("utf-8")),
            modes.CBC(iv.encode("utf-8")),
        ).decryptor()
        plain = decryptor.update(raw) + decryptor.finalize()
        plain = plain.rstrip(b"\x00")
        return plain.decode("utf-8", "ignore")
    except Exception:
        return ""


def aes_ecb_pkcs7_encrypt(plain: str, key: str) -> str:
    try:
        key_bytes = key.encode("utf-8")
        if len(key_bytes) not in (16, 24, 32):
            return ""
        raw = plain.encode("utf-8")
        pad = 16 - len(raw) % 16
        raw += bytes([pad]) * pad
        encryptor = Cipher(
            algorithms.AES(key_bytes),
            modes.ECB(),
        ).encryptor()
        out = encryptor.update(raw) + encryptor.finalize()
        return base64.b64encode(out).decode("ascii")
    except Exception:
        return ""


def encrypt_password(password: str) -> str:
    return _aes_cbc_zero_encrypt(password, STATIC_KEY, STATIC_KEY)


def decrypt_secret_key(value: str) -> str:
    return aes_cbc_zero_decrypt(value, STATIC_KEY, STATIC_KEY)
