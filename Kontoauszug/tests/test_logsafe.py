import logging

import pytest

from common import logsafe


@pytest.mark.parametrize(
    "text",
    [
        "login pin=1234 ok",
        "data {'pin': '1234'}",
        'data {"pin": "1234"}',
        "PIN 123456",
        "tan=654321,next",
        "Password: hunter2 end",
        "pin is 1234",
        "pin_code=1234",
        "PIN='12 34 hunter2'",
        "user typed TAN 654321 now",
    ],
)
def test_redact(text):
    out = logsafe.redact(text)
    assert "1234" not in out and "654321" not in out and "hunter2" not in out
    assert "***" in out


def test_other_text_untouched():
    assert logsafe.redact("tan_required for account 42") == "tan_required for account 42"


def make_logger(name, stream):
    logger = logging.getLogger(name)
    logger.handlers.clear()
    handler = logging.StreamHandler(stream)
    handler.addFilter(logsafe.RedactFilter())
    logger.addHandler(handler)
    return logger


def test_filter_redacts_args_and_exceptions(capsys):
    import io

    stream = io.StringIO()
    log = make_logger("t.filter", stream)
    log.error("fail pin=%s", "9999")
    try:
        raise RuntimeError("bad tan=424242")
    except RuntimeError:
        log.exception("boom")
    out = stream.getvalue()
    assert "9999" not in out and "424242" not in out
    assert "fail pin***" in out


def test_setup_logging_filters_third_party_loggers(capsys):
    root = logging.getLogger()
    before = list(root.handlers)
    try:
        log = logsafe.setup_logging("t.setup")
        logsafe.setup_logging("t.setup")
        added = [h for h in root.handlers if h not in before]
        assert len(added) == 1
        log.warning("pin=5555")
        logging.getLogger("fints.client").warning("sending TAN 777777")
        err = capsys.readouterr().err
        assert "5555" not in err and "777777" not in err and "pin***" in err
    finally:
        root.handlers[:] = before


def test_fints_and_urllib3_debug_not_emitted(capfd):
    root = logging.getLogger()
    saved = root.handlers[:], root.level
    root.handlers.clear()
    try:
        logsafe.setup_logging("t")
        logging.getLogger("fints.connection").debug("Sending HNSHA pin=987654")
        logging.getLogger("urllib3.connectionpool").debug("POST secret987654")
        logging.getLogger("fints.connection").warning("fine")
    finally:
        root.handlers[:], root.level = saved
        logging.getLogger("fints").setLevel(logging.NOTSET)
        logging.getLogger("urllib3").setLevel(logging.NOTSET)
    err = capfd.readouterr().err
    assert "987654" not in err and "fine" in err
