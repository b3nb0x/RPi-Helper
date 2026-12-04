"""Helpers for the setup assistant: describe a TAN challenge and run a resumable login.

The returned `data` holds the pickled dialog, which probably includes the PIN: treat it as a
secret. Keep it in memory only (never on disk, never in a browser) and drop it after a short TTL.
"""

import base64

from fints.client import NeedRetryResponse, NeedTANResponse
from fints.exceptions import FinTSUnsupportedOperation
from fints.hhd import flicker
from fints.segments.statement import HKEKA3, HKEKA4, HKEKA5

from sync import fints_client, lock

LOCK_TIMEOUT = 60


def describe_challenge(ch):
    out = {"kind": "text", "text": ch.challenge, "flicker": None, "image": None, "start_code": None}
    if ch.decoupled:
        out["kind"] = "decoupled"
    elif ch.challenge_matrix:
        out["kind"] = "image"
        out["image"] = tuple(ch.challenge_matrix)
    elif ch.challenge_hhduc:
        try:
            out["start_code"] = flicker.parse(ch.challenge_hhduc).startcode.data
            out["flicker"] = flicker.code_to_bitstream(ch.challenge_hhduc)
            out["kind"] = "flicker"
        except (ValueError, IndexError):
            out["start_code"] = out["flicker"] = None  # unparsable: fall back to the text
    return out


def list_tan_mechanisms(client):
    return [(m.security_function, m.name) for m in client.get_tan_mechanisms().values()]


def list_tan_media(client):
    """Names of the TAN media (phones, generators) to choose from; [] if the bank asks for none.
    Needs the chosen mechanism and the bank parameter data."""
    if not client.is_tan_media_required():
        return []
    _, media = client.get_tan_media() or (None, [])
    return [m.tan_medium_name for m in media if m.tan_medium_name]


def supports_statements(client):
    """Needs the bank parameter data, i.e. call after a successful login."""
    try:
        client._find_highest_supported_command(HKEKA3, HKEKA4, HKEKA5)
        return True
    except FinTSUnsupportedOperation:
        return False


def _b64(b):
    return base64.b64encode(b).decode()


def _step(client, challenge):
    """Freeze the open dialog if a TAN is pending, else finish and persist state."""
    if isinstance(challenge, NeedTANResponse):
        data = {
            "dialog": _b64(client.pause_dialog()),
            "client": _b64(client.deconstruct(including_private=True)),
            "challenge": _b64(challenge.get_data()),
            "decoupled": bool(challenge.decoupled),
        }
        return challenge, data
    if isinstance(challenge, NeedRetryResponse):
        raise RuntimeError(f"unsupported bank confirmation step: {type(challenge).__name__}")
    return None, None


def _start_dialog(cfg, secrets):
    """Returns (None, None) when logged in, else (NeedTANResponse, data) for send_tan()."""
    client = fints_client.make_client(cfg, secrets)
    if not client.get_tan_mechanisms():
        client.fetch_tan_mechanisms()
        fints_client.select_tan(client, cfg)
    with client:
        challenge, data = _step(client, client.init_tan_response)
    if challenge is None:
        fints_client.persist(client, secrets)
        fints_client.clear_auth_failed()
    return challenge, data


def _send_tan(cfg, secrets, data, tan):
    """Answer a pending challenge (tan="" polls a decoupled one). Same return as start_dialog."""
    resumed = dict(secrets, fints_state=data["client"])
    client = fints_client.make_client(cfg, resumed)
    challenge = NeedTANResponse.from_data(base64.b64decode(data["challenge"]))
    challenge.decoupled = data["decoupled"]  # not part of the serialized blob
    with client.resume_dialog(base64.b64decode(data["dialog"])):
        result = client.send_tan(challenge, tan)
        challenge, data = _step(client, result)
    if challenge is None:
        fints_client.persist(client, secrets)
        fints_client.clear_auth_failed()
    return challenge, data


def start_dialog(cfg, secrets):
    with lock.locked(LOCK_TIMEOUT):
        return _start_dialog(cfg, secrets)


def send_tan(cfg, secrets, data, tan):
    with lock.locked(LOCK_TIMEOUT):
        return _send_tan(cfg, secrets, data, tan)
