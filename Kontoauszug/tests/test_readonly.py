import ast
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
FORBIDDEN = {"simple_sepa_transfer", "sepa_transfer", "sepa_debit", "add_payment"}


def violations(source):
    """Names of attributes/calls that would initiate a payment."""
    found = []
    for node in ast.walk(ast.parse(source)):
        name = node.attr if isinstance(node, ast.Attribute) else getattr(node, "id", None)
        if name and (name in FORBIDDEN or name.startswith("sepa_") or "transfer" in name):
            found.append(name)
    return found


def test_detector_flags_payment_calls():
    assert violations("client.simple_sepa_transfer(a)") == ["simple_sepa_transfer"]
    assert violations("f = client.sepa_debit") == ["sepa_debit"]
    assert violations("add_payment(x)") == ["add_payment"]
    assert violations("client.do_transfer_now()") == ["do_transfer_now"]
    assert violations("client.get_sepa_accounts(); client.get_statements()") == []


def test_no_payment_calls_in_code():
    dirs = ("common", "sync", "printer", "assistant")
    files = [f for d in dirs for f in (ROOT / d).rglob("*.py")]
    assert files
    bad = {str(f.relative_to(ROOT)): v for f in files if (v := violations(f.read_text()))}
    assert not bad
