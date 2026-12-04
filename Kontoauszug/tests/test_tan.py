import base64
from unittest.mock import MagicMock, patch

import pytest
from fints.client import NeedTANResponse
from fints.exceptions import FinTSUnsupportedOperation

from sync import fints_client, lock, tan

# HHD 1.3 code: start code 8712, three data elements. Luhn (9) checked by hand; frames follow
# the 6xq.net/ccc-ffm flicker spec: sync preamble, then swapped nibbles with a clock bit.
CODE = "120487120301230410000"
RENDERED = "0B02871202012F034100009D"


def _challenge(**kw):
    ch = MagicMock(spec=NeedTANResponse)
    ch.challenge = "Bitte TAN eingeben"
    ch.decoupled = False
    ch.challenge_hhduc = None
    ch.challenge_matrix = None
    for k, v in kw.items():
        setattr(ch, k, v)
    return ch


def test_flicker_challenge():
    d = tan.describe_challenge(_challenge(challenge_hhduc=CODE))
    assert d["kind"] == "flicker" and d["start_code"] == "8712"
    frames = d["flicker"]
    assert frames[:7] == ["10000", "00000", "11111", "01111", "11111", "01111", "11111"]
    assert len(frames) == 7 + 2 * len(RENDERED)
    # first data nibble: swapped bytes -> 'B' = 1011 -> clock high then bits LSB first
    assert frames[7:9] == ["11101", "01101"]


def test_unparsable_hhduc_falls_back_to_text():
    d = tan.describe_challenge(_challenge(challenge_hhduc="zz"))
    assert d["kind"] == "text" and d["flicker"] is None and d["text"] == "Bitte TAN eingeben"


def test_image_challenge():
    d = tan.describe_challenge(_challenge(challenge_matrix=("image/png", b"\x89PNG")))
    assert d["kind"] == "image" and d["image"] == ("image/png", b"\x89PNG")


def test_decoupled_challenge():
    assert tan.describe_challenge(_challenge(decoupled=True))["kind"] == "decoupled"


def test_text_challenge():
    d = tan.describe_challenge(_challenge())
    assert d == {"kind": "text", "text": "Bitte TAN eingeben", "flicker": None, "image": None,
                 "start_code": None}


def test_list_tan_mechanisms():
    client = MagicMock()
    client.get_tan_mechanisms.return_value = {
        "912": MagicMock(security_function="912", **{"name": "chipTAN"}),
    }
    client.get_tan_mechanisms.return_value["912"].name = "chipTAN"
    assert tan.list_tan_mechanisms(client) == [("912", "chipTAN")]


def _media_client(required, media):
    client = MagicMock()
    client.is_tan_media_required.return_value = required
    client.get_tan_media.return_value = media
    return client


def test_list_tan_media():
    named = [MagicMock(tan_medium_name="Handy"), MagicMock(tan_medium_name="Karte"),
             MagicMock(tan_medium_name=None)]
    assert tan.list_tan_media(_media_client(True, ("ALL", named))) == ["Handy", "Karte"]


@pytest.mark.parametrize("required,media", [(False, ("ALL", [MagicMock(tan_medium_name="x")])),
                                            (True, None), (True, ("ALL", []))])
def test_list_tan_media_empty_when_bank_needs_no_choice(required, media):
    client = _media_client(required, media)
    assert tan.list_tan_media(client) == []
    if not required:
        client.get_tan_media.assert_not_called()


def test_supports_statements():
    client = MagicMock()
    assert tan.supports_statements(client)
    client._find_highest_supported_command.side_effect = FinTSUnsupportedOperation("x")
    assert not tan.supports_statements(client)


CFG = {"bank": {"blz": "12345678", "fints_url": "u", "product_id": "P", "tan_mechanism": "912"}}


def _client(init=None):
    c = MagicMock()
    c.__exit__.return_value = False
    c.init_tan_response = init
    c.deconstruct.return_value = b"state"
    c.pause_dialog.return_value = b"dialog"
    return c


def test_start_dialog_done_persists_state():
    secrets = {"user_id": "u", "pin": "1"}
    with patch.object(fints_client, "make_client", return_value=_client()), \
            patch.object(fints_client.secrets_store, "load", return_value=dict(secrets)), \
            patch.object(fints_client.secrets_store, "save") as save:
        assert tan.start_dialog(CFG, secrets) == (None, None)
    assert secrets["fints_state"] == base64.b64encode(b"state").decode()
    save.assert_called_once()


def test_start_dialog_pending_then_send_tan():
    ch = _challenge(decoupled=True)
    ch.get_data.return_value = b"chal"
    secrets = {"user_id": "u", "pin": "1"}
    with patch.object(fints_client, "make_client", return_value=_client(ch)):
        got, data = tan.start_dialog(CFG, secrets)
    assert got is ch and data["decoupled"] is True
    assert "fints_state" not in secrets  # nothing persisted before login completes

    resumed = _client()
    resumed.resume_dialog.return_value.__enter__.return_value = resumed
    resumed.resume_dialog.return_value.__exit__.return_value = False
    resumed.send_tan.return_value = object()  # a plain response: login finished
    restored = _challenge()
    with patch.object(fints_client, "make_client", return_value=resumed) as mk, \
            patch.object(tan.NeedTANResponse, "from_data", return_value=restored) as fd, \
            patch.object(fints_client.secrets_store, "load", return_value=dict(secrets)), \
            patch.object(fints_client.secrets_store, "save"):
        assert tan.send_tan(CFG, secrets, data, "") == (None, None)
    fd.assert_called_once_with(b"chal")
    assert restored.decoupled is True
    assert mk.call_args.args[1]["fints_state"] == data["client"]
    resumed.resume_dialog.assert_called_once_with(b"dialog")
    resumed.send_tan.assert_called_once_with(restored, "")
    assert secrets["fints_state"]


def test_send_tan_still_pending_returns_new_data():
    resumed = _client()
    resumed.resume_dialog.return_value.__enter__.return_value = resumed
    resumed.resume_dialog.return_value.__exit__.return_value = False
    again = _challenge(decoupled=True)
    again.get_data.return_value = b"again"
    resumed.send_tan.return_value = again
    data = {k: base64.b64encode(b"x").decode() for k in ("dialog", "client", "challenge")}
    data["decoupled"] = True
    with patch.object(fints_client, "make_client", return_value=resumed), \
            patch.object(tan.NeedTANResponse, "from_data", return_value=_challenge()):
        got, new = tan.send_tan(CFG, {"user_id": "u", "pin": "1"}, data, "")
    assert got is again and new["challenge"] == base64.b64encode(b"again").decode()


@pytest.mark.parametrize("n", [1])
def test_real_flicker_lib_render(n):
    from fints.hhd import flicker

    assert flicker.parse(CODE).render() == RENDERED


def test_non_tan_retry_response_is_an_error_not_success():
    from fints.client import NeedRetryResponse

    client = _client()
    with pytest.raises(RuntimeError):
        tan._step(client, MagicMock(spec=NeedRetryResponse))


def test_start_dialog_clears_auth_marker_on_success(root):
    from common import paths

    marker = paths.STATE_DIR / "auth_failed"
    marker.parent.mkdir(parents=True)
    marker.touch()
    secrets = {"user_id": "u", "pin": "1"}
    with patch.object(fints_client, "make_client", return_value=_client()), \
            patch.object(fints_client.secrets_store, "load", return_value=dict(secrets)), \
            patch.object(fints_client.secrets_store, "save"):
        tan.start_dialog(CFG, secrets)
    assert not marker.exists()


def test_start_dialog_fails_clearly_when_sync_holds_the_lock(root):
    with lock.locked(0), patch.object(tan, "LOCK_TIMEOUT", 0.1), \
            pytest.raises(lock.Busy):
        tan.start_dialog(CFG, {"user_id": "u", "pin": "1"})
