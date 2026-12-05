import base64
import logging
import os
import tomllib
from pathlib import Path

from fints.client import FinTS3PinTanClient

from common import config, paths
from common import secrets as secrets_store


class ConfigError(ValueError):
    pass


def app_version():
    """Our version for the FinTS element "Produktversion" (registration duty; an..5)."""
    try:
        with open(Path(__file__).resolve().parents[1] / "pyproject.toml", "rb") as f:
            return tomllib.load(f)["project"]["version"]  # length <= 5 is checked by a test
    except (OSError, KeyError, tomllib.TOMLDecodeError) as e:
        logging.getLogger("sync").warning("pyproject.toml unreadable (%s), Produktversion=0", e)
        return "0"  # never python-fints' own version: that would claim to be another product


def make_client(cfg, secrets):
    bank = cfg["bank"]
    # The image ships the registered ID via product.env; a value in config.yaml wins.
    product_id = bank.get("product_id") or os.environ.get("AUSZUGSDRUCK_PRODUCT_ID", "")
    if not product_id:
        raise ConfigError("bank.product_id is empty: register a FinTS product ID first")
    try:
        config.validate_fints_url(bank.get("fints_url"))
    except ValueError as e:
        raise ConfigError(f"bank.fints_url: {e}") from None
    state = secrets.get("fints_state")
    client = FinTS3PinTanClient(
        bank["blz"],
        secrets["user_id"],
        secrets["pin"],
        bank["fints_url"],
        customer_id=secrets.get("customer_id") or None,
        tan_medium=bank.get("tan_medium") or None,
        product_id=product_id,
        product_version=app_version(),
        from_data=base64.b64decode(state) if state else None,
    )
    client.connection.session.max_redirects = 0  # a redirect would send the PIN elsewhere
    select_tan(client, cfg)
    return client


def select_tan(client, cfg):
    if cfg["bank"].get("tan_mechanism"):
        client.set_tan_mechanism(cfg["bank"]["tan_mechanism"])


def auth_marker():
    return paths.STATE_DIR / "auth_failed"


def clear_auth_failed():
    auth_marker().unlink(missing_ok=True)


def persist(client, secrets):
    """Store the client state (system id, BPD/UPD) so the next run needs no new TAN setup."""
    state = base64.b64encode(client.deconstruct(including_private=True)).decode()
    fresh = secrets_store.load()  # the assistant may have changed other fields meanwhile
    fresh["fints_state"] = state
    secrets_store.save(fresh)
    secrets["fints_state"] = state
