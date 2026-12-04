"""The box may only READ from the bank. Allowlist for fints imports, a ban on anything that
smells like a payment, and a ban on dynamic code that could dodge both."""

import ast
import re
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
PAYMENT = re.compile(r"sepa_transfer|sepa_debit|transfer|HKCC|HKDS|HKDM|HKTU|HKIP|add_payment"
                     r"|simple_sepa", re.IGNORECASE)
DYNAMIC = re.compile(r"getattr|setattr|__import__|importlib|eval|exec")
ALLOWED_MODULES = {"fints.client", "fints.exceptions", "fints.formals", "fints.hhd.flicker",
                   "fints.segments.statement"}
ALLOWED_NAMES = {"fints.formals": re.compile(r"StatementFormat"),
                 "fints.segments.statement": re.compile(r"HKEKA\d*")}
# Methods the code may use on FinTS client objects.
ALLOWED_CLIENT_ATTRS = {
    "get_sepa_accounts", "get_statements", "get_statement", "get_tan_mechanisms",
    "get_tan_media", "is_tan_media_required",
    "fetch_tan_mechanisms", "set_tan_mechanism", "set_tan_medium", "init_tan_response",
    "send_tan", "pause_dialog", "resume_dialog", "deconstruct", "_find_highest_supported_command"}


def violations(source):
    found = []
    for node in ast.walk(ast.parse(source)):
        if isinstance(node, ast.Import):
            found += [a.name for a in node.names
                      if (a.name.split(".")[0] == "fints" and a.name not in ALLOWED_MODULES)
                      or DYNAMIC.fullmatch(a.name)]
        elif isinstance(node, ast.ImportFrom):
            mod = node.module or ""
            if mod.split(".")[0] == "importlib":
                found.append(mod)
            if mod.split(".")[0] != "fints":
                continue
            for a in node.names:
                full = f"{mod}.{a.name}"
                ok = (mod in ALLOWED_MODULES and (mod not in ALLOWED_NAMES
                                                  or ALLOWED_NAMES[mod].fullmatch(a.name))
                      or full in ALLOWED_MODULES)  # from fints.hhd import flicker
                if not ok:
                    found.append(full)
        names = [getattr(node, k) for k in ("id", "attr", "name", "arg") if
                 isinstance(getattr(node, k, None), str)]
        if isinstance(node, ast.Constant) and isinstance(node.value, str):
            names.append(node.value)
        found += [n for n in names if PAYMENT.search(n) or DYNAMIC.fullmatch(n)]
    return found


def test_detector_flags_payment_calls():
    assert violations("client.simple_sepa_transfer(a)") == ["simple_sepa_transfer"]
    assert violations("f = client.sepa_debit") == ["sepa_debit"]
    assert violations("add_payment(x)") == ["add_payment"]
    assert violations("client.do_transfer_now()") == ["do_transfer_now"]
    assert violations("client.get_sepa_accounts(); client.get_statements()") == []
    assert violations("c.HKCCS1") == ["HKCCS1"]


def test_detector_flags_string_and_dynamic_tricks():
    assert violations("x = 'sepa_Transfer'") == ["sepa_Transfer"]
    assert violations("getattr(c, 'x')") == ["getattr"]
    assert violations("__import__('fints')") == ["__import__"]
    assert "importlib" in violations("import importlib")
    assert violations("eval('1')") == ["eval"] and violations("exec('1')") == ["exec"]
    assert violations("def __getattr__(n): pass") == []  # module hook, not the builtin


def test_detector_import_allowlist():
    ok = ("from fints.client import FinTS3PinTanClient\nfrom fints.exceptions import X\n"
          "from fints.formals import StatementFormat\nfrom fints.hhd import flicker\n"
          "from fints.segments.statement import HKEKA3, HKEKA5\nimport fints.client\n")
    assert violations(ok) == []
    assert violations("from fints.formals import Amount") == ["fints.formals.Amount"]
    assert violations("from fints.segments.statement import HIKAZ") == [
        "fints.segments.statement.HIKAZ"]
    assert violations("from fints.segments.debit import X") == ["fints.segments.debit.X"]
    assert violations("import fints.utils") == ["fints.utils"]
    assert violations("from fints import client") == []


def test_no_payment_calls_in_code():
    dirs = ("common", "sync", "printer", "assistant")
    files = [f for d in dirs for f in (ROOT / d).rglob("*.py")]
    assert files
    bad = {str(f.relative_to(ROOT)): v for f in files if (v := violations(f.read_text()))}
    assert not bad


def test_client_attributes_are_allowlisted():
    used = set()
    for d in ("sync", "assistant"):
        for f in (ROOT / d).rglob("*.py"):
            used |= set(re.findall(r"\b(?:client|fints|c)\.(\w+)", f.read_text()))
    # only look at names that are FinTS operations, not e.g. client.session of the test client
    ops = {u for u in used if u.startswith(("get_", "set_", "fetch_", "send_", "init_", "pause_",
                                           "resume_", "deconstruct", "_find"))}
    assert ops <= ALLOWED_CLIENT_ATTRS, ops - ALLOWED_CLIENT_ATTRS
