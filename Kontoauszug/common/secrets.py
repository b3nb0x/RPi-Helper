"""Encrypted secrets file. Never log values from here."""

import json
import os
from pathlib import Path

from cryptography.exceptions import InvalidTag
from cryptography.hazmat.primitives import hashes
from cryptography.hazmat.primitives.ciphers.aead import AESGCM
from cryptography.hazmat.primitives.kdf.hkdf import HKDF

from common import atomic, paths

VERSION = b"\x01"
NONCE_LEN = 12
COMPATIBLE_FILE = Path("/proc/device-tree/compatible")  # overridable for tests
# rpi-otp-private-key only works on BCM2711 (Pi 4, 400, CM4) and BCM2712 (Pi 5, 500, CM5)
OTP_CHIPS = (b"brcm,bcm2711", b"brcm,bcm2712")


def has_otp_key_store():
    try:
        compatible = COMPATIBLE_FILE.read_bytes()
    except OSError:
        return False
    return any(chip in compatible for chip in OTP_CHIPS)


def hardware_key_expected():
    """OTP board, or firstboot has sealed a key to the TPM (device.cred exists)."""
    return has_otp_key_store() or _tpm_cred_exists()


def _tpm_cred_exists():
    try:
        paths.TPM_CRED.stat()
    except FileNotFoundError:
        return False
    except OSError:
        return True  # present but hidden from us (root-only dir): assume a sealed key, fail closed
    return True


def _device_key():
    """Hex key that firstboot (root) derives from the Pi's OTP; the service user cannot read
    the OTP itself. Returns None if missing or invalid."""
    try:
        key = bytes.fromhex(paths.DEVICE_KEY.read_text().strip())
    except (OSError, ValueError):
        return None
    # unprogrammed OTP reads as zeros: that is no key
    return key if len(key) == 32 and any(key) else None


def using_fallback_key():
    return _device_key() is None


def _key():
    ikm = _device_key()
    if ikm is None:
        # a hardware key must never silently fall back to a key file an attacker could plant
        if hardware_key_expected():
            raise SecretsError("Geräteschlüssel nicht lesbar")
        key_file = paths.STATE_DIR / "secret.key"
        _create_key_file(key_file)
        ikm = key_file.read_bytes()
        if len(ikm) != 32:
            raise SecretsError(f"{key_file} is damaged")
    return HKDF(hashes.SHA256(), 32, None, b"auszugsdruck secrets v1").derive(ikm)


class SecretsError(Exception):
    pass


def _create_key_file(key_file):
    """O_EXCL so two processes starting at once can never end up with different keys."""
    key_file.parent.mkdir(parents=True, exist_ok=True)
    try:
        fd = os.open(key_file, os.O_CREAT | os.O_EXCL | os.O_WRONLY, 0o600)
    except FileExistsError:
        return
    try:
        os.write(fd, os.urandom(32))
        os.fsync(fd)
    finally:
        os.close(fd)
    atomic.fsync_dir(key_file.parent)


def exists():
    return paths.SECRETS.exists()


def save(data):
    nonce = os.urandom(NONCE_LEN)
    ct = AESGCM(_key()).encrypt(nonce, json.dumps(data).encode(), VERSION)
    atomic.write(paths.SECRETS, VERSION + nonce + ct, 0o600)


def load():
    raw = paths.SECRETS.read_bytes()
    if raw[:1] != VERSION:
        raise ValueError("unsupported secrets file version")
    nonce, ct = raw[1 : 1 + NONCE_LEN], raw[1 + NONCE_LEN :]
    try:
        return json.loads(AESGCM(_key()).decrypt(nonce, ct, VERSION))
    except InvalidTag:
        raise SecretsError(
            "secrets cannot be decrypted (other device or key changed): run the assistant again"
        ) from None
