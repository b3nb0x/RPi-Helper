import logging
import re

# Redacts everything after pin/tan/passw* up to the end of the line. Over-eager on purpose
# ("TAN required" -> "TAN***"): a lost log detail is cheap, a leaked PIN is not.
# The status keyword "tan_required" carries no secret and stays readable.
_SECRET = re.compile(r"\b(pin|tan(?!_required)|passw)\w*.*", re.IGNORECASE)


def redact(text):
    return _SECRET.sub(r"\1***", text)


class RedactFilter(logging.Filter):
    def filter(self, record):
        record.msg = redact(record.getMessage())
        record.args = None
        if record.exc_info:
            record.exc_text = redact(logging.Formatter().formatException(record.exc_info))
            record.exc_info = None
        if record.stack_info:
            record.stack_info = redact(record.stack_info)
        return True


def setup_logging(name):
    """Log to stderr (journald picks it up). The filter sits on the root handler so records
    from third-party loggers (fints, urllib3) are redacted too."""
    root = logging.getLogger()
    if not any(isinstance(f, RedactFilter) for h in root.handlers for f in h.filters):
        handler = logging.StreamHandler()
        handler.addFilter(RedactFilter())
        handler.setFormatter(logging.Formatter("%(name)s %(levelname)s %(message)s"))
        root.addHandler(handler)
        root.setLevel(logging.INFO)
    for noisy in ("fints", "urllib3"):  # python-fints logs whole messages, PIN included, at DEBUG
        logging.getLogger(noisy).setLevel(logging.WARNING)
    return logging.getLogger(name)
